"""The inputs recorded in one piece to a WAV file while the analyzer only listens (POST /capture; Controller.capture).

The stream is the one continuous mode opens when it only listens (qa403.live.LiveSession, which this session is): the
outputs are sent zeros, and every transfer that comes back is kept. Two threads, neither with anything else to do: the
stream's own thread reads the transfers and puts them in a queue as they are (it looks at each one's peak, for the
inputs' limit, and nothing more), and the writer turns them into volts and writes them. Nothing is analysed.

Frame n of the file was taken n / rate after frame 0, as far as the program can tell. Where frames are known to be
missing, by count, the file has as many zeros, and `lost` has the place, the number and the cause:

- "short": a transfer that came back short (qa403.errors.ShortRead): the frames it lacks;
- "writer": the queue between the two threads full, because the disk fell behind (QUEUE_BYTES): the transfers left out.

What no count shows is told from when the transfers came (Arrivals), and is an estimate, with how exact its length and
its place are. The audio is left as it came, unless zeros are asked for (`fill`):

- "stream": from this transfer on, all came late by this much, for good: frames were lost in the analyzer, or the
  computer has noticed the transfers late since;
- "unsettled": the lateness didn't settle in this stretch, so the arrivals tell nothing of it.

The writer makes every entry, as it comes to the transfer it belongs to: they are in the order of the file, and none is
past its end. A transfer that failed, or the analyzer gone, ends the recording with what came before it. The analyzer has
no counter of its samples that the program can read, so frames it drops with no transfer late for it can't be seen."""
from __future__ import annotations

import collections
import datetime as _dt
import errno
import os
import struct
import threading
import time
from pathlib import Path
from typing import Deque, List, Optional

import numpy as np

from qa403 import protocol as P
from qa403 import signals
from qa403.analyzer import OVERLOAD_FRACTION, input_over_of, input_peaks
from qa403.arrivals import Arrivals, Loss, Transfer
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
    return f"the file could not be written ({getattr(e, 'strerror', None) or str(e) or type(e).__name__})"


class WavFile:
    """A recording's file while it is written: 2 channels, 32-bit float. It is made here: a file that is already there is
    never touched (FileExistsError). Its header is brought up to date with every write, so that it can be read whatever
    ends the recording: the program, the disk, a writer that never comes back. `frames`: as many as the header says."""

    def __init__(self, path, fs: int):
        self.fs, self.frames = int(fs), 0
        self._f = open(path, "xb", buffering=0)
        try:
            self._all(wav_header(self.fs, 0))
        except BaseException:                          # (no room for a header: no empty file is left behind)
            self._f.close()
            Path(path).unlink()
            raise

    def _all(self, data: bytes) -> None:
        view = memoryview(data)
        while len(view):                               # (a disk with room for a part of it takes that part, then says so)
            view = view[self._f.write(view):]

    def _head(self, frames: int) -> None:
        head, at = wav_header(self.fs, frames), 0
        while at < HEADER:                             # (all of it or an error: half a header gives two lengths)
            put = os.pwrite(self._f.fileno(), head[at:], at)
            if not put:
                raise OSError(errno.EIO, os.strerror(errno.EIO))
            at += put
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


class Recorder(LiveSession):
    """`want` frames of both inputs, on the input range the analyzer is on, written to `path` (made here). start(), then
    `streamed` is set once the stream has stopped, and `finished` once the file is closed too; end() ends it early. The
    analyzer's settings (the gain before the inputs, the calibration, the range) are those at the start: nothing changes
    them meanwhile. `fill`: zeros are written for a loss that only the arrivals tell of, too."""

    def __init__(self, qa, path: Path, want: int, fill: bool = False):
        qa._need()
        qa._not_live()
        super().__init__(qa, block=P.CHUNK_FRAMES, tone_hz=None, tone_dbv=None, channels="L", queue_blocks=1)
        self.path, self.want, self.fill = Path(path), int(want), bool(fill)
        self.input_range = qa.input_range
        self._cal = qa.calibration.adc_db[self.input_range]
        self._ext = tuple(getattr(qa, "ext_db", (0.0, 0.0)))
        self._lost: List[dict] = []                    # what is missing, in the order of the file (_entry; lost_in)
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
        self._file = WavFile(self.path, self.fs)
        self._writer = threading.Thread(target=self._write, name="qa403-app-capture-writer", daemon=True)

    @property
    def frames(self) -> int:
        """Written so far, the zeros for missing frames among them."""
        return self._file.frames

    def lost_in(self, frames: int) -> List[dict]:
        """What is missing in the first `frames` frames of the file, in its order: the writer makes an entry before it has
        written the zeros, and a disk that is full takes only some of them."""
        return [dict(e, frames=min(e["frames"], frames - e["frame"]) if e["filled"] else e["frames"])
                for e in list(self._lost) if e["frame"] < frames]

    @property
    def lost(self) -> List[dict]:
        return self.lost_in(self.frames)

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

    def _place(self, t: Transfer, loss: Optional[Loss]) -> None:
        """A transfer to its place in the file, with zeros and an entry for what is missing before it and in it."""
        n = P.CHUNK_FRAMES
        if not t.keep:
            return
        if loss is None and t.dry:                     # nothing late after a queue seen empty: fewer frames than can show, if any
            loss = Loss(None, self._line.shows(), n)
        if loss is not None:
            self._estimated(t.at + self._inserted, loss)
        if self._estimate is not None:                 # later transfers took some of it back: that much was delay
            self._estimate["withinFrames"] = max(self._estimate["withinFrames"], int(round(self._line.came_back * self.fs)))
        at = t.at + self._inserted
        first = max(0, -at)
        if first < t.have:
            b = min(t.have, first + self.want - self.frames)
            if t.data is None:
                self._missing(t.have - first, "writer")
            elif first < b:
                self._file.write(self._volts(t.data, first, b))
        if t.have < n:
            ends = at + t.have                         # what it lacks, before frame 0 and from there on
            if ends < 0:
                self.lost_before.append(self._entry(ends, min(n - t.have, -ends), "short"))
            self._missing(n - max(first, t.have), "short")

    @staticmethod
    def _entry(frame: int, frames: Optional[int], cause: str, estimated: bool = False, filled: bool = False,
               within: Optional[int] = 0, around: int = 0) -> dict:
        return {"frame": frame, "frames": frames, "cause": cause, "estimated": estimated, "filled": filled,
                "withinFrames": within, "placeWithinFrames": around}

    def _estimated(self, at: int, loss: Loss) -> None:
        """The entry of what only the arrivals tell, before the transfer at `at`, with its zeros if they are asked for."""
        around, last = loss.around, self._lost[-1] if self._lost else None
        if loss.cause == "unsettled":
            self._estimate = None                      # what comes back now is no part of the loss before
            if at < 0 < at + around:                   # the part of the stretch that is in the file
                at, around = 0, at + around
            if last is not None and last["cause"] == loss.cause and last["frame"] + last["placeWithinFrames"] == at:
                last["placeWithinFrames"] += around    # it goes on: one stretch
                return
        fill = self.fill and bool(loss.frames) and at >= 0
        entry = self._entry(at, 0 if fill else loss.frames, loss.cause, True, fill, loss.within, around)
        if loss.frames:
            self._estimate = entry
        if fill:
            if at == 0:                                # (the file begins that much before the first frame that came)
                self.first_frame_at -= loss.frames / self.fs
            self._zeros(loss.frames, entry)
            self._inserted += loss.frames
        else:
            (self._lost if at >= 0 else self.lost_before).append(entry)

    def _missing(self, count: int, cause: str) -> None:
        """Zeros for frames known to be missing, by count."""
        last = self._lost[-1] if self._lost else None
        if last is not None and last["cause"] == cause and last["frame"] + last["frames"] == self.frames:
            self._zeros(count, last)                   # one stretch, however many transfers it covers
        else:
            self._zeros(count, self._entry(self.frames, 0, cause, filled=True))

    def _zeros(self, count: int, entry: dict) -> None:
        """As many zeros next in the file, up to its end, taken into their entry."""
        count = min(count, self.want - self.frames)
        if count <= 0:
            return
        if not self._lost or self._lost[-1] is not entry:
            self._lost.append(entry)
        entry["frames"] += count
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
