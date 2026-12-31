"""The test-file sink [design 4.3]: a stream that writes each signal it is given as a file, for a DAC the
computer can't feed (a streamer, a disc player, a phone) and for a playback chain as it is really used.

FileSink(folder, fmt=...) lists one device, "Test files". A stream opened on it writes, for every play(feed), one
file: the audible header (dac.files.header: the pilot, the file's number, the idle) and then the feed's frames for
the reading's length, numbered in the order written; the set's manifest (dac.files.manifest) is kept beside the
files and rewritten after each one. PCM goes to WAV (16-bit for a signal of 16 bits or fewer, else 24-bit, the
codes shifted left as any wider stream carries them; the WAV layout is the RIFF format's);
DSD to DSF [DSF 1.01] or DSDIFF [DSDIFF 1.5] as `fmt` says ("wav" writes DSD as DSF).

Every file is at least as long as the longest reading taken from it, so no dither or modulator noise repeats
[design 4.3, 5.2; AES17 5.1.3]. The person plays a file once, and the runner takes its readings from that one play as it
does from a stream that plays once (dac.run.Runner.part for DSD): so an endless feed is written for play_seconds, the
runner's own arithmetic: per capture the reading as whole periods of the signal plus [design 8.2]'s margins
(dac.run.record_frames) at the capture rate that needs most, and the gap between records; three captures for a plan on
two ranges [design 7.2 items 2, 3], one on one range; and the wait before the first. The sizing is the program's own. A
DSD stream is rendered for that length by write_set.

A DSD stream (dac.dsd.render) starts with half a second of the silence pattern [DSDIFF 1.5 §1.2] so that a DoP receiver
locks [DoP 1.1 §4; design 4.4]. In a file that lead comes straight after the header's idle, where [design 4.3] forbids
the pattern (a DAC may mute on it and undo the pilot), and the header has already locked any receiver: so the file holds
the stream from its fade-in on. Its tail (the fade-out and the pattern) is kept: nothing follows it.

A PCM part timed by pilots (a plan's `pilots`, as dac.run.Plan has it) is timed by a pilot straight before and
straight after it [design 8.5]: its file ends with a closing pilot, the header's idle and then the header's pilot
again, so the ratio can be interpolated between the two with the drift between them as its bound (the manifest's
closingPilotAt says where it starts). Where this computer plays the files (write_set's weak_pilots), so does every
other PCM part too weak to time by its own lines (weak_tone): the header's pilot alone can't bound the drift over it.
The closing pilot comes after the signal proper, so no reading taken from the file holds it. Pilots around a DSD stream are not built (as on the direct route):
a DSD file has the header's pilot alone.

The wait for the analyzer's input to settle (dac.settleS; `settle_s` here, 0 for none): a reading starts at least that
long after the signal starts in the file and after the input range last changed, so a PCM file holds that much more
signal for each reading taken from one play of it (play_seconds), and its manifest entry says what it was written for.

None of the read-backs of [design 6.1] exist on this route [design 4.3]: readback() refuses, saying so, and a result
from these files says "path checked for rate and word length only".

write_set(folder, plans, fmt) writes a whole set from the plans of a measurement (anything with name, spec, seconds
and ranges, as dac.run.Plan) and returns its manifest.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import tempfile
import threading
from contextlib import contextmanager, nullcontext
from pathlib import Path
from typing import Any, Callable, Iterable, List, Optional, Tuple, Union

import numpy as np

from dac import model as _M
from dac import text as _X
from dac import thresholds as _T
from dac.errors import OpenRefused, Refused
from dac.files import dsdiff as _DSDIFF
from dac.files import dsf as _DSF
from dac.files import header as _H
from dac.files import wav as _WAV
from dac.files.dop import silence_bits
from dac.files import manifest as _MF
from dac.files.manifest import FileEntry, Manifest, file_digest, format_words
from dac.sink.base import (Device, Feed, OpenRequest, Readback, Sink, Stream, StreamStatus,
                           to_stream)

FMTS = ("wav", "dsf", "dsdiff")       # what FileSink's fmt chooses: the container of DSD files ("wav": DSF)
DEVICE_ID = "test-files"
DEVICE_NAME = "Test files"
PCM_RATES = (44100, 48000, 88200, 96000, 176400, 192000, 352800, 384000, 705600, 768000)   # [design 4.2, 12.2]
WAV_WIDTHS = (16, 24)                 # [design 4.3]: WAV for PCM, 16 or 24 bit
CAPTURE_RATES = (48000, 96000, 192000, 384000)   # [design 7.1, 12.8]: the analyzer's capture rates (384 kHz once it
                                      # is allowed): a file is long enough for whichever the run captures at
DSD_RENDER_TRIES = 3                  # write_set renders a DSD stream again, longer, at most this many times (the
                                      # program's choice) ...
DSD_RENDER_MORE_S = 0.1               # ... each this much over what the stream rendered last showed it needs
NO_READBACK_WORDS = ("Test files have no read-back (4.3): the player's rate, format, volume and processing can't be "
                     "read, so the path is checked for rate and word length only.")
# A file written for the wait for the input to settle (play_seconds with settle_s above 0) is reckoned from what the
# reader does with it (app.dacsource._FileListener, played by this computer; the program's own figures): the span that
# reads the header may run on past the reading's start by the player's largest start allowance and the delay before
# it starts (app.dacsource PLAY_START_MOST_S + PLAY_AFTER_S) and the lead before a reading (READ_LEAD_S); then every
# reading the plan takes comes after a change of range: the analyzer's wait for its relays in force (relay_s), the wait
# counted in frames captured after it, a round trip for each piece the wait is recorded in (app.dacsource
# WAIT_PIECE_S, ROUND_TRIP_S), the reading itself and READING_SPARE_S (a round trip, the timestamps' slack). No room is
# written for a retake: a reading that overloads has the part played again on the range up, as without the wait
WAIT_START_MOST_S = 4.1
WAIT_READ_LEAD_S = 0.25
WAIT_PIECE_S = 0.5
WAIT_ROUND_TRIP_S = 0.1
READING_SPARE_S = 0.5
RELAY_S_DEFAULT = 0.3                 # the analyzer's own default wait for its relays (qa403.analyzer settle_s)
# [design 8.5]: a part too weak to time the DAC's clock by its own lines (weak_tone): none of the lines the fit may time
# by at the capture rate (dac.clock.fit.can_time_by), or the strongest of them, by its timing (its peak re full scale
# times its frequency times the root of the reading's seconds: a line's timing scatter in noise goes as the inverse),
# under this figure. The program's own, set between what timed itself in simulation (Noise modulation's 41 Hz tone at
# -40 dBFS read for 0.3 s: 0.22) and what did not (at -50 dBFS read for 1.4 s: 0.15)
WEAK_TIMING_UNDER = 0.2
_SLUG = re.compile(r"[^a-z0-9]+")
# The names this program gives a set's files (FileSink._path_for): only such a file, listed in a manifest of its own,
# is ever removed when a set is written again: a manifest.json of someone else's could otherwise name their own files.
_OWN_NAME = re.compile(r"[0-9]{4}-[a-z0-9-]{1,40}\.(wav|dsf|dff)")
_EXTENSIONS = {"wav": "wav", "dsf": "dsf", "dsdiff": "dff"}  # and each container's own ending
IN_THE_WAY = "files_in_the_way"       # the refusal's code: a file in the folder that is not this program's set
_STAGE_PREFIX = ".timbrescope-"       # a file or folder of this program's own while a set is written (hidden, and
                                      # never of the set's own form, so never taken for a file of a set)
_FOLDER_LOCKS: dict = {}              # one lock per folder written into (its real path): see folder_lock
_FOLDER_LOCKS_LOCK = threading.Lock()
_FOLDER_HELD: dict = {}               # folder (real path): how deep this process holds it, for folder_lock
FOLDER_WAIT_S = 120.0                 # how long folder_lock waits for another process writing the folder (the
                                      # program's choice) before refusing


def _lock_other_processes(key: str):
    """The folder locked against other processes (an advisory lock on the folder itself, so nothing is left in it):
    the open descriptor, or None where the file system or platform has no such locks. Refused IN_THE_WAY when
    another process holds it for longer than FOLDER_WAIT_S. The method is the program's own."""
    try:
        import fcntl
    except ImportError:                       # no advisory locks on this platform
        return None
    import time
    Path(key).mkdir(parents=True, exist_ok=True)
    fd = os.open(key, os.O_RDONLY)
    end = time.monotonic() + FOLDER_WAIT_S
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fd
        except BlockingIOError:
            if time.monotonic() >= end:
                os.close(fd)
                raise Refused(IN_THE_WAY, f"{Path(key).name} is being written by another program (or another copy "
                                          "of this one), so nothing was written or removed: try again once it has "
                                          "finished.", path=key) from None
            time.sleep(0.05)
        except OSError:                       # a file system without such locks (some network shares)
            os.close(fd)
            return None


@contextmanager
def folder_lock(folder: Union[str, Path]):
    """Held while a set is written into `folder`, from the check of the folder to the last manifest: two writers of
    one folder (two exports, an export and a run, in this process or another) take turns, so their files and numbers
    never mix. The method is the program's own."""
    key = os.path.realpath(os.fspath(folder))
    with _FOLDER_LOCKS_LOCK:
        lock = _FOLDER_LOCKS.setdefault(key, threading.RLock())
    with lock:
        fd = None
        if not _FOLDER_HELD.get(key):
            fd = _lock_other_processes(key)
        _FOLDER_HELD[key] = _FOLDER_HELD.get(key, 0) + 1
        try:
            yield
        finally:
            _FOLDER_HELD[key] -= 1
            if fd is not None:
                os.close(fd)                  # (closing the descriptor releases its lock)


def _plain_json(x: Any) -> Any:
    return json.loads(json.dumps(x))


def _slug(name: str) -> str:
    s = _SLUG.sub("-", str(name).lower()).strip("-")
    return (s[:40].rstrip("-")) or "signal"


def _wav_width(bits: int) -> int:
    return 16 if int(bits) <= 16 else 24


def _proper(stream: _M.DsdStream) -> int:
    """A rendered stream's signal proper, in samples: without its lead and its tail."""
    return int(stream.bits.shape[0]) - int(stream.lead) - int(stream.tail)


def _pattern_lead(stream: _M.DsdStream) -> int:
    """The silence-pattern lead at the start of a rendered stream, in samples: the longest whole number of DoP words
    (within the stream's lead) over which every channel is the pattern."""
    lead = int(stream.lead)
    if lead <= 0:
        return 0
    pat = silence_bits(lead, stream.bits.shape[1])
    same = np.all(stream.bits[:lead] == pat, axis=1)
    k = lead if same.all() else int(np.argmin(same))
    return k - k % 16


def _sent_for_length(sent: Any, rate: int) -> Any:
    """The signal sent, or for codes given as a bare array a stand-in with no period (the reading is then the seconds
    asked, as dac.run.reading_periods takes a signal with no period)."""
    if sent is not None:
        return sent
    from types import SimpleNamespace
    return SimpleNamespace(spec=SimpleNamespace(rate=int(rate), kind="codes", fmt="pcm"), rate=int(rate), period=0)


def weak_tone(sent: Any, seconds: float, capture_hz: float) -> bool:
    """Whether a PCM signal read for `seconds` and captured at capture_hz may be too weak to time the DAC's clock by its
    own lines [design 8.5]: decided by the lines the fit may time by at that capture rate (dac.clock.fit.can_time_by,
    the fit's own test), as written, not by the signal's peak, which an offset or a code pattern sets without giving
    the fit anything to time: none of them, or the strongest under WEAK_TIMING_UNDER (see there). Never a signal
    played once, which carries its own marks (dac.signals.response)."""
    from dac.clock.fit import can_time_by
    if getattr(sent, "once", False):
        return False
    rate = float(getattr(getattr(sent, "spec", None), "rate", 0) or 0)
    got = [abs(float(ln.amp)) * float(ln.freq) for ln in getattr(sent, "lines", ()) or ()
           if can_time_by(ln, float(capture_hz), rate)]
    if not got:
        return True
    return max(got) * math.sqrt(max(float(seconds), 0.0)) < WEAK_TIMING_UNDER


def play_seconds(seconds: float, sent: Any, ranges: str = "two", settle_s: float = 0.0,
                 relay_s: float = RELAY_S_DEFAULT) -> float:
    """How long a file's signal must last for readings of `seconds` taken from one play of it, as dac.run.Runner takes
    them from a stream that plays once: per capture, dac.run.record_frames (the reading as whole periods of the signal,
    plus [design 8.2]'s margins) at the capture rate of CAPTURE_RATES that records longest, the gap between records
    (dac.run.DSD_SPARE_S); three captures with ranges "two" ([design 7.2 items 2, 3]: the range, one up, the first
    again), one with "one"; and the wait before the first (dac.run.DSD_WAIT_S). With a wait for the input to settle
    (settle_s above 0) the length is reckoned from what the reader does instead (WAIT_START_MOST_S and the figures
    beside it), so every reading the plan takes lies within the signal: the span's overhang, then for each reading the
    relays' wait in force (relay_s), the wait, the round trips of its pieces, the reading and its spare. `sent`: the
    PcmSignal or DsdStream (its period counts), a dac.run stand-in with spec and period, or None for codes with no
    period. A signal played once (dac.signals.response) lasts what it lasts, whatever the readings: its own silences
    hold the margins, and no wait is added to it."""
    from dac import run as _RUN
    if ranges not in _RUN.RANGES:
        raise ValueError(f"ranges {ranges!r}: choose one of {', '.join(_RUN.RANGES)}")
    seconds = float(seconds)
    if not (math.isfinite(seconds) and seconds > 0):
        raise ValueError(f"a reading lasts a positive number of seconds, not {seconds!r}")
    if sent is None:
        raise ValueError("play_seconds needs the signal sent, or a stand-in with its rate and period")
    if getattr(sent, "once", False):
        return float(sent.period) / float(sent.spec.rate)
    settle_s = float(settle_s or 0.0)
    if not (math.isfinite(settle_s) and settle_s >= 0):
        raise ValueError(f"the wait for the input to settle is 0 or more seconds, not {settle_s!r}")
    per = max(_RUN.record_frames(seconds, sent, fs) / float(fs) for fs in CAPTURE_RATES)
    captures = 3 if ranges == "two" else 1
    if settle_s > 0:
        relay_s = max(0.0, float(relay_s or 0.0))
        pieces = math.ceil(settle_s / WAIT_PIECE_S)
        step = relay_s + settle_s + pieces * WAIT_ROUND_TRIP_S + per + READING_SPARE_S
        return WAIT_READ_LEAD_S + WAIT_START_MOST_S + captures * step
    return captures * (per + _RUN.DSD_SPARE_S) + _RUN.DSD_WAIT_S


def _plan_parts(plan: Any) -> Tuple[str, _M.SignalSpec, float, str]:
    """(name, spec, seconds, ranges) from a plan: anything with name, spec, seconds and ranges (dac.run.Plan), a
    dict with those keys, or a tuple (name, spec[, seconds[, ranges]]). ranges is "two" when not given, as
    dac.run.Plan's default."""
    if isinstance(plan, dict):
        name, spec, seconds = plan.get("name"), plan.get("spec"), plan.get("seconds")
        ranges = plan.get("ranges")
    elif isinstance(plan, (tuple, list)):
        name, spec = plan[0], plan[1]
        seconds = plan[2] if len(plan) > 2 else None
        ranges = plan[3] if len(plan) > 3 else None
    else:
        name, spec, seconds = getattr(plan, "name", None), getattr(plan, "spec", None), getattr(plan, "seconds", None)
        ranges = getattr(plan, "ranges", None)
    if isinstance(spec, dict):
        spec = _M.SignalSpec.from_json(spec)
    if not isinstance(spec, _M.SignalSpec):
        raise ValueError(f"a plan needs a SignalSpec, not {type(spec).__name__}")
    seconds = _T.ACQUISITION_S_DEFAULT if seconds is None else float(seconds)
    if not (math.isfinite(seconds) and seconds > 0):
        raise ValueError(f"a plan's reading must last a positive number of seconds, not {seconds!r}")
    ranges = "two" if ranges is None else str(ranges)
    if ranges not in ("one", "two"):
        raise ValueError(f"a plan's ranges are 'one' or 'two', not {ranges!r}")
    return str(name or spec.kind), spec, seconds, ranges


def _in_the_way(path: Path, why: str) -> Refused:
    return Refused(IN_THE_WAY, f"{path.name} in {path.parent} {why}, so nothing was written or removed: choose another "
                               "folder, or move that file.", path=str(path))


def _put_back(staged: Path, path: Path) -> None:
    """A file moved aside put back where it was, unless something else has taken its name meanwhile (then it stays
    where it was moved to, never written over anything). A file goes back by a hard link, which fails rather than
    replace a name that is taken, or where the file system has none by a copy into a file created only if absent; a
    link goes back as a link made only if absent."""
    try:
        if staged.is_symlink():
            os.symlink(os.readlink(staged), path)
        elif staged.is_dir():
            if not os.path.lexists(path):
                os.rename(staged, path)       # (a folder replaces nothing but an empty folder)
            return
        else:
            try:
                os.link(staged, path)
            except FileExistsError:
                raise
            except OSError:
                _copy_new(staged, path)
    except OSError:
        return                                # the name is taken, or the file couldn't be put back: it stays aside
    try:
        os.unlink(staged)
    except OSError:
        pass


def _copy_new(src_path: Path, path: Path) -> Tuple[int, int]:
    """Copy src_path into a new file at `path`, created only if absent (FileExistsError otherwise); a copy that fails
    part way removes the file it made, and only that one. The new file's (device, inode)."""
    made = None
    try:
        with open(src_path, "rb") as src, open(path, "xb") as dst:
            made = os.fstat(dst.fileno())
            shutil.copyfileobj(src, dst)
    except BaseException:
        if made is not None:
            _unlink_if(path, (made.st_dev, made.st_ino))
        raise
    return made.st_dev, made.st_ino


def _unlink_if(path: Path, ident: Optional[Tuple[int, int]]) -> None:
    """Remove `path` only while it is still the file `ident` (device, inode) names: never a file put under its name
    since."""
    try:
        now = os.lstat(path)
        if ident is not None and (now.st_dev, now.st_ino) == tuple(ident):
            os.unlink(path)
    except OSError:
        pass


def _set_aside(folder: Path, man: Manifest) -> Tuple[Path, List[Tuple[Path, Path]]]:
    """Move the files of an earlier set and its manifest aside into a folder of this program's own, each file's bytes
    checked there against the manifest's fileDigest and the manifest against the one read, so a file changed (or
    swapped for a link) after earlier_set checked it is never removed: every file moved is put back and the write
    refused. Returns (the folder, [(where it was, where it is now)]) for _restore or _discard."""
    stage = Path(tempfile.mkdtemp(prefix=_STAGE_PREFIX + "old-", dir=str(folder)))
    moved: List[Tuple[Path, Path]] = []
    try:
        for f in man.files:
            p = folder / f.path
            q = stage / f.path
            try:
                os.rename(p, q)
            except FileNotFoundError:
                continue                    # gone since the check: nothing of it to remove
            moved.append((p, q))
            if q.is_symlink() or not q.is_file() or not f.file_digest or file_digest(q) != f.file_digest:
                raise _in_the_way(p, "is not the file the set's manifest records (its bytes differ)")
        mp, mq = folder / _MF.MANIFEST_NAME, stage / _MF.MANIFEST_NAME
        try:
            os.rename(mp, mq)
        except FileNotFoundError:
            pass
        else:
            moved.append((mp, mq))
            try:
                same = (not mq.is_symlink() and mq.is_file()
                        and _plain_json(json.loads(mq.read_text(encoding="utf-8"))) == _plain_json(man.to_json()))
            except (OSError, ValueError):
                same = False
            if not same:
                raise _in_the_way(mp, "is not the manifest that was checked (it changed since)")
    except BaseException:
        _restore(stage, moved)
        raise
    return stage, moved


def _restore(stage: Path, moved: List[Tuple[Path, Path]]) -> None:
    """Put back what _set_aside moved (never over a name taken since: that stays in `stage`, a hidden folder)."""
    for p, q in reversed(moved):
        _put_back(q, p)
    try:
        stage.rmdir()
    except OSError:
        pass


def _discard(stage: Path, moved: List[Tuple[Path, Path]]) -> None:
    """Delete what _set_aside moved and checked: the earlier set, once the new one is whole."""
    for _, q in moved:
        try:
            q.unlink()
        except FileNotFoundError:
            pass
    stage.rmdir()


def _remove_set(folder: Path, man: Manifest) -> None:
    """Remove the files of an earlier set and its manifest: each moved aside and checked first (_set_aside), so only
    what was moved aside and checked is deleted."""
    _discard(*_set_aside(folder, man))


def _publish(staged: Path, path: Path) -> Tuple[int, int]:
    """Give a file written under a name of this program's own its set's name, never over a file already there
    (one that appeared after _path_for found the name free): Refused IN_THE_WAY then. A hard link where the file
    system has them, else a copy into a file created only if absent; the staged name is removed either way. The
    published file's (device, inode), by which it is told from any file put under its name later."""
    try:
        try:
            os.link(staged, path)
            st = os.stat(staged)
            return st.st_dev, st.st_ino
        except FileExistsError:
            raise _in_the_way(path, "is already there and is not part of this set") from None
        except OSError:
            # a file system without hard links (a memory card's): copied into a file made only if absent; a copy
            # that fails part way removes the file it made (and only that one), so no part-written file keeps the
            # set's name unlisted and the name stays free for the next write
            try:
                return _copy_new(staged, path)
            except FileExistsError:
                raise _in_the_way(path, "is already there and is not part of this set") from None
    finally:
        try:
            os.unlink(staged)
        except OSError:
            pass


def earlier_set(folder: Union[str, Path]) -> Optional[Manifest]:
    """The set this program wrote earlier into `folder` (its manifest), or None when the folder has no manifest. A
    manifest is taken as this program's only when it carries the set's own marks: a JSON object of this program's
    version (MANIFEST_VERSION or lower) with the header layout the files are written with, every entry a well-formed
    file entry naming a plain file of the set's own form (NNNN-name.wav, .dsf or .dff, as its container says) in the
    folder itself, present, not a link, and holding the bytes its fileDigest records. Anything else is someone's own file: Refused
    IN_THE_WAY naming it, and nothing in the folder is deleted or written over."""
    folder = Path(folder)
    mp = folder / _MF.MANIFEST_NAME
    if not os.path.lexists(mp):
        return None
    if mp.is_symlink() or not mp.is_file():
        raise _in_the_way(mp, "is not a test-file set's manifest")
    try:
        d = json.loads(mp.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise _in_the_way(mp, "is not a test-file set's manifest") from None
    if not (isinstance(d, dict) and isinstance(d.get("version"), int) and not isinstance(d.get("version"), bool)
            and 1 <= d["version"] <= _MF.MANIFEST_VERSION and isinstance(d.get("files"), list)
            and _plain_json(d.get("header")) == _plain_json(_MF.header_layout())):
        raise _in_the_way(mp, "is not a manifest of this program's test files")
    try:
        man = Manifest.from_json(d)
    except (KeyError, TypeError, ValueError):
        raise _in_the_way(mp, "is not a manifest of this program's test files") from None
    names = set()
    for f in man.files:
        if (not _OWN_NAME.fullmatch(str(f.path)) or f.path in names
                or f.path.rpartition(".")[2] != _EXTENSIONS[f.container]):
            raise _in_the_way(mp, f"lists {f.path!r}, which is not one of this program's test files")
        names.add(f.path)
        p = folder / f.path
        if p.is_symlink() or not p.is_file():
            raise _in_the_way(mp, f"lists {f.path}, which is not in the folder as written")
        if not f.file_digest or file_digest(p) != f.file_digest:
            raise _in_the_way(p, "is not the file the set's manifest records (its bytes differ)")
    return man


class FileSink(Sink):
    """Writes test files into `folder` [design 4.3]. fmt: "wav", "dsf" or "dsdiff" (the container DSD is written in; PCM
    is always WAV). An existing manifest in the folder is carried on, numbering after its last file, unless
    replace=True, which removes the files it lists (nothing else) and starts the set again at `first`. Either way the
    manifest must be this program's own set (earlier_set): a folder holding someone else's manifest.json is refused
    (Refused IN_THE_WAY) before anything is removed, and a file about to be written that is already there and not part
    of that set is refused likewise, never written over."""
    kind = "files"

    def __init__(self, folder: Union[str, Path], *, fmt: str = "wav", first: int = 1, replace: bool = False,
                 _earlier: Any = False, aside: bool = False):
        if fmt not in FMTS:
            raise ValueError(f"test files are written as one of {', '.join(FMTS)}, not {fmt!r}")
        if isinstance(first, bool) or int(first) != first or not 0 <= int(first) <= _H.NUMBER_MAX:
            raise ValueError(f"the first file number is 0 to {_H.NUMBER_MAX}, not {first!r}")
        self.folder = Path(folder)
        self.fmt = fmt
        self.first = int(first)
        self.folder.mkdir(parents=True, exist_ok=True)
        # _earlier: write_set's own check of the folder, so the files are read once (False: not checked yet)
        kept = earlier_set(self.folder) if _earlier is False else _earlier
        self.manifest = Manifest()
        self._made: dict = {}                 # each file this sink published: its name, its (device, inode)
        # aside: the earlier set is moved aside, not deleted, until commit() (the new set whole) or rollback() (the
        # new set removed and the earlier one put back), so a write that fails never loses the set that was there
        self._aside: Optional[Tuple[Path, List[Tuple[Path, Path]]]] = None
        if kept is not None:
            if replace and aside:
                self._aside = _set_aside(self.folder, kept)
            elif replace:
                _remove_set(self.folder, kept)
            else:
                self.manifest = kept

    def commit(self) -> None:
        """The new set is whole: the earlier set moved aside (aside=True) is deleted."""
        if self._aside is not None:
            _discard(*self._aside)
            self._aside = None

    def rollback(self, whole: bool = False) -> None:
        """The new set failed: every file this sink published (only while it is still that file) and the manifest it
        wrote are removed, and the earlier set moved aside (aside=True) is put back, never over a name taken since. With no
        earlier set, a set that stopped part way stays as far as it got; `whole`, one written to its end and refused, goes."""
        if self._aside is None and not whole:
            return
        for name, ident in self._made.items():
            _unlink_if(self.folder / name, ident)
        mp = self.folder / _MF.MANIFEST_NAME
        try:
            ours = (not mp.is_symlink() and mp.is_file()
                    and _plain_json(json.loads(mp.read_text(encoding="utf-8"))) == _plain_json(self.manifest.to_json()))
        except (OSError, ValueError):
            ours = False
        if ours:
            try:
                mp.unlink()
            except OSError:
                pass
        self.manifest = Manifest()
        if self._aside is not None:
            _restore(*self._aside)
        self._aside = None

    @property
    def dsd_container(self) -> str:
        return "dsdiff" if self.fmt == "dsdiff" else "dsf"

    def list_devices(self) -> List[Device]:
        return [Device(id=DEVICE_ID, name=DEVICE_NAME, transport="file", channels=2,
                       rates=PCM_RATES + tuple(_T.DSD_RATES), formats=("int16", "int24"), volume=False, mute=False,
                       dop=True, about=f"Writes each signal as a file into {self.folder.name or str(self.folder)} with "
                                       f"an audible header and a manifest (4.3): WAV for PCM, "
                                       f"{self.dsd_container.upper()} for DSD.")]

    def open(self, req: OpenRequest) -> "FileStream":
        device = self.device(req.device_id)
        if int(req.channels) != 2:
            raise OpenRefused("format", f"Test files are written in two channels, not {req.channels}.",
                              device=device.id)
        if req.carrier == "pcm":
            if int(req.bits) > max(WAV_WIDTHS):
                raise OpenRefused("format", f"Test files are 16 or 24-bit WAV: a {int(req.bits)}-bit signal can't "
                                            "be written whole.", device=device.id)
            if int(req.rate) <= 2 * max(_H.TONES_HZ):
                raise OpenRefused("rate", f"The header's tones need a rate above {int(2 * max(_H.TONES_HZ))} Hz.",
                                  device=device.id)
        return FileStream(self, req)

    # --- the writing itself, shared by every stream of this sink so the numbering runs on

    def _path_for(self, number: int, name: str, ext: str) -> Path:
        p = self.folder / f"{number:04d}-{_slug(name)}.{ext}"
        if os.path.lexists(p):
            # every file of this set's own is listed in its manifest; one already there under a new number is not
            raise _in_the_way(p, "is already there and is not part of this set")
        return p

    def _staged(self) -> Path:
        """A new empty file of this program's own in the folder, for a file to be written under before _publish."""
        fd, name = tempfile.mkstemp(prefix=_STAGE_PREFIX, suffix=".part", dir=str(self.folder))
        os.close(fd)
        return Path(name)

    def _number(self) -> int:
        n = self.manifest.next_number(self.first)
        if n > _H.NUMBER_MAX:
            raise ValueError(f"a set holds files numbered up to {_H.NUMBER_MAX}; start another set")
        return n

    def _write_pcm(self, feed: Feed, req: OpenRequest, seconds: Optional[float], name: Optional[str],
                   loop: bool, ranges: str = "two", pilots: bool = False, settle_s: float = 0.0,
                   relay_s: float = RELAY_S_DEFAULT) -> FileEntry:
        sig = getattr(feed, "signal", None)
        rate = int(req.rate)
        sbits = int(feed.bits)
        if sbits > int(req.bits):
            raise ValueError(f"a {sbits}-bit feed on a stream opened for {int(req.bits)} bits")
        if int(getattr(feed, "channels", 2)) != 2:
            raise ValueError("test files are written from two-channel feeds")
        if sig is not None and int(sig.spec.rate) != rate:
            raise ValueError(f"the signal is at {int(sig.spec.rate)} Hz; the stream was opened for {rate} Hz")
        notes: List[str] = []
        reading = float(_T.ACQUISITION_S_DEFAULT if seconds is None else seconds)
        if not (math.isfinite(reading) and reading > 0):
            raise ValueError(f"a reading lasts a positive number of seconds, not {seconds!r}")
        sent = _sent_for_length(sig, rate)
        once = bool(getattr(sig, "once", False))           # played from end to end, never round again
        if once:
            settle_s = 0.0
        if feed.length is not None and not loop:
            n = int(feed.length)
            if seconds is not None and n < reading * rate:
                raise ValueError(f"the feed holds {n} frames, less than the {_X.num(reading, 's')} reading asked "
                                 "of it")
            if seconds is None and n < reading * rate:
                # no reading asked and fewer frames than the default one: the longest reading is what the file holds
                reading = n / float(rate)
                notes.append(f"The feed holds {_X.num(reading, 's')}, less than the default reading of "
                             f"{_X.num(_T.ACQUISITION_S_DEFAULT, 's')}: no longer reading can be taken from this file.")
            if n < play_seconds(reading, sent, ranges, settle_s, relay_s) * rate:
                notes.append(f"The file holds {_X.num(n / rate, 's')} of signal, less than the "
                             f"{_X.num(play_seconds(reading, sent, ranges, settle_s, relay_s), 's')} a run takes its readings "
                             "over from one play: play it again for each capture.")
            frames = feed.frames(0, n)
        else:
            n = int(sig.period) if once else int(math.ceil(play_seconds(reading, sent, ranges, settle_s, relay_s) * rate))
            if feed.length is not None:                 # a finite feed played round and round
                idx = np.arange(n) % int(feed.length)
                frames = feed.frames(0, int(feed.length))[idx]
            else:
                frames = feed.frames(0, n)
        frames = np.asarray(frames)
        width = _wav_width(int(req.bits))
        if sbits != width:
            notes.append(f"The {sbits}-bit codes travel in a {width}-bit WAV, shifted left by {width - sbits} bits.")
        number = self._number()
        head = _H.header_codes(number, rate, width, int(sig.spec.seed) if sig is not None else 1)
        parts = [head, to_stream(frames, sbits, width)]
        closing = None
        if pilots:
            # [design 8.5]: a pilot straight after the signal as well as the header's before it: the header's idle
            # (dither alone, never codes a DAC may mute on [design 4.3]) and then the header's pilot again
            idle, pilot = int(round(_H.IDLE_S * rate)), int(round(_H.PILOT_S * rate))
            closing = head.shape[0] + frames.shape[0] + idle
            parts += [head[head.shape[0] - idle:], head[:pilot]]
        data = np.vstack(parts)
        label = name or (sig.spec.kind if sig is not None else f"file {number}")
        path = self._path_for(number, label, "wav")
        staged, published = self._staged(), False
        try:
            _WAV.write_wav(staged, data, rate, width)
            self._made[path.name] = _publish(staged, path)
            published = True
            if sig is not None:
                spec = sig.spec
                digest = sig.digest or _M.digest(spec, sig.codes)
                frames_digest = _M.digest(spec, frames)
                as_sent = None
                try:
                    from dac import assent as _A
                    # (a signal played once has no period to read its lines from: its layout says what it holds)
                    as_sent = None if once else _A.as_sent(sig).to_json()
                except (ValueError, Refused) as e:
                    notes.append(f"The as-sent figures could not be read: {getattr(e, 'words', None) or e}.")
            else:
                spec, digest, as_sent = None, "", None
                frames_digest = "sha256:" + hashlib.sha256(
                    np.ascontiguousarray(frames, dtype="<i4").tobytes()).hexdigest()
                notes.append("Codes given as an array: no signal description, no as-sent figures.")
            h = head.shape[0]
            entry = FileEntry(number=number, name=label, path=path.name, digest=digest, frames_digest=frames_digest,
                              file_digest=file_digest(path), spec=None if spec is None else spec.to_json(),
                              seconds=reading, format=format_words("wav", rate, width), container="wav", rate=rate,
                              bits=width, signal_bits=sbits, frames=int(data.shape[0]), header_frames=h, signal_at=h,
                              signal_frames=int(n), as_sent=as_sent, notes=tuple(notes), closing_pilot_at=closing,
                              settle_s=float(settle_s or 0.0),
                              layout=sig.layout.to_json() if once and getattr(sig, "layout", None) is not None else None)
            self._keep(entry)
        except BaseException:
            if os.path.lexists(staged):
                os.unlink(staged)
            if published:
                self._unwritten(path)      # never a file of the set's own name that its manifest doesn't list
            raise
        return entry

    def _write_dsd(self, feed: Feed, req: OpenRequest, seconds: Optional[float], name: Optional[str],
                   ranges: str = "two") -> FileEntry:
        stream = getattr(feed, "signal", None)
        if not isinstance(stream, _M.DsdStream):
            raise ValueError("a DSD test file is written from a feed of a DsdStream (BitsFeed, or its DoP feed)")
        rate = int(req.rate)
        if int(stream.rate) != rate:
            raise ValueError(f"the stream is at {int(stream.rate)} Hz; the stream was opened for {rate} Hz")
        proper = _proper(stream)
        reading = float(_T.ACQUISITION_S_DEFAULT if seconds is None else seconds)
        if seconds is not None and proper < reading * rate:
            raise ValueError(f"the stream holds {_X.num(proper / rate, 's')} of signal, less than the "
                             f"{_X.num(reading, 's')} reading asked of it: render it longer")
        notes = []
        if seconds is None and proper < reading * rate:
            reading = proper / float(rate)
            notes.append(f"The stream holds {_X.num(reading, 's')} of signal, less than the default reading of "
                         f"{_X.num(_T.ACQUISITION_S_DEFAULT, 's')}: no longer reading can be taken from this file.")
        need = play_seconds(reading, stream, ranges)
        if proper < need * rate:
            notes.append(f"The file holds {_X.num(proper / rate, 's')} of signal, less than the {_X.num(need, 's')} a "
                         "run takes its readings over from one play: play it again for each capture.")
        cut = _pattern_lead(stream)
        body = np.ascontiguousarray(stream.bits[cut:], dtype=np.uint8)
        number = self._number()
        head = _H.header_dsd(number, rate, stream.profile, int(stream.spec.seed))
        label = name or stream.spec.kind
        container = self.dsd_container
        path = self._path_for(number, label, "dsf" if container == "dsf" else "dff")
        staged, published = self._staged(), False
        try:
            if container == "dsf":
                _DSF.write_dsf(staged, [head, body], rate)
            else:
                _DSDIFF.write_dsdiff(staged, [head, body], rate)
            self._made[path.name] = _publish(staged, path)
            published = True
            if cut:
                notes.append(f"The stream's lead of silence pattern ({cut} samples) is left out: the header has locked "
                             "any DoP receiver, and the pattern after its idle could mute the DAC (4.3).")
            h = head.shape[0]
            entry = FileEntry(number=number, name=label, path=path.name, digest=stream.digest or
                              _M.digest(stream.spec, stream.bits), frames_digest=_M.digest(stream.spec, body),
                              file_digest=file_digest(path), spec=stream.spec.to_json(), seconds=reading,
                              format=format_words(container, rate, 1), container=container, rate=rate, bits=1,
                              signal_bits=1, frames=int(h + body.shape[0]), header_frames=h,
                              signal_at=h + int(stream.lead) - cut, signal_frames=int(body.shape[0]),
                              as_sent=_M._plain(stream.figures), notes=tuple(notes))
            self._keep(entry)
        except BaseException:
            if os.path.lexists(staged):
                os.unlink(staged)
            if published:
                self._unwritten(path)      # never a file of the set's own name that its manifest doesn't list
            raise
        return entry

    def _keep(self, entry: FileEntry) -> None:
        self.manifest.add(entry)
        try:
            self.manifest.write(self.folder)
        except BaseException:
            self.manifest.files.remove(entry)  # the set in hand stays the one on disk
            raise

    def _unwritten(self, path: Path) -> None:
        """Remove a file of this set that failed before its manifest listed it (a disk filling up, a figure that
        couldn't be worked out). Left, it would carry the set's own name with no entry, and every later write into the
        folder would take it for someone else's file and refuse. Removed only while it is still the file _publish put
        there (its device and inode), never one put under its name since."""
        if not any(f.path == path.name for f in self.manifest.files):
            _unlink_if(path, self._made.pop(path.name, None))


class BitsFeed:
    """A Feed of a DsdStream's own bits, for a DSD test file: nothing is packed, and `signal` is the stream."""
    carrier, bits, channels = "dsd-file", 1, 2

    def __init__(self, stream: _M.DsdStream):
        self.signal, self.length = stream, int(stream.bits.shape[0])

    def frames(self, start: int, n: int) -> np.ndarray:
        return self.signal.bits[int(start):int(start) + int(n)]


class FileStream(Stream):
    """A stream on the test-file sink: each play() writes one numbered file (header and signal) and updates the
    manifest; it returns when the file is written, with its manifest entry."""

    def __init__(self, sink: FileSink, req: OpenRequest):
        self.sink, self.req = sink, req
        self.entries: List[FileEntry] = []
        self.closed = False

    def readback(self) -> Readback:
        raise Refused("no_readback", NO_READBACK_WORDS, device=DEVICE_ID)

    def play(self, feed: Feed, loop: bool = False, *, seconds: Optional[float] = None,
             name: Optional[str] = None, ranges: str = "two", pilots: bool = False,
             settle_s: float = 0.0, relay_s: float = RELAY_S_DEFAULT) -> FileEntry:
        """Write the feed as the next file: its header, then its frames for play_seconds(seconds, signal, ranges)
        when the feed is endless or looped (the readings of `seconds`, ACQUISITION_S_DEFAULT when not given, as a run takes
        them from one play, on "one" or "two" ranges); a finite feed is written whole (refused when shorter than the
        reading asked; when no reading is asked and it holds less than the default, its own length is the reading).
        `name` names the file (the signal's kind when not given). pilots: the part is timed by pilots [design 8.5],
        so a PCM file ends with a closing pilot. settle_s: the wait for the input to settle a PCM file is written for
        (play_seconds); a DSD file is written as it was (the wait does not apply to a DSD stream)."""
        if self.closed:
            raise ValueError("the stream is closed")
        carrier = str(getattr(feed, "carrier", "pcm"))
        if carrier != self.req.carrier:
            raise ValueError(f"a {carrier} feed on a stream opened for {self.req.carrier}")
        if ranges not in ("one", "two"):
            raise ValueError(f"ranges {ranges!r}: choose one of one, two")
        if self.req.kind == "dsd":
            entry = self.sink._write_dsd(feed, self.req, seconds, name, ranges)
        else:
            entry = self.sink._write_pcm(feed, self.req, seconds, name, bool(loop), ranges, bool(pilots),
                                         float(settle_s or 0.0), float(relay_s))
        self.entries.append(entry)
        return entry

    def status(self) -> StreamStatus:
        return StreamStatus(frames_played=sum(e.frames for e in self.entries), underruns=0, overloads=0, changes=[],
                            playing=False)

    def stop(self) -> None:
        return None

    def close(self) -> None:
        if not self.closed:
            self.closed = True
            self.sink.manifest.write(self.sink.folder)


def dsd_stream(spec: _M.SignalSpec, seconds: float, ranges: str = "two", *,
               cache_dir: Optional[Path] = None) -> _M.DsdStream:
    """The DSD stream write_set writes for a plan: rendered (dac.dsd.render) for play_seconds of the reading as
    dac.run.Runner.part sizes its own play-once stream; a stream's period is known only once it is rendered, so one
    whose whole-period readings need more than it holds is rendered again, longer (DSD_RENDER_TRIES at most)."""
    from dac.dsd import render as _R
    from dac.run import _DsdLength
    secs = play_seconds(seconds, _DsdLength(spec), ranges)
    stream = _R.render(spec, seconds=secs, cache_dir=cache_dir)
    for _ in range(DSD_RENDER_TRIES):
        need = play_seconds(seconds, stream, ranges)
        if _proper(stream) >= need * int(stream.rate):
            break
        secs = max(need, secs) + DSD_RENDER_MORE_S
        stream = _R.render(spec, seconds=secs, cache_dir=cache_dir)
    return stream


def check_room(folder: Union[str, Path], plans: Iterable[Any], fmt: str = "wav", *, first: int = 1,
               replace: bool = True) -> Optional[Manifest]:
    """Before anything is removed or written: the folder's manifest is this program's set (earlier_set), and no file
    of the set the plans make would land on one that is someone else's (a file of the earlier set being replaced may).
    Every file of the set is checked, so a name in the way of the last is refused before the first is written or the
    earlier set removed. Returns the earlier set (None when there is none), for FileSink's _earlier."""
    parts = [_plan_parts(plan) for plan in plans]
    earlier = earlier_set(folder) if Path(folder).is_dir() else None
    number = int(first) if replace or earlier is None else earlier.next_number(first)
    going = {f.path for f in earlier.files} if (earlier is not None and replace) else set()
    for name, spec, _, _ in parts:
        ext = "wav" if spec.fmt != "dsd" else ("dff" if fmt == "dsdiff" else "dsf")
        p = Path(folder) / f"{number:04d}-{_slug(name)}.{ext}"
        if os.path.lexists(p) and p.name not in going:
            raise _in_the_way(p, "is already there and is not part of this program's earlier set")
        number += 1
    return earlier


def write_set(folder: Union[str, Path], plans: Iterable[Any], fmt: str = "wav", *, first: int = 1,
              cache_dir: Optional[Path] = None, replace: bool = True, settle_s: float = 0.0,
              relay_s: float = RELAY_S_DEFAULT, weak_pilots: bool = False,
              capture_hz: float = 192000.0, publish: Callable = nullcontext) -> Manifest:
    """Write one file per plan into `folder` (each plan: name, spec, seconds, ranges, as dac.run.Plan) and return the
    set's manifest (also written beside the files). PCM signals come from dac.signals.make, DSD streams from
    dac.dsd.render (for play_seconds, cached in cache_dir when given: a stream's period is known only once rendered,
    so one whose whole-period reading needs more is rendered again, longer). Every file holds play_seconds of signal,
    so every reading a run takes from one play of it lies within it. replace: start the set afresh, removing the
    files an earlier manifest in the folder listed. The folder is held (folder_lock) from its check to the last
    manifest. A plan's `pilots` ends its PCM file with a closing pilot, and with weak_pilots (this computer plays the
    files) so does a part too weak to time itself at capture_hz (weak_tone); settle_s: the wait for the
    input to settle its PCM files are written for (play_seconds, with the analyzer's wait for its relays relay_s), as
    the run that plays them waits. publish: a context the set is committed in once it is whole, the folder still held; where it
    refuses, by raising, nothing of the set stays and the one there before is put back."""
    plans = list(plans)
    parts = [_plan_parts(plan) for plan in plans]
    pilots = [bool(plan.get("pilots") if isinstance(plan, dict) else getattr(plan, "pilots", False)) for plan in plans]
    with folder_lock(folder):
        return _write_set(folder, parts, fmt, first, cache_dir, replace, pilots, float(settle_s or 0.0),
                          float(relay_s), bool(weak_pilots), float(capture_hz), publish)


def _write_set(folder, parts, fmt, first, cache_dir, replace, pilots, settle_s=0.0,
               relay_s=RELAY_S_DEFAULT, weak_pilots=False, capture_hz=192000.0, publish=nullcontext) -> Manifest:
    from dac import signals as _S
    from dac.sink.base import signal_feed
    earlier = check_room(folder, parts, fmt, first=first, replace=replace)
    # the earlier set is moved aside, not deleted, until the new one is whole: a write that fails puts it back
    sink, whole = FileSink(folder, fmt=fmt, first=first, replace=replace, _earlier=earlier, aside=True), False
    commits = False
    try:
        for (name, spec, seconds, ranges), timed_by_pilots in zip(parts, pilots):
            if spec.fmt == "dsd":
                feed = BitsFeed(dsd_stream(spec, seconds, ranges, cache_dir=cache_dir))
                req = OpenRequest(DEVICE_ID, int(spec.rate), 1, carrier=feed.carrier)
            else:
                sig = _S.make(spec)
                feed = signal_feed(sig)
                req = OpenRequest(DEVICE_ID, int(spec.rate), int(spec.bits))
                timed_by_pilots = timed_by_pilots or (weak_pilots and weak_tone(sig, seconds, capture_hz))
            with sink.open(req) as st:
                st.play(feed, seconds=seconds, name=name, ranges=ranges, pilots=timed_by_pilots,
                        settle_s=0.0 if spec.fmt == "dsd" else settle_s, relay_s=relay_s)
        whole = True
        with publish():
            commits = True
            sink.commit()
    except BaseException:
        if not commits:                       # (the earlier set is being removed: nothing to go back to)
            sink.rollback(whole)
        raise
    return sink.manifest
