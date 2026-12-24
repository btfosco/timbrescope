"""The inputs recorded in one piece to a WAV file while the analyzer only listens (POST /capture; Controller.capture).

The stream is the one continuous mode opens when it only listens (qa403.live.LiveSession, which this session is): the
outputs are sent zeros, and every transfer that comes back is kept. Two threads, neither with anything else to do: the
stream's own thread reads the transfers and puts them in a queue as they are (it looks at each one's peak, for the
inputs' limit, and nothing more), and the writer turns them into volts and writes them. Nothing is analysed.

Time in the file is true: frame n was taken n / rate after frame 0. Where frames are known to be missing, the file holds
as many zeros, and `lost` has the place, the number and the cause:

- a transfer that came back short (qa403.errors.ShortRead): the frames it lacks;
- the queue between the two threads full, because the disk fell behind (QUEUE_BYTES): the transfers left out;
- the stream's own queue run dry (StreamStats.underruns): frames may have passed unread there. The transport sees that
  it happened and where, not how many, so `frames` is None and the file has no zeros for them.

A transfer that failed, or the analyzer gone, ends the recording with what came before it. The analyzer has no counter
of its samples that the program can read, so frames it drops itself, every transfer whole and on time, can't be seen."""
from __future__ import annotations

import collections
import datetime as _dt
import threading
import time
from pathlib import Path
from typing import Deque, List, Optional, Tuple, Union

import numpy as np

from qa403 import protocol as P
from qa403 import signals
from qa403.analyzer import OVERLOAD_FRACTION, input_over_of, input_peaks
from qa403.errors import ShortRead, TransferError
from qa403.live import TAIL_CHUNKS, LiveSession
from qa403.transport import stream_depth

QUEUE_BYTES = 64 << 20               # what the queue to the writer holds: 43 s at 192 kHz, 21 s at 384 kHz
SHORT = "a transfer from the analyzer came back short"
DRY = "the stream to the analyzer ran dry: some frames may have passed unread here, how many is not known"
BEHIND = "writing the file fell behind"


def wav_header(fs: int, frames: int) -> bytes:
    """A WAVE header for 2-channel 32-bit float (format 3), `frames` long."""
    import struct
    data = frames * 8
    return (b"RIFF" + struct.pack("<I", 36 + data) + b"WAVE" + b"fmt " + struct.pack("<IHHIIHH", 16, 3, 2, fs, fs * 8, 8, 32)
            + b"data" + struct.pack("<I", data))


class Recorder(LiveSession):
    """`want` frames of both inputs, on the input range the analyzer is on, written to `path` (made here). start(), then
    `finished` is set once the stream has stopped and the file is closed; end() ends it early. The analyzer's settings
    (the gain before the inputs, the calibration, the range) are those at the start: nothing changes them meanwhile."""

    def __init__(self, qa, path: Path, want: int):
        qa._need()
        qa._not_live()
        super().__init__(qa, block=P.CHUNK_FRAMES, tone_hz=None, tone_dbv=None, channels="L", queue_blocks=1)
        self.path, self.want = Path(path), int(want)
        self.input_range = qa.input_range
        self._cal = qa.calibration.adc_db[self.input_range]
        self._ext = tuple(getattr(qa, "ext_db", (0.0, 0.0)))
        self.frames = 0                                # written so far, the zeros for missing frames among them
        self.lost: List[dict] = []                     # [{frame, frames, cause}], in the order of the file
        self.why: Optional[str] = None                 # why it ended before `want` frames; None: it didn't, or was stopped
        self.over: Optional[dict] = None               # the block past the inputs' limit that ended it (QA403.input_over)
        self.clipped = False                           # an input reached the converter's full scale in it
        self.first_frame_at: Optional[float] = None    # time.time() of frame 0
        self.finished = threading.Event()
        self._queue: Deque[Union[int, Tuple[bytes, int, int]]] = collections.deque()    # a number of zeros, or (bytes, from, to)
        self._queued = 0                               # bytes in it
        self._cv = threading.Condition()
        self._gap = 0                                  # frames left out since the last one queued
        self._ended = False                            # nothing more comes
        self._broken = False                           # the file can't be written: what still comes is dropped
        self._file = open(self.path, "xb")
        self._file.write(wav_header(self.fs, 0))
        self._writer = threading.Thread(target=self._write, name="qa403-app-capture-writer", daemon=True)

    # -- the stream's thread: reads, and nothing else ------------------------------------------------------------------
    def start(self) -> None:
        self.qa._live = self
        self._writer.start()
        super().start()

    def end(self) -> None:
        """End it now, with what came before; `finished` says when the file is closed."""
        with self._lock:
            self._stopping = True

    def _run(self) -> None:
        try:
            super()._run()                             # an error: the outputs silent and disarmed, kept in self.error
        finally:
            if self.error is not None and self.why is None:
                self.why = str(self.error) or type(self.error).__name__
            with self._cv:
                if self._gap:
                    self._queue.append(self._gap)
                    self._gap = 0
                self._ended = True
                self._cv.notify_all()
            self._writer.join()
            if self.qa._live is self:
                self.qa._live = None
            self.finished.set()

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
        done = False
        try:
            while True:
                while put - got < depth and tail < TAIL_CHUNKS:
                    if done or self._stopping:
                        tail += 1
                    dry = st.stats.underruns
                    st.put(silent)
                    if st.stats.underruns > dry and 0 < put * n - skip < self.want:
                        self._note(put * n - skip, None, DRY)
                    put += 1
                    self.stats.chunks += 1
                if put == got:
                    return
                try:
                    data = st.get()
                except ShortRead as e:                 # what it brought; the frames it lacks are said (_take)
                    data = e.data
                    if len(data) % P.FRAME_BYTES:      # not whole frames: what follows can't be told left from right
                        raise TransferError(f"a transfer from the analyzer came back with {len(data)} bytes, not a whole "
                                            "number of frames") from None
                if self.first_frame_at is None:
                    # handed over as its last frame was taken: its first came its own length before, frame 0 `skip` later
                    self.first_frame_at = time.time() + (skip - n) / fs
                at = got * n - skip                    # the transfer's first frame, in the file
                got += 1
                self.stats.underruns = st.stats.underruns
                if done or tail:
                    continue                           # ending: what still comes isn't part of it
                a, b = max(0, -at), min(n, self.want - at)
                if a < b:
                    done = not self._take(data, at, a, b)
                done = done or b < n or at + n >= self.want
        finally:
            st.close()

    def _take(self, data: bytes, at: int, a: int, b: int) -> bool:
        """A transfer's frames a to b, the file's from at + a: to the writer. False when it ends the recording: an input
        past the limit (QA403.input_over), none of it kept."""
        have = min(b, len(data) // P.FRAME_BYTES)
        if have > a:
            raw_l, raw_r = P.deinterleave_in(data[a * P.FRAME_BYTES:have * P.FRAME_BYTES])
            peaks = input_peaks(raw_l, raw_r, self.input_range, self._cal)
            if self.qa._inputs_read(peaks):            # as for any block that is held to the limit: the outputs disarmed
                self.over = input_over_of(peaks)
                self.why = self.over["words"]
                return False
            top = max(np.abs(raw_l).max(), np.abs(raw_r).max())
            self.clipped = self.clipped or bool(top >= OVERLOAD_FRACTION * P.FULL_SCALE)
            with self._cv:
                if self._queued + len(data) > QUEUE_BYTES:
                    self._gap += have - a
                    self._note(at + a, have - a, BEHIND)
                else:
                    if self._gap:
                        self._queue.append(self._gap)
                        self._gap = 0
                    self._queue.append((data, a, have))
                    self._queued += len(data)
                self._cv.notify_all()
        if have < b:
            first = max(a, have)
            with self._cv:
                self._gap += b - first
            self._note(at + first, b - first, SHORT)
        return not self._broken

    def _note(self, frame: int, frames: Optional[int], cause: str) -> None:
        last = self.lost[-1] if self.lost else None
        if last is not None and frames and last["frames"] and last["cause"] == cause and last["frame"] + last["frames"] == frame:
            last["frames"] += int(frames)              # one stretch, however many transfers it covers
        else:
            self.lost.append({"frame": int(frame), "frames": None if frames is None else int(frames), "cause": cause})

    # -- the writer's thread ---------------------------------------------------------------------------------------------
    def _write(self) -> None:
        try:
            while True:
                with self._cv:
                    self._cv.wait_for(lambda: self._queue or self._ended)
                    if not self._queue:
                        break
                    item = self._queue.popleft()
                    if not isinstance(item, int):
                        self._queued -= len(item[0])
                if isinstance(item, int):
                    for k in range(0, item, 1 << 16):
                        self._file.write(bytes(8 * min(1 << 16, item - k)))
                    self.frames += item
                else:
                    self._file.write(self._volts(*item))
                    self.frames += item[2] - item[1]
        except Exception as e:                         # noqa: BLE001  the disk full, the folder gone: it ends here
            words = getattr(e, "strerror", None) or str(e) or type(e).__name__
            self.why = f"the file could not be written: {words}"
            self._broken = True
            with self._cv:
                self._queue.clear()
                self._queued = 0
        try:
            self._file.seek(0)
            self._file.write(wav_header(self.fs, self.frames))
            self._file.close()
        except Exception as e:                         # noqa: BLE001
            self.why = self.why or f"the file could not be written: {getattr(e, 'strerror', None) or e}"

    def _volts(self, data: bytes, a: int, b: int) -> bytes:
        """Frames a to b of a transfer as the file holds them: volts at the device, 32-bit float, IN L then IN R."""
        raw = P.deinterleave_in(data[a * P.FRAME_BYTES:b * P.FRAME_BYTES])
        out = np.empty((b - a, 2), dtype="<f4")
        for k in (0, 1):
            out[:, k] = P.adc_to_volts(raw[k], self.input_range, self._cal[k]) * 10 ** (-self._ext[k] / 20)
        return out.tobytes()

    # -- what it has -------------------------------------------------------------------------------------------------------
    def started_at(self) -> Optional[str]:
        """The computer's clock time of frame 0: ISO 8601, UTC, to the millisecond; None before the first transfer."""
        if self.first_frame_at is None:
            return None
        t = _dt.datetime.fromtimestamp(self.first_frame_at, _dt.timezone.utc)
        return t.isoformat(timespec="milliseconds").replace("+00:00", "Z")
