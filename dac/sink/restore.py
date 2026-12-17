"""Restore records and the guard process [design 4.1, 15.2 B11]: a device's settings are put back however the
measuring process ends. The design asks for the record, the guard and the start-up check; how each is done here (the
atomic write, the writer's lock, the appliers) is the program's own.

Before anything on a device is changed, its settings as found are written to a restore record (`write_record`,
atomic). A guard process (`Guard.start`, running `python -m dac.sink.guard RECORD GENERATION`) holds a pipe from the
measuring process; when the pipe closes for any reason, a kill or a crash in compiled code included, it applies the
record, trying again while the dying process still holds sole use, and removes it once the device reads back right. On a
clean close the measuring process restores the settings itself, removes the record and tells the guard "clean"
before the pipe closes, so nothing is restored twice. At the next start `pending` sorts the records left behind:
those whose device is attached are applied now (and the user told), the others are kept until that device is seen.

How a record's settings reach a device is an applier, named by the record's `applier` field as "<kind>:<argument>"
and looked up in APPLIERS by its kind. Each applier makes ONE attempt: write the settings, read them back, and say
whether they match. `apply` repeats the attempt until they do. The only applier here is "file": a JSON file standing
for devices, used by the tests; the simulated sink registers "sim", the device sink "coreaudio" (the computer's audio
devices) and "fakehal" (its fake). Nothing here touches a real audio device itself."""
from __future__ import annotations

import errno
import fcntl
import hashlib
import importlib
import json
import os
import re
import secrets
import select
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Iterator, List, Optional, Tuple

from dac.errors import DacError

RECORD_PREFIX = "restore-"
RECORD_SUFFIX = ".json"
RECORD_VERSION = 1
# apply()'s defaults (the program's choice): 20 attempts 50 ms apart, about a second.
APPLY_TRIES = 20
APPLY_WAIT_S = 0.05
# The guard tries for longer: the process that just died may hold sole use of the device for a moment while the
# system tidies up after it [design 4.1]. 200 attempts 50 ms apart, about ten seconds (the program's choice).
GUARD_TRIES = 200
GUARD_WAIT_S = 0.05
# What the measuring process writes down the pipe on a clean close, and what the guard says once its signals are
# ignored.
CLEAN = b"clean"
READY = b"ready"
# How long Guard.start waits for the guard to say it is ready (a fresh interpreter starts in a tenth of a second).
GUARD_START_S = 10.0
# How long publishing, recovering or removing a device's record waits for the device's lock while another process
# works on that record: longer than a guard's ten seconds of attempts (the program's choice).
DEVICE_LOCK_WAIT_S = 30.0
# How long taking a record's writer's lock keeps trying before it says another session holds it: a probe from
# another process (writer_running) holds the lock for a moment without the device's lock, and must not make a
# publication refuse (the program's choice; a probe takes far less).
HOLD_RETRY_S = 0.5


# Who is putting a record back in this process: "" (the program itself, or a later start), "guard" (set by the guard
# process before it applies the record it was started for), read by appliers that treat the two differently.
CONTEXT = ""


class GuardNotStarted(DacError):
    """The guard process did not start: nothing may be changed on the device without it [design 4.1]."""


class OutsideFolder(DacError):
    """A restore record names a file for its applier to write that lies outside the program's own DAC folder: it is
    refused and kept (for the person to see and dismiss), and that file is never written to."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class RestoreRecord:
    """A device's settings as found, before anything was changed: `settings` in whatever terms its applier
    understands; `applier` "<kind>:<argument>" (e.g. "file:/path/devices.json"); the writing process's pid (for the
    user to see: whether the writer still runs is proved by its lock, see `writer_running`); when it was made (ISO
    8601, UTC); its generation, a random token new with each record, by which a guard knows the record it was started
    for from a later session's record of the same device ("" in a record written before records carried one)."""
    device_id: str
    device_name: str
    settings: Dict[str, Any]
    applier: str
    pid: int = field(default_factory=os.getpid)
    made: str = field(default_factory=_now)
    generation: str = field(default_factory=lambda: secrets.token_hex(8))

    def __post_init__(self):
        if not isinstance(self.device_id, str) or not self.device_id:
            raise ValueError("a restore record needs the device's identifier")
        if not isinstance(self.applier, str) or ":" not in self.applier:
            raise ValueError(f"a restore record's applier is '<kind>:<argument>', not {self.applier!r}")
        if not isinstance(self.settings, dict):
            raise ValueError("a restore record's settings are a dict")

    @property
    def applier_kind(self) -> str:
        return self.applier.split(":", 1)[0]

    @property
    def applier_arg(self) -> str:
        return self.applier.split(":", 1)[1]

    def to_json(self) -> Dict[str, Any]:
        return {"version": RECORD_VERSION, "deviceId": self.device_id, "deviceName": self.device_name,
                "settings": self.settings, "applier": self.applier, "pid": int(self.pid), "made": self.made,
                "generation": self.generation}

    @staticmethod
    def from_json(d: Dict[str, Any]) -> "RestoreRecord":
        if not isinstance(d, dict):
            raise ValueError("a restore record is a JSON object")
        try:
            return RestoreRecord(device_id=d["deviceId"], device_name=d.get("deviceName", ""),
                                 settings=d["settings"], applier=d["applier"], pid=int(d.get("pid", 0)),
                                 made=str(d.get("made", "")), generation=str(d.get("generation") or ""))
        except KeyError as e:
            raise ValueError(f"a restore record lacks {e.args[0]!r}") from None
        except (TypeError, OverflowError) as e:     # a pid that is null, a list or infinite: a damaged record
            raise ValueError(f"a restore record's pid is not a whole number ({e})") from None


# ---------------------------------------------------------------------------------------------------------------------
# Writing and reading records

def atomic_write_json(path: Path, obj: Any) -> Path:
    """Write JSON to a temporary file beside `path`, flush it to disk, then rename it over `path`: a reader sees the
    old file or the new one, never half of one. The temporary file is made new by this call (O_EXCL, under a name
    nobody can foresee), so a file or a link already standing beside `path` is never written through or truncated."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    while True:
        tmp = path.with_name(f".{path.name}.{os.getpid()}.{secrets.token_hex(8)}.tmp")
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
            break
        except FileExistsError:
            continue
    try:
        with open(fd, "w", encoding="utf-8") as f:
            json.dump(obj, f, indent=1, sort_keys=True)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return path


def _slug(device_id: str) -> str:
    # A file name for the device, readable and unique: its identifier with anything odd replaced, plus a short hash
    # of the whole identifier so that two identifiers differing only in odd characters still differ.
    keep = re.sub(r"[^A-Za-z0-9._-]+", "_", device_id)[:48].strip("._") or "device"
    return f"{keep}-{hashlib.sha256(device_id.encode('utf-8')).hexdigest()[:8]}"


def record_path(dirpath: Path, device_id: str) -> Path:
    """Where the record of this device lives: one record per device."""
    return Path(dirpath) / f"{RECORD_PREFIX}{_slug(device_id)}{RECORD_SUFFIX}"


def lock_path(path: Path) -> Path:
    """The writer's lock file beside a record (hidden, and outside the records' glob)."""
    p = Path(path)
    return p.with_name(f".{p.name}.lock")


def device_lock_path(path: Path) -> Path:
    """The device's lock file beside a record (hidden, outside the records' glob, and never removed, so that every
    process locks the same file)."""
    p = Path(path)
    return p.with_name(f".{p.name}.device-lock")


@contextmanager
def _device_lock(path: Path, timeout: float = DEVICE_LOCK_WAIT_S) -> Iterator[None]:
    """The device's lock, held while its record is published, recovered (read, applied, read back and removed) or
    removed, so that none of these runs in another process in between: a recovery never removes a record published
    after it read its own. FileExistsError when another process keeps it longer than `timeout`. Not to be taken
    twice in one thread: a second descriptor's lock would wait on the first."""
    lp = device_lock_path(path)
    lp.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(lp, os.O_RDWR | os.O_CREAT, 0o644)
    try:
        deadline = time.monotonic() + float(timeout)
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as e:
                if e.errno not in (errno.EWOULDBLOCK, errno.EAGAIN):
                    raise
                if time.monotonic() >= deadline:
                    raise FileExistsError(f"the restore record {path} is being worked on by another process") from None
                time.sleep(0.01)
        yield
    finally:
        os.close(fd)            # closing the descriptor lets the lock go


# The writer's locks this process holds, by record path: open descriptors with an exclusive flock. A pid alone can't
# say the writer is still running (pids are reused, after a reboot above all); a lock is let go by the system the
# moment its holder dies, however it dies, so a lock that can be taken proves the writer gone.
_HELD: Dict[str, int] = {}
# Guards _HELD together with the lock taken or probed, so that no thread of this process sees a lock taken here
# before it is listed as this process's own (the program's own).
_HELD_LOCK = threading.RLock()


def _key(path: Path) -> str:
    # One spelling per record (the program's own): its folder resolved, links and ".." followed, so that a record
    # written through one spelling of its folder is known as this process's own by any other.
    p = Path(path)
    return str(p.parent.resolve() / p.name)


def _release(path: Path) -> None:
    with _HELD_LOCK:
        fd = _HELD.pop(_key(path), None)
    if fd is not None:
        try:
            os.close(fd)        # closing the descriptor lets the flock go
        except OSError:
            pass


def hand_over(path: Path) -> None:
    """Let go of the writer's lock of this process's record, which stays on disk: its guard (told next) or the next
    start owns it from now on. A record whose writer still holds its lock counts as held by a live session, so a guard
    would refuse to touch the device while this process lives (the program's own)."""
    _release(path)


def _same_file(fd: int, path: Path) -> bool:
    try:
        a, b = os.fstat(fd), os.stat(path)
    except OSError:
        return False
    return (a.st_dev, a.st_ino) == (b.st_dev, b.st_ino)


def _hold(path: Path) -> None:
    """Take the writer's lock of this record and keep it for the life of this process (or until `remove`).
    FileExistsError when another running process holds it. A lock this process already holds on the lock file there
    now is kept as it is, never let go and taken again: in between, another process's probe would find the record
    unlocked and take it for one left by a crash, or hold the lock for a moment and make this call refuse."""
    lp = lock_path(path)
    lp.parent.mkdir(parents=True, exist_ok=True)
    with _HELD_LOCK:
        old = _HELD.get(_key(path))
        if old is not None and _same_file(old, lp):
            return
        _release(path)          # an earlier lock file may have been removed by a guard: lock the one there now
        fd = os.open(lp, os.O_RDWR | os.O_CREAT, 0o644)
        deadline = time.monotonic() + HOLD_RETRY_S
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as e:
                if e.errno in (errno.EWOULDBLOCK, errno.EAGAIN) and time.monotonic() < deadline:
                    time.sleep(0.005)       # another process's probe holds it for a moment: try again
                    continue
                os.close(fd)
                raise FileExistsError(f"the restore record {path} belongs to a session that is still running") \
                    from None
        _HELD[_key(path)] = fd


def held_here(path: Path) -> bool:
    """Whether this very process wrote the record at `path` and still holds its writer's lock (its own session's
    record), as against one left by a session that died or one another running process holds."""
    with _HELD_LOCK:
        return _key(path) in _HELD


def writer_running(path: Path) -> bool:
    """Whether the process that wrote this record still runs (another session holds the device). Proved by its lock,
    never by its pid: a lock that can be taken, or no lock file at all, means the writer is gone. A record written by
    this very process is never taken as held by a running writer."""
    p = Path(path)
    with _HELD_LOCK:
        if _key(p) in _HELD:
            return False
        try:
            fd = os.open(lock_path(p), os.O_RDONLY)
        except OSError:
            return False
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return True
        finally:
            os.close(fd)        # lets go of the lock just taken, if it was
        return False


def write_record(dirpath: Path, rec: RestoreRecord, *, replace: bool = False) -> Path:
    """Write the record atomically (one per device) and return its path. A record already there for the device holds
    the settings as found before the earlier change, so it is never overwritten unless `replace`: FileExistsError
    (apply it, or let the user dismiss it, first). The writer's lock is taken before the record appears and held
    until `remove` or the end of this process, so `pending` elsewhere never mistakes a live session's record for one
    left by a crash. All of it under the device's lock, so that no recovery of an earlier record is part way through."""
    p = record_path(dirpath, rec.device_id)
    with _device_lock(p):
        if p.exists() and not replace:
            raise FileExistsError(f"a restore record for {rec.device_name or rec.device_id} is already waiting: {p}")
        was_held = held_here(p)
        _hold(p)
        try:
            return atomic_write_json(p, rec.to_json())
        except BaseException:
            # Nothing was published: a lock taken for this call is let go, so that another process may publish the
            # device's record; one this process held already stays with its own record, if that is still on disk.
            if not (was_held and p.exists()):
                _release(p)
            raise


def read_record(path: Path) -> RestoreRecord:
    """One record from its file; ValueError when the file is not a record."""
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
    except (json.JSONDecodeError, RecursionError) as e:     # RecursionError: nested too deeply to read
        raise ValueError(f"{path} is not a restore record: {e}") from None
    return RestoreRecord.from_json(d)


def read_records(dirpath: Path) -> List[Tuple[Path, RestoreRecord]]:
    """Every record in the folder, by file name. A file that can't be read as a record is left where it is and
    skipped (it is listed by `unreadable`), so one damaged file never hides the others."""
    d = Path(dirpath)
    if not d.is_dir():
        return []
    out = []
    for p in sorted(d.glob(f"{RECORD_PREFIX}*{RECORD_SUFFIX}")):
        try:
            out.append((p, read_record(p)))
        except (OSError, ValueError):
            continue
    return out


def unreadable(dirpath: Path) -> List[Path]:
    """Record files in the folder that are not records (damaged), for the user to see."""
    d = Path(dirpath)
    if not d.is_dir():
        return []
    bad = []
    for p in sorted(d.glob(f"{RECORD_PREFIX}*{RECORD_SUFFIX}")):
        try:
            read_record(p)
        except (OSError, ValueError):
            bad.append(p)
    return bad


def remove(path: Path) -> bool:
    """Remove a record (applied, or dismissed by the user) and its writer's lock file, letting go of the lock when
    this process holds it; False when the record was already gone, or when it is now the record of a session that
    another running process holds (published since it was read), which is left to that session. Under the device's
    lock."""
    p = Path(path)
    with _device_lock(p):
        if not held_here(p) and writer_running(p):
            return False
        return _remove(p)


def _remove(p: Path) -> bool:
    # remove(), with the device's lock already held by the caller
    try:
        p.unlink()
        gone = True
    except FileNotFoundError:
        gone = False
    try:
        lock_path(p).unlink()
    except OSError:
        pass
    _release(p)
    return gone


def pending(dirpath: Path, attached: Iterable[str]) -> Tuple[List[Tuple[Path, RestoreRecord]],
                                                              List[Tuple[Path, RestoreRecord]]]:
    """Sort the records left in the folder: (apply now, keep for later). A record is applied now when its device is
    attached and the process that wrote it is gone; it is kept when its device is not attached (the system remembers a
    device's volume while it is unplugged, so the record waits for it [design 4.1]) or when its writer is still running
    (another session holds that device, and its guard looks after it). Whether the writer runs is proved by its lock
    (`writer_running`), not by the record's pid, which a reboot or a long-running machine can hand to an unrelated
    process. Call it at start, before this process writes records of its own: a record of this very process is never
    taken as held by a running writer."""
    ids = set(attached)
    now, later = [], []
    for p, rec in read_records(dirpath):
        held = writer_running(p)
        (now if rec.device_id in ids and not held else later).append((p, rec))
    return now, later


# ---------------------------------------------------------------------------------------------------------------------
# Appliers

def _norm(v: Any) -> Any:
    # Compare as JSON compares: tuples as lists, 1 and 1.0 alike.
    return json.loads(json.dumps(v))


def read_file_devices(path: Path) -> Dict[str, Dict[str, Any]]:
    """The "file" applier's device file: {device id: {setting: value}}; {} when there is none yet."""
    p = Path(path)
    if not p.exists():
        return {}
    d = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(d, dict):
        raise ValueError(f"{p} is not a device file (a JSON object of devices)")
    return d


def write_file_devices(path: Path, devices: Dict[str, Dict[str, Any]]) -> Path:
    """Write the "file" applier's device file atomically."""
    return atomic_write_json(Path(path), devices)


def _file_applier(rec: RestoreRecord) -> bool:
    """One attempt on a JSON device file: write the record's settings into the device's entry, read the file back,
    and say whether every setting reads as recorded. A device whose entry holds "refuseWrites": n ignores the next n
    writes (it reads back as it was), standing for a device that is still held by a process that is dying."""
    path = Path(rec.applier_arg)
    devices = read_file_devices(path)
    dev = devices.get(rec.device_id)
    if dev is None:
        return False
    refuse = int(dev.get("refuseWrites", 0) or 0)
    if refuse > 0:
        dev["refuseWrites"] = refuse - 1
    else:
        dev.update(_norm(rec.settings))
    dev["writes"] = int(dev.get("writes", 0) or 0) + 1
    write_file_devices(path, devices)
    back = read_file_devices(path).get(rec.device_id, {})
    return all(_norm(back.get(k)) == _norm(v) for k, v in rec.settings.items())


APPLIERS: Dict[str, Callable[[RestoreRecord], bool]] = {"file": _file_applier}
# The module that registers each other kind when imported, so that a guard (a fresh process that imported nothing
# else) finds the applier a record names. The simulated sink registers "sim".
APPLIER_MODULES: Dict[str, str] = {"sim": "dac.sink.simulated", "coreaudio": "dac.sink.device",
                                   "fakehal": "dac.sink.device"}


def applier(kind: str) -> Callable[[RestoreRecord], bool]:
    """The registered applier of this kind, importing the module that registers it when needed; ValueError when
    there is none."""
    fn = APPLIERS.get(kind)
    if fn is None and kind in APPLIER_MODULES:
        importlib.import_module(APPLIER_MODULES[kind])
        fn = APPLIERS.get(kind)
    if fn is None:
        raise ValueError(f"no applier {kind!r} is registered for restore records")
    return fn


# The appliers whose argument is a file they write (the device state they stand for): such a file must lie inside the
# program's own DAC folder, the folder that holds the records' folder (<config>/dac for <config>/dac/devices).
FILE_APPLIERS = ("file", "sim", "fakehal")
# The appliers whose file is the one state file the program keeps beside the records, by its name there
# (dac.sink.simulated.STATE_FILE): a record of such a kind names that file and no other (the program's own rule).
STATE_FILES: Dict[str, str] = {"sim": "sim-devices.json", "fakehal": "fake-audio-devices.json"}


def dac_folder_of(record_dir: Path) -> Path:
    """The program's own DAC folder for records kept in `record_dir`: the folder holding it."""
    return Path(record_dir).resolve().parent


def check_inside(rec: RestoreRecord, folder: Path, records: Optional[Path] = None) -> None:
    """OutsideFolder unless the file the record's applier writes lies inside `folder` (both resolved, links and ".."
    followed) and, with `records` (the records' folder), is the one state file kept there for an applier of
    STATE_FILES. Appliers that write no file (none yet) pass."""
    if rec.applier_kind not in FILE_APPLIERS:
        return
    top = Path(folder).resolve()
    arg = rec.applier_arg
    target = Path(arg).expanduser()
    inside = bool(arg) and target.is_absolute()
    if inside:
        target = target.resolve()
        inside = target != top and top in target.parents
    if not inside:
        raise OutsideFolder(f"the restore record of {rec.device_name or rec.device_id} names {arg!r} for its settings, "
                            f"outside the program's DAC folder ({top}): it was not applied, and that file was not "
                            "touched. Dismiss the record.")
    own = STATE_FILES.get(rec.applier_kind)
    if records is not None and own is not None and target != Path(records).resolve() / own:
        raise OutsideFolder(f"the restore record of {rec.device_name or rec.device_id} names {arg!r} for its settings, "
                            f"not the devices' state file saved with the records ({own}): it was not applied, and "
                            "that file was not touched. Dismiss the record.")


def _not_redirected(record_dir: Path) -> None:
    """OutsideFolder when the records' folder, or the DAC folder holding it, is a link to somewhere else: the folder a
    record may write in is found from them, so a link would move it (the program's own rule)."""
    d = Path(record_dir)
    for f in (d, d.parent):
        if f.is_symlink():
            raise OutsideFolder(f"the restore records' folder {d} is reached through a link ({f}): no record in it was "
                                "applied, and nothing was written there.")


def apply(rec: RestoreRecord, tries: int = APPLY_TRIES, wait_s: float = APPLY_WAIT_S, *,
          within: Optional[Path] = None, records: Optional[Path] = None) -> bool:
    """Write the record's settings to its device and read them back, again (`wait_s` apart) until they match, at
    most `tries` times. True once they match. An attempt that raises (the device busy or briefly gone) counts as one
    that did not match. ValueError for an applier nobody registered. within: the program's own DAC folder; a record
    whose applier would write a file outside it raises OutsideFolder before anything is written (apply_file always
    gives it: the folder holding the record's folder). records: the records' folder, where an applier of STATE_FILES
    keeps its one state file (check_inside)."""
    if within is not None:
        check_inside(rec, within, records)
    fn = applier(rec.applier_kind)
    for i in range(max(1, int(tries))):
        try:
            if fn(rec):
                return True
        except Exception:
            pass
        if i + 1 < tries:
            time.sleep(max(0.0, float(wait_s)))
    return False


def apply_file(path: Path, tries: int = APPLY_TRIES, wait_s: float = APPLY_WAIT_S,
               generation: Optional[str] = None) -> bool:
    """Apply the record in this file and remove the file once the device reads back right; keep it otherwise. A file
    already gone means a clean close got there first: nothing to do, True. A record whose applier would write a file
    outside the program's DAC folder (the folder holding this record's folder) raises OutsideFolder and is kept.
    All of it under the device's lock, so that no new record is published between the reading and the removing.
    generation: the record the caller owns (a guard: the one it was started for); a record of another generation in
    the file is a later session's, left untouched (True: nothing of the caller's is left to restore). None (a
    recovery at start): a record whose writer runs (another session published it since it was listed) is left to
    that session and its guard: False. A records' folder reached through a link, or a record naming any other file
    than its applier's (check_inside), is refused before any lock is taken or file opened for writing."""
    p = Path(path)
    _not_redirected(p.parent)
    try:
        first = read_record(p)
    except (OSError, ValueError):
        first = None                                   # gone, or not a record: as below, under the device's lock
    if first is not None:
        check_inside(first, dac_folder_of(p.parent), p.parent)
    with _device_lock(p):
        if not p.exists():
            return True
        rec = read_record(p)
        if generation is not None:
            if rec.generation != generation:
                return True
        elif not held_here(p) and writer_running(p):
            return False
        if apply(rec, tries, wait_s, within=dac_folder_of(p.parent), records=p.parent):
            _remove(p)
            return True
        return False


# ---------------------------------------------------------------------------------------------------------------------
# The guard

def _pythonpath() -> str:
    # The current sys.path, so the guard finds this very copy of the code (a worktree, an unpacked app) first.
    parts = [p for p in sys.path if p and os.path.exists(p)]
    old = os.environ.get("PYTHONPATH")
    if old:
        parts += [p for p in old.split(os.pathsep) if p and p not in parts]
    return os.pathsep.join(dict.fromkeys(parts))


class Guard:
    """The guard of one restore record [design 4.1]: a process in a session of its own that ignores the terminal's
    signals and applies the record when the pipe from this process closes, unless it was told "clean" first."""

    def __init__(self, proc: subprocess.Popen, record_path: Path):
        self.proc = proc
        self.record_path = Path(record_path)
        self._cleaned = False

    @classmethod
    def start(cls, record_path: Path, timeout: float = GUARD_START_S) -> "Guard":
        """Start the guard of this record and wait until it says it is ready (its signals ignored), so that nothing
        on the device is changed before the guard is in place. The record's generation is read here, by the process
        that wrote it and still holds its writer's lock, and handed to the guard: a guard slow to start, whose
        writer died meanwhile, must not take a later session's record for its own. GuardNotStarted when the record
        can't be read, carries no generation, or the guard does not say it is ready in time."""
        try:
            generation = read_record(record_path).generation
        except (OSError, ValueError) as e:
            raise GuardNotStarted(f"the guard of {record_path} was not started: the record can't be read ({e})") \
                from None
        if not generation:
            raise GuardNotStarted(f"the guard of {record_path} was not started: the record carries no generation")
        env = dict(os.environ)
        env["PYTHONPATH"] = _pythonpath()
        proc = subprocess.Popen([sys.executable, "-m", "dac.sink.guard", str(record_path), generation],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                start_new_session=True, env=env, close_fds=True)
        line = b""
        try:
            try:
                got, _, _ = select.select([proc.stdout], [], [], float(timeout))
                if got:
                    line = proc.stdout.readline()
            finally:
                proc.stdout.close()
        except BaseException:
            cls(proc, record_path).kill()       # a handshake that failed: the guard is stopped, reaped, its pipe shut
            raise
        if line.strip() != READY:
            g = cls(proc, record_path)
            g.kill()
            raise GuardNotStarted(f"the guard of {record_path} did not start (it said {line!r})")
        return cls(proc, record_path)

    @property
    def pid(self) -> int:
        return int(self.proc.pid)

    def alive(self) -> bool:
        return self.proc.poll() is None

    def clean(self, timeout: float = 5.0) -> None:
        """Tell the guard nothing is to be restored (the settings are back and the record removed), close the pipe,
        and wait for it to leave."""
        if self._cleaned:
            return
        self._cleaned = True
        try:
            if self.proc.stdin is not None:
                try:
                    self.proc.stdin.write(CLEAN)
                    self.proc.stdin.flush()
                finally:
                    self.proc.stdin.close()     # also on a broken pipe (the descriptor is let go even if this raises)
        except (BrokenPipeError, OSError):
            pass
        try:
            self.proc.wait(timeout)
        except subprocess.TimeoutExpired:
            pass

    def release(self, timeout: float = 5.0) -> None:
        """Close the pipe without "clean": the guard applies the record now (as after a crash), and is waited for."""
        try:
            if self.proc.stdin is not None:
                self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(timeout)
        except subprocess.TimeoutExpired:
            pass

    def kill(self) -> None:
        """Stop the guard outright, record untouched (tests and shutdown of a broken session only). Killed before
        its pipe is closed, so it never sees the pipe close and applies nothing."""
        try:
            self.proc.kill()
        except OSError:
            pass
        try:
            if self.proc.stdin is not None:
                self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(5.0)
        except subprocess.TimeoutExpired:
            pass
