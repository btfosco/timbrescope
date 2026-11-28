"""The players that play test files for the program [design 4.3]: this computer's (macOS's afplay, to the sound
output the computer has selected) and the demo's (the simulated DAC, on the simulated analyzer's time base), and the
lead-in copies a play may start with.

The test-file route (app.dacsource) asks a player to play a file at the moment it is ready to listen: the analyzer's
record has begun, so the record holds the file's whole pilot. A player plays one file at a time: a new play stops the
one before first, stop() ends the play, halt() ends it and refuses any later one (a Stop, Outputs off, the hookup
withdrawn), close() halts and removes its copies.

A lead-in is quiet signal played before the file, for a DAC that mutes, or locks late, when a stream starts: the
player plays a copy of the file with the lead-in in front (with_lead), in its own temporary folder, the file's own
samples unchanged after it and in its format; the set and its manifest are never touched. Quiet noise first; then a
quiet low tone, far from the pilot's 997 Hz and from the header's tones (1200 to 2400 Hz). Never digital zero, which a
DAC may mute on [design 4.3]. The lead-ins' kinds, lengths and levels are the program's own.

Nothing here plays a sound by being imported or made: this computer's player starts its subprocess only when asked to
play."""
from __future__ import annotations

import math
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple

import numpy as np

__all__ = ["AFPLAY", "ComputerPlayer", "SimulatedPlayer", "with_lead", "lead_codes", "play_through", "file_frames",
           "LEAD_KINDS", "LEAD_NOISE_DBFS", "LEAD_TONE_HZ", "LEAD_TONE_DBFS"]

AFPLAY = "/usr/bin/afplay"          # macOS's own command-line player: it plays to the computer's current sound output
LEAD_KINDS = ("noise", "tone")
LEAD_NOISE_DBFS = -80.0             # the quiet noise's RMS, dB re a full-scale sine: a few LSB at 16 bits, never zero
LEAD_TONE_HZ = 200.0                # the quiet low tone: 797 Hz under the pilot, 1000 Hz under the header's lowest tone
LEAD_TONE_DBFS = -60.0              # its RMS, dB re a full-scale sine: 40 dB under the pilot
LEAD_RAMP_S = 0.01                  # the tone is faded in and out over this long (a raised cosine): no click
LEAD_SEED = 0x4C454144              # the noise's generator ("LEAD"): the same lead-in every time
EXITED_WORDS = "the player stopped at once (exit code {code}), playing nothing"
NOT_STARTED_WORDS = "the player ({command}) could not be started: {why}"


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


def file_frames(path: Path, container: Optional[str] = None) -> Tuple[np.ndarray, str, int, int]:
    """(frames [n, channels] as int codes, carrier "pcm" or "dop", the rate they play at, their word length) of a test
    file as a player sends it: a WAV's codes; a DSF or DSDIFF file's bits as DoP words, the silence pattern after
    them [DoP 1.1 §2; DSF 1.01 Annotation 2; DSDIFF 1.5 §3.3]. The container is the file's suffix unless given."""
    from dac import thresholds as _T
    path = Path(path)
    kind = container or {".wav": "wav", ".dsf": "dsf", ".dff": "dsdiff"}.get(path.suffix.lower(), "wav")
    if kind == "wav":
        from dac.files.wav import read_wav
        codes, rate, bits = read_wav(path)
        return np.asarray(codes, dtype=np.int64), "pcm", int(rate), int(bits)
    from dac.files import dop as _DOP
    if kind == "dsf":
        from dac.files.dsf import read_dsf
        bits_arr, rate = read_dsf(path)
    else:
        from dac.files.dsdiff import read_dsdiff
        bits_arr, rate = read_dsdiff(path)
    # a last word the file fills in part keeps its bits, the rest the silence pattern on its own byte grid
    bits_arr = np.asarray(bits_arr)
    n = len(bits_arr)
    m16 = -(-n // 16) * 16
    words = _DOP.pack(np.vstack([bits_arr, _DOP.silence_bits(m16, bits_arr.shape[1])[n:]]))
    # the DAC's DoP decoder looks past the end of what plays: the silence pattern follows the file
    tail = _DOP.pack(_DOP.silence_bits(16 * 4096, words.shape[1]), _DOP.next_start(0, len(words)))
    frames = np.vstack([words, tail])
    return np.asarray(frames, dtype=np.int64), "dop", int(_DOP.carrier_rate(int(rate))), int(_T.DOP_WORD_BITS)


def play_through(sim_dac: Any, path: Path, start_s: float, container: Optional[str] = None) -> None:
    """Play test file `path` through the simulated DAC sim_dac from analyzer time start_s, as a player pressing play
    would (a play replaces the one before)."""
    frames, carrier, rate, bits = file_frames(path, container)
    m = len(frames)

    def get(a: int, k: int) -> np.ndarray:
        out = np.zeros((k, frames.shape[1]), dtype=np.int64)
        j = max(0, min(k, m - a))
        if j > 0 and a >= 0:
            out[:j] = frames[a:a + j]
        return out
    sim_dac.play(rate=rate, bits=bits, frames=get, lines=[], start_s=float(start_s), length=m, carrier=carrier)


class _Player:
    """What both players share: the lead-in copies in a folder of their own, one play at a time, halt and close."""

    plays_dsd = False

    def __init__(self, folder: Optional[Path] = None):
        self._folder = Path(folder) if folder is not None else None
        self._lock = threading.RLock()
        self._halted = False
        self._gen = 0                        # each play and stop moves it on: a start asked for earlier is dropped
        self._started_at: Optional[float] = None
        self._words = ""

    def clock(self) -> float:
        """The time the player's start is told on (status()["startedAt"])."""
        return time.monotonic()

    def _copies(self) -> Path:
        if self._folder is None:
            self._folder = Path(tempfile.mkdtemp(prefix="timbrescope-play-"))
        return self._folder

    def _source(self, path: Path, lead: str, lead_s: float) -> Path:
        if not lead or float(lead_s) <= 0:
            return Path(path)
        if Path(path).suffix.lower() != ".wav":
            return Path(path)                # DSD: a lead-in is not built; the file plays as written
        return with_lead(Path(path), lead, float(lead_s), self._copies())

    def play(self, path: Path, *, lead: str = "", lead_s: float = 0.0, after_s: float = 0.0) -> None:
        """Play `path` (with a lead-in of lead_s seconds of `lead` in front: with_lead) after_s seconds from now; the
        play before is stopped first. Nothing plays once halted."""
        with self._lock:
            if self._halted:
                return
            self._end()
            self._gen += 1
            self._started_at, self._words = None, ""
            src = self._source(Path(path), lead, lead_s)
            self._begin(src, float(after_s), self._gen)

    def stop(self) -> None:
        """End the play now (or one asked for that hasn't started)."""
        with self._lock:
            self._gen += 1
            self._end()

    def halt(self) -> None:
        """End the play and refuse any later one."""
        with self._lock:
            self._halted = True
            self.stop()

    def close(self) -> None:
        """Halt, and remove the lead-in copies."""
        self.halt()
        with self._lock:
            if self._folder is not None:
                shutil.rmtree(self._folder, ignore_errors=True)

    def status(self) -> Dict[str, Any]:
        """{running, startedAt (on clock(), None until it started), exit (the code of a play that has ended by
        itself, or None), words (what went wrong, or "")}."""
        raise NotImplementedError

    # the player's own
    def _begin(self, src: Path, after_s: float, gen: int) -> None:
        raise NotImplementedError

    def _end(self) -> None:
        raise NotImplementedError


class ComputerPlayer(_Player):
    """This computer's player: afplay (`command`) plays each file to the computer's current sound output, as a
    subprocess started when asked to play (after_s later, on a timer of its own) and killed when the play is stopped.
    `popen` and `timer` stand in for subprocess.Popen and threading.Timer (tests)."""

    def __init__(self, *, command: str = AFPLAY, popen: Optional[Callable[..., Any]] = None,
                 timer: Optional[Callable[..., Any]] = None, folder: Optional[Path] = None):
        super().__init__(folder)
        self.command = str(command)
        self._popen = popen or subprocess.Popen
        self._timer_of = timer or threading.Timer
        self._proc: Any = None
        self._timer: Any = None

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
        with self._lock:
            if gen != self._gen or self._halted or self._proc is not None:
                return
            self._timer = None
            try:
                self._proc = self._popen([self.command, str(src)], stdin=subprocess.DEVNULL,
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
            except OSError as e:                # no such player here, or it can't be run: the play says so
                self._proc, self._words = None, NOT_STARTED_WORDS.format(command=self.command, why=e)
                return
            self._started_at = self.clock()

    def _end(self) -> None:
        t, self._timer = self._timer, None
        if t is not None:
            try:
                t.cancel()
            except Exception:                  # noqa: BLE001
                pass
        p, self._proc = self._proc, None
        if p is None:
            return
        try:
            if p.poll() is None:
                p.kill()
            p.wait(timeout=2.0)
        except Exception:                      # noqa: BLE001  gone already, or won't say: nothing more to do
            pass

    def status(self) -> Dict[str, Any]:
        with self._lock:
            p = self._proc
            code = None
            if p is not None:
                try:
                    code = p.poll()
                except Exception:              # noqa: BLE001
                    code = None
            words = self._words or (EXITED_WORDS.format(code=code) if code not in (None, 0) else "")
            return {"running": p is not None and code is None, "startedAt": self._started_at, "exit": code,
                    "words": words}


class SimulatedPlayer(_Player):
    """The demo's player: each file plays through the simulated DAC sim_dac, attached as the simulated analyzer's
    source, from the analyzer's source time when it is asked plus after_s (the time base the DAC plays on), stopping
    the play before as it starts."""

    plays_dsd = True

    def __init__(self, sim_dac: Any, qa: Any, folder: Optional[Path] = None):
        super().__init__(folder)
        from . import dacsource as _DS
        self.sim = sim_dac
        self._fake = _DS._fake_of(qa)
        if self._fake is not None:
            self._fake.source = sim_dac
        self._running = False

    def clock(self) -> float:
        if self._fake is not None:
            return float(self._fake.source_time_s)
        return float(getattr(self.sim, "now_s", 0.0))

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
        return {"running": self._running, "startedAt": self._started_at, "exit": None, "words": ""}
