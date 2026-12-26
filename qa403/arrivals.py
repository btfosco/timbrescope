"""Frames a stream lost, by count and by when its transfers came: for the recording of the inputs (app.capture), for a
listening session that is asked to throw nothing away (qa403.live, Losses) and for a single acquisition (QA403.record,
of_acquisition). Nothing here talks to the analyzer."""
from __future__ import annotations

import collections
import math
from dataclasses import dataclass
from typing import Deque, List, NamedTuple, Optional, Sequence, Tuple

import numpy as np

from . import protocol as P


@dataclass
class Transfer:
    """One transfer of the stream, on its way to a recording's file or to a listening session's blocks."""
    k: int                       # its number in the stream
    at: int                      # its first frame, counted from frame 0 of the recording as if no frames were lost between transfers
    data: Optional[bytes]        # as it came; None: left out, whoever takes them behind
    have: int                    # the frames it brought (P.CHUNK_FRAMES unless it came back short)
    arrived: float               # time.monotonic() as it was complete
    dry: bool = False            # the stream's queue was seen empty as it was queued (StreamStats.underruns)
    keep: bool = True            # part of the recording; else it only tells when it came
    late: float = 0.0            # how much later it came than the first one and the sample rate give, s
    read: float = 0.0            # time.monotonic() as the reading thread had it (a listening session's)
    underruns: int = 0           # the times the stream's queue had been seen empty before it (a listening session's)
    empty: int = 0               # the most frames that can have gone by with the queue empty before it (a single acquisition's)
    reach: Optional[Tuple[int, int]] = None      # told of a loss (Loss.around): how far before its start and how far after, frames


class Loss(NamedTuple):
    """What the arrivals tell of frames lost just before a transfer."""
    frames: Optional[int]        # None: the timing tells no number
    within: Optional[int]        # how exact that number is, frames; None: the timing tells nothing
    around: int                  # the loss, or the losses, are within this many frames of the transfer's start
    cause: str = "stream"        # or "unsettled": no steady lateness for as long as transfers are held, `around` frames


class Arrivals:
    """Finds the frames a stream lost between transfers from when the transfers came. At a steady sample rate a transfer
    can't come earlier than the frames before it take: against the line of the earliest arrivals each one is on time or
    late. A busy computer notices some late, and then catches up; frames lost in the analyzer (or a pause of its stream)
    make every later transfer late, by as much, for good. So a transfer on time clears itself and those before it, which
    are handed on at once; and where none has been on time for LASTING_S (or up to the end of the recording), what they all
    are late by, at the least, is a loss. A computer that from some moment on notices every transfer later, by a steady
    amount, looks the same: the arrivals can't tell the two apart.

    The line is that of the last NEAR_S, so that the two clocks' difference (some 40 parts per million) plays no part.
    A transfer that comes back short tells nothing: a loss told from the first late one after it may have been in it.
    Only transfers on time make the line and its scatter: one that was held up says nothing of either. No more than `hold`
    transfers are held: where the lateness hasn't settled by then, they are handed on as "unsettled".
    Not verified on a real analyzer: what it does when its stream runs dry is not known."""

    LASTING_S, NEAR_S = 5.0, 1.0
    HOLD_S, HOLD_BYTES = 10.0, 16 << 20      # the most that is held (the bytes are the lower of the two at 384 kHz: 5.5 s)
    TOL_S = 0.001                # on time: within this of the line, or four times the arrivals' usual scatter if that is more
    AT_LEAST = 3                 # transfers that have to follow a loss for it to be one
    UNSETTLED_S = 0.25           # at the end of a recording, what is late for less than this without settling is delay

    def __init__(self, fs: int, n: int):
        self.fs, self.n = int(fs), int(n)
        self.near = max(5, math.ceil(self.NEAR_S * fs / n))
        self.lasting = math.ceil(self.LASTING_S * fs / n)
        self.hold = min(math.ceil(self.HOLD_S * fs / n), self.HOLD_BYTES // (n * P.FRAME_BYTES))
        self.known: Deque[float] = collections.deque(maxlen=self.near)     # how late the last transfers on time were
        self.held: List[Transfer] = []                                     # late, and not yet known whether for good
        self.shorts = 0          # the short ones handed on since the last whole one: they tell nothing of a loss in them
        self.came_back = 0.0     # after a loss, how much of it later transfers took back, s: that much was delay

    def _line(self) -> Tuple[float, float]:
        """(the earliest arrivals, how much later is still on time), s."""
        xs = sorted(self.known)
        return xs[0], max(self.TOL_S, 4 * (xs[len(xs) // 2] - xs[0]))

    def shows(self) -> int:
        """The most frames that a loss can have and not show, now."""
        return int((self._line()[1] if self.known else self.TOL_S) * self.fs)

    def _whole(self, t: Transfer) -> bool:             # (a short transfer may come early: it tells nothing of the line)
        return t.have == self.n

    def _on_time(self, t: Transfer) -> bool:
        return self._whole(t) and (not self.known or t.late <= sum(self._line()))

    def feed(self, t: Transfer) -> List[Tuple[Transfer, Optional[Loss]]]:
        """The next transfer. Returns those now known, in order, each with what was lost just before it, else None."""
        t.late = t.arrived - (t.k + 1) * self.n / self.fs
        self.held.append(t)
        out: list = []
        count = len(self.held)                         # (those before it were late against the same line, and still are)
        if self._on_time(t) or (count == 1 and not self._whole(t)):
            self._hand_on(count, out)
        elif count >= self.hold or (count >= self.lasting and (count - self.lasting) % (self.lasting // 4) == 0):
            self._settle(False, out)
        return out

    def end(self) -> List[Tuple[Transfer, Optional[Loss]]]:
        """Nothing more comes: the rest, by what is known."""
        out: list = []
        self._settle(True, out)
        return out

    def _settle(self, last: bool, out: list) -> None:
        while self.held and (last or len(self.held) >= self.lasting):
            step = self._step()
            if step is None:
                if last and len(self.held) < max(self.AT_LEAST, self.UNSETTLED_S * self.fs / self.n):
                    self._hand_on(len(self.held), out)
                elif last or len(self.held) >= self.hold:
                    self._unsettled(out)
                return
            place, after, loss = step
            self._hand_on(place, out)
            self._line_from(after)
            self._hand_on(1, out, loss)
            self._hand_on(next((i for i in range(len(self.held), 0, -1) if self._on_time(self.held[i - 1])), 0), out)

    def _line_from(self, late: List[float]) -> None:
        self.known.clear()
        self.known.extend(late)
        self.came_back = 0.0

    def _unsettled(self, out: list) -> None:
        """All that is held, as it came; the line goes on from the last of them."""
        late = [t.late for t in self.held if self._whole(t)][-1:]
        for t in self.held:
            t.dry = False                              # said by this
        self._hand_on(len(self.held), out, Loss(None, None, self.n * sum(t.keep for t in self.held), "unsettled"))
        self._line_from(late)

    def _hand_on(self, count: int, out: list, loss: Optional[Loss] = None) -> None:
        for t in self.held[:count]:
            self.shorts = 0 if self._whole(t) else self.shorts + 1
            if self._whole(t):
                line, tol = self._line() if self.known else (t.late, 0.0)
                if loss is None and t.late < line - tol:   # those before it had all been held up: the line begins here
                    self.came_back += line - t.late
                    self.known.clear()
                if t.late <= line + tol:
                    self.known.append(t.late)
            out.append((t, loss))
            loss = None
        del self.held[:count]

    def _step(self) -> Optional[Tuple[int, List[float], Loss]]:
        """(which of those held comes first after the loss, how late the ones on time after it were, the loss), or None
        where they are still catching up, or falling behind."""
        held, (line, tol) = self.held, self._line()
        late = np.array([t.late if self._whole(t) else np.inf for t in held])
        whole, start = np.flatnonzero(np.isfinite(late)), 0
        while True:
            on = start + np.flatnonzero(late[start:] <= late[start:].min() + tol) if len(whole) else whole
            if not len(on) or len(held) - on[0] < self.AT_LEAST:
                return None
            if len(on) >= self.AT_LEAST or on[-1] == whole[-1]:
                break
            start = int(on[-1]) + 1                    # one or two a little late just before the loss: delay
        first, half = int(on[0]), self.n / self.fs / 2
        after = late[on][:self.near].tolist()
        level = min(after)                             # what all from here on are late by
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
        q = 0.5 if min(len(after), len(self.known)) >= 5 else 0.95
        spread = max(self._quantile(after, q) - level, self._quantile(self.known, q) - line)
        # it is after the last transfer on time, and not after the first one that is as late as all that follow
        reach = held[place].reach = self.n * (self.shorts + place), self.n * (max(first, place) + 1 - place)
        return place, after, Loss(int(round((level - line) * self.fs)), max(1, math.ceil(2 * spread * self.fs)), max(reach))

    @staticmethod
    def _quantile(xs, q: float) -> float:
        return sorted(xs)[int(q * (len(xs) - 1) + 0.5)]


class Losses:
    """What a listening session lost, as entries with the fields of a recording's `lost` (docs/api.md): fed every transfer
    in turn, also those after the last frame wanted, which show what the lateness before them was. Places are counted from
    the session's frame 0. Counted losses ("short", "writer") are filled with silence by the session, so a frame's place is
    its time; estimated ones ("stream", "unsettled") are only listed, and what follows them stands that much too early. One
    that may be in the recording stays in the list, its place moved into it, whichever side of its first or its last frame
    the transfer begins that it was told from."""

    START = 5                    # transfers: as the stream begins they may come in a bunch, and say nothing of the program

    def __init__(self, fs: int, n: int):
        self.fs, self.n = int(fs), int(n)
        self._line = Arrivals(fs, n)
        self._entries: List[dict] = []
        self._estimate: Optional[dict] = None          # the entry of the last loss told from the arrivals
        self._behind: List[Tuple[int, float]] = []     # (a transfer's first frame, how late it was, s): each later than any before

    def feed(self, t: Transfer) -> None:
        if t.keep and t.data is None:
            self._count(t.at, self.n, "writer")
        elif t.keep and t.have < self.n:
            self._count(t.at + t.have, self.n - t.have, "short")
        self._lateness(t)
        for x, loss in self._line.feed(t):
            self._told(x, loss)

    def end(self) -> None:
        for x, loss in self._line.end():
            self._told(x, loss)

    def upto(self, frames: int) -> List[dict]:
        """What is missing in the first `frames` frames, in their order; what came after them doesn't count."""
        out = []
        for e in sorted(self._entries, key=lambda e: e["frame"]):
            e = dict(e)
            before, after = e.pop("reach", None) or (0, 0)
            at, left = e["frame"], frames - e["frame"]
            if e["cause"] == "stream":                 # anywhere from `before` frames before its place to `after` behind it
                if at - before >= frames or at + after <= 0:
                    continue
                if at < 0:
                    e["frame"], e["placeWithinFrames"] = 0, min(at + after, frames)
                elif left <= 0:
                    e["frame"], e["placeWithinFrames"] = frames - 1, frames - 1 - max(0, at - before)
            elif left <= 0:
                continue
            elif e["filled"]:
                e["frames"] = min(e["frames"], left)
            else:
                e["placeWithinFrames"] = min(e["placeWithinFrames"], left)
            out.append(e)
        return out

    def leave_out(self, before: int) -> None:
        """No loss told from the arrivals before this frame."""
        self._entries = [e for e in self._entries if e["cause"] != "stream" or e["frame"] > before]

    def behind(self, frames: int) -> float:
        """The furthest the program was behind the stream in the first `frames` frames, s."""
        return max((s for at, s in self._behind if at < frames), default=0.0)

    def _lateness(self, t: Transfer) -> None:
        """How late a transfer was when the program had it, against the line of the earliest arrivals. Not the time since it
        came: with the whole program stopped, that is noticed as late as the transfer is read. The stream's first ones are
        left out, and so is what the one after them says of them."""
        if t.k < self.START:
            return
        came = t.arrived - (t.k + 1) * self.n / self.fs
        line = min(self._line.known, default=came)
        late = max(came, t.read - (t.k + 1) * self.n / self.fs) - line
        if t.have == self.n and t.k > self.START:
            late = max(late, line - came)              # earlier than all before it: they were late by that
        if t.at + self.n > 0 and late > (self._behind[-1][1] if self._behind else 0.0):
            self._behind.append((t.at, late))

    @staticmethod
    def _entry(frame: int, frames: Optional[int], cause: str, estimated: bool, within: Optional[int], around: int) -> dict:
        return {"frame": frame, "frames": frames, "cause": cause, "estimated": estimated, "filled": not estimated,
                "withinFrames": within, "placeWithinFrames": around}

    def _count(self, at: int, frames: int, cause: str) -> None:
        at, frames = max(0, at), frames - max(0, -at)
        if frames <= 0:
            return
        last = next((e for e in reversed(self._entries) if e["filled"]), None)
        if last is not None and last["cause"] == cause and last["frame"] + last["frames"] == at:
            last["frames"] += frames                   # one stretch, however many transfers it covers
        else:
            self._entries.append(self._entry(at, frames, cause, False, 0, 0))

    def _told(self, t: Transfer, loss: Optional[Loss]) -> None:
        if not t.keep and (loss is None or loss.frames is None):
            return                                     # (a loss told from the first one after the end may have been before it)
        # nothing late after a queue seen empty: fewer frames than can show, if any (one that is counted already is said)
        if loss is None and t.dry and t.have == self.n and t.data is not None:
            loss = Loss(None, self._line.shows() + t.empty, self.n)
        if loss is not None:
            self._estimated(t.at, loss, t.reach if loss.frames is not None else None)
        if self._estimate is not None:                 # later transfers took some of it back: that much was delay
            self._estimate["withinFrames"] = max(self._estimate["withinFrames"], int(round(self._line.came_back * self.fs)))

    def _estimated(self, at: int, loss: Loss, reach: Optional[Tuple[int, int]]) -> None:
        around = loss.around
        if loss.cause == "unsettled":
            self._estimate = None                      # what comes back now is no part of the loss before
            if at < 0 < at + around:
                at, around = 0, at + around
            last = self._entries[-1] if self._entries else None
            if last is not None and last["cause"] == loss.cause and last["frame"] + last["placeWithinFrames"] == at:
                last["placeWithinFrames"] += around    # it goes on: one stretch
                return
            if at < 0:                                 # all of it before frame 0: it moves no frame of the recording
                return
        entry = self._entry(at, loss.frames, loss.cause, True, loss.within, around)
        if loss.cause == "stream":
            entry["reach"] = reach or (around, around)
        if loss.frames:
            self._estimate = entry
        self._entries.append(entry)


def of_acquisition(fs: int, times: Sequence[Tuple[float, float]], first: int, frames: int) -> List[dict]:
    """What a single acquisition lost, as a listening session's `losses`: times, for each of its transfers, when it was
    handed over and when it was complete (time.monotonic()); `frames` frames from its frame `first` on are what its caller
    gets, and the places are counted there. Nothing is filled.

    Here it is known when each transfer was handed over, so a queue that ran dry is known too: a transfer handed over after
    those before it had ended, by the earliest that they can have. A loss just before the record's end, with too few
    transfers after it to show, is told by that alone, with no number but the most it can be; and a step in the arrivals as
    the stream begins is no loss where every transfer had been handed over in time (it is not known how evenly a real
    analyzer's first transfers come)."""
    n = P.CHUNK_FRAMES
    found = Losses(fs, n)
    dry, ends = [], None                               # when what was handed over so far had ended, at the latest
    for k, (queued, arrived) in enumerate(times):
        dry.append(ends is not None and queued > ends)
        over = arrived - (ends if ends is not None else arrived) - n / fs
        ends = arrived if ends is None else min(arrived, max(ends, queued) + n / fs)
        at = k * n - first
        found.feed(Transfer(k, at, b"", n, arrived, dry[k], keep=at + n > 0 and at < frames, read=arrived,
                            empty=max(0, math.ceil(over * fs)) if dry[k] else 0))
    found.end()
    if not any(dry[:Losses.START + 2]):
        found.leave_out(Losses.START * n - first)
    return found.upto(frames)
