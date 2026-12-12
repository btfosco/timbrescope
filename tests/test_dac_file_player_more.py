"""The test-file route with the program playing its own files, further [design 4.3]: what a play must give before a
part is taken from it (a header read whole, of the part asked for; a reading that lies wholly in the settled signal),
the hookup and the DAC check following who plays the files, a part left out never standing as a whole run, and the
player's own failures and housekeeping.

Nothing here plays a sound: as in test_dac_file_player, the computer's player is given stand-ins for its subprocess
and timer, and the demo's player plays through a simulated DAC into the simulated analyzer (unpaced), its waits for
the input relays run on the DAC's time base where a test says so."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from app import dacplayer as DP
from app import dacsource as DS
from dac.files import header as H
from dac.files.wav import read_wav, write_wav

from dac.run import Plan
from qa403.fake import FakeAnalyzer
from tests.test_dac_file_player import (_Deaf, _analyzer, _ctx, _dac, _native_dir, _only, _settings,  # noqa: F401
                                        _settling, _silent_outputs)


class _Garbled(DP.SimulatedPlayer):
    """The demo's player, playing for the plays listed in `garbled` (from 1), or for every play of a file whose name
    begins with one of `files`, a copy of it whose header symbols are silent: its pilot is whole, so the header reader
    finds a start and a fit, but no number."""

    def __init__(self, sim, qa, garbled=(), files=(), **kw):
        super().__init__(sim, qa, **kw)
        self.garbled, self.files, self.n = set(garbled), tuple(files), 0

    def _begin(self, src, after_s, gen):
        self.n += 1
        if self.n in self.garbled or (self.files and Path(src).name.startswith(self.files)):
            codes, rate, bits = read_wav(src)
            a, _ = H.symbol_span(0, rate)
            _, b = H.symbol_span(H.SYMBOLS - 1, rate)
            codes = np.array(codes, dtype=np.int64)
            codes[a:b] = 0
            out = Path(src).with_name(Path(src).stem + "-garbled.wav")
            write_wav(out, codes, rate, bits)
            src = out
        super()._begin(src, after_s, gen)


# ---- A: a part the program played is taken only from its own header, read whole ---------------------------------

def test_a_play_whose_header_is_not_read_is_played_again_never_named_by_the_user(tmp_path, monkeypatch):
    fake, qa = _analyzer()
    s = _settings()
    _only(monkeypatch, "thd", ("t60",), s)
    ctx = _ctx(qa, s, tmp_path)
    ctx.dac_player = _Garbled(_dac(), qa, garbled=(1,))
    raw = DS.acquire(ctx, "thd")
    row = raw.meta["parts"][0]
    play = row["meta"]["play"]
    assert play["tries"] == 2, play
    assert play["missed"][0]["kind"] == "header" and "not the header's symbols" in play["missed"][0]["why"]
    assert row["meta"]["namedBy"] == "header" and row["meta"]["header"]["number"] == 1
    assert "namedByWords" not in row["meta"]
    _silent_outputs(fake)


def test_a_play_never_identified_leaves_the_part_out(tmp_path, monkeypatch):
    fake, qa = _analyzer()
    s = _settings()
    _only(monkeypatch, "thd", ("t0", "t60"), s)
    monkeypatch.setattr(DS, "LEAD_INS", (("", 0.0), ("noise", 0.5)))
    monkeypatch.setattr(DS, "PLAYED_TRIES", 2)
    ctx = _ctx(qa, s, tmp_path)
    ctx.dac_player = _Garbled(_dac(), qa, files=("0002",))        # every play of the second part
    raw = DS.acquire(ctx, "thd")
    assert [r["name"] for r in raw.meta["parts"]] == ["t0"]
    assert raw.meta["leftOut"][0]["name"] == "t60"
    assert all(m["kind"] == "header" for m in raw.meta["leftOut"][0]["missed"])
    _silent_outputs(fake)


# ---- B: who plays the files is part of the hookup and of the DAC check it counts under ---------------------------------

from tests.test_dac_controller import checked, confirm, ctl  # noqa: E402,F401  (ctl: the fixture)


def test_switching_who_plays_the_files_withdraws_the_hookup(ctl):
    ctl.patch_settings({"dac": {"source": "Test files", "player": "I play them"}})
    person = ctl.hookup_info()["key"]
    assert person.startswith("dac|Test files|test-files|PCM|") and "|player I play them" in person
    confirm(ctl)
    assert ctl.hookup_info()["confirmed"]
    ctl.patch_settings({"dac": {"player": "This computer"}})
    info = ctl.hookup_info()
    assert not info["confirmed"] and info["key"] != person and "|player This computer" in info["key"]
    assert "who plays the files, from I play them to This computer" in ctl.log()[-1]["text"]
    assert "this computer's sound output" in " ".join(info["checks"])
    # the audio-device route names no player: its key is as it was
    ctl.patch_settings({"dac": {"source": "Audio device"}})
    assert "player" not in ctl.hookup_info()["key"]


def test_a_dac_check_made_with_the_other_player_is_not_this_ones(ctl):
    ctl.patch_settings({"dac": {"source": "Test files", "player": "I play them"}})
    rid = checked(ctl, l1=-0.5, l2=1.99)
    with ctl.lock:
        assert ctl._dac_last()[0] == rid
    ctl.patch_settings({"dac": {"player": "This computer"}})
    with ctl.lock:
        assert ctl._dac_last() is None
        assert "with the files played by you" in (ctl._dac_checked_otherwise() or "")
    assert ctl.dac_info()["l1Dbfs"] is None


def test_a_kept_check_with_no_player_counts_as_played_by_the_person(ctl):
    ctl.patch_settings({"dac": {"source": "Test files", "player": "I play them"}})
    with ctl.lock:
        old = {k: (dict(v) if isinstance(v, dict) else v) for k, v in ctl.settings.items()}
    old["dac"].pop("player")                    # a check kept before who plays the files was a setting
    with ctl.lock:
        assert ctl._dac_key(old) == ctl._dac_key(ctl.settings)
        ctl.settings["dac"]["player"] = "This computer"
        assert ctl._dac_key(old) != ctl._dac_key(ctl.settings)


# ---- C: every reading lies wholly in the settled signal, placed on the acquisition clock ------------------------------

def _plans_as_planned(monkeypatch, meas, names, s):
    """The measurement's own plans for these parts, as it makes them (their seconds and their ranges, "two" for the
    harmonics' parts), and no others."""
    keep = [p for p in DS.plans(meas, s) if p.name in names]
    monkeypatch.setattr(DS, "plans", lambda meas, s, l1_dbfs=None, **kw: keep)
    return keep


def _quarters_db(x, fs, hz):
    """The tone's level at hz in each quarter of a capture, dB re 1 V (a fit of a sine and cosine at hz)."""
    x = np.asarray(x, float)
    out = []
    for q in np.array_split(x, 4):
        t = np.arange(len(q)) / fs
        a = 2.0 * np.mean(q * np.cos(2 * np.pi * hz * t))
        b = 2.0 * np.mean(q * np.sin(2 * np.pi * hz * t))
        out.append(20 * np.log10(max(np.hypot(a, b), 1e-12)))
    return out


def _all_steady(raw, row, hz=997.0, fs=48000, full_scale_v=2.0):
    """Every capture of the part (its own, one range up, the first again) holds the steady tone throughout, at the
    level it was sent at (the sharp DAC's 2 V at full scale): no quarter of it lies in the header's idle, the closing
    pilot or the silence after the file, and silence throughout never passes."""
    from dac.model import SignalSpec
    level = float(SignalSpec.from_json(row["spec"]).level)
    want = 20 * np.log10(full_scale_v * 10 ** (level / 20.0) * np.sqrt(2.0))      # the tone's peak, dB re 1 V
    got = {}
    for tag in ("", "@up", "@again"):
        key = row["name"] + tag + ":L"
        if key in raw.arrays:
            q = _quarters_db(raw.arrays[key], fs, hz)
            got[tag or "first"] = q
            assert max(q) - min(q) < 0.5, (row["name"], tag, q)
            assert all(abs(x - want) < 1.0 for x in q), (row["name"], tag, q, want)
    return got


@pytest.mark.parametrize("settle", [0.3, 1.5, 2.0])     # 1.5 s: settle_s with no release time kept
@pytest.mark.parametrize("known", [True, False])
def test_readings_on_the_normal_range_sequence_lie_in_the_settled_signal(tmp_path, monkeypatch, settle, known):
    """Level & distortion's t60 on its own plan (the range, one up, the first again), the analyzer waiting `settle`
    for its relays at each change while the DAC plays on: each reading taken is the steady tone throughout, and one
    that can't be placed whole in the signal is not taken (said so), never taken past the file's end. With the DAC's
    level not known the header is recorded on the highest range and every reading is a further record."""
    from tests.test_dac_file_player import _analyzer as mk
    fake, qa = mk(settle_s=settle, gap_s=0.1, settling=True)
    s = _settings(readS=0.5)
    plan = _plans_as_planned(monkeypatch, "thd", ("t60",), s)[0]
    assert plan.ranges == "two"
    ctx = _ctx(qa, s, tmp_path)
    if known:
        ctx.dac_levels = {"l1Dbfs": 0.0, "l2V": 2.0}
    ctx.dac_player = DP.SimulatedPlayer(_dac(), qa)
    raw = DS.acquire(ctx, "thd")
    row = raw.meta["parts"][0]
    got = _all_steady(raw, row)
    assert "first" in got
    notes = " ".join(row["meta"].get("notes") or [])
    if not row["up"]:
        assert "was not taken" in notes
    if row["up"] and not row["again"]:
        assert "The first range read again (7.2 item 3) was not taken" in notes
    _silent_outputs(fake)


def test_a_reading_whose_header_ended_late_is_not_taken_from_the_header_idle(tmp_path, monkeypatch):
    """The player starting late: the header is read near the end of the span, the reading taken after it on its own
    range lies in the signal, not in the half second of dither after the symbols."""
    from tests.test_dac_file_player import _analyzer as mk
    fake, qa = mk(settle_s=0.3, gap_s=0.1, settling=True)
    s = _settings(readS=0.5)
    _plans_as_planned(monkeypatch, "thd", ("t60",), s)
    monkeypatch.setattr(DS, "PLAY_AFTER_S", 0.6)          # the player sounds late in the span's allowance
    ctx = _ctx(qa, s, tmp_path)
    ctx.dac_player = DP.SimulatedPlayer(_dac(), qa)
    raw = DS.acquire(ctx, "thd")
    _all_steady(raw, raw.meta["parts"][0])
    _silent_outputs(fake)


# ---- D: a part left out never passes for a whole run ---------------------------------------------------------------

class _DeafTo(DP.SimulatedPlayer):
    """The demo's player, playing nothing for the files of the parts named (as a DAC that never woke for them)."""

    def __init__(self, sim, qa, parts=(), **kw):
        super().__init__(sim, qa, **kw)
        self.parts = tuple(parts)

    def play(self, path, **kw):
        name = Path(path).stem.split("-", 1)[1] if "-" in Path(path).stem else ""
        from dac.sink.files import _slug
        if any(name == _slug(p) for p in self.parts):
            self.stop()
            return
        super().play(path, **kw)


def _check_run(tmp_path, monkeypatch, gone, levels=None):
    """A DAC check of t20 and the ladder alone, the parts in `gone` never heard; analysed."""
    from app import dacanalyse as DA
    fake, qa = _analyzer()
    s = _settings(readS=0.3)
    names = ("t20",) + tuple(f"ladder:{x:g}" for x in DS.LADDER_DBFS)
    _plans_as_planned(monkeypatch, "dac", names, s)
    monkeypatch.setattr(DS, "LEAD_INS", (("", 0.0),))
    monkeypatch.setattr(DS, "PLAYED_TRIES", 1)
    ctx = _ctx(qa, s, tmp_path)
    if levels:
        ctx.dac_levels = levels
    ctx.dac_player = _DeafTo(_dac(), qa, parts=gone)
    raw = DS.acquire(ctx, "dac")
    assert sorted(x["name"] for x in raw.meta.get("leftOut") or []) == sorted(gone)
    return raw, DA.analyse(raw, s)


def test_a_ladder_step_left_out_is_never_interpolated_across(tmp_path, monkeypatch):
    raw, res = _check_run(tmp_path, monkeypatch, ("ladder:-3",))
    rec = res["dac"]["record"]
    # the sharp DAC reaches neither -40 dB THD+N nor the shortfall by full scale: with every step read, L1 is full
    # scale; with -3 dBFS missing nothing above -6 dBFS is known, so L1 is not known, and says why
    assert rec["l1Dbfs"] is None and "ladder:-3" in (rec.get("l1Why") or ""), rec.get("l1Why")
    assert "left out" in rec["l1Why"]
    # the path check that reads the ladder names the step it did not see, and does not read "confirmed" for the run
    level = next(p for p in res["dac"]["paths"] if p["name"] == "level")
    assert level["word"] != "confirmed" and "ladder:-3" in level["detail"], level


def test_a_check_whose_ladder_was_left_out_hands_on_no_earlier_levels(tmp_path, monkeypatch):
    gone = tuple(f"ladder:{x:g}" for x in DS.LADDER_DBFS)
    raw, res = _check_run(tmp_path, monkeypatch, gone, levels={"l1Dbfs": -0.5, "l2V": 1.99})
    rec = res["dac"]["record"]
    assert rec["l1Dbfs"] is None and rec["l2V"] is None, (rec.get("l1Dbfs"), rec.get("l2V"))
    assert "left out" in (rec.get("l1Why") or "")


def test_continuity_says_which_parts_it_did_not_see(tmp_path, monkeypatch):
    raw, res = _check_run(tmp_path, monkeypatch, ("ladder:-10",))
    cont = next(p for p in res["dac"]["paths"] if p["name"] == "continuity")
    assert cont["word"] != "confirmed", cont
    assert "ladder:-10" in cont["detail"] and "left out" in cont["detail"]
    assert cont["figures"]["leftOut"] == ["ladder:-10"]


# ---- E to N, and the bench's own findings: the player's failures, timing and housekeeping ---------------------------

from tests.test_dac_file_player import _Proc, _Timer  # noqa: E402


class _Now(_Timer):
    """A timer that fires as it is started (the simulated record takes no time)."""

    def start(self):
        self.fire()


def _sounding(fake, sim, log, codes=None):
    """A stand-in for subprocess.Popen whose process sounds the file it is given through the simulated DAC, 0.12 s
    after it is started, falls silent when killed, and ends with the codes given in turn (None: it runs on)."""
    codes = list(codes or [])

    def popen(args, **kw):
        assert fake._whole_buffer             # started while the analyzer's samples flow
        p = _Proc(log, args, exit_code=codes.pop(0) if codes else None,
                  on_kill=lambda: sim.stop(float(fake.source_time_s)), **kw)
        DP.play_through(sim, Path(args[-1]), float(fake.source_time_s) + 0.12)
        return p
    return popen


def test_a_missing_player_fails_at_once_before_anything_is_recorded_or_copied(tmp_path, monkeypatch):
    fake, qa = _analyzer()
    s = _settings()
    _only(monkeypatch, "thd", ("t60",), s)
    ctx = _ctx(qa, s, tmp_path)
    ctx.dac_player = DP.ComputerPlayer(command=str(tmp_path / "no-such-player"), folder=tmp_path / "c")
    streams = fake.streams
    with pytest.raises(DS.Refusal) as e:
        DS.acquire(ctx, "thd")
    assert e.value.code == "dac_not_built" and "is not here" in e.value.words and "I play them" in e.value.words
    assert fake.streams == streams and not (tmp_path / "c").exists() and not (tmp_path / "files").exists()


@pytest.mark.parametrize("code", [1, 0])
def test_a_play_whose_player_stopped_early_is_not_taken_from_the_silence(tmp_path, monkeypatch, code):
    """The player sounds the header and stops (an error, or ending early): the reading after it is never taken from
    the silence; the part is played again."""
    fake, qa = _analyzer()
    s = _settings()
    _only(monkeypatch, "thd", ("t60",), s)
    sim = _dac()
    fake.source = sim
    log = []
    ctx = _ctx(qa, s, tmp_path)
    ctx.dac_player = DP.ComputerPlayer(popen=_sounding(fake, sim, log, codes=[code]), timer=_Now,
                                       folder=tmp_path / "c")
    raw = DS.acquire(ctx, "thd")
    play = raw.meta["parts"][0]["meta"]["play"]
    assert play["tries"] == 2 and play["missed"][0]["kind"] == "player", play["missed"]
    assert ("exit code 1" if code else "before its part had played through") in play["missed"][0]["why"]
    ctx.dac_player.close()


def test_a_player_that_starts_late_gets_a_longer_allowance_on_the_retry(tmp_path, monkeypatch):
    fake, qa = _analyzer()
    s = _settings()
    _only(monkeypatch, "thd", ("t60",), s)

    class Late(DP.SimulatedPlayer):           # sounds 2 s after it is started, every time
        def _begin(self, src, after_s, gen):
            super()._begin(src, after_s + 2.0, gen)
    ctx = _ctx(qa, s, tmp_path)
    ctx.dac_player = Late(_dac(), qa)
    raw = DS.acquire(ctx, "thd")
    play = raw.meta["parts"][0]["meta"]["play"]
    assert play["tries"] >= 2, play
    assert play["missed"][0]["timings"]["startAllowS"] == pytest.approx(DS.PLAY_START_S)
    assert play["startAllowS"] > DS.PLAY_START_S


def test_the_lead_in_copy_is_made_before_the_record_begins(tmp_path, monkeypatch):
    fake, qa = _analyzer()
    s = _settings()
    _only(monkeypatch, "thd", ("t60",), s)
    made = []
    was = DP.with_lead

    def watched(*a, **k):
        made.append(fake._whole_buffer)
        return was(*a, **k)
    monkeypatch.setattr(DP, "with_lead", watched)
    ctx = _ctx(qa, s, tmp_path)
    ctx.dac_player = _Deaf(_dac(), qa, deaf=(1,))
    DS.acquire(ctx, "thd")
    assert made == [False]                    # one copy, for the retry, and not inside the record


def test_a_player_that_cannot_be_stopped_is_said_and_no_other_is_started(tmp_path):
    from tests.test_dac_file_player import _wav

    class Stuck(_Proc):
        def kill(self):
            self.log.append(("kill", self.args[-1]))      # it stays running

        def wait(self, timeout=None):
            import subprocess
            raise subprocess.TimeoutExpired(self.args, timeout)
    a = tmp_path / "a.wav"
    _wav(a)
    log = []
    p = DP.ComputerPlayer(popen=lambda args, **kw: Stuck(log, args, **kw), folder=tmp_path / "c")
    p.play(a)
    p.stop()
    assert "could not be stopped" in p.status()["words"]
    p.play(a)
    assert [w for w, _ in log].count("start") == 1      # never two at once
    assert "could not be stopped" in p.status()["words"]


def test_a_file_written_again_after_the_run_took_it_never_plays_as_the_part(tmp_path, monkeypatch):
    fake, qa = _analyzer()
    s = _settings()
    _only(monkeypatch, "thd", ("t60",), s)
    ctx = _ctx(qa, s, tmp_path)
    ctx.dac_player = DP.SimulatedPlayer(_dac(), qa)

    def progress(k, n, msg):
        if k == 0:                            # someone writes the file again just before it plays
            wav = next((tmp_path / "files").glob("0001-*.wav"))
            codes, rate, bits = read_wav(wav)
            write_wav(wav, np.asarray(codes, np.int64) // 2, rate, bits)
    ctx.progress = progress
    from app import engine as E
    with pytest.raises(E.MeasureError) as e:
        DS.acquire(ctx, "thd")
    assert "changed after the run took it" in str(e.value)


def test_readings_over_time_keep_their_step_when_the_program_plays(tmp_path, monkeypatch):
    """[AES17 6.2.5]: the trend's readings are taken their step apart, first frame to first frame, as the plan has
    them, not one straight after the other."""
    fake, qa = _analyzer()
    # (the wait for the input to settle off, as this test was made: the wait between parts ends up to about 0.13 s past
    # its due on this simulated analyzer, a record's overhead, which the wait to settle only shifts from part to part)
    s = _settings(readS=0.3, settleS=0.0)
    s["trend"].update(by="Time", duration=30.0, every=10)
    ps = DS.plans("trend", s)
    step = DS._stab(s, 0.3).step_s
    assert step == pytest.approx(10.0)
    ctx = _ctx(qa, s, tmp_path)
    ctx.dac_player = DP.SimulatedPlayer(_dac(), qa)
    raw = DS.acquire(ctx, "trend")
    at = [r["meta"]["atS"] for r in raw.meta["parts"] if r["name"].startswith("stab:")]
    assert len(at) == len([p for p in ps if p.name.startswith("stab:")]) >= 3
    gaps = np.diff(at)
    # never more than the step apart; after the first wait has learnt how long a play takes to its reading, near it
    assert np.all(gaps <= step + 0.05) and np.all(gaps[1:] >= step - 0.5), gaps


def test_a_run_where_nothing_is_heard_keeps_every_plays_timings_in_the_log_and_the_record(tmp_path, monkeypatch):
    fake, qa = _analyzer()
    s = _settings()
    _only(monkeypatch, "thd", ("t0", "t60"), s)
    monkeypatch.setattr(DS, "LEAD_INS", (("", 0.0), ("noise", 0.5)))
    monkeypatch.setattr(DS, "PLAYED_TRIES", 2)
    ctx = _ctx(qa, s, tmp_path)
    ctx.dac_player = _Deaf(_dac(), qa, deaf=("all",))
    said = []
    ctx.dac_log = said.append
    ctx.dac_diag_dir = tmp_path / "diag"
    with pytest.raises(DS.Refusal) as e:
        DS.acquire(ctx, "thd")
    plays = [w for w in said if "Play " in w]
    assert len(plays) == 4 and all("listening began" in w for w in plays), said   # each miss, as it happened
    gone = e.value.details["leftOut"]
    assert [g["name"] for g in gone] == ["t0", "t60"] and all(m["timings"] for g in gone for m in g["missed"])
    # each failed play's record is kept, to be looked at afterwards
    kept = sorted((tmp_path / "diag").glob("*.npz"))
    assert len(kept) == 4
    z = np.load(kept[0])
    assert z["left"].dtype == np.float32 and int(z["fs"]) == 48000 and "listenS" in str(z["play"])


def test_a_dac_that_needs_a_lead_in_gets_it_from_the_first_play_of_every_later_part(tmp_path, monkeypatch):
    """A DAC that mutes for the first 0.8 s of every stream (the bench's T+A drops to No Data between files): once a
    lead-in has worked, the later parts start with it, and the run's record keeps it for the next run."""
    fake, qa = _analyzer()
    s = _settings()
    _only(monkeypatch, "thd", ("t0", "t60", "t20"), s)

    class Muting(_Deaf):
        def _begin(self, src, after_s, gen):
            codes, rate, bits = read_wav(src)
            codes = np.array(codes, dtype=np.int64)
            codes[:int(0.8 * rate)] = 0
            out = Path(src).with_name(Path(src).stem + "-muted.wav")
            write_wav(out, codes, rate, bits)
            super()._begin(out, after_s, gen)
    ctx = _ctx(qa, s, tmp_path)
    ctx.dac_player = player = Muting(_dac(), qa)
    raw = DS.acquire(ctx, "thd")
    assert [(lead, secs) for _, lead, secs in player.plays] == [("", 0.0), ("noise", 1.5), ("noise", 1.5),
                                                                ("noise", 1.5)]
    assert raw.meta["plays"]["leadIn"] == ["noise", 1.5]
    # the next run, with the check's record carrying it, starts there
    ctx = _ctx(qa, s, tmp_path / "again")
    ctx.dac_levels = {"leadIn": ["noise", 1.5]}
    ctx.dac_player = player = Muting(_dac(), qa)
    DS.acquire(ctx, "thd")
    assert [lead for _, lead, _ in player.plays] == ["noise"] * 3


def test_listening_counts_the_time_it_takes_not_the_probes_frames(tmp_path, monkeypatch):
    fake, qa = _analyzer(gap_s=1.0)          # each probe's round trip takes a second
    fake.source = _dac()                     # (the simulated time runs while a DAC is attached, playing nothing)
    monkeypatch.setattr(DS, "LISTEN_MOST_S", 3.0)
    s = _settings()
    _only(monkeypatch, "thd", ("t60",), s)
    ctx = _ctx(qa, s, tmp_path, pause=lambda w, d: None)    # nobody plays anything
    streams = []
    was = DS._FileListener._probe

    def probe(self, seq):
        streams.append(1)
        return was(self, seq)
    monkeypatch.setattr(DS._FileListener, "_probe", probe)
    with pytest.raises(DS.Refusal):
        DS.acquire(ctx, "thd")
    per_ask = len(streams) / DS.FILE_TRIES
    assert per_ask <= 5, per_ask              # 3 s of listening at over a second a probe, not 3 s of their frames


def test_an_unplugged_analyzer_halts_the_programs_player(ctl):
    from app.controller import Job
    halted = []

    class Player:
        def halt(self):
            halted.append(True)
    job = Job("j1", "run", ["noise"])
    job.dac_player = Player()
    with ctl.lock:
        ctl.job = job
        ctl._lost(ctl.qa)
    assert halted == [True]


def test_the_dac_pages_steps_follow_who_plays_the_files():
    import json
    root = Path(__file__).resolve().parents[1]
    steps = " ".join(json.loads((root / "app" / "ui" / "help.json").read_text(encoding="utf-8"))["guides"]["dac"]["steps"])
    assert "plays each one itself" in steps and "I play them" in steps


# ---- round two -------------------------------------------------------------------------------------------------------

def test_a_check_with_no_levels_of_its_own_never_reads_an_earlier_checks_as_this_runs(tmp_path, monkeypatch):
    """Within the same check: once max_levels found no L1 or L2, no later procedure (path.level among them) takes the
    earlier check's as this run's full-scale output; the earlier one is named only as the earlier one."""
    gone = tuple(f"ladder:{x:g}" for x in DS.LADDER_DBFS)
    raw, res = _check_run(tmp_path, monkeypatch, gone, levels={"l1Dbfs": -0.5, "l2V": 1.99})
    level = next(p for p in res["dac"]["paths"] if p["name"] == "level")
    assert level["figures"].get("l2V") != 1.99, level
    assert not level["detail"].startswith("Full-scale output 1.99 V"), level["detail"]


@pytest.mark.parametrize("proc, gone, downgraded", [
    ("path.level", "lvl:0", True),               # the level sweep's full-scale step: path.level reads it
    ("path.level", "lvl:-40", False),            # a step it never reads
    ("path.dop", "dsd:silence", False),          # the silence pattern: DoP reads the decoded tones alone
    ("path.dop", "dsd:t20", True),
    ("path.deemphasis", "f:1000:-1", False),     # de-emphasis reads the response at -20 dB alone
    ("path.deemphasis", "f:1000:-20", True),
])
def test_a_path_check_is_qualified_by_the_parts_it_reads_and_no_others(proc, gone, downgraded):
    from app import dacanalyse as DA
    from dac import model as M
    pc = M.PathCheck(proc.split(".")[1], "confirmed", "As read.", {})
    res = M.Result(procedure=proc, checks=[pc], record={"path": {pc.name: pc.to_json()}})
    DA._left_out_paths(res, proc, {"leftOut": [{"name": gone}], "l1Dbfs": 0.0})
    assert (res.checks[0].word == "cannot tell") is downgraded, res.checks[0]
    assert (gone in res.checks[0].detail) is downgraded


class _DiesAt(_Proc):
    """A stand-in process that sounds its file and then stops by itself (exit `code`) once the analyzer has begun its
    `after`-th record after the play's own."""

    def __init__(self, log, args, fake=None, after=1, code=1, **kw):
        super().__init__(log, args, **kw)
        self.fake, self.at, self.code = fake, fake.streams + after, code

    def poll(self):
        if self.returncode is None and self.fake.streams > self.at:
            self.returncode = self.code
        return self.returncode


@pytest.mark.parametrize("code", [1, 0])
def test_a_player_that_stops_during_the_range_up_has_the_part_played_again(tmp_path, monkeypatch, code):
    """Level & distortion's t60 on its own plan (the range, one up, the first again): the player stops while the
    reading one range up is recorded (an error, or its own early end): that record is never kept as a reading; the
    part is played again."""
    fake, qa = _analyzer()
    s = _settings(readS=0.5)
    _plans_as_planned(monkeypatch, "thd", ("t60",), s)
    sim = _dac()
    fake.source = sim
    log, n = [], {"k": 0}

    def popen(args, **kw):
        n["k"] += 1
        DP.play_through(sim, Path(args[-1]), float(fake.source_time_s) + 0.12)
        if n["k"] == 1:
            return _DiesAt(log, args, fake=fake, after=1, code=code,
                           on_kill=lambda: sim.stop(float(fake.source_time_s)), **kw)
        return _Proc(log, args, on_kill=lambda: sim.stop(float(fake.source_time_s)), **kw)
    ctx = _ctx(qa, s, tmp_path)
    ctx.dac_levels = {"l1Dbfs": 0.0, "l2V": 2.0}          # the reading cut from the span: the range up is the next
    ctx.dac_player = DP.ComputerPlayer(popen=popen, timer=_Now, folder=tmp_path / "c")
    raw = DS.acquire(ctx, "thd")
    row = raw.meta["parts"][0]
    play = row["meta"]["play"]
    assert play["tries"] == 2 and play["missed"][0]["kind"] == "player", play["missed"]
    assert row["up"]
    _all_steady(raw, row)
    ctx.dac_player.close()


def test_a_miss_is_logged_when_it_happens_though_the_retry_is_heard(tmp_path, monkeypatch):
    fake, qa = _analyzer()
    s = _settings()
    _only(monkeypatch, "thd", ("t60",), s)
    ctx = _ctx(qa, s, tmp_path)
    ctx.dac_player = _Deaf(_dac(), qa, deaf=(1,))
    said = []
    ctx.dac_log = said.append
    raw = DS.acquire(ctx, "thd")
    assert raw.meta["parts"][0]["meta"]["play"]["tries"] == 2
    assert len(said) == 1 and said[0].startswith("Tone at −60 dB: Play 1:") and "listening began" in said[0]


def test_a_part_left_out_after_unread_headers_is_never_said_named_by_the_user(tmp_path, monkeypatch):
    fake, qa = _analyzer()
    s = _settings()
    _only(monkeypatch, "thd", ("t0", "t60"), s)
    monkeypatch.setattr(DS, "LEAD_INS", (("", 0.0), ("noise", 0.5)))
    monkeypatch.setattr(DS, "PLAYED_TRIES", 2)
    ctx = _ctx(qa, s, tmp_path)
    ctx.dac_player = _Garbled(_dac(), qa, files=("0002",))
    raw = DS.acquire(ctx, "thd")
    gone = raw.meta["leftOut"][0]
    assert "named by the user" not in gone["why"] and "named by the user" not in gone["words"], gone["why"]
    assert all("named by the user" not in m["why"] for m in gone["missed"])


def test_with_no_notice_of_its_start_a_record_places_no_reading_by_estimate(tmp_path, monkeypatch):
    """A transport that never says when its samples flowed (the person playing the files, as nothing the program
    starts can wait on it): the reading in the header's own span stands (the header places it), but none of a further
    record is placed by a guess at when it began: the readings one range up and the first again are not taken."""
    class Silent(FakeAnalyzer):
        def stream(self, out, in_flight=None, started=None):
            return super().stream(out, in_flight)          # the notice is never given
    from qa403.analyzer import QA403
    fake = Silent(realtime=False, seed=5)
    qa = QA403(fake, sample_rate=48000, settle_s=0.02, relock_s=0.0)
    qa.connect()
    s = _settings(readS=0.5, player="I play them")
    _plans_as_planned(monkeypatch, "thd", ("t60",), s)
    folder = tmp_path / "files"
    player = DS.demo_player(folder, _dac(), qa=qa, stop_first=True)
    ctx = _ctx(qa, s, tmp_path, pause=lambda w, d: player(d["number"]))
    ctx.dac_levels = {"l1Dbfs": 0.0, "l2V": 2.0}
    raw = DS.acquire(ctx, "thd")
    row = raw.meta["parts"][0]
    assert not row["up"] and "was not taken" in " ".join(row["meta"].get("notes") or [])
    _all_steady(raw, row)


def test_the_closing_pilot_is_looked_for_in_its_own_interval_alone(tmp_path, monkeypatch):
    """A part between pilots whose own body is a 997 Hz tone (t20, at the pilot's level), its closing pilot muted: the
    body is never taken for the closing pilot; the part has no pilots' fit, and says why."""
    fake, qa = _analyzer()
    s = _settings(readS=0.3)
    by = {p.name: p for p in DS.plans("thd", s)}
    monkeypatch.setattr(DS, "plans", lambda meas, s, l1_dbfs=None, **kw: [
        Plan("t20", by["t20"].spec, seconds=0.3, ranges="one", pilots=True)])

    class Muted(DP.SimulatedPlayer):
        def _begin(self, src, after_s, gen):
            from dac.files.manifest import Manifest
            e = Manifest.read(tmp_path / "files").entry(1)
            codes, rate, bits = read_wav(src)
            codes = np.array(codes, dtype=np.int64)
            at = len(codes) - (e.frames - e.closing_pilot_at)
            codes[at:at + int(H.PILOT_S * rate)] = 0
            out = Path(src).with_name(Path(src).stem + "-muted.wav")
            write_wav(out, codes, rate, bits)
            super()._begin(out, after_s, gen)
    ctx = _ctx(qa, s, tmp_path)
    ctx.dac_player = Muted(_dac(), qa)
    raw = DS.acquire(ctx, "thd")
    meta = raw.meta["parts"][0]["meta"]
    assert "closingPilot" not in meta, meta.get("closingPilot")
    assert "closing pilot" in meta["pilots"]["why"]


def test_a_pilot_still_sounding_at_the_records_end_grows_the_allowance(tmp_path, monkeypatch):
    fake, qa = _analyzer()
    s = _settings()
    _only(monkeypatch, "thd", ("t60",), s)

    class Late(DP.SimulatedPlayer):           # sounds 2.9 s after it is started: its pilot still on as the record ends
        def _begin(self, src, after_s, gen):
            super()._begin(src, after_s + 2.9, gen)
    ctx = _ctx(qa, s, tmp_path)
    ctx.dac_player = Late(_dac(), qa)
    raw = DS.acquire(ctx, "thd")
    play = raw.meta["parts"][0]["meta"]["play"]
    assert play["tries"] <= DS.PLAYED_TRIES and play["startAllowS"] > DS.PLAY_START_S


def test_a_parts_time_is_its_readings_own_first_frame_whatever_the_waits_after_it(tmp_path, monkeypatch):
    """[AES17 6.2.5; design 10.2 X18]: a part's time from the run's first is that of its reading's first frame on the
    acquisition clock, not reckoned back from the end of its last record: the relays' waits for the readings one range
    up and the first again (1.5 s each here) never move it. The truth is where the simulated DAC played the frame."""
    from tests.test_dac_file_player import _analyzer as mk
    fake, qa = mk(settle_s=1.5, gap_s=0.1, settling=True)
    s = _settings(readS=0.5)
    by = {p.name: p for p in DS.plans("thd", s)}
    monkeypatch.setattr(DS, "plans", lambda meas, s, l1_dbfs=None, **kw: [
        Plan("t60", by["t60"].spec, seconds=0.5, ranges="two"), Plan("t0", by["t0"].spec, seconds=0.5, ranges="one")])
    starts = []

    class Told(DP.SimulatedPlayer):
        def _begin(self, src, after_s, gen):
            super()._begin(src, after_s, gen)
            starts.append((Path(src).name, self._started_at))
    ctx = _ctx(qa, s, tmp_path)
    ctx.dac_levels = {"l1Dbfs": 0.0, "l2V": 2.0}
    ctx.dac_player = Told(_dac(), qa)
    raw = DS.acquire(ctx, "thd")
    from dac.files.manifest import Manifest
    man = Manifest.read(tmp_path / "files")
    truth = []
    for row, (name, at) in zip(raw.meta["parts"], starts):
        e = man.by_name(row["name"])
        truth.append(at + (e.signal_at + row["meta"]["playedFrom"]) / e.rate)
    got = [row["meta"]["atS"] for row in raw.meta["parts"]]
    assert got[1] - got[0] == pytest.approx(truth[1] - truth[0], abs=0.01), (got, truth)


def test_a_dsd_retry_reports_and_keeps_no_lead_in_it_never_played(tmp_path, monkeypatch):
    from tests.test_dac_dsd_meas import native  # noqa: F401
    from qa403.analyzer import QA403
    fake = FakeAnalyzer(realtime=False, seed=5)
    qa = QA403(fake, sample_rate=192000, settle_s=0.02, relock_s=0.0)   # DSD's header read at the DAC capture rate
    qa.connect()
    s = _settings(format="DSD")
    keep = [p for p in DS.plans("thd", s) if p.name == "dsd:t60"]
    monkeypatch.setattr(DS, "plans", lambda meas, s, l1_dbfs=None, **kw: keep)
    ctx = _ctx(qa, s, tmp_path)
    ctx.dac_cache_dir = tmp_path / "cache"
    from dac.sim.presets import DEMO_DACS
    dsd_dac = next(make for dev, make in DEMO_DACS if getattr(dev, "dop", False))()      # one that takes DoP
    ctx.dac_player = player = _Deaf(dsd_dac, qa, deaf=(1,))
    raw = DS.acquire(ctx, "thd")
    play = raw.meta["parts"][0]["meta"]["play"]
    assert play["tries"] == 2 and play["leadIn"] is None and play["leadInS"] == 0.0
    assert "leadIn" not in raw.meta["plays"]


def test_a_player_closed_prepares_and_plays_nothing(tmp_path):
    from tests.test_dac_file_player import _popen, _wav
    a = tmp_path / "a.wav"
    _wav(a)
    log = []
    p = DP.ComputerPlayer(popen=_popen(log), folder=tmp_path / "c")
    p.close()
    p.play(a)                                 # as the transport's notice might, after a shutdown closed it
    assert log == [] and not any((tmp_path / "c").glob("*")) if (tmp_path / "c").exists() else log == []
