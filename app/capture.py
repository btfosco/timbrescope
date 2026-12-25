"""The inputs recorded in one piece to a WAV file while the analyzer only listens (POST /capture; Controller.capture).

The stream is the one continuous mode opens when it only listens (qa403.live.LiveSession, which this session is): the
outputs are sent zeros, and every transfer that comes back is kept. Two threads, neither with anything else to do: the
stream's own thread reads the transfers and puts them in a queue as they are (it looks at each one's peak, for the
inputs' limit, and nothing more), and the writer turns them into volts and writes them. Nothing is analysed.

Time in the file is true: frame n was taken n / rate after frame 0. Where frames are missing, the file holds as many
zeros, and `lost` has the place, the number and the cause:

- "short": a transfer that came back short (qa403.errors.ShortRead): the frames it lacks;
- "writer": the queue between the two threads full, because the disk fell behind (QUEUE_BYTES): the transfers left out;
- "stream": frames gone between two transfers, each of them whole. No count shows these: they are told from when the
  transfers came (Arrivals), so the number is an estimate, and `withinFrames` says how exact it is.

The writer makes every entry, as it comes to the transfer it belongs to: they are in the order of the file, and none is
past its end. A transfer that failed, or the analyzer gone, ends the recording with what came before it. The analyzer has
no counter of its samples that the program can read, so frames it drops with no transfer late for it can't be seen."""
from __future__ import annotations

import collections
import datetime as _dt
import math
import os
import struct
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Deque, List, Optional, Tuple

import numpy as np

from qa403 import protocol as P
from qa403 import signals
from qa403.analyzer import OVERLOAD_FRACTION, input_over_of, input_peaks
from qa403.errors import ShortRead, TransferError
from qa403.live import TAIL_CHUNKS, LiveSession
from qa403.transport import stream_depth

QUEUE_BYTES = 64 << 20               # what the queue to the writer holds: 43 s at 192 kHz, 21 s at 384 kHz


def wav_header(fs: int, frames: int) -> bytes:
    """A WAVE header for 2-channel 32-bit float (format 3), `frames` long."""
    data = frames * 8
    return (b"RIFF" + struct.pack("<I", 36 + data) + b"WAVE" + b"fmt " + struct.pack("<IHHIIHH", 16, 3, 2, fs, fs * 8, 8, 32)
            + b"data" + struct.pack("<I", data))


HEADER = len(wav_header(48000, 0))


def cannot_write(e: BaseException) -> str:
    """Why a recording's file ended, in the system's words."""
    return f"the file could not be written: {getattr(e, 'strerror', None) or str(e) or type(e).__name__}"


class WavFile:
    """A recording's file while it is written: 2 channels, 32-bit float. Its header is brought up to date with every
    write, so that it can be read with what it holds whatever ends it: the program, the disk, a writer that never comes
    back. `frames`: as many as the header says."""

    def __init__(self, path, fs: int, new: bool = False):
        self.fs, self.frames = int(fs), 0
        self._f = open(path, "xb" if new else "wb", buffering=0)
        try:
            self._all(wav_header(self.fs, 0))
        except BaseException:
            self._f.close()
            raise

    def _all(self, data: bytes) -> None:
        view = memoryview(data)
        while len(view):                               # (a disk with room for a part of it takes that part, then says so)
            view = view[self._f.write(view):]

    def _head(self, frames: int) -> None:
        os.pwrite(self._f.fileno(), wav_header(self.fs, frames), 0)
        self.frames = frames

    def write(self, data: bytes) -> None:
        self._all(data)
        self._head(self.frames + len(data) // 8)

    def close(self) -> None:
        """Closed, whatever fails, with as many frames in it as its header says: the whole ones of a write that failed
        part-way are taken in where the header can still be written."""
        if self._f.closed:
            return
        try:
            there = (os.fstat(self._f.fileno()).st_size - HEADER) // 8
            if there > self.frames:
                try:
                    self._head(there)
                except OSError:
                    pass
            os.ftruncate(self._f.fileno(), HEADER + 8 * self.frames)
        finally:
            self._f.close()


@dataclass
class Transfer:
    """One transfer of the stream, on its way to the file."""
    k: int                       # its number in the stream
    at: int                      # its first frame, counted from frame 0 of the recording as if no frames were lost between transfers
    data: Optional[bytes]        # as it came; None: left out, the writer behind
    have: int                    # the frames it brought (P.CHUNK_FRAMES unless it came back short)
    arrived: float               # time.monotonic() as it was complete
    dry: bool = False            # the stream's queue was seen empty as it was queued (StreamStats.underruns)
    keep: bool = True            # part of the recording; else it only tells when it came
    late: float = 0.0            # how much later it came than the first one and the sample rate give, s


class Arrivals:
    """Finds the frames a stream lost between transfers from when the transfers came. At a steady sample rate a transfer
    can't come earlier than the frames before it take: against the line of the earliest arrivals each one is on time or
    late. A busy computer notices some late, and then catches up; frames lost in the analyzer (or a pause of its stream)
    make every later transfer late, by as much, for good. So a transfer on time clears itself and those before it, which
    are handed on at once; and where none has been on time for LASTING_S (or up to the end of the recording), what they all
    are late by, at the least, is a loss.

    The line is that of the last NEAR_S, so that the two clocks' difference (some 40 parts per million) plays no part.
    Not verified on a real analyzer: what it does when its stream runs dry is not known."""

    LASTING_S, NEAR_S = 5.0, 1.0
    TOL_S = 0.001                # on time: within this of the line, or three times the arrivals' usual scatter if that is more
    AT_LEAST = 3                 # transfers that have to follow a loss for it to be one

    def __init__(self, fs: int, n: int):
        self.fs, self.n = int(fs), int(n)
        self.near = max(5, math.ceil(self.NEAR_S * fs / n))
        self.lasting = math.ceil(self.LASTING_S * fs / n)
        self.known: Deque[float] = collections.deque(maxlen=self.near)     # how late the last transfers handed on were
        self.held: List[Transfer] = []                                     # late, and not yet known whether for good
        self.came_back = 0.0     # after a loss, how much of it later transfers took back, s: that much was delay

    def _line(self) -> Tuple[float, float]:
        """(the earliest arrivals, how much later is still on time), s."""
        xs = sorted(self.known)
        return xs[0], max(self.TOL_S, 3 * (xs[len(xs) // 2] - xs[0]))

    def shows(self) -> int:
        """The most frames that a loss can have and not show, now."""
        return int((self._line()[1] if self.known else self.TOL_S) * self.fs)

    def _whole(self, t: Transfer) -> bool:             # (a short transfer may come early: it tells nothing of the line)
        return t.have == self.n

    def feed(self, t: Transfer) -> List[Tuple[Transfer, Optional[Tuple[int, int]]]]:
        """The next transfer. Returns those now known, in order, each with (frames, within) where frames were lost just
        before it (within: how exact that is, frames), else None."""
        t.late = t.arrived - (t.k + 1) * self.n / self.fs
        self.held.append(t)
        return self._settle(False)

    def end(self) -> List[Tuple[Transfer, Optional[Tuple[int, int]]]]:
        """Nothing more comes: the rest, by what is known."""
        return self._settle(True)

    def _settle(self, last: bool) -> list:
        out: list = []
        while self.held:
            on_time = self._on_time()
            if on_time:
                self._hand_on(on_time, out)
                continue
            step = self._step() if last or len(self.held) >= self.lasting else None
            if step is None:
                if last:
                    self._hand_on(len(self.held), out)
                break
            place, after, lost, within = step
            self._hand_on(place, out)
            self.known.clear()                         # the line from here on
            self.known.extend(after)
            self.came_back = 0.0
            self._hand_on(1, out, (lost, within))
        return out

    def _on_time(self) -> int:
        """How many of those held are cleared: up to the last that is on time."""
        if not self.known or not any(self._whole(t) for t in self.held):
            return 1
        line, tol = self._line()
        for i in range(len(self.held), 0, -1):
            if self._whole(self.held[i - 1]) and self.held[i - 1].late <= line + tol:
                return i
        return 0

    def _hand_on(self, count: int, out: list, lost: Optional[Tuple[int, int]] = None) -> None:
        for t in self.held[:count]:
            if self._whole(t):
                if self.known and lost is None:
                    line, tol = self._line()
                    self.came_back += line - t.late if t.late < line - tol else 0.0
                self.known.append(t.late)
            out.append((t, lost))
            lost = None
        del self.held[:count]

    def _step(self) -> Optional[Tuple[int, List[float], int, int]]:
        """(which of those held comes first after the loss, how late the ones after it were, the frames lost, how exact),
        or None where they are still catching up."""
        held, (line, tol) = self.held, self._line()
        whole = [i for i, t in enumerate(held) if self._whole(t)]
        while True:
            level = min((held[i].late for i in whole), default=line)       # what all from here on are late by
            on = [i for i in whole if held[i].late <= level + tol]
            if not on or len(held) - on[0] < self.AT_LEAST:
                return None
            if len(on) >= self.AT_LEAST or on[-1] == whole[-1]:
                break
            whole = [i for i in whole if i > on[-1]]   # one or two a little late just before the loss: delay
        first, half = on[0], self.n / self.fs / 2
        place = first

        def heels(i):                                  # right behind the one before: both had been waiting to be noticed
            return held[i].arrived - held[i - 1].arrived < half
        if first and heels(first):
            # the computer was held up and noticed them all at once, so the loss comes after them; where the stream's
            # queue was seen empty among them, there
            place = next((i for i in range(first + 2) if held[i].dry), first + 1)
        else:                                          # late by nearly as much already, and none waiting: the loss before it
            while place and not heels(place) and level - tol <= held[place - 1].late < 2 * level - line:
                place -= 1
        for t in held[:place + 2]:                     # said by this loss
            t.dry = False
        after = [held[i].late for i in whole if first <= i <= on[-1]][:self.near]
        q = 0.5 if min(len(after), len(self.known)) >= 5 else 0.95
        spread = max(self._quantile(after, q) - level, self._quantile(self.known, q) - line)
        return place, after, int(round((level - line) * self.fs)), max(1, math.ceil(2 * spread * self.fs))

    @staticmethod
    def _quantile(xs, q: float) -> float:
        return sorted(xs)[int(q * (len(xs) - 1) + 0.5)]


class Recorder(LiveSession):
    """`want` frames of both inputs, on the input range the analyzer is on, written to `path` (made here). start(), then
    `streamed` is set once the stream has stopped, and `finished` once the file is closed too; end() ends it early. The
    analyzer's settings (the gain before the inputs, the calibration, the range) are those at the start: nothing changes
    them meanwhile."""

    def __init__(self, qa, path: Path, want: int):
        qa._need()
        qa._not_live()
        super().__init__(qa, block=P.CHUNK_FRAMES, tone_hz=None, tone_dbv=None, channels="L", queue_blocks=1)
        self.path, self.want = Path(path), int(want)
        self.input_range = qa.input_range
        self._cal = qa.calibration.adc_db[self.input_range]
        self._ext = tuple(getattr(qa, "ext_db", (0.0, 0.0)))
        self.lost: List[dict] = []                     # [{frame, frames, cause, estimated, withinFrames}], in the order of the file
        self.lost_before: List[dict] = []              # the same for what passed before frame 0: frame under nought
        self.why: Optional[str] = None                 # what ended it; None: nothing did, or it was stopped
        self.over: Optional[dict] = None               # the block past the inputs' limit that ended it (QA403.input_over)
        self.clipped = False                           # an input reached the converter's full scale in it
        self.stop_failed: Optional[str] = None         # why the analyzer's stream couldn't be stopped at the end
        self.first_frame_at: Optional[float] = None    # time.time() of frame 0
        self.streamed, self.finished = threading.Event(), threading.Event()
        self._queue: Deque[Transfer] = collections.deque()
        self._queued = 0                               # bytes in it
        self._cv = threading.Condition()
        self._ended = False                            # nothing more comes
        self._broken = False                           # the file can't be written: what still comes is dropped
        self._inserted = 0                             # zeros put in for frames lost between transfers: what follows is that much later
        self._estimate: Optional[dict] = None          # the entry of the last loss told from the arrivals
        self._line = Arrivals(self.fs, P.CHUNK_FRAMES)
        self._file = WavFile(self.path, self.fs, new=True)
        self._writer = threading.Thread(target=self._write, name="qa403-app-capture-writer", daemon=True)

    @property
    def frames(self) -> int:
        """Written so far, the zeros for missing frames among them."""
        return self._file.frames

    def _because(self, words: str) -> None:            # the first cause is the cause
        self.why = self.why or words

    # -- the stream's thread: reads, and nothing else ------------------------------------------------------------------
    def start(self) -> None:
        self.qa._live = self
        try:
            self._writer.start()
            super().start()
        except BaseException:                          # no thread to be had: nothing is left half begun
            self._finished.set()
            self._stream_over()
            if self._writer.ident is not None:
                self._writer.join()
            self._file.close()
            self.finished.set()
            raise

    def end(self) -> None:
        """End it now, with what came before; `finished` says when the file is closed."""
        with self._lock:
            self._stopping = True

    def _stream_over(self) -> None:
        if self.qa._live is self:
            self.qa._live = None
        self.streamed.set()
        with self._cv:
            self._ended = True
            self._cv.notify_all()

    def _run(self) -> None:
        try:
            super()._run()                             # an error: kept in self.error
        finally:
            if self.error is not None:
                self._because(str(self.error) or type(self.error).__name__)
            self._stream_over()                        # the analyzer is free: it waits for no disk
            self._writer.join()
            self.finished.set()

    def _after_error(self) -> None:
        self.qa.disarm()                               # nothing played: no silent block to end a tone with

    def _segment(self) -> None:
        """The stream, driven as continuous mode drives it when it only listens: `depth` transfers in flight, zeros to the
        outputs, two more after the end, and the queue let play out."""
        qa, fs = self.qa, self.fs
        silent, n = bytes(P.CHUNK_BYTES), P.CHUNK_FRAMES
        depth = stream_depth(fs)
        # before frame 0: the lead-in every recording has, and what is left of the wait after a change of input range
        skip = signals.lead_frames(fs) + int(max(0.0, qa.settle_s - (qa.clock() - qa.input_changed_at)) * fs)
        st = qa.transport.open_stream(depth)
        self.stats.segments += 1
        put = got = tail = 0
        dry = set()                                    # the transfers before which the queue was seen empty
        done = False
        try:
            while True:
                while put - got < depth and tail < TAIL_CHUNKS:
                    if done or self._stopping:
                        tail += 1
                    before = st.stats.underruns
                    st.put(silent)
                    if st.stats.underruns > before:
                        dry.add(put)
                    put += 1
                    self.stats.chunks += 1
                if put == got:
                    return
                try:
                    data = st.get()
                except ShortRead as e:                 # what it brought; the frames it lacks are said (_place)
                    data = e.data
                    if len(data) % P.FRAME_BYTES:      # not whole frames: what follows can't be told left from right
                        raise TransferError(f"a transfer from the analyzer came back with {len(data)} bytes, not a whole "
                                            "number of frames") from None
                arrived = st.arrived if st.arrived is not None else time.monotonic()
                t = Transfer(got, got * n - skip, data, len(data) // P.FRAME_BYTES, arrived, got in dry,
                             keep=not (done or tail))
                got += 1
                self.stats.underruns = st.stats.underruns
                if self.first_frame_at is None and t.at + n > 0:
                    # complete as its last frame was taken: frame 0 was taken as many frames earlier as it has from there on
                    self.first_frame_at = time.time() - (time.monotonic() - arrived) - (t.at + n) / fs
                if not self._within_limit(t):
                    t.keep, done = False, True         # none of the transfer that was over is kept
                self._send(t)
                done = done or self._broken or t.at + n >= self.want
        finally:
            st.close()
            self.stop_failed = st.stop_failed

    def _within_limit(self, t: Transfer) -> bool:
        """Every sample that comes is held to the inputs' limit, whether the file takes it or not: False where one is past
        it, the outputs disarmed (QA403.input_over)."""
        if not t.have:
            return True
        raw = P.deinterleave_in(t.data)
        peaks = input_peaks(*raw, self.input_range, self._cal)
        if self.qa._inputs_read(peaks):                # as for any block that is held to the limit
            if self.over is None:
                self.over = input_over_of(peaks)
                self._because(self.over["words"])
            return False
        a, b = max(0, -t.at), min(t.have, self.want - t.at)
        if t.keep and a < b and not self.clipped and any(clip for _v, clip in peaks):
            self.clipped = bool(max(np.abs(x[a:b]).max() for x in raw) >= OVERLOAD_FRACTION * P.FULL_SCALE)
        return True

    def _send(self, t: Transfer) -> None:
        """To the writer; without its samples where those don't fit in the queue, or aren't part of the recording."""
        with self._cv:
            if self._broken:
                return
            if not t.keep or self._queued + len(t.data) > QUEUE_BYTES:
                t.data = None
            else:
                self._queued += len(t.data)
            self._queue.append(t)
            self._cv.notify_all()

    # -- the writer's thread ---------------------------------------------------------------------------------------------
    def _write(self) -> None:
        try:
            while True:
                with self._cv:
                    self._cv.wait_for(lambda: self._queue or self._ended)
                    t = self._queue.popleft() if self._queue else None
                    self._queued -= len(t.data) if t is not None and t.data is not None else 0
                for x, lost in (self._line.feed(t) if t is not None else self._line.end()):
                    self._place(x, lost)
                if t is None:
                    break
        except Exception as e:                         # noqa: BLE001  the disk full, the folder gone: it ends here
            self._because(cannot_write(e))
            with self._cv:
                self._broken = True
                self._queue.clear()
                self._queued = 0
        finally:
            try:
                self._file.close()
            except Exception as e:                     # noqa: BLE001
                self._because(cannot_write(e))
            there = self.frames                        # of the entries, what is really in the file
            self.lost = [dict(e, frames=e["frames"] and min(e["frames"], there - e["frame"])) for e in self.lost if e["frame"] < there]

    def _place(self, t: Transfer, lost: Optional[Tuple[int, int]]) -> None:
        """A transfer to its place in the file, with zeros and an entry for what is missing before it and in it."""
        n = P.CHUNK_FRAMES
        if not t.keep:
            return
        at = t.at + self._inserted
        if lost is not None or t.dry:
            # (nothing late after a queue seen empty: fewer frames than the arrivals can show, if any)
            frames, within = lost or (None, self._line.shows())
            entry = {"frame": at, "frames": frames, "cause": "stream", "estimated": True, "withinFrames": within}
            self._estimate = entry if frames else self._estimate
            if at < 0:
                self.lost_before.append(entry)
            else:
                self._zeros(frames, entry)
                if at == 0 and frames:                 # (the file begins that much before the first frame that came)
                    self.first_frame_at -= frames / self.fs
                self._inserted += frames or 0
        if self._estimate is not None:                 # later transfers took some of it back: that much was delay
            self._estimate["withinFrames"] = max(self._estimate["withinFrames"], int(round(self._line.came_back * self.fs)))
        first = max(0, -at)
        if first < t.have:
            b = min(t.have, first + self.want - self.frames)
            if t.data is None:
                self._missing(t.have - first, "writer")
            elif first < b:
                self._file.write(self._volts(t.data, first, b))
        if t.have < n:
            self._missing(n - max(first, t.have), "short")

    def _missing(self, count: int, cause: str) -> None:
        """Zeros for frames known to be missing, by count."""
        last = self.lost[-1] if self.lost else None
        if last is not None and last["cause"] == cause and last["frame"] + last["frames"] == self.frames:
            self._zeros(count, last)                   # one stretch, however many transfers it covers
        else:
            self._zeros(count, {"frame": self.frames, "frames": 0, "cause": cause, "estimated": False, "withinFrames": 0})

    def _zeros(self, count: Optional[int], entry: dict) -> None:
        """As many zeros next in the file, taken into their entry; count None: the entry alone."""
        room = self.want - self.frames
        if room <= 0 or count == 0:
            return
        if not self.lost or self.lost[-1] is not entry:
            self.lost.append(entry)
        if count is None:
            return
        count = min(count, room)
        entry["frames"] = count if entry["estimated"] else entry["frames"] + count
        for k in range(0, count, 1 << 16):
            self._file.write(bytes(8 * min(1 << 16, count - k)))

    def _volts(self, data: bytes, a: int, b: int) -> bytes:
        """Frames a to b of a transfer as the file holds them: volts at the device, 32-bit float, IN L then IN R."""
        raw = P.deinterleave_in(data[a * P.FRAME_BYTES:b * P.FRAME_BYTES])
        out = np.empty((b - a, 2), dtype="<f4")
        for k in (0, 1):
            out[:, k] = P.adc_to_volts(raw[k], self.input_range, self._cal[k]) * 10 ** (-self._ext[k] / 20)
        return out.tobytes()

    # -- what it has -------------------------------------------------------------------------------------------------------
    def started_at(self) -> Optional[str]:
        """The computer's clock time of frame 0: ISO 8601, UTC, to the millisecond; None before its transfer came."""
        if self.first_frame_at is None:
            return None
        t = _dt.datetime.fromtimestamp(self.first_frame_at, _dt.timezone.utc)
        return t.isoformat(timespec="milliseconds").replace("+00:00", "Z")
