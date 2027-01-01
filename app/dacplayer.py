"""The players that play test files for the program [design 4.3]: this computer's own (DevicePlayer: the program plays
each file itself to the audio device chosen, with sole use of it, its rate set from the file and read back before the
file plays), macOS's player (ComputerPlayer: afplay, to the sound output the computer has selected; kept for a computer
where the program has no audio layer of its own), the demo's (the simulated DAC, on the simulated analyzer's time
base), and the lead-in copies a play may start with.

The test-file route (app.dacsource) asks a player to play a file at the moment it is ready to listen: the analyzer's
record has begun, so the record holds the file's whole pilot. A player plays one file at a time: a new play stops the
one before first, stop() ends the play, halt() ends it and refuses any later one (a Stop, Outputs off, the hookup
withdrawn), close() halts and removes its copies.

Every play is of a private copy of the file (prepare), checked against the manifest's digest, in a temporary folder
of the player's own, so a set written again meanwhile never changes what plays. A lead-in is quiet signal played
before the file, for a DAC that mutes, or locks late, when a stream starts: the copy then has the lead-in in front
(with_lead), the file's own samples unchanged after it and in its format; the set and its manifest are never
touched. Quiet noise first; then a
quiet low tone, far from the pilot's 997 Hz and from the header's tones (1200 to 2400 Hz). Never digital zero, which a
DAC may mute on [design 4.3]. The lead-ins' kinds, lengths and levels are the program's own.

Nothing here plays a sound by being imported or made: this computer's player starts its subprocess only when asked to
play."""
from __future__ import annotations

import math
import os
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple

import numpy as np

__all__ = ["AFPLAY", "ComputerPlayer", "DevicePlayer", "SimulatedPlayer", "with_lead", "lead_codes", "play_through", "file_frames",
           "LEAD_KINDS", "LEAD_NOISE_DBFS", "LEAD_TONE_HZ", "LEAD_TONE_DBFS"]

AFPLAY = "/usr/bin/afplay"          # macOS's own command-line player: it plays to the computer's current sound output
LEAD_KINDS = ("noise", "tone")
LEAD_NOISE_DBFS = -80.0             # the quiet noise's RMS, dB re a full-scale sine: a few LSB at 16 bits, never zero
LEAD_TONE_HZ = 200.0                # the quiet low tone: 797 Hz under the pilot, 1000 Hz under the header's lowest tone
LEAD_TONE_DBFS = -60.0              # its RMS, dB re a full-scale sine: 40 dB under the pilot
LEAD_RAMP_S = 0.01                  # the tone is faded in and out over this long (a raised cosine): no click
LEAD_SEED = 0x4C454144              # the noise's generator ("LEAD"): the same lead-in every time
EXITED_WORDS = "it stopped with exit code {code}, before its part had played"
EARLY_WORDS = "it stopped before its part had played through"
NOT_STARTED_WORDS = "{command} could not be started ({why})"
MISSING_WORDS = ("{command}, the player this computer plays test files with, is not here (it comes with macOS). "
                 "Choose Manual under Playback mode, and play them on another player.")
STUCK_WORDS = "the play before could not be stopped, so no other was started"
KILL_FAILED_WORDS = "the player could not be stopped: {why}"
EARLY_SLACK_S = 0.5                 # a play that ended this much or more before its copy's length ended early


def lead_codes(kind: str, seconds: float, rate: int, bits: int, channels: int = 2) -> np.ndarray:
    """A lead-in's integer codes [n, channels] at `bits`: quiet noise ("noise", LEAD_NOISE_DBFS, Gaussian, rounded)
    or a quiet low tone ("tone", LEAD_TONE_HZ at LEAD_TONE_DBFS on every channel, faded in and out). ValueError for
    another kind."""
    if kind not in LEAD_KINDS:
        raise ValueError(f"a lead-in is {' or '.join(LEAD_KINDS)}, not {kind!r}")
    n = int(round(float(seconds) * int(rate)))
    full = float(2 ** (int(bits) - 1))
    top = full - 1.0
    if kind == "noise":
        rms = full / math.sqrt(2.0) * 10.0 ** (LEAD_NOISE_DBFS / 20.0)
        x = np.random.default_rng(LEAD_SEED).normal(0.0, rms, size=(n, channels))
    else:
        amp = full * 10.0 ** (LEAD_TONE_DBFS / 20.0)          # a sine's peak, its RMS that many dB re full scale
        t = np.arange(n) / float(rate)
        w = np.sin(2.0 * np.pi * LEAD_TONE_HZ * t)
        r = min(n // 2, int(round(LEAD_RAMP_S * rate)))
        if r > 0:
            ramp = 0.5 - 0.5 * np.cos(np.pi * np.arange(r) / r)
            w[:r] *= ramp
            w[n - r:] *= ramp[::-1]
        x = np.repeat((amp * w)[:, None], channels, axis=1)
        # dithered (TPDF, 2 LSB peak to peak), so its rounding leaves no harmonics: those of a low tone would land on
        # the pilot's and the header's frequencies
        rng = np.random.default_rng(LEAD_SEED)
        x = x + rng.uniform(-0.5, 0.5, x.shape) + rng.uniform(-0.5, 0.5, x.shape)
    return np.clip(np.round(x), -full, top).astype(np.int64)


def with_lead(src: Path, kind: str, seconds: float, folder: Path) -> Path:
    """A copy of the WAV file src with a lead-in of `seconds` of `kind` (lead_codes) in front, in `folder` (made when
    missing): the file's own samples unchanged after it, at its rate and word length. ValueError for a file that isn't
    a 16 or 24-bit WAV, or a lead-in of another kind."""
    from dac.files.wav import read_wav, write_wav
    if kind not in LEAD_KINDS:
        raise ValueError(f"a lead-in is {' or '.join(LEAD_KINDS)}, not {kind!r}")
    src = Path(src)
    codes, rate, bits = read_wav(src)
    lead = lead_codes(kind, seconds, rate, bits, channels=codes.shape[1])
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / f"{src.stem}-{kind}-{int(round(float(seconds) * 1000))}ms{src.suffix}"
    write_wav(out, np.vstack([lead, np.asarray(codes, dtype=np.int64)]), rate, bits)
    return out


def is_dsd_file(path: Path) -> bool:
    """Whether a file is a DSD file, by its name or by what it holds (the first bytes of a DSF or DSDIFF file)."""
    path = Path(path)
    if path.suffix.lower() in (".dsf", ".dff"):
        return True
    with open(path, "rb") as fh:
        return fh.read(4) in (b"DSD ", b"FRM8")


def _refuse_dsd(path: Path) -> None:
    """OpenRefused "not_offered" for a DSD file, on a player that sends PCM: its DoP words, played as PCM through anything
    that changes them, are loud noise."""
    if is_dsd_file(path):
        from dac.errors import OpenRefused
        from .dacsource import COMPUTER_NO_DSD_WORDS
        raise OpenRefused("not_offered", COMPUTER_NO_DSD_WORDS, file=Path(path).name)


# The silence pattern played after a DSD file, in words of sixteen bits: the DAC's decoder looks past the end of what plays.
DSD_TAIL_WORDS = 4096


def _container_of(path: Path, container: Optional[str]) -> str:
    return container or {".wav": "wav", ".dsf": "dsf", ".dff": "dsdiff"}.get(Path(path).suffix.lower(), "wav")


def _dsd_file(path: Path, kind: str) -> Tuple[Any, int]:
    """(the bits as the file holds them, dac.files.dop.FileBits, the DSD rate) of a DSF or DSDIFF file."""
    if kind == "dsf":
        from dac.files.dsf import open_dsf
        return open_dsf(path)
    from dac.files.dsdiff import open_dsdiff
    return open_dsdiff(path)


def file_frames(path: Path, container: Optional[str] = None) -> Tuple[np.ndarray, str, int, int]:
    """(frames [n, channels] as int codes, carrier "pcm" or "dop", the rate they play at, their word length) of a test
    file as a player sends it: a WAV's codes; a DSF or DSDIFF file's bits as DoP words, the silence pattern after
    them [DoP 1.1 §2; DSF 1.01 Annotation 2; DSDIFF 1.5 §3.3]. The container is the file's suffix unless given. A DSD
    file too fast for DoP is refused (dac.sink.base.dop_carrier_rate)."""
    from dac import thresholds as _T
    path = Path(path)
    kind = _container_of(path, container)
    if kind == "wav":
        from dac.files.wav import read_wav
        codes, rate, bits = read_wav(path)
        return np.asarray(codes, dtype=np.int64), "pcm", int(rate), int(bits)
    from dac.files import dop as _DOP
    from dac.sink.base import dop_carrier_rate
    held, rate = _dsd_file(path, kind)
    carrier = dop_carrier_rate(int(rate))
    # a last word the file fills in part keeps its bits, the rest the silence pattern on its own byte grid
    whole = held.shape[0] // 16 * 16
    words = _DOP.pack(held.read(0, whole))
    end = _bits_then_silence(held)(whole, (0 if whole == held.shape[0] else 16) + 16 * DSD_TAIL_WORDS)
    frames = np.vstack([words, _DOP.pack(end, _DOP.next_start(0, len(words)))])
    return np.asarray(frames, dtype=np.int64), "dop", carrier, int(_T.DOP_WORD_BITS)


def _bits_then_silence(held: Any) -> Callable[[int, int], np.ndarray]:
    """bits(start, n) of a DSD file [n, channels], the silence pattern going on from its end on its own byte grid."""
    from dac.files import dop as _DOP
    n, ch = held.shape

    def bits(a: int, k: int) -> np.ndarray:
        j = max(0, min(k, n - a))
        if j == k:
            return held.read(a, k)
        at = (a + j) % 8
        rest = _DOP.silence_bits(at + k - j, ch)[at:]
        return np.vstack([held.read(a, j), rest]) if j else rest
    return bits


def play_through(sim_dac: Any, path: Path, start_s: float, container: Optional[str] = None) -> None:
    """Play test file `path` through the simulated DAC sim_dac from analyzer time start_s, as a player pressing play
    would (a play replaces the one before). A DSD file too fast for DoP is handed over as its own bits, a stretch at a
    time (play_bits): the same output, but for the words a DoP receiver plays before it locks."""
    from dac.files import dop as _DOP
    from dac.sink.base import DOP_CARRIER_MAX_HZ
    kind = _container_of(path, container)
    if kind != "wav":
        held, dsd_rate = _dsd_file(Path(path), kind)
        if _DOP.carrier_rate(int(dsd_rate)) > DOP_CARRIER_MAX_HZ:
            return play_bits(sim_dac, held, int(dsd_rate), start_s)
        del held
    frames, carrier, rate, bits = file_frames(path, container)
    m = len(frames)
    if frames.dtype == np.int64 and int(bits) <= 32:
        frames = frames.astype(np.int32)        # half the memory for as long as the DAC remembers the play

    def get(a: int, k: int) -> np.ndarray:
        out = np.zeros((k, frames.shape[1]), dtype=np.int64)
        j = max(0, min(k, m - a))
        if j > 0 and a >= 0:
            out[:j] = frames[a:a + j]
        return out
    sim_dac.play(rate=rate, bits=bits, frames=get, lines=[], start_s=float(start_s), length=m, carrier=carrier)


def play_bits(sim_dac: Any, held: Any, dsd_rate: int, start_s: float) -> None:
    """Play a DSD file's own bits (dac.files.dop.FileBits) through the simulated DAC, the silence pattern after them for
    as long as file_frames plays it."""
    words = -(-held.shape[0] // 16) + DSD_TAIL_WORDS
    sim_dac.play(rate=int(dsd_rate), bits=1, frames=_bits_then_silence(held), lines=[], start_s=float(start_s),
                 length=16 * words, carrier="dsd-file")


class _Player:
    """What both players share: the private copies they play from (prepare), in a temporary folder of their own (a
    child made in `folder` when one is given: never the folder itself), one play at a time, stop, halt and close.

    Every play is of a private copy (prepare): the file as it was when the run took it, so a set written again into
    the folder meanwhile never changes what plays, and a lead-in copy is made there too. Preparing is the slow part
    (reading and writing the file) and is done before the analyzer's record begins and under no lock a Stop needs;
    play() itself only starts what is prepared."""

    plays_dsd = False                        # without it a DSD file is refused, before anything opens or plays

    def __init__(self, folder: Optional[Path] = None):
        self._root = Path(folder) if folder is not None else None
        self._folder: Optional[Path] = None          # the player's own: made at the first copy, removed by close()
        self._lock = threading.RLock()
        self._halted = False
        self._closed = False
        self._gen = 0                        # each play and stop moves it on: a start asked for earlier is dropped
        self._started_at: Optional[float] = None
        self._words = ""
        self._prepared: Dict[str, float] = {}    # each copy made, by path: its length in seconds
        self._leads: Dict[str, float] = {}       # ... and the lead-in it really has
        self._current: Optional[Path] = None     # the copy now playing (or about to)
        self._length_s: Optional[float] = None   # ... and its length

    def clock(self) -> float:
        """The time the player's start is told on (status()["startedAt"])."""
        return time.monotonic()

    def _copies(self) -> Path:
        if self._folder is None:
            if self._root is not None:
                self._root.mkdir(parents=True, exist_ok=True)
            self._folder = Path(tempfile.mkdtemp(prefix="timbrescope-play-",
                                                 dir=str(self._root) if self._root is not None else None))
        return self._folder

    def check(self) -> str:
        """What keeps this player from playing anything at all, in words, or "" when nothing does."""
        return ""

    def prepare(self, path: Path, *, lead: str = "", lead_s: float = 0.0, digest: Optional[str] = None) -> Path:
        """A private copy of `path` to play (with a lead-in of lead_s seconds of `lead` in front: with_lead; a DSD
        file has none), in the player's own folder. `digest`: the file's bytes as the run took them (the manifest's
        fileDigest); a copy whose bytes are otherwise is refused (ValueError), so a file written again meanwhile never
        plays as the part. A DSD file is refused (OpenRefused) by a player that plays none. Not under the player's lock:
        it may take a while."""
        from dac.files.manifest import file_digest
        src = Path(path)
        with self._lock:
            if self._closed:
                raise ValueError("the player is closed: it prepares nothing more")
        folder = self._copies()
        snap = folder / src.name
        k = 1
        while str(snap) in self._prepared or snap.exists():
            snap = folder / f"{src.stem}-{k}{src.suffix}"
            k += 1
        shutil.copyfile(src, snap)
        if digest and file_digest(snap) != digest:
            snap.unlink(missing_ok=True)
            raise ValueError(f"{src.name} changed after the run took it (its bytes are not the manifest's)")
        if not self.plays_dsd:
            try:
                _refuse_dsd(snap)
            except BaseException:
                snap.unlink(missing_ok=True)
                raise
        out = snap
        played_lead = 0.0
        if lead and float(lead_s) > 0 and src.suffix.lower() == ".wav":
            out = with_lead(snap, lead, float(lead_s), folder)
            snap.unlink(missing_ok=True)
            played_lead = float(lead_s)
        length = None
        if out.suffix.lower() == ".wav":
            try:
                import wave
                with wave.open(str(out), "rb") as w:
                    length = w.getnframes() / float(w.getframerate())
            except Exception:                  # noqa: BLE001  a length not known: an early end is not told
                length = None
        with self._lock:
            self._prepared[str(out)] = length if length is not None else -1.0
            self._leads[str(out)] = played_lead
        return out

    def lead_of(self, path: Path) -> float:
        """The lead-in a prepared copy really has, seconds (0 for one with none: a DSD file has none)."""
        with self._lock:
            return float(self._leads.get(str(path), 0.0))

    def stuck(self) -> bool:
        """A process of this player's that was told to stop and is not known to have ended."""
        return False

    def play(self, path: Path, *, lead: str = "", lead_s: float = 0.0, after_s: float = 0.0) -> None:
        """Play `path` after_s seconds from now: a copy prepare() made (lead and lead_s say what it holds), else one is
        prepared here first. The play before is stopped first. Nothing plays once halted. Starting a prepared copy
        does nothing slow: it may be called as the analyzer's samples begin to flow."""
        path = Path(path)
        with self._lock:                         # halted first: nothing is prepared, let alone played, after it
            if self._halted:
                return
            prepared = str(path) in self._prepared
        if not prepared:
            # (the listener prepares every copy before the record: this is for a caller that didn't, never on the
            # transport's thread)
            path = self.prepare(path, lead=lead, lead_s=lead_s)
        reap = None
        with self._lock:
            if self._halted:
                return
            reap = self._end()
            self._gen += 1
            self._started_at, self._words = None, ""
            self._current = path
            got = self._prepared.get(str(path))
            self._length_s = got if got is not None and got > 0 else None
            self._begin(path, float(after_s), self._gen)
        self._reap(reap, wait=False)

    def stop(self) -> None:
        """End the play now (or one asked for that hasn't started), and wait for it to have ended; its copy is
        removed."""
        with self._lock:
            self._gen += 1
            reap = self._end()
            done = self._current
            self._current = None
        self._reap(reap, wait=True)
        if done is not None and self._settled():
            self._drop(done)

    def halt(self) -> None:
        """End the play and refuse any later one, waiting for nothing: what a Stop, Outputs off or a withdrawn hookup
        asks, with other locks held. A later stop() or close() makes sure it has ended."""
        with self._lock:
            self._halted = True
            self._gen += 1
            reap = self._end()
        self._reap(reap, wait=False)

    def close(self) -> None:
        """Halt, make sure the play has ended, and remove the player's own folder with every copy in it."""
        self.halt()
        self.stop()
        with self._lock:
            self._closed = True
            if self._folder is not None and self._settled():
                shutil.rmtree(self._folder, ignore_errors=True)
                self._folder = None
                self._prepared.clear()

    def _drop(self, path: Path) -> None:
        with self._lock:
            self._prepared.pop(str(path), None)
        try:
            Path(path).unlink(missing_ok=True)
        except OSError:
            pass

    def status(self) -> Dict[str, Any]:
        """{running, startedAt (on clock(), None until it started), exit (the code of a play that has ended by
        itself, or None), early (it ended before its copy could have played through), words (what went wrong, or
        "")}."""
        raise NotImplementedError

    # the player's own
    def _begin(self, src: Path, after_s: float, gen: int) -> None:
        raise NotImplementedError

    def _end(self) -> Any:
        """(the lock held) Stop what plays at once; what is left to wait for (reaped by _reap), or None."""
        raise NotImplementedError

    def _reap(self, what: Any, wait: bool) -> None:
        return None

    def _settled(self) -> bool:
        """Nothing of the player's is still running."""
        return True


class ComputerPlayer(_Player):
    """This computer's player: afplay (`command`) plays each file to the computer's current sound output, as a
    subprocess started when asked to play (after_s later, on a timer of its own) and killed when the play is stopped.
    Its process is kept until it is known to have ended: while one may still be running none other is started, and
    one that could not be stopped is said. `popen` and `timer` stand in for subprocess.Popen and threading.Timer
    (tests)."""

    WAIT_S = 2.0                             # how long a stop waits for the process to have ended

    def __init__(self, *, command: str = AFPLAY, popen: Optional[Callable[..., Any]] = None,
                 timer: Optional[Callable[..., Any]] = None, folder: Optional[Path] = None):
        super().__init__(folder)
        self.command = str(command)
        self._popen = popen or subprocess.Popen
        self._timer_of = timer or threading.Timer
        self._proc: Any = None
        self._timer: Any = None
        self._dying: list = []               # processes killed and not yet known to have ended
        self._ended: Dict[int, Tuple[Any, Any, float]] = {}   # each process's own end as it came: (it, exit code,
                                                               # when); by id, the process kept to tell one reused
        self._killed: set = set()            # processes ended by a stop, not by themselves

    def check(self) -> str:
        if self._popen is not subprocess.Popen:
            return ""                        # a stand-in (tests): it says for itself
        if not (os.path.isfile(self.command) and os.access(self.command, os.X_OK)):
            return MISSING_WORDS.format(command=self.command)
        return ""

    def _begin(self, src: Path, after_s: float, gen: int) -> None:
        if after_s > 0:
            t = self._timer_of(after_s, self._start, (src, gen))
            try:
                t.daemon = True
            except Exception:                  # noqa: BLE001  a stand-in that has no such attribute
                pass
            self._timer = t
            t.start()
        else:
            self._start(src, gen)

    def _alive(self, p: Any) -> bool:
        try:
            return p.poll() is None
        except Exception:                      # noqa: BLE001  one that won't say may still be running
            return True

    def _start(self, src: Path, gen: int) -> None:
        with self._lock:
            if gen != self._gen or self._halted or self._proc is not None:
                return
            self._timer = None
            self._dying = [p for p in self._dying if self._alive(p)]
            if self._dying:                    # never two at once: the one before is not known to have ended
                self._words = STUCK_WORDS
                return
            try:
                self._proc = self._popen([self.command, str(src)], stdin=subprocess.DEVNULL,
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
            except OSError as e:                # no such player here, or it can't be run: the play says so
                self._proc, self._words = None, NOT_STARTED_WORDS.format(command=self.command, why=e)
                return
            self._started_at = self.clock()
            p = self._proc
        # its end is latched as it comes (exit code and time), so a status asked later still tells an early end
        threading.Thread(target=self._watch, args=(p,), name="timbrescope-player-watch", daemon=True).start()

    def _watch(self, p: Any) -> None:
        while True:
            try:
                code = p.poll()
            except Exception:                  # noqa: BLE001  one that won't say: not known to have ended
                code = None
            if code is not None:
                with self._lock:
                    if self._ended.get(id(p), (None,))[0] is not p:
                        self._ended[id(p)] = (p, code, self.clock())
                return
            with self._lock:
                if p is not self._proc and p not in self._dying:
                    return                     # let go of and not running: nothing more to watch
            time.sleep(0.02)

    def _end(self) -> Any:
        t, self._timer = self._timer, None
        if t is not None:
            try:
                t.cancel()
            except Exception:                  # noqa: BLE001
                pass
        p, self._proc = self._proc, None
        if p is None:
            return None
        if self._alive(p):
            self._killed.add(id(p))
            try:
                p.kill()
            except Exception as e:             # noqa: BLE001  said by the wait below, if it has not ended
                self._words = KILL_FAILED_WORDS.format(why=e)
        self._dying.append(p)
        return p

    def _reap(self, what: Any, wait: bool) -> None:
        with self._lock:
            dying = list(self._dying)
        for p in dying:
            try:
                if wait:
                    p.wait(timeout=self.WAIT_S)
                ended = not self._alive(p)
            except Exception:                  # noqa: BLE001  a wait that timed out or failed: not known to have ended
                ended = False
            with self._lock:
                if ended and p in self._dying:
                    self._dying.remove(p)
                elif wait and not ended:
                    self._words = self._words or KILL_FAILED_WORDS.format(why="it was still running after "
                                                                              f"{self.WAIT_S:g} s")

    def _settled(self) -> bool:
        with self._lock:
            return self._proc is None and not any(self._alive(p) for p in self._dying)

    def stuck(self) -> bool:
        """A process of this player's that was told to stop and is not known to have ended."""
        with self._lock:
            dying = list(self._dying)
        return any(self._alive(p) for p in dying)

    def status(self) -> Dict[str, Any]:
        with self._lock:
            p = self._proc
            code, ended_at = None, None
            if p is not None:
                got = self._ended.get(id(p))
                if got is not None and got[0] is p:
                    _, code, ended_at = got
                else:
                    try:
                        code = p.poll()
                    except Exception:          # noqa: BLE001
                        code = None
                    if code is not None:
                        ended_at = self.clock()
                        self._ended[id(p)] = (p, code, ended_at)
            # ended by itself before its copy could have played through (the time its end came, not the time asked)
            early = (code is not None and p is not None and id(p) not in self._killed
                     and self._started_at is not None and self._length_s is not None and ended_at is not None
                     and ended_at - self._started_at < self._length_s - EARLY_SLACK_S)
            words = self._words or (EXITED_WORDS.format(code=code) if code not in (None, 0) else
                                    EARLY_WORDS if early else "")
            return {"running": p is not None and code is None, "startedAt": self._started_at, "exit": code,
                    "early": bool(early), "words": words}


NO_DEVICE_WORDS = ("No playback device is chosen: under Signal source, choose the audio device that feeds the DAC "
                   "(the program plays each test file to it itself, with sole use of it).")
GONE_DEVICE_WORDS = "The playback device chosen, {device}, is not attached: plug it in, or choose another."
UNDERRUN_WORDS = ("the stream to {device} ran short {n} time{s} ({frames} frames of silence filled in): the file did "
                  "not play exact")
OVERLOAD_WORDS = "the audio system reported {n} overload{s} while the file played: it did not play exact"
FAULT_WORDS = ("the device's callback was handed another buffer layout than it was started for ({n} time{s}): "
               "silence was played")


class DevicePlayer(_Player):
    """This computer's own player [design 4.3, 4.2]: each file is played by the program itself to the audio device
    chosen (`device_id`, through the device sink `sink`: dac.sink.device), with sole use of it. The device is opened
    at the first file and held until close(); before each file plays (prepare, ahead of the analyzer's record) its rate
    is set from the file under the sole use held and read back, so the system never converts it; a refusal says the
    condition that failed (dac.errors.OpenRefused). A play with any underrun or overload says so in status()["words"].
    Every read-back is kept (`readbacks`) for the run's record. `clock` and `timer` stand in for time.monotonic and
    threading.Timer (tests)."""

    plays_dsd = False
    check_code = "dac_device_gone"          # what the test-file route answers when check() finds no device

    def __init__(self, sink: Any, device_id: str, *, folder: Optional[Path] = None,
                 timer: Optional[Callable[..., Any]] = None):
        super().__init__(folder)
        self.sink = sink
        self.device_id = str(device_id or "")
        self.stream: Any = None
        self.readbacks: list = []
        self._timer_of = timer or threading.Timer
        self._timer: Any = None
        self._started = False
        self._fmt: Optional[Tuple[int, int]] = None
        self._name = self.device_id
        self.closed_stream: Any = None
        self._stop_failed: Optional[str] = None   # (N1) a stop not confirmed, in words: stuck() until a stop is
        self.overloads_uncounted = False       # a play whose overloads the system did not let the program count
        self.restored_ok: Optional[bool] = None

    def check(self) -> str:
        if not self.device_id:
            return NO_DEVICE_WORDS
        try:
            dev = self.sink.device(self.device_id)
        except Exception:                      # noqa: BLE001  not attached
            return GONE_DEVICE_WORDS.format(device=f"“{self.device_id}”")
        self._name = dev.name
        return ""

    def _hold(self, rate: int, bits: int) -> None:
        """Hold the device at this rate and word length: opened at the first file, its rate set again under the sole
        use held for a file at another rate; read back either way and kept."""
        from dac.sink.base import OpenRequest
        if self.stream is None or getattr(self.stream, "closed", False):
            self.stream = self.sink.open(OpenRequest(self.device_id, int(rate), int(bits)))
            rb = self.stream.readback()
        elif self._fmt != (int(rate), int(bits)):
            rb = self.stream.set_rate(int(rate), int(bits))
        else:
            rb = self.stream.readback()
            from dac.sink.base import refuse_unless
            refuse_unless(self.stream.device, self.stream.req, rb)
        self._fmt = (int(rate), int(bits))
        self._name = getattr(self.stream.device, "name", self.device_id)
        entry = {"rate": int(rate), "bits": int(bits), "readback": rb.to_json()}
        with self._lock:
            if not self.readbacks or self.readbacks[-1]["readback"] != entry["readback"]:
                self.readbacks.append(entry)

    def prepare(self, path: Path, *, lead: str = "", lead_s: float = 0.0, digest: Optional[str] = None) -> Path:
        out = super().prepare(path, lead=lead, lead_s=lead_s, digest=digest)
        if out.suffix.lower() == ".wav":
            import wave
            with wave.open(str(out), "rb") as w:
                rate, bits = int(w.getframerate()), int(w.getsampwidth()) * 8
            self._hold(rate, bits)
        return out

    def _begin(self, src: Path, after_s: float, gen: int) -> None:
        if after_s > 0:
            t = self._timer_of(after_s, self._start, (src, gen))
            try:
                t.daemon = True
            except Exception:                  # noqa: BLE001  a stand-in that has no such attribute
                pass
            self._timer = t
            t.start()
        else:
            self._start(src, gen)

    def _start(self, src: Path, gen: int) -> None:
        from dac.sink.base import array_feed
        refused: Optional[BaseException] = None
        try:
            _refuse_dsd(src)                   # (prepare refused it already: nothing reaches the device by another way)
            frames, carrier, rate, bits = file_frames(src)
        except Exception as e:                 # noqa: BLE001  said by status() below
            refused = e
        with self._lock:
            if gen != self._gen or self._halted:
                return
            self._timer = None
            try:
                if refused is not None:
                    raise refused
                if self._fmt != (int(rate), int(bits)):
                    self._hold(rate, bits)
                self.stream.play(array_feed(frames, bits))
            except Exception as e:             # noqa: BLE001  said by status(): the play is heard as not played
                self._words = f"{self._name} could not play the file ({getattr(e, 'words', None) or e})"
                return
            self._started = True
            self._started_at = self.clock()

    def _end(self) -> Any:
        t, self._timer = self._timer, None
        if t is not None:
            try:
                t.cancel()
            except Exception:                  # noqa: BLE001
                pass
        if self.stream is not None and (self._started or self._stop_failed):
            # the device stays held, at its rate, for the next file. (N1) A stop is confirmed by the stream's state read
            # back, not by the absence of an error: one that failed, or reads as playing still, is kept (stuck())
            try:
                self.stream.stop()
                st = self.stream.status()
                why = getattr(st, "stop_failed", None) or ("it still reads as playing" if st.playing else None)
            except Exception as e:             # noqa: BLE001  said: never taken for silence
                why = str(getattr(e, "words", None) or e)
            self._stop_failed = (f"the stream to {self._name} could not be confirmed stopped ({why})" if why else None)
        self._started = False
        return None

    def stuck(self) -> bool:
        """(N1) A play whose stop could not be confirmed: its stream may still play (nothing else starts beside it)."""
        with self._lock:
            return bool(self._stop_failed)

    def _settled(self) -> bool:
        with self._lock:
            return not self._stop_failed

    def status(self) -> Dict[str, Any]:
        """As the other players', and: a play that ran short (an underrun), overloaded, was handed another buffer layout
        or whose feed failed is `early` (not clean: the route plays it again within its limit, then leaves the part
        out); a device that changed under the run gives `refusal` (and `refusalCode`), which stops the run."""
        with self._lock:
            st = self.stream.status() if (self.stream is not None and self._started) else None
            words, early, refusal, fault = self._words, bool(self._words), None, False
            if st is not None:
                if getattr(st, "overloads_counted", True) is False:
                    self.overloads_uncounted = True
                n, k, f = int(st.underruns), int(st.overloads), int(getattr(st, "faults", 0) or 0)
                err = getattr(st, "error", None)
                if st.changes:
                    refusal = " ".join(st.changes) + " Nothing more was played on it."
                elif not words and (n or k or f or err is not None):
                    early = fault = True
                    words = (UNDERRUN_WORDS.format(device=self._name, n=n, s="" if n == 1 else "s",
                                                   frames=int(self.stream.counts().get("silent", 0))) if n else
                             OVERLOAD_WORDS.format(n=k, s="" if k == 1 else "s") if k else
                             FAULT_WORDS.format(n=f, s="" if f == 1 else "s") if f else
                             f"the samples stopped reaching {self._name} ({err})")
            return {"running": bool(st is not None and st.playing), "startedAt": self._started_at, "exit": None,
                    "early": early, "fault": fault, "words": words, "refusal": refusal,
                    "refusalCode": "dac_path_not_exact" if refusal else None,
                    "overloadsCounted": not self.overloads_uncounted}

    def played_to(self) -> Optional[Dict[str, Any]]:
        """What the run's record keeps of the device the files were played to: its id, name and transport, and each
        rate and word length it was set to with the read-back taken before the files at it played."""
        if self.stream is None and not self.readbacks:
            return None
        dev = getattr(self.stream, "device", None)
        out = {"device": dev.to_json() if dev is not None else {"id": self.device_id, "name": self._name},
               "readbacks": [dict(x) for x in self.readbacks]}
        if self.overloads_uncounted:
            out["overloadsCounted"] = False            # (the system did not let the program listen for them)
        return out

    def close(self) -> None:
        """Halt, make sure the play has ended, give the device back as it was found (its rate, format, volume and
        sole use), and remove the copies."""
        try:
            super().close()
        finally:
            st, self.stream = self.stream, None
            if st is not None:
                self.closed_stream = st            # what it left (put back, moved) is said by the controller
                st.close()
                self.restored_ok = getattr(st, "restored_ok", None)


class SimulatedPlayer(_Player):
    """The demo's player: each file plays through the simulated DAC sim_dac, attached as the simulated analyzer's
    source, from the analyzer's source time when it is asked plus after_s (the time base the DAC plays on), stopping
    the play before as it starts."""

    plays_dsd = True

    def __init__(self, sim_dac: Any, qa: Any, folder: Optional[Path] = None, device: Any = None):
        super().__init__(folder)
        from . import dacsource as _DS
        self.sim = sim_dac
        self.device = device                           # (the sink's Device it is, where the run's record is to name it)
        self._fake = _DS._fake_of(qa)
        if self._fake is not None:
            self._fake.source = sim_dac
        self._running = False

    def clock(self) -> float:
        if self._fake is not None:
            return float(self._fake.source_time_s)
        return float(getattr(self.sim, "now_s", 0.0))

    def played_to(self) -> Optional[Dict[str, Any]]:
        """What the run's record keeps of the simulated DAC that the files were played to, as DevicePlayer's."""
        return {"device": self.device.to_json(), "readbacks": []} if self.device is not None else None

    def detach(self) -> None:
        """The simulated DAC let go of as the analyzer's source."""
        if self._fake is not None and getattr(self._fake, "source", None) is self.sim:
            self._fake.source = None

    def _begin(self, src: Path, after_s: float, gen: int) -> None:
        t = self.clock()
        self.sim.stop(t)
        play_through(self.sim, src, t + after_s)
        self._started_at = t + after_s
        self._running = True

    def _end(self) -> None:
        if self._running:
            self.sim.stop(self.clock())
        self._running = False

    def status(self) -> Dict[str, Any]:
        return {"running": self._running, "startedAt": self._started_at, "exit": None, "early": False, "words": ""}
