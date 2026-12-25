"""Live acquisition, for Bench mode: the analyzer streams without a break, the generator plays continuously, and the
inputs come back as consecutive analysis blocks, several a second, as on the APx500's Bench mode. QuantAsylum's
application instead starts and stops the tone for every acquisition.

    with qa.live(block=32768, tone_hz=1000, tone_dbv=-10, channels="LR") as live:
        for _ in range(20):
            blk = live.next_block()            # LiveBlock: volts per input, the tone in force, settled or not
            ...
        live.set_tone(2000, -10)               # a change at the outputs ramps over 10 ms; no click
        live.set_input_range(0)                # range changes pause the stream for a moment (see below)

The safety rules hold as for single acquisitions: a tone needs the output armed and is checked against the ceiling
(at the device) before it plays; every change at the outputs is a 10 ms raised-cosine ramp; stopping fades the tone
out and ends in silence; any error disarms the output and leaves it silent, and so does a block that read past
what the analyzer's inputs take (QA403.input_over). Registers are only ever written with the
stream stopped: a range change fades the outputs out, stops the stream, changes the range (an attenuated range to
0 dBV still goes through +6 dBV), and starts again, the first blocks skipped while the inputs settle."""
from __future__ import annotations

import collections
import queue
import threading
import time
from dataclasses import dataclass
from typing import Deque, List, Optional, Tuple

import numpy as np

from . import protocol as P
from . import signals
from .errors import AboveCeiling, NotArmed, QA403Error, TransferError
from .transport import stream_depth

FADE_S = signals.FADE_S            # every change at the outputs is a raised-cosine ramp this long
TONE_SETTLE_S = 0.05               # blocks within this of a change at the outputs are marked unsettled
LATENCY_MARGIN = 256               # frames: more than the analyzer's output-to-input delay at any rate
TAIL_CHUNKS = 2                    # silent chunks played after a fade-out, before the stream stops


@dataclass
class LiveBlock:
    index: int                     # 0, 1, 2 ... over the whole session
    left: np.ndarray               # IN L, volts
    right: np.ndarray              # IN R, volts
    fs: int
    segment: int                   # 1 for the first stream, +1 after each range change restarts it
    frame_start: int               # the block's first input frame, counted from the start of its segment
    input_range: int
    output_range: Optional[int]
    tone_hz: Optional[float]       # bin-centred for the block length
    tone_dbv: Optional[float]
    channels: Optional[str]
    tone_phase: float              # radians: output frame k of the segment plays sin(2 pi tone_hz k / fs + tone_phase)
    settled: bool                  # False when a change at the outputs falls inside the block (or just before it)
    overloaded: bool
    adc_peak_fraction: float
    output_wiring: Optional[str]
    input_wiring: str
    at: float                      # time.monotonic() when the block was complete


@dataclass
class LiveStats:
    blocks: int = 0
    dropped: int = 0               # blocks thrown away because the reader fell behind
    chunks: int = 0
    underruns: int = 0             # times the output queue had run dry (the output may have gapped)
    segments: int = 0
    sounding: int = 0              # output frames played with the generator not silent: what the outputs carried, fades included
    stop_late: bool = False        # stop() waited out its timeout and disarmed the output to end the session


class _Generator:
    """A sine whose amplitude follows raised-cosine ramps, phase-continuous across changes. Volts at the device;
    the session scales them per leg and converts them for the DAC. It runs ahead of the inputs by the output queue,
    so it keeps a history of what it played when, for labelling each block with the tone it actually holds."""

    def __init__(self, fs: int):
        self.fs = fs
        self.ramp_len = max(1, int(FADE_S * fs))
        self.f: Optional[float] = None
        self.phase = 0.0
        self.loop: Optional[Tuple[np.ndarray, np.ndarray]] = None      # any waveform, played round and round (volts)
        self.loop_info: Tuple[Optional[float], Optional[float], str] = (None, None, "")
        self.new_segment()

    def new_segment(self) -> None:
        self.k = 0                                     # output frames generated in this segment
        self.now = 0                                   # the frame a change made now takes effect at
        self.f, self.dbv, self.chans, self.phase = None, None, "", 0.0
        self.loop_at = 0                               # the output frame the loop's own frame 0 fell on
        self.amp = 0.0                                 # peak volts, steady value (a loop: its gain, 0 to 1)
        self.ramp: Optional[List] = None               # [from, to, length, done]
        self.then: Deque = collections.deque()         # what to do when the ramp ends, in order
        self.changes: List[Tuple[int, int]] = []       # output-frame spans of every change, for the settled flag
        self.history: List[Tuple[int, Optional[float], Optional[float], str, float]] = [(0, None, None, "", 0.0)]

    def _note(self) -> None:
        self.history.append((self.now, self.f, self.dbv, self.chans, self.phase))
        del self.history[:-64]
        del self.changes[:-64]

    def state_at(self, frame: int) -> Tuple[Optional[float], Optional[float], str, float]:
        st = self.history[0]
        for h in self.history:
            if h[0] <= frame:
                st = h
        return st[1], st[2], st[3], st[4]

    def _switch(self, f: Optional[float], dbv: Optional[float], chans: str) -> None:
        if f is not None:
            old = 0.0 if self.f is None else 2 * np.pi * self.f * self.now / self.fs + self.phase
            self.phase = float((old - 2 * np.pi * f * self.now / self.fs) % (2 * np.pi))
        self.f, self.dbv, self.chans = f, dbv, chans
        self.loop = None                               # a tone, or silence: the loop is over
        self._note()

    def _ramp_to(self, a: float) -> None:
        self.ramp = [self.amp, a, self.ramp_len, 0]
        self.changes.append((self.now, self.now + self.ramp_len))

    @property
    def busy(self) -> bool:
        return self.ramp is not None or bool(self.then)

    def tone(self, f: float, dbv: float, chans: str, _now: bool = False) -> None:
        if self.busy and not _now:                     # a change is under way: this one follows it
            self.then.append(lambda: self.tone(f, dbv, chans, True))
            return
        a = np.sqrt(2) * 10 ** (dbv / 20)
        if self.f == f and self.chans == chans and self.amp > 0:
            self.dbv = dbv                             # a level change: ramp straight to the new level
            self._note()
            self._ramp_to(a)
        elif self.amp == 0:
            self._switch(f, dbv, chans)
            self._ramp_to(a)
        else:                                          # a new frequency or channels: out, switch, back in
            self._ramp_to(0.0)
            self.then.appendleft(lambda: (self._switch(f, dbv, chans), self._ramp_to(a)))

    def quiet(self, _now: bool = False) -> None:
        if self.busy and not _now:
            self.then.append(lambda: self.quiet(True))
            return
        if self.amp > 0:
            self._ramp_to(0.0)
            self.then.appendleft(lambda: self._switch(None, None, ""))
        elif self.f is not None:
            self._switch(None, None, "")

    def play_loop(self, left: np.ndarray, right: np.ndarray, f: Optional[float], dbv: Optional[float], chans: str) -> None:
        """Play a waveform round and round (volts at the device, per channel, one length), faded in. f and dbv are
        what blocks are labelled with (the waveform's fundamental, if it has one, and its level)."""
        def go():
            self.loop, self.loop_info, self.loop_at = (np.asarray(left, dtype=float), np.asarray(right, dtype=float)), (f, dbv, chans), self.now
            self.f, self.dbv, self.chans, self.phase = f, dbv, chans, 0.0
            self._note()
            self._ramp_to(1.0)
        if self.amp > 0 or self.ramp is not None:
            self.quiet()
            self.then.append(go)
        else:
            go()

    @property
    def silent(self) -> bool:
        return self.amp == 0 and self.ramp is None and not self.then

    def render(self, n: int) -> Tuple[np.ndarray, np.ndarray]:
        left, right = np.zeros(n), np.zeros(n)
        pos = 0
        while pos < n:
            self.now = self.k + pos
            if self.ramp is None and self.then:
                self.then.popleft()()
                continue
            if self.ramp is not None:
                a0, a1, length, done = self.ramp
                m = min(n - pos, length - done)
                t = (done + np.arange(m)) / length
                env = a0 + (a1 - a0) * (0.5 - 0.5 * np.cos(np.pi * t))
                self.ramp[3] += m
                if self.ramp[3] >= length:
                    self.amp, self.ramp = a1, None
            else:
                m = n - pos
                env = self.amp
            if self.loop is not None:                  # a looped waveform, its gain following the ramps
                idx = (self.k + pos - self.loop_at + np.arange(m)) % len(self.loop[0])
                left[pos:pos + m] = env * self.loop[0][idx]
                right[pos:pos + m] = env * self.loop[1][idx]
            elif self.f is not None:                   # the channels in force for this part of the chunk
                k = self.k + pos + np.arange(m)
                x = env * np.sin(2 * np.pi * self.f * k / self.fs + self.phase)
                if "L" in self.chans:
                    left[pos:pos + m] = x
                if "R" in self.chans:
                    right[pos:pos + m] = x
            pos += m
        self.k += n
        self.now = self.k
        return left, right


class LiveSession:
    """See the module docstring. Made by QA403.live(), which starts it."""

    def __init__(self, qa, block: int, tone_hz: Optional[float], tone_dbv: Optional[float], channels: str,
                 queue_blocks: int = 8, wait_when_full: bool = False, hop: Optional[int] = None,
                 waveform: Optional[Tuple[np.ndarray, np.ndarray]] = None, waveform_hz: Optional[float] = None,
                 round_to_bin: bool = True):
        if block < 256:
            raise ValueError("a live block is at least 256 frames")
        self.qa = qa
        self.block = int(block)
        self.round_to_bin = bool(round_to_bin)             # a tone moved to a bin of the block (the usual), or played exactly as asked
        # frames from one block's start to the next: the block (consecutive blocks), or less (overlapping blocks, a
        # new one sooner: a 1M-point block takes 22 s to fill at 48 kHz, but can come every 2.7 s)
        self.hop = int(hop) if hop else self.block
        if not 256 <= self.hop <= self.block:
            raise ValueError("hop is from 256 frames to the block length")
        self.fs = qa.sample_rate
        self.queue: "queue.Queue[Optional[LiveBlock]]" = queue.Queue(maxsize=max(1, queue_blocks))
        self.wait_when_full = wait_when_full              # only for the simulated analyzer: never stall a real stream
        self.stats = LiveStats()
        self.error: Optional[BaseException] = None
        self._cmds: Deque = collections.deque()
        self._lock = threading.Lock()
        self._gen = _Generator(self.fs)
        self._tone: Optional[Tuple[float, float, str]] = None    # what should play: (f, dbv, channels)
        self._registers: List[Tuple[str, object]] = []            # changes waiting for the stream to stop
        self._stopping = False
        self._thread: Optional[threading.Thread] = None
        self._finished = threading.Event()
        self._index = 0
        self._wave = None
        if waveform is not None:
            # any waveform, looped (volts at the device per channel): under the ceiling like a tone, on the output
            # range its peak needs; blocks are labelled with waveform_hz and tone_dbv, if given
            wl, wr = np.asarray(waveform[0], dtype=float), np.asarray(waveform[1], dtype=float)
            if len(wl) != len(wr) or len(wl) < 16:
                raise ValueError("a looped waveform is the same length on both channels, 16 frames or more")
            qa._check_ceiling(wl, wr, periodic=True)                 # the loop's peak between its samples too
            plays = ("L" if np.any(wl) else "") + ("R" if np.any(wr) else "")
            qa._need_outputs(plays)                                  # only the outputs the hookup names (NotArmed)
            peak = float(max(signals.true_peak_of(wl), signals.true_peak_of(wr)))      # the loop's true peak
            self._wave = (wl, wr, waveform_hz, tone_dbv, plays)
            self._tone = (waveform_hz or 0.0, tone_dbv if tone_dbv is not None else 0.0, self._wave[4] or "L")   # "something plays"
            self._out_range = qa.output_range_for(peak * qa.out_scale)
        elif tone_hz is not None:
            self._tone = self._checked(tone_hz, tone_dbv, channels)
            self._out_range = qa.output_range_for(np.sqrt(2) * 10 ** (tone_dbv / 20) * qa.out_scale)
        else:
            from .analyzer import REST_OUTPUT_DBV
            pin = getattr(qa, "output_pin", None)
            self._out_range = REST_OUTPUT_DBV if pin is None else pin   # silent: the quietest range (see QA403._play)

    # -- control, from any thread --------------------------------------------------------------------------------
    def _checked(self, tone_hz: float, tone_dbv: Optional[float], channels: str) -> Tuple[float, float, str]:
        if tone_dbv is None:
            raise ValueError("a tone needs a level (tone_dbv)")
        if channels not in ("L", "R", "LR"):
            raise ValueError("channels is 'L', 'R' or 'LR'")
        peak = np.sqrt(2) * 10 ** (tone_dbv / 20)
        self.qa._check_ceiling(np.array([peak, -peak]))   # NotArmed or AboveCeiling, before anything changes
        self.qa._need_outputs(channels)                   # NotArmed on an output the hookup doesn't name
        # Round to the FFT Off: the exact frequency (tuning a notch wants it; the analysis reads a tone between bins)
        f = signals.bin_centred(tone_hz, self.fs, self.block) if self.round_to_bin else float(tone_hz)
        return f, float(tone_dbv), channels

    def set_tone(self, tone_hz: float, tone_dbv: float, channels: Optional[str] = None) -> float:
        """Change what the outputs play; returns the frequency used (bin-centred for the block). A level change ramps;
        a new frequency fades out and back in; a level that needs another output range restarts the stream."""
        chans = channels or (self._tone[2] if self._tone else "L")
        t = self._checked(tone_hz, tone_dbv, chans)
        rng = self.qa.output_range_for(np.sqrt(2) * 10 ** (tone_dbv / 20) * self.qa.out_scale)
        with self._lock:
            self._cmds.append(("tone", t, rng))
        return t[0]

    def silence(self) -> None:
        """Fade the outputs out; the inputs carry on."""
        with self._lock:
            self._cmds.append(("silence",))

    def set_input_range(self, dbv: int) -> None:
        P.input_range_index(dbv)
        with self._lock:
            self._cmds.append(("range", dbv))

    def next_block(self, timeout: Optional[float] = None) -> Optional[LiveBlock]:
        """The next block, waiting up to `timeout` s (None: as long as a block takes to fill, the lead-in and the
        inputs' settling, plus 5 s: a 1M-point block takes 22 s at 48 kHz). None once the session has ended and every
        block has been read. Raises what stopped the session if it failed."""
        if timeout is None:
            timeout = 5.0 + (self.block + signals.lead_frames(self.fs)) / self.fs + float(getattr(self.qa, "settle_s", 0.0) or 0.0)
        try:
            item = self.queue.get(timeout=timeout)
        except queue.Empty:
            if self.error is not None:
                raise self.error
            if self._finished.is_set():
                return None
            raise TransferError(f"no live block within {timeout:.1f} s") from None
        if item is None:
            if self.error is not None:
                raise self.error
            return None
        return item

    def stop(self, timeout: float = 5.0) -> None:
        """Fade out, play a little silence, stop streaming. Safe to call twice. A session that hasn't ended within
        `timeout` s is made to: the output is disarmed (the session fades out at once on that) and stats.stop_late says so."""
        with self._lock:
            self._stopping = True
        th = self._thread
        if th is not None and th is not threading.current_thread():
            th.join(timeout)
            if th.is_alive():
                self.stats.stop_late = True
                try:
                    self.qa.disarm()
                except Exception:
                    pass
                th.join(1.0)
        if self.qa._live is self:
            self.qa._live = None

    @property
    def running(self) -> bool:
        return self._thread is not None and not self._finished.is_set()

    def __enter__(self) -> "LiveSession":
        return self

    def __exit__(self, *exc) -> None:
        self.stop()

    # -- the session thread ----------------------------------------------------------------------------------------
    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="qa403-live", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        try:
            if self._out_range is not None:
                self.qa._set_output_range(self._out_range)
            while True:
                self._segment()
                with self._lock:
                    if self._stopping:
                        break
                    todo, self._registers = self._registers, []
                if not todo:
                    break
                for kind, value in todo:                 # the stream is stopped: registers may be written
                    if kind == "range":
                        self.qa.set_input_range(value)
                    elif kind == "out":
                        self.qa._set_output_range(value)
        except BaseException as e:                       # anything at all: leave the outputs silent and disarmed
            self.error = e
            try:
                self._after_error()
            except Exception:
                pass
        finally:
            self._finished.set()
            self._offer(None)

    def _after_error(self) -> None:
        """What an error leaves to do (a session that never plays has less: app.capture)."""
        self.qa._after_failed_tone()

    def _offer(self, item: Optional[LiveBlock]) -> None:
        if item is not None and self.wait_when_full:
            while True:
                try:
                    self.queue.put(item, timeout=0.05)
                    return
                except queue.Full:
                    with self._lock:
                        if self._stopping:
                            break
        while True:
            try:
                self.queue.put_nowait(item)
                return
            except queue.Full:
                try:
                    self.queue.get_nowait()
                    self.stats.dropped += 1
                except queue.Empty:
                    pass

    def _commands(self) -> None:
        """Apply what the other threads asked for; a change that needs registers ends the segment."""
        with self._lock:
            cmds = list(self._cmds)
            self._cmds.clear()
            stopping = self._stopping
        g = self._gen
        for c in cmds:
            if c[0] == "tone":
                _, t, rng = c
                self._tone = t
                if self._ending:
                    # the segment is ending for a register change: the next one fades this tone in. Played now, it kept
                    # the generator from going silent, so the segment never ended and the change never came. Its output
                    # range goes with it, written even when it is the one in use, so the stream starts again.
                    with self._lock:
                        self._registers = [r for r in self._registers if r[0] != "out"] + [("out", rng)]
                elif rng != self.qa.output_range:
                    self._end_for(("out", rng))
                else:
                    g.tone(*t)
            elif c[0] == "silence":
                self._tone, self._wave = None, None
                g.quiet()
            elif c[0] == "range":
                if c[1] != self.qa.input_range:
                    self._end_for(("range", c[1]))
        if self._tone is not None and not self._may_play() and not g.silent:
            self._tone = None                            # disarmed from outside (or re-armed for other outputs): fade out at once
            g.quiet()
        if stopping:                                     # whatever was ending already: stopping always fades out
            self._ending = True
            if not g.silent:
                g.quiet()

    def _may_play(self) -> bool:
        """Armed, and for every output what should play is on (the outputs arm() was given: the hookup's)."""
        plays = self._wave[4] if self._wave is not None else self._tone[2] if self._tone is not None else ""
        return bool(self.qa.armed) and all(c in getattr(self.qa, "armed_channels", "LR") for c in plays)

    def _end_for(self, what) -> None:
        with self._lock:
            self._registers.append(what)
        if not self._ending:
            self._ending = True
            self._gen.quiet()

    def _dac(self, vl: np.ndarray, vr: np.ndarray) -> bytes:
        qa = self.qa
        if qa.capture_only:                              # 384 kHz: zeros, nothing else, ever
            return bytes(len(vl) * P.FRAME_BYTES)
        rng = qa.output_range
        dac_r_db, dac_l_db = qa.calibration.dac_db[rng]  # slot 0 (OUT R) takes the 'left' factor, as in _play
        s = qa.out_scale
        return P.interleave_out(P.volts_to_dac(vl * s, rng, dac_l_db), P.volts_to_dac(vr * s, rng, dac_r_db))

    def _segment(self) -> None:
        qa, fs, n_blk, hop = self.qa, self.fs, self.block, self.hop
        g = self._gen
        g.new_segment()
        self._ending = False
        if self._wave is not None and self._may_play():
            g.play_loop(*self._wave)                     # a looped waveform, faded in
        elif self._tone is not None and self._may_play():
            g.tone(*self._tone)                          # fade in from silence
        depth = stream_depth(fs)
        st = qa.transport.open_stream(depth)
        self.stats.segments += 1
        seg = self.stats.segments
        skip = signals.lead_frames(fs) + int(qa.settle_s * fs)   # latency, fade-in, and the inputs settling
        cal_l, cal_r = qa.calibration.adc_db[qa.input_range]
        buf_l, buf_r = np.empty(n_blk, dtype=np.int64), np.empty(n_blk, dtype=np.int64)
        fill = 0
        k_in = 0
        blk_start = skip
        tail = 0
        queued = 0
        underruns0 = self.stats.underruns              # before this segment: the stream's own count is added live below
        try:
            while True:
                while queued < depth and tail < TAIL_CHUNKS:
                    self._commands()
                    silent_chunk = self._ending and g.silent      # silent from its first sample: part of the tail
                    sounding = not g.silent
                    vl, vr = g.render(P.CHUNK_FRAMES)
                    if sounding or not g.silent:
                        self.stats.sounding += P.CHUNK_FRAMES
                    st.put(self._dac(vl, vr))
                    queued += 1
                    self.stats.chunks += 1
                    if silent_chunk:
                        tail += 1
                if queued == 0:
                    break
                raw_l, raw_r = P.deinterleave_in(st.get())
                queued -= 1
                self.stats.underruns = underruns0 + st.stats.underruns      # live: an underrun shows at once, not at the segment's end
                if tail >= TAIL_CHUNKS:
                    continue                             # ending: the last inputs aren't needed
                # Assemble consecutive blocks from the input frames after `skip`.
                pos = 0
                while pos < len(raw_l):
                    frame = k_in + pos
                    if frame < blk_start:
                        pos = min(len(raw_l), pos + (blk_start - frame))
                        continue
                    m = min(len(raw_l) - pos, n_blk - fill)
                    buf_l[fill:fill + m], buf_r[fill:fill + m] = raw_l[pos:pos + m], raw_r[pos:pos + m]
                    fill += m
                    pos += m
                    if fill == n_blk:
                        # the analyzer's own, or longer for the device (E7); read at each block, so a new value set
                        # while live runs acts from the next change, not from the next segment
                        settle = int(max(TONE_SETTLE_S, float(getattr(self, "settle_s", 0.0) or 0.0)) * fs)
                        self._emit(buf_l, buf_r, cal_l, cal_r, seg, blk_start, settle)
                        if hop < n_blk:                  # overlapping: keep the newest part, the next block begins there
                            buf_l[:n_blk - hop] = buf_l[hop:]
                            buf_r[:n_blk - hop] = buf_r[hop:]
                            fill = n_blk - hop
                        else:
                            fill = 0
                        blk_start += hop
                k_in += len(raw_l)
        finally:
            st.close()
            self.stats.underruns = underruns0 + st.stats.underruns

    def _emit(self, raw_l, raw_r, cal_l, cal_r, seg, start, settle) -> None:
        qa, g, n_blk = self.qa, self._gen, self.block
        peak = float(max(np.abs(raw_l).max(), np.abs(raw_r).max()) / P.FULL_SCALE)
        lo, hi = start - LATENCY_MARGIN, start + n_blk
        settled = not any(c0 - LATENCY_MARGIN < hi and c1 + settle + LATENCY_MARGIN > lo for c0, c1 in g.changes)
        f, dbv, chans, phase = g.state_at(start + n_blk - 1)     # what played for this block, not what plays now
        if f is None:
            dbv, chans = None, None
        if (self._tone is not None or self._wave is not None) and qa.armed and hasattr(qa, "_inputs_read"):
            # what plays reached the inputs past what they take: disarmed now, and _commands fades the outputs out
            from .analyzer import input_peaks
            qa._inputs_read(input_peaks(raw_l, raw_r, qa.input_range, (cal_l, cal_r)))
        ext = getattr(qa, "ext_db", (0.0, 0.0))            # what sits before the inputs: volts at the device
        in_l = P.adc_to_volts(raw_l.copy(), qa.input_range, cal_l)              # volts on the analyzer's inputs
        in_r = P.adc_to_volts(raw_r.copy(), qa.input_range, cal_r)
        vl, vr = in_l * 10 ** (-ext[0] / 20), in_r * 10 ** (-ext[1] / 20)
        add = getattr(qa, "reach_add", None)               # what every block reached (QA403.reach), dropped or not
        if add is not None:
            add((vl, vr), (in_l, in_r))
        blk = LiveBlock(self._index, vl, vr, self.fs, seg, start, qa.input_range,
                        qa.output_range if f is not None else None, f, dbv, chans, phase, settled,
                        peak >= 0.999, peak, qa.output_wiring if f is not None else None, qa.input_wiring,
                        time.monotonic())
        self._index += 1
        self.stats.blocks += 1
        self._offer(blk)
