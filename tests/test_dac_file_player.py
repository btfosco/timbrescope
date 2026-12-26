"""The test-file route with the program playing its own files [design 4.3]: app.dacplayer (this computer's player,
the demo's simulated one, the lead-in copies) and app.dacsource's listener with a player.

Nothing here plays a sound: the computer's player is given a stand-in for its subprocess (the command line, the start
and kill order and the copies it plays are checked), and the demo's player plays through a simulated DAC into the
simulated analyzer (unpaced). The analyzer's waits for its input relays to settle are run on the simulated DAC's own
time base where a test says so (_settling): at the bench the DAC plays on while the analyzer waits, which the
simulation otherwise leaves out.

Where the figures come from: the pilot's length and level and the header reader's needs are [design 4.3]'s and
dac.files.header's; the analyzer's settling (0.3 s) is qa403.analyzer's default; the 0.1 s between two records is a
judgement of the bench (a record's round trip over USB), not a measured figure."""
from __future__ import annotations

import math
import types
from pathlib import Path

import numpy as np
import pytest

import dac.native as N
from app import dacplayer as DP
from app import dacsource as DS
from app import engine as E
from app import settings as ST
from dac.files.wav import read_wav, write_wav
from dac.run import Plan
from dac.sim.presets import DEMO_DACS
from qa403.analyzer import QA403
from qa403.fake import FakeAnalyzer

FS = 48000
SHARP = "sim-sharp-filter"
ROUND_TRIP_S = 0.1              # between two records at the bench (see the module's docstring)
SETTLE_S = 0.3                  # qa403.analyzer's settle_s default


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    """Anything that may build the compiled library builds it in a temporary folder."""
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


def _settings(**dac):
    s = ST.defaults()
    s["dac"].update(dict({"source": "Test files", "acquisitionS": 0.3}, **dac))
    s["noise"]["mains"] = 50
    return s


def _analyzer(settle_s=0.02, gap_s=0.05, settling=False):
    fake = FakeAnalyzer(realtime=False, seed=5, source_gap_s=gap_s)
    qa = QA403(fake, sample_rate=FS, settle_s=settle_s, relock_s=0.0)
    qa.connect()
    if settling:
        def sleep(self, seconds):
            # the DAC plays on while the analyzer waits for its relays: the wait runs on the DAC's time base
            if seconds > 0:
                fake.source_time_s += seconds
        qa._sleep = types.MethodType(sleep, qa)
        # and the analyzer's clock, which times those waits, is the DAC's time base too: both are real time there
        qa.clock = types.MethodType(lambda self: float(fake.source_time_s), qa)
        # and so is the simulation's own clock, which times a too-quick change of range into 0 dBV (its burst)
        fake._clock = lambda: float(fake.source_time_s)
        # the times the analyzer kept on the wall clock before (at connecting) put on the same time base, or its
        # first wait would be the machine's uptime
        qa._input_changed_at = qa.clock()
        qa._attenuator_out_at = qa.clock() - 10.0
    return fake, qa


def _settling():
    return _analyzer(settle_s=SETTLE_S, gap_s=ROUND_TRIP_S, settling=True)


def _dac():
    return next(make for dev, make in DEMO_DACS if dev.id == SHARP)()


def _only(monkeypatch, meas, names, s):
    by = {p.name: p for p in DS.plans(meas, s)}
    only = [Plan(n, by[n].spec, seconds=0.3, ranges="one", pilots=by[n].pilots) for n in names]
    monkeypatch.setattr(DS, "plans", lambda meas, s, l1_dbfs=None, **kw: only)
    return only


def _ctx(qa, s, tmp_path, **kw):
    ctx = E.Ctx(qa=qa, settings=s, **kw)
    ctx.dac_state_dir = tmp_path / "state"
    ctx.dac_files_dir = tmp_path / "files"
    return ctx


def _silent_outputs(fake):
    assert fake.voiced_with_source == 0
    assert fake._last_out is None or fake._last_out.count(0) == len(fake._last_out)


# ---- the cause: the analyzer's settling ate the pilot ----------------------------------------------------------------

def test_the_first_file_is_heard_at_the_first_ask_though_the_analyzer_settles_for_0_3_s(tmp_path, monkeypatch):
    """At the bench a step's first file was mostly missed at its first ask and heard when asked again. The listener
    heard the pilot's onset in a probe on the highest range, changed the range for the span and recorded it: the
    change waits 0.3 s for the relays (qa403.analyzer settle_s) while the DAC plays on, which with the probe's tail,
    the round trip and the span's own lead-in leaves under the 0.4 s of steady pilot the header reader needs
    (dac.files.header STEADY_BEFORE_S). Asked again, the range was already set and nothing waited. The span is now
    recorded on the range the onset was heard on whenever a change would not leave the pilot whole, so each file is
    heard at its first ask, and every reading is still on the lowest range holding it (a further record of the same
    play)."""
    fake, qa = _settling()
    s = _settings()
    _only(monkeypatch, "thd", ("t0", "t60"), s)
    folder = tmp_path / "files"
    player = DS.demo_player(folder, _dac(), qa=qa, stop_first=True)
    asked = []

    def pause(words, details):
        asked.append(words)
        player(details["number"])
    ctx = _ctx(qa, s, tmp_path, pause=pause)
    raw = DS.acquire(ctx, "thd")
    assert asked == ["Play track 1, Tone at 0 dB, on the player now", "Play track 2, Tone at −60 dB, on the player now"], asked
    from dac import capture as CP
    for row in raw.meta["parts"]:
        cap = raw.arrays[row["name"] + ":L"]
        assert row["meta"]["header"]["number"] in (1, 2) and not row["overloaded"]
        assert row["range"] == CP.lowest_range(CP.peak_dbv(float(np.max(np.abs(cap))))), row["name"]
    _silent_outputs(fake)


# ---- this computer's player ------------------------------------------------------------------------------------------

class _Proc:
    """A stand-in for subprocess.Popen: nothing runs; what was asked, and its killing, are kept in `log`."""

    def __init__(self, log, args, sound=None, exit_code=None, on_kill=None, **kw):
        self.args, self.kw, self.log, self.returncode = list(args), kw, log, exit_code
        self.on_kill = on_kill
        log.append(("start", self.args[-1]))
        if sound is not None:
            sound(self.args[-1])

    def poll(self):
        return self.returncode

    def kill(self):
        if self.returncode is None:
            self.log.append(("kill", self.args[-1]))
            self.returncode = -9
            if self.on_kill is not None:
                self.on_kill()

    def terminate(self):
        self.kill()

    def wait(self, timeout=None):
        return self.returncode


def _popen(log, sound=None):
    return lambda args, **kw: _Proc(log, args, sound=sound, **kw)


class _Timer:
    """threading.Timer's stand-in: started timers are kept; fire() runs them."""

    made = []

    def __init__(self, seconds, fn, args=(), kwargs=None):
        self.seconds, self.fn, self.args, self.cancelled = seconds, fn, args, False
        _Timer.made.append(self)
        self.daemon = False

    def start(self):
        pass

    def cancel(self):
        self.cancelled = True

    def fire(self):
        if not self.cancelled:
            self.fn(*self.args)


def _wav(path, seconds=0.2, rate=48000, bits=24):
    n = int(seconds * rate)
    t = np.arange(n) / rate
    x = np.round(0.25 * (2 ** (bits - 1) - 1) * np.sin(2 * np.pi * 997.0 * t)).astype(np.int64)
    codes = np.stack([x, -x], axis=1)
    write_wav(path, codes, rate, bits)
    return codes


def test_the_computer_plays_with_afplay_one_play_at_a_time_and_kills_it_on_stop(tmp_path):
    a, b = tmp_path / "a.wav", tmp_path / "b.wav"
    _wav(a)
    _wav(b)
    log = []
    p = DP.ComputerPlayer(popen=_popen(log), folder=tmp_path / "copies")
    p.play(a)
    # it plays a private copy of the file, in a folder of its own made inside the one given
    played_a = Path(log[0][1])
    assert log == [("start", str(played_a))] and played_a.name == "a.wav" and played_a.parent.parent == tmp_path / "copies"
    proc = p._proc
    assert proc.args == ["/usr/bin/afplay", str(played_a)] == [DP.AFPLAY, str(played_a)]
    assert proc.kw.get("stdin") is not None and proc.kw.get("stdout") is not None   # nothing of its own on a terminal
    p.play(b)                                       # never two at once: the first is killed before the next starts
    played_b = Path(log[2][1])
    assert log == [("start", str(played_a)), ("kill", str(played_a)), ("start", str(played_b))]
    p.stop()
    assert log[-1] == ("kill", str(played_b)) and not p.status()["running"]
    assert not played_b.exists()                    # a copy is removed once its play has ended
    p.stop()                                        # nothing to stop: nothing more happens
    assert len(log) == 4
    p.halt()                                        # Stop, Outputs off, the hookup withdrawn: nothing plays again
    p.play(a)
    assert len(log) == 4
    p.close()
    # only the player's own folder goes: the one given, and the files, stay
    assert (tmp_path / "copies").is_dir() and not any((tmp_path / "copies").iterdir())
    assert a.is_file() and b.is_file()


def test_a_play_started_later_is_never_started_once_stopped(tmp_path):
    a = tmp_path / "a.wav"
    _wav(a)
    log = []
    _Timer.made = []
    p = DP.ComputerPlayer(popen=_popen(log), timer=_Timer, folder=tmp_path / "copies")
    p.play(a, after_s=0.1)
    assert log == [] and _Timer.made[-1].seconds == pytest.approx(0.1)
    _Timer.made[-1].fire()
    first = log[0][1]
    assert log == [("start", first)]
    p.play(a, after_s=0.1)
    assert log[-1] == ("kill", first)               # the play before is stopped at once, the next one later
    p.stop()
    _Timer.made[-1].fire()                           # its timer fires after the stop: nothing starts
    assert log == [("start", first), ("kill", first)]
    p.close()


def test_a_player_that_exits_at_once_says_so(tmp_path):
    a = tmp_path / "a.wav"
    _wav(a)
    p = DP.ComputerPlayer(popen=lambda args, **kw: _Proc([], args, exit_code=1, **kw), folder=tmp_path / "c")
    p.play(a)
    st = p.status()
    assert st["exit"] == 1 and not st["running"] and "exit code 1" in st["words"]
    p.close()


def test_a_player_that_cannot_be_started_says_so_and_the_run_ends(tmp_path, monkeypatch):
    def missing(args, **kw):
        raise FileNotFoundError(2, "No such file or directory", args[0])
    fake, qa = _analyzer()
    s = _settings()
    _only(monkeypatch, "thd", ("t0", "t60", "t20"), s)
    monkeypatch.setattr(DS, "LEAD_INS", (("", 0.0), ("noise", 0.5)))
    monkeypatch.setattr(DS, "PLAYED_TRIES", 2)
    ctx = _ctx(qa, s, tmp_path)
    class Now(_Timer):                  # the timer fires as it is started (the simulated record takes no time)
        def start(self):
            self.fire()
    ctx.dac_player = DP.ComputerPlayer(popen=missing, timer=Now, folder=tmp_path / "c")
    with pytest.raises(DS.Refusal) as e:
        DS.acquire(ctx, "thd")
    assert e.value.code == "dac_file_not_heard"
    assert e.value.words.startswith("This computer's player played nothing: /usr/bin/afplay could not be started") \
        and "Manual under Playback mode" in e.value.words
    _silent_outputs(fake)


@pytest.mark.parametrize("bits", [16, 24])
def test_a_lead_in_copy_is_the_file_after_quiet_noise_or_a_quiet_low_tone_never_digital_zero(tmp_path, bits):
    src = tmp_path / "f.wav"
    codes = _wav(src, bits=bits)
    full = 2.0 ** (bits - 1)
    for kind, seconds in (("noise", 1.5), ("tone", 3.0)):
        out = DP.with_lead(src, kind, seconds, tmp_path / "copies")
        assert out.parent == tmp_path / "copies" and out != src
        got, rate, b = read_wav(out)
        n = int(round(seconds * rate))
        assert (rate, b) == (48000, bits) and len(got) == n + len(codes)
        assert np.array_equal(got[n:], codes)           # the file's own samples, unchanged after the lead-in
        lead = got[:n].astype(float)
        assert np.count_nonzero(lead) > 0.5 * lead.size  # never digital zero, which a DAC may mute on
        rms_dbfs = 20 * math.log10(np.sqrt(np.mean(lead ** 2)) / (full / math.sqrt(2)))
        if kind == "noise":
            assert rms_dbfs == pytest.approx(DP.LEAD_NOISE_DBFS, abs=1.5)
        else:
            assert rms_dbfs == pytest.approx(DP.LEAD_TONE_DBFS, abs=0.5)
            spec = np.abs(np.fft.rfft(lead[:, 0] * np.hanning(n)))
            f = np.fft.rfftfreq(n, 1.0 / rate)
            assert f[np.argmax(spec)] == pytest.approx(DP.LEAD_TONE_HZ, abs=1.0)
            # far from the pilot (997 Hz) and the header's tones (1200 to 2400 Hz): nothing there within 60 dB
            near = (f > 900) & (f < 2500)
            assert spec[near].max() < spec.max() * 1e-3
            assert lead[0].max() == 0 or abs(lead[0, 0]) < 0.01 * full   # it fades in, no click
    assert read_wav(src)[0].shape == codes.shape        # the set's own file is untouched
    with pytest.raises(ValueError):
        DP.with_lead(src, "silence", 1.0, tmp_path / "copies")


def test_the_lead_ins_grow_then_change_kind_and_there_are_more_tries_than_three():
    leads = list(DS.LEAD_INS)
    assert DS.PLAYED_TRIES == len(leads) > 3
    assert leads[0] == ("", 0.0)
    assert leads[1] == ("noise", pytest.approx(1.5)) and leads[2] == ("noise", pytest.approx(3.0))
    assert all(k == "tone" for k, _ in leads[3:]) and leads[3][1] >= 3.0
    assert DS.PLAYERS == ("This computer", "I play them")


# ---- the program plays the files: the listener -----------------------------------------------------------------------

def _sim_player(qa, **kw):
    return DP.SimulatedPlayer(_dac(), qa, **kw)


class _Deaf(DP.SimulatedPlayer):
    """The demo's player, playing nothing for the plays listed in `deaf` (counted from 1, every part together), as a
    DAC that missed the start would: every play's lead-in is kept."""

    def __init__(self, sim, qa, deaf=(), **kw):
        super().__init__(sim, qa, **kw)
        self.deaf, self.plays = set(deaf), []

    def play(self, path, *, lead="", lead_s=0.0, after_s=0.0):
        self.plays.append((Path(path).name, lead, lead_s))
        if len(self.plays) in self.deaf or "all" in self.deaf:
            self.stop()
            return
        super().play(path, lead=lead, lead_s=lead_s, after_s=after_s)


def test_the_program_plays_each_file_itself_and_its_record_holds_the_whole_pilot(tmp_path, monkeypatch):
    """No one is asked (ctx.pause is None: there is no one to ask), and with the analyzer's settling on the DAC's
    time base every part is heard at its first play: the capture starts before the player, on the range the pilot's
    known level asks for, so the record the header is read from holds the whole pilot."""
    fake, qa = _settling()
    s = _settings()
    _only(monkeypatch, "thd", ("t0", "t60", "t20"), s)
    ctx = _ctx(qa, s, tmp_path)
    ctx.dac_levels = {"l1Dbfs": 0.0, "l2V": 2.0}          # the DAC check found 2 V at full scale
    ctx.dac_player = player = _Deaf(_dac(), qa)
    told = []
    ctx.progress = lambda k, n, msg: told.append(msg)
    raw = DS.acquire(ctx, "thd")
    assert [nm for nm, _, _ in player.plays] == ["0001-t0.wav", "0002-t60.wav", "0003-t20.wav"]
    assert all(lead == "" for _, lead, _ in player.plays)
    assert [r["name"] for r in raw.meta["parts"]] == ["t0", "t60", "t20"] and not raw.meta.get("leftOut")
    for row in raw.meta["parts"]:
        play = row["meta"]["play"]
        assert play["tries"] == 1 and play["pilotHeldS"] >= 0.97, (row["name"], play)
        assert play["playerAfterS"] == pytest.approx(DS.PLAY_AFTER_S, abs=0.02)
        assert row["meta"]["header"]["number"] is not None and row["meta"]["namedBy"] == "header"
    # the window's words: the parts in plain words, never a file
    assert told[:3] == ["Tone at 0 dB", "Tone at −60 dB", "Tone at −20 dB"]
    assert not any("file" in m.lower() for m in told), told
    _silent_outputs(fake)
    assert not player.status()["running"]                   # nothing plays on once the run has ended


def test_a_miss_is_played_again_silently_with_a_longer_lead_in(tmp_path, monkeypatch):
    fake, qa = _analyzer()
    s = _settings()
    _only(monkeypatch, "thd", ("t60",), s)
    ctx = _ctx(qa, s, tmp_path)
    ctx.dac_player = player = _Deaf(_dac(), qa, deaf=(1, 2))
    raw = DS.acquire(ctx, "thd")
    assert [(lead, secs) for _, lead, secs in player.plays] == [("", 0.0), ("noise", 1.5), ("noise", 3.0)]
    row = raw.meta["parts"][0]
    play = row["meta"]["play"]
    assert play["tries"] == 3 and len(play["missed"]) == 2
    for miss in play["missed"]:
        # each miss keeps its timings, and its words say plainly which it was
        assert miss["kind"] == "nothing" and "no 997 Hz pilot at all" in miss["words"]
        t = miss["timings"]
        assert {"listenS", "rangeS", "recordS", "playerS", "pilotHeldS", "range"} <= set(t)
        assert t["pilotHeldS"] == 0.0
    # the run's record counts the retries; nothing was shown as a banner (nobody asked)
    # (and the lead-in that worked, which the next part and the next run start with)
    assert raw.meta["plays"] == {"tries": 3, "retried": {"t60": 2}, "leftOut": 0, "leadIn": ["noise", 3.0]}
    assert row["meta"]["header"]["number"] == 1
    _silent_outputs(fake)


def test_a_part_that_is_never_heard_is_left_out_and_the_rest_of_the_step_stands(tmp_path, monkeypatch):
    fake, qa = _analyzer()
    s = _settings()
    _only(monkeypatch, "thd", ("t0", "t60", "t20"), s)
    monkeypatch.setattr(DS, "LEAD_INS", (("", 0.0), ("noise", 0.5)))
    monkeypatch.setattr(DS, "PLAYED_TRIES", 2)
    ctx = _ctx(qa, s, tmp_path)
    ctx.dac_player = player = _Deaf(_dac(), qa, deaf=(2, 3))     # the second part's two plays
    raw = DS.acquire(ctx, "thd")
    assert [r["name"] for r in raw.meta["parts"]] == ["t0", "t20"]
    left = raw.meta["leftOut"]
    assert len(left) == 1 and left[0]["name"] == "t60"
    words = left[0]["words"]
    assert "\n" not in words and words.startswith("Tone at −60 dB was left out")
    assert "file" not in words.lower() and "2 plays" in words
    assert raw.meta["plays"]["leftOut"] == 1
    # the analysis says so, in one line, and reads the rest
    from app import dacanalyse as DA
    res = DA.analyse(raw, s)
    assert any(c["text"] == words for c in res["checks"]), res["checks"]
    assert res["dac"]["record"]["leftOut"][0]["name"] == "t60"
    _silent_outputs(fake)


def test_a_run_where_nothing_is_ever_heard_ends_saying_so(tmp_path, monkeypatch):
    fake, qa = _analyzer()
    s = _settings()
    _only(monkeypatch, "thd", ("t0", "t60", "t20"), s)
    monkeypatch.setattr(DS, "LEAD_INS", (("", 0.0), ("noise", 0.5)))
    monkeypatch.setattr(DS, "PLAYED_TRIES", 2)
    ctx = _ctx(qa, s, tmp_path)
    ctx.dac_player = player = _Deaf(_dac(), qa, deaf=("all",))
    with pytest.raises(DS.Refusal) as e:
        DS.acquire(ctx, "thd")
    assert e.value.code == "dac_file_not_heard"
    assert "Nothing was heard from the DAC" in e.value.words and "file" not in e.value.words.lower()
    assert len(player.plays) == 4                          # two parts, two plays each, then the run ends
    assert not player.status()["running"]
    _silent_outputs(fake)


def test_a_stop_ends_the_play(tmp_path, monkeypatch):
    fake, qa = _analyzer()
    s = _settings()
    _only(monkeypatch, "thd", ("t0", "t60"), s)
    state = {"stop": False}
    ctx = _ctx(qa, s, tmp_path, should_stop=lambda: state["stop"])
    ctx.dac_player = player = _Deaf(_dac(), qa)
    ctx.progress = lambda k, n, msg: state.update(stop=k >= 1)    # Stop pressed as the second part comes up
    with pytest.raises(E.Cancelled):
        DS.acquire(ctx, "thd")
    assert len(player.plays) == 1 and not player.status()["running"]


def test_this_computer_plays_its_files_end_to_end_through_a_stand_in_for_afplay(tmp_path, monkeypatch):
    """The computer's player with its subprocess replaced: each command is afplay with the file (or its lead-in copy),
    started after the analyzer's record has begun, never two at once, and killed when the part is done. The
    stand-in sounds the file through the simulated DAC 0.12 s after it is started, as afplay takes a while to."""
    fake, qa = _settling()
    s = _settings()
    _only(monkeypatch, "thd", ("t0", "t60"), s)
    sim = _dac()
    fake.source = sim
    events = []
    qa.on_capture = lambda secs: events.append("capture") if secs is not None else None

    def sound(path):
        events.append("player")
        DP.play_through(sim, Path(path), float(fake.source_time_s) + 0.12)
    log = []
    deaf = {"n": 0}

    played = []

    def popen(args, **kw):
        assert fake._whole_buffer                 # started while the analyzer's samples flow, never before
        played.append(read_wav(args[-1])[0])     # what it was given to play, as it was then
        deaf["n"] += 1
        # the first play is not heard; a killed play falls silent
        return _Proc(log, args, sound=None if deaf["n"] == 1 else sound,
                     on_kill=lambda: sim.stop(float(fake.source_time_s)), **kw)
    _Timer.made = []

    class Now(_Timer):
        def start(self):
            self.fire()
    ctx = _ctx(qa, s, tmp_path)
    ctx.dac_player = player = DP.ComputerPlayer(popen=popen, timer=Now, folder=tmp_path / "copies")
    raw = DS.acquire(ctx, "thd")
    starts = [p for what, p in log if what == "start"]
    assert len(starts) == 3, [m["words"] for r in raw.meta["parts"] for m in r["meta"]["play"]["missed"]]
    assert Path(starts[0]).name == "0001-t0.wav"
    assert Path(starts[1]).parent.parent == tmp_path / "copies" and "noise" in Path(starts[1]).name  # a lead-in copy
    # what each play was given: file 1 as written; then file 1 behind its lead-in; then file 2 behind the lead-in that
    # worked (the next part starts with it), its own samples unchanged
    f1, f2 = (read_wav(next((tmp_path / "files").glob(f"000{k}-*.wav")))[0] for k in (1, 2))
    assert np.array_equal(played[0], f1)
    assert len(played[1]) > len(f1) and np.array_equal(played[1][-len(f1):], f1)
    assert len(played[2]) == len(f2) + int(1.5 * 48000) and np.array_equal(played[2][-len(f2):], f2)
    assert not np.array_equal(played[2][-len(f1):], f1) if len(f1) <= len(played[2]) else True
    # each start comes after its record began, and each play is killed before the next starts
    assert events[0] == "capture"
    running = 0
    for what, _ in log:
        running += 1 if what == "start" else -1
        assert 0 <= running <= 1
    assert running == 0
    assert [r["name"] for r in raw.meta["parts"]] == ["t0", "t60"]
    assert raw.meta["parts"][0]["meta"]["play"]["tries"] == 2
    player.close()
    assert not any((tmp_path / "copies").iterdir())
    _silent_outputs(fake)


def test_dsd_files_are_not_offered_to_this_computers_player(tmp_path):
    fake, qa = _analyzer()
    s = _settings(format="DSD")
    ctx = _ctx(qa, s, tmp_path)
    ctx.dac_player = DP.ComputerPlayer(popen=_popen([]), folder=tmp_path / "c")
    with pytest.raises(DS.Refusal) as e:
        DS.acquire(ctx, "noise")
    assert e.value.code == "dac_format_not_offered" and "Manual under Playback mode" in e.value.words


# ---- which player, and the window's words ----------------------------------------------------------------------------

def test_the_player_follows_the_setting(tmp_path):
    fake, qa = _analyzer()
    assert ST.defaults()["dac"]["player"] == "This computer"
    sim = _dac()
    demo = DS.file_player(_settings(), qa, tmp_path / "c", sim_dac=sim)
    assert isinstance(demo, DP.SimulatedPlayer)
    assert DS.file_player(_settings(player="I play them"), qa, tmp_path / "c", sim_dac=sim) is None
    real = DS.file_player(_settings(), object(), tmp_path / "c")
    assert isinstance(real, DP.ComputerPlayer) and real.command == DP.AFPLAY
    assert real._proc is None                                # nothing started by being made
    for p in (demo, real):
        p.close()


@pytest.mark.parametrize("name, words", [
    ("ratecheck", "Rate check"), ("ladder:-20", "Level step −20 dBFS"), ("toggle:17", "Word length, bit 17"),
    ("zero", "Silence (idle noise)"), ("zero:codes", "Silence (all-zero codes)"),
    ("xt:20:L", "Crosstalk 20 Hz, left driven"), ("xt:20000:R:0", "Crosstalk 20 kHz, right driven, at full level"),
    ("pair:hf", "Two tones, high-frequency pair"), ("lin:-40", "Gain linearity −40 dB"),
    ("image:16000", "Images 16 kHz"), ("peaks:8", "Peaks between samples, rate ÷ 8"), ("t60", "Tone at −60 dB"),
    ("f:997:-20", "Frequency 997 Hz at −20 dB"), ("lowmod:-50", "Noise modulation −50 dB"), ("left", "Left channel"),
    ("stab:3", "Stability, reading 4"), ("sweep20:31.5", "Sweep at −20 dBFS, 31.5 Hz"),
    ("filter:19440", "Filter 19.44 kHz"),
    ("headroom:mls:0.5", "Headroom, sequence at 0.5"), ("known:90", "Known distortion, 90°"),
    ("something:new", "something new"),
])
def test_each_part_has_words(name, words):
    assert DS.part_words(name) == words


def test_every_part_any_measurement_plays_has_words_with_no_file_or_colon_in_them():
    s = _settings()
    s["oob"]["what"] = "All"
    s["lowlevel"]["what"] = "All"
    for meas in ("dac", "nmod", "oob", "lowlevel", "jtest", "impulse", "thd", "noise", "tvf", "tvl", "xtalk", "imd", "trend"):
        for p in DS.plans(meas, s, l1_dbfs=-1.0):
            w = DS.part_words(p.name)
            assert w and ":" not in w and "file" not in w.lower() and w != p.name.replace(":", " "), (meas, p.name, w)
