"""Projects on disk. A project is a folder named "<Name>.qa403", wherever its owner puts it (by default in the projects
folder, ~/Documents/Timbrescope):

    <Name>.qa403/project.json        the project's fields, settings, limits, run index and event log
    <Name>.qa403/runs/r0001.json     one run: the settings it was taken with, its results, its verdict, its analyzer
    <Name>.qa403/runs/r0001.npz      the run's raw recordings, for analysing it again later
    <Name>.qa403/reports/            PDF and CSV reports

Everything is written as it happens, so nothing is lost if the app quits: there is no Save, only Save As (a copy, with
or without its runs, to continue in). The app's own memory, apart from any project, is in ~/.timbrescope: the recent
projects and the preferences. Folders from before projects (a session.json, no .qa403) still open."""
from __future__ import annotations

import collections
import contextlib
import copy
import datetime as _dt
import hashlib
import json
import os
import re
import secrets
import shutil
import tempfile
import threading
from pathlib import Path
from typing import Callable, Dict, Iterable, List, NamedTuple, Optional, Sequence, Tuple

import numpy as np

from . import canned
from . import dsdfiles as DF
from . import jsonin
from . import recipes as RC
from . import settings as ST
from .engine import Raw

from . import APP_NAME, APP_VERSION, CONFIG_DIR, LEGACY_PROJECTS_DIR       # noqa: E402,F401 (CONFIG_DIR is taken from here by others)

# The projects folder: ~/Documents/Timbrescope, or the folder of the app's first name where that is the one in use
DEFAULT_ROOT = (LEGACY_PROJECTS_DIR if LEGACY_PROJECTS_DIR.is_dir() and not (Path.home() / "Documents" / APP_NAME).exists()
                else Path.home() / "Documents" / APP_NAME)
SESSION_VERSION = 1             # project.json format; a newer one is refused rather than misread
PROJECT_EXT = ".qa403"
PROJECT_FILE = "project.json"
LEGACY_FILE = "session.json"    # before projects
RECENT_MAX = 10
RECIPE_FOLDER = "recipes"       # the recipe folder, in the app's own folder: the user's recipe files and the built-in ones' copies
BUILTIN_LIST = ".builtin-ids"   # in it: the built-in recipes the app put there at its last start, one id per line
RECIPE_MAX = 1_000_000          # a recipe file bigger than this isn't read
NESTED_WORDS = "it is nested too deeply to be a sequence"
DANGLING_WORDS = "it is a link that points to nothing"
MARKER_WORDS = ("carries the built-in marker (\"builtin\": true), so it isn't read as one of yours: take that line out to "
                "make the file yours")
DEFAULT_PREFS = {"openLastAtStart": False,
                 "followRuns": True,       # the window goes to a measurement when something starts it running
                 "resultLayout": "columns",                     # how a measurement page lays its results out
                 "checkForRelease": True}  # GitHub asked once, as the window opens, for the latest release (app/releases.py)
PREF_CHOICES = {"resultLayout": ("columns", "ledger")}          # (cards in stacks; one result per row)


LOG_KEEP = 500                  # log entries kept in the project file; older ones go to log.old.jsonl beside it
LOG_BYTES = 2 * 2 ** 20         # ... which is turned over at this size,
LOG_FILES = 4                   # keeping this many files in all
RUNS_FORMAT = "qa403-runs"
RUN_FILE = re.compile(r"(?:^|/)runs/(r[0-9]{4,})[.](json|npz)$")
MAX_RECORD, MAX_RECORDING = 60 * 2 ** 20, 600 * 2 ** 20
IN_USE_FILE = ".in-use.lock"    # in a project folder: locked (flock) by the process that has the project open
# the diagnostics bundle the program writes into a project's reports folder (Controller.diagnostics_bundle): made for
# one request for help, so never carried on in a whole-project archive (the program's own rule)
DIAGNOSTICS_FILE = re.compile(r"diagnostics_[0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{6}[.]zip")


def _project_name(data: dict, fallback: str) -> str:
    """A project's name from its project file (as Session.name has it), or the folder's."""
    try:
        return str(((data.get("settings") or {}).get("session") or {}).get("name") or fallback)
    except AttributeError:
        return fallback


def of_sequence(record: Optional[dict], read: Callable[[str], dict]) -> bool:
    """Whether a test sequence's step made a run, by its record: its own step (`recipe`), the step it was in the project that it was
    imported from (`importedFrom.recipe`), or its own word (`ofSequence`: a recalculation, and any run imported since 0.66.0). A
    recalculation saved by an earlier version has none: the run that it was made from is asked (`read`: a record by its number, in
    the project that this one is of), but not for an imported one, whose numbers are another project's."""
    for _ in range(100):
        if not record:
            return False
        origin = record.get("importedFrom") or {}
        if record.get("recipe") or record.get("ofSequence") or origin.get("recipe"):
            return True
        if origin:
            return False
        try:
            record = read((record.get("reanalysedFrom") or {}).get("id"))
        except (KeyError, OSError, ValueError):
            return False
    return False


class RunsSource:
    """Somewhere runs can be imported from: a runs archive (.qa403runs.zip), a project's export (.zip) or a project
    folder (Name.qa403). Only files named runs/rNNNN.json and .npz are ever read from it."""

    def __init__(self, src: Path):
        import zipfile
        self.src, self.zip, self.files, self.name = src, None, {}, src.stem
        if src.is_dir():
            f = src / PROJECT_FILE if (src / PROJECT_FILE).exists() else src / LEGACY_FILE
            if not f.exists():
                raise ValueError(f"{src} isn't a project folder: there is no {PROJECT_FILE} in it")
            try:
                self.name = _project_name(json.loads(f.read_text(encoding="utf-8")), src.stem)
            except (OSError, ValueError):
                pass
            for p in sorted((src / "runs").glob("r*.*")) if (src / "runs").is_dir() else []:
                m = RUN_FILE.search("runs/" + p.name)
                if m:
                    self.files.setdefault(m.group(1), {})[m.group(2)] = p
        elif src.is_file():
            try:
                self.zip = zipfile.ZipFile(src)
            except (zipfile.BadZipFile, OSError) as e:
                raise ValueError(f"{src.name} isn't a zip archive ({e})")
            for info in self.zip.infolist():
                m = RUN_FILE.search(info.filename)
                if m and not info.is_dir():
                    self.files.setdefault(m.group(1), {})[m.group(2)] = info
            for n in self.zip.namelist():
                if n == "runs.json" or n.endswith("/" + PROJECT_FILE) and n.count("/") == 1:
                    try:
                        d = json.loads(self.zip.read(n).decode("utf-8"))
                        self.name = str(d.get("from") or self.name) if n == "runs.json" else _project_name(d, Path(n.split("/")[0]).stem)
                    except (ValueError, KeyError, OSError):
                        pass
        else:
            raise ValueError(f"there is nothing at {src}")
        self.files = {rid: f for rid, f in self.files.items() if "json" in f and "npz" in f}

    def _read(self, rid: str, ext: str, limit: int) -> bytes:
        f = self.files[rid][ext]
        size = f.stat().st_size if isinstance(f, Path) else f.file_size
        if size > limit:
            raise ValueError(f"{rid}.{ext} is too big to be a run's ({size / 1e6:.0f} MB)")
        return f.read_bytes() if isinstance(f, Path) else self.zip.read(f)

    def record(self, rid: str) -> dict:
        if rid not in self.files:
            raise KeyError(rid)
        rec = json.loads(self._read(rid, "json", MAX_RECORD).decode("utf-8"))
        if not isinstance(rec, dict) or not isinstance(rec.get("settings"), dict) or not isinstance(rec.get("results"), dict):
            raise ValueError(f"{rid} isn't a run's record")
        return rec

    def recording(self, rid: str) -> bytes:
        data = self._read(rid, "npz", MAX_RECORDING)
        if data[:2] != b"PK":
            raise ValueError(f"{rid}'s recording isn't one")
        return data

    def listing(self) -> List[dict]:
        out = []
        for rid in sorted(self.files):
            try:
                rec = self.record(rid)
            except (ValueError, OSError, KeyError):
                continue
            out.append({"id": rid, "meas": rec.get("meas"), "created": rec.get("created"), "summary": (rec.get("results") or {}).get("summary", ""),
                        "name": rec.get("name") or "", "note": rec.get("note") or "", "verdict": _listed_verdict(rec.get("verdict"), rec.get("settings") or {}),
                        "device": (rec["settings"].get("session") or {}).get("device", "")})
        return out

    def close(self) -> None:
        if self.zip is not None:
            self.zip.close()


class SessionUnreadable(Exception):
    """A project folder whose project.json can't be read, or was written by a newer version of the app."""


class NotAProject(SessionUnreadable):
    """A project file that isn't one: what it holds is no project at all."""


class NotDeletable(Exception):
    """A folder that Delete doesn't move: `code` (as the API gives it) and why, in words that follow "it was not deleted because"."""

    def __init__(self, code: str, why: str):
        super().__init__(why)
        self.code = code


class OutsideProject(OSError):
    """A run's file that would be moved or deleted is not in the project's own folder: one of its folders is a link."""


class ProjectInUse(SessionUnreadable):
    """The project is held by another running process (the app, or a command keeping a run in it): opening it here
    as well would let both keep runs under the same ids."""


class ProjectExists(Exception):
    """Something is already at the place a new project would go."""


def project_folder_name(name: str) -> str:
    """The project's name as a folder name: what a file system can't take replaced, and .qa403 after it."""
    clean = re.sub(r"\s*[/:\\\x00-\x1f]+\s*", " - ", (name or "").strip()).strip(" .-")[:80]
    return (clean or "Untitled") + PROJECT_EXT


def _now() -> str:
    return _dt.datetime.now().isoformat(timespec="seconds")


TRASH_ENV = "TIMBRESCOPE_TRASH"  # a folder used in place of this computer's Trash (the test suite sets it)


def _system_trash(path: Path) -> None:
    """This computer's own Trash, asked of the system, as the Finder does. OSError where it can't."""
    try:
        import Foundation
    except ImportError as e:
        raise OSError(f"the Trash can't be reached ({e})") from None
    ok, _, err = Foundation.NSFileManager.defaultManager().trashItemAtURL_resultingItemURL_error_(
        Foundation.NSURL.fileURLWithPath_(str(path)), None, None)
    if not ok:
        raise OSError(str(err.localizedDescription()) if err is not None else "the system refused")


def trash_folder(home=None) -> Optional[Path]:
    """The folder that takes the Trash's part, or None for this computer's own Trash: the one TIMBRESCOPE_TRASH names, else
    .Trash in `home` (HOME unless given) where that isn't this account's own home folder: a run with a home of its own
    never reaches the person's."""
    named = os.environ.get(TRASH_ENV, "").strip()
    if named:
        return Path(named)
    import pwd
    home = Path(home) if home is not None else Path.home()
    return None if home.resolve() == Path(pwd.getpwuid(os.getuid()).pw_dir).resolve() else home / ".Trash"


def move_to_trash(path, folder=None) -> None:
    """Move a file or a folder to the Trash, or into `folder` in its place (beside what is there: never over it). OSError
    where it can't be moved; it is then where it was, and nothing is erased."""
    path = Path(path)
    if folder is None:
        _system_trash(path)
        return
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    dest, k = folder / path.name, 2
    while os.path.lexists(dest):                       # (a link that leads nowhere is something there too)
        dest = folder / f"{path.stem} {k}{path.suffix}"
        k += 1
    shutil.move(str(path), str(dest))


def to_trash(path, folder=None) -> None:
    """Move a project's folder to the Trash: the one way the program deletes a project, so that it can be taken out again.
    `folder`, or the one trash_folder() names, takes the Trash's part (a self-test's, the test suite's). OSError where it
    can't be moved (move_to_trash). Never a link: what it leads to is elsewhere."""
    path = Path(path)
    if path.is_symlink() or not path.is_dir():
        raise OSError("it is a link, not a folder" if path.is_symlink() else "its folder is not there")
    move_to_trash(path, folder or trash_folder())


def _now_utc() -> str:
    """The same moment in UTC, to the millisecond: `created` is local time for display; this one is unambiguous."""
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _slug(text: str) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "-", text.strip()).strip("-").lower()
    return s[:40] or "session"


def _replace_with(path: Path, write: Callable, place: Callable = contextlib.nullcontext) -> None:
    """Write a file whole beside `path` and move it into place, within `place()` (an export's, which may refuse it: then
    nothing of it stays). The temporary file is made new here (O_EXCL, under a
    name nobody can foresee), so a file or a link already standing beside `path` is never written through or
    truncated; it is removed again if the writing fails. The program's own arrangement."""
    path = Path(path)
    while True:
        tmp = path.with_name(f"{path.name}.{secrets.token_hex(8)}.tmp")
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
            break
        except FileExistsError:
            continue
    try:
        with open(fd, "wb") as f:
            write(f)
        with place():
            os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _dump(path: Path, obj, indent: Optional[int] = 1) -> None:
    text = json.dumps(obj, indent=indent, default=_json_default)
    _replace_with(path, lambda f: f.write(text.encode("utf-8")))


def _json_default(o):
    if isinstance(o, np.bool_):
        return bool(o)
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    raise TypeError(f"not JSON: {type(o)}")


def cap_recipe_runs(runs: List[dict], keep: int) -> List[dict]:
    """Cut a list of recipe runs, oldest first, to at most `keep` in place, never through a series (rounds of one job
    with `series`): a series the cut would split goes whole. The newest run always stays. Returns what was cut."""
    cut = len(runs) - keep
    if cut <= 0:
        return []

    def series_of(r):
        return r.get("job") if isinstance(r, dict) and r.get("series") else None
    while 0 < cut < len(runs) - 1 and series_of(runs[cut]) is not None and series_of(runs[cut]) == series_of(runs[cut - 1]):
        cut += 1                                       # inside a series: the rest of it goes too
    gone = runs[:cut]
    del runs[:cut]
    return gone


def read_capture(path) -> Raw:
    """One kept capture (a run's rNNNN.npz) as the Raw its analysis takes, read on its own: no project need be open.
    The one reader of a kept recording (Session.raw reads through it) [design F10 step 1, 4]. The file is NumPy's .npz
    container laid out in the program's own way: one array per signal, with __meta__ (JSON text), __fs__ and __meas__
    beside them. KeyError when there is no such file."""
    p = Path(path)
    if not p.is_file():
        raise KeyError(str(p))
    with np.load(p, allow_pickle=False) as z:
        meta = json.loads(str(z["__meta__"]))
        return Raw(str(z["__meas__"]), int(z["__fs__"]), {k: z[k] for k in z.files if not k.startswith("__")}, meta)


_LEFT_OUT = object()                                   # _shared_capture: this capture does not go into the archive

# An archive that leaves the analyzer's serial number out (serial false on /project/export and /runs/export) carries
# these words where the program records it: the analyzer's record kept with a run and its capture ({serial, firmware,
# ...}: Controller.analyzer_record), and the log's line when a unit connects ("Connected: QA403 <serial> at ...")
# (the program's own rule, as the diagnostics bundle's [design F10 step 1, 5]).
SHARED_SERIAL = "(the unit's serial, left out)"
CONNECTED_SERIAL = re.compile(r"(Connected: QA403 )(\S+)( at )")


def _unserialed(obj, serials: Sequence[str] = ()):
    """JSON with the analyzer's serial put out where the program records it (SHARED_SERIAL), and `serials` (those of
    four characters or more, as the diagnostics bundle takes them) put out of every text value as well, wherever they
    were written (a project's or a device's name, a capture's notes); a key is never rewritten and nothing else is
    touched."""
    if isinstance(obj, dict):
        out = {k: _unserialed(v, serials) for k, v in obj.items()}
        if "firmware" in obj and isinstance(obj.get("serial"), str) and obj["serial"]:
            out["serial"] = SHARED_SERIAL
        return out
    if isinstance(obj, list):
        return [_unserialed(v, serials) for v in obj]
    if isinstance(obj, str):
        obj = CONNECTED_SERIAL.sub(lambda m: m.group(1) + SHARED_SERIAL + m.group(3), obj)
        for sn in sorted({str(x) for x in serials if x and len(str(x)) >= 4}, key=len, reverse=True):
            obj = obj.replace(sn, SHARED_SERIAL)
        return obj
    return obj


def recorded_serials(obj) -> List[str]:
    """The analyzer serials a JSON value records where _unserialed puts them out."""
    out: List[str] = []
    if isinstance(obj, dict):
        if "firmware" in obj and isinstance(obj.get("serial"), str) and obj["serial"]:
            out.append(obj["serial"])
        for v in obj.values():
            out += recorded_serials(v)
    elif isinstance(obj, list):
        for v in obj:
            out += recorded_serials(v)
    elif isinstance(obj, str):
        out += [m.group(2) for m in CONNECTED_SERIAL.finditer(obj)]
    return out


def _shared_capture(p: Path, serial: bool = True, serials: Sequence[str] = ()) -> Optional[object]:
    """A kept capture as it goes into an archive made to be shared: None when it goes byte for byte, else the capture
    rewritten without the folder an earlier test-file run named in its raw header (the files' layout and every signal
    kept) [design 11.1], and without the analyzer's serial in its notes when `serial` is false (_unserialed, with
    `serials`). Only the
    notes are rewritten: every other member is copied as it lies, so one that cannot be read as an array still goes and
    none is held in memory whole; a capture to be rewritten that cannot be read through is _LEFT_OUT, never copied as it
    is (the program's own rule). The kept file itself is never altered."""
    import io
    import zipfile
    import zlib
    try:
        with np.load(p, allow_pickle=False) as z:
            meta = json.loads(str(z["__meta__"]))
    except (OSError, ValueError, KeyError):
        return None if serial else _LEFT_OUT
    was = json.dumps(meta, default=_json_default)
    hdr = meta.get("header") if isinstance(meta, dict) else None
    if isinstance(hdr, dict):
        hdr.pop("folder", None)
    if not serial:
        meta = _unserialed(meta, serials)
    if json.dumps(meta, default=_json_default) == was:
        return None
    head = io.BytesIO()
    np.save(head, np.array(json.dumps(meta, default=_json_default)), allow_pickle=False)
    buf = io.BytesIO()
    try:
        with zipfile.ZipFile(p) as src, zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as out:
            for info in src.infolist():
                if info.filename in ("__meta__.npy", "__meta__"):       # the names np.load reads it under
                    out.writestr(info.filename, head.getvalue())
                    continue
                with src.open(info) as r, out.open(info.filename, "w", force_zip64=True) as w:
                    shutil.copyfileobj(r, w)
    except (OSError, ValueError, EOFError, zipfile.BadZipFile, zlib.error):
        return _LEFT_OUT
    return buf.getvalue()


SHARED_HOME, SHARED_USER = "~", "(this computer's user)"


def _local_path(v) -> bool:
    """A file named by where it lies on this computer (an absolute path, ~ included), as the Generator's file chosen
    here is [design 12.2]. The program's own rule (as Controller._local_file)."""
    t = v.strip() if isinstance(v, str) else ""
    # "~" or "~name" (a home folder, even one of an account this computer hasn't), a Windows drive or share
    return bool(t) and (t.startswith(("/", "~")) or re.match(r"^([A-Za-z]:[\\/]|[\\/]{2})", t) is not None)


def _shared_words() -> Callable[[str], str]:
    """How text goes into an archive made to be shared: this computer's home folder as ~, as a diagnostics bundle does
    (the program's own rule). The name this computer's user signs in under is put out only where the program records
    it (shared_login), never wherever it appears as a word: on a computer whose sign-in name is a word the program
    uses ("dac", "gen") that would rewrite settings and results."""
    homes = {os.path.expanduser("~")}
    homes.add(os.path.realpath(next(iter(homes))))
    subs = [(re.compile(re.escape(h) + r"(?![\w.-])"), SHARED_HOME)
            for h in sorted((h for h in homes if h and h not in ("/", "~")), key=len, reverse=True)]

    def words(text: str) -> str:
        for rx, by in subs:
            text = rx.sub(lambda _m: by, text)
        return text
    return words


# Where the program records the name this computer's user signs in under: a Continue that named no one
# (Controller._continued_by), "Continued by <name> (this computer's user: ...)", its log entry's `by`, and a recipe's
# hookup line after it, "confirmed by Continue (<name>)" (as app.report reads them). The program's own rule.
LOGIN_CONTINUE = re.compile(r"(Continued by )(.+?)( \(this computer's user: )")


def recorded_logins(texts: Iterable[str]) -> List[str]:
    """The sign-in names Continues that named no one were recorded under, as the texts say (LOGIN_CONTINUE), longest
    first."""
    names = {m.group(2) for t in texts for m in LOGIN_CONTINUE.finditer(str(t or ""))}
    return sorted((n for n in names if n), key=len, reverse=True)


def shared_login(text: str, names: Sequence[str], by: str = SHARED_USER) -> str:
    """A text with the sign-in names (recorded_logins) put out where the program records them: the Continue's own
    words and a recipe hookup's "confirmed by Continue (<name>)". Nothing else in it is touched."""
    if not names or not isinstance(text, str):
        return text
    text = LOGIN_CONTINUE.sub(lambda m: m.group(1) + (by if m.group(2) in names else m.group(2)) + m.group(3), text)
    for n in names:
        text = text.replace(f"confirmed by Continue ({n})", f"confirmed by Continue ({by})")
    return text


def _shared_entry(e, names: Sequence[str], words: Callable[[str], str]):
    """One log entry as a shared archive carries it: through _shared_json, and the sign-in names put out where the
    program records them (its text, and the `by` of a Continue that named no one)."""
    out = _shared_json(e, words)
    if isinstance(out, dict) and isinstance(out.get("text"), str):
        cont = LOGIN_CONTINUE.search(out["text"])
        out["text"] = shared_login(out["text"], names)
        if cont is not None and out.get("by") in names:
            out["by"] = SHARED_USER
    return out


def _shared_json(obj, words: Optional[Callable[[str], str]] = None, logins: Sequence[str] = ()):
    """A project's or run's JSON as an archive made to be shared carries it: the Generator's file left out of every
    settings where it is a path on this computer [design 12.2] (a run's analysis never reads it: the recording holds
    what was played), and every text value through _shared_words; a key is never rewritten. A project's log (its
    "log") with the sign-in names put out where the program records them (_shared_entry): those its own lines record,
    and `logins`, those the project's older logs record. Everything else as it was."""
    words = words or _shared_words()
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k == "gen" and isinstance(v, dict) and _local_path(v.get("file")):
                v = {gk: gv for gk, gv in v.items() if gk != "file"}
            out[k] = _shared_json(v, words)
        if isinstance(obj.get("log"), list):
            names = recorded_logins(e.get("text") for e in obj["log"] if isinstance(e, dict))
            names = sorted(set(names) | set(logins), key=len, reverse=True)
            out["log"] = [_shared_entry(e, names, words) for e in obj["log"]]
        return out
    if isinstance(obj, list):
        return [_shared_json(v, words) for v in obj]
    if isinstance(obj, str):
        return words(obj)
    return obj


def _shared_record(p: Path, raw: Optional[bytes] = None, logins: Sequence[str] = (), serial: bool = True,
                   serials: Sequence[str] = ()) -> Optional[bytes]:
    """A project's or run's JSON file (or `raw`, its bytes as read already) as it goes into an archive made to be
    shared: None when it goes byte for byte (nothing to leave out, or not JSON), else rewritten through _shared_json
    (`logins`: as it takes them) and, with `serial` false, _unserialed (with `serials`). The file itself is never
    altered."""
    try:
        data = json.loads((p.read_bytes() if raw is None else raw).decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError, RecursionError):
        return None
    shared = _shared_json(data, logins=logins)
    if not serial:
        shared = _unserialed(shared, serials)
    if shared == data:
        return None
    return json.dumps(shared, indent=1, default=_json_default).encode("utf-8")


def _shared_old_log(p: Path, raw: Optional[bytes] = None, logins: Sequence[str] = (), serial: bool = True,
                    serials: Sequence[str] = ()) -> Optional[bytes]:
    """A project's older log (log.old*.jsonl, an entry a line; or `raw`, its bytes as read already) as a shared archive
    carries it: each entry through _shared_entry, with the sign-in names its own lines record and `logins`, those the
    project's other logs record; None when it goes byte for byte (nothing to put out, or not the program's lines)."""
    try:
        lines = (p.read_bytes() if raw is None else raw).decode("utf-8").splitlines()
        entries = [json.loads(ln) for ln in lines if ln.strip()]
    except (OSError, UnicodeDecodeError, ValueError, RecursionError):
        return None
    words = _shared_words()
    names = recorded_logins(e.get("text") for e in entries if isinstance(e, dict))
    names = sorted(set(names) | set(logins), key=len, reverse=True)
    shared = [_shared_entry(e, names, words) for e in entries]
    if not serial:                                     # the connection lines' serial put out (_unserialed)
        shared = [_unserialed(e, serials) for e in shared]
    if shared == entries:
        return None
    return "".join(json.dumps(e, ensure_ascii=False, default=_json_default) + "\n" for e in shared).encode("utf-8")


def _holds(p: Path, data: Optional[bytes], serials: Sequence[str]) -> bool:
    """Whether `data` (None: the file at `p`, read a piece at a time) holds any of `serials` (those of four characters
    or more, as the diagnostics bundle takes them), searched for as bytes."""
    needles = [sn.encode("utf-8") for sn in serials if len(sn) >= 4]
    if not needles:
        return False
    if data is not None:
        return any(n in data for n in needles)
    keep = max(len(n) for n in needles) - 1
    tail = b""
    with open(p, "rb") as f:
        while True:
            piece = f.read(1 << 20)
            if not piece:
                return False
            buf = tail + piece
            if any(n in buf for n in needles):
                return True
            tail = buf[-keep:] if keep else b""


def _put_shared(z, p: Path, arcname, raw: Optional[bytes] = None, info=None, logins: Sequence[str] = (),
                serials: Optional[Sequence[str]] = None) -> bool:
    """One file into a shared archive: a kept capture through _shared_capture, a JSON file through _shared_record, an
    older log through _shared_old_log, anything else as it is; a capture _shared_capture leaves out does not go. `raw`
    and `info`: the file's bytes and its zip entry as taken earlier (_Taken), written in place of the file as it lies
    now; `logins`: the sign-in names the project's logs record, wherever its lines fell (_project_logins). serials:
    None, the analyzer's serial goes as the project keeps it; else it is put out (_unserialed: where the program
    records it, and `serials` out of every text value of a JSON file, an older log and a capture's notes), and a file
    that still holds one of `serials` as it goes (one the program doesn't rewrite: a file not of its own JSON) is left
    out. Whether the file went."""
    import zipfile
    keep = serials is None
    data = ((_shared_capture(p) if keep else _shared_capture(p, serial=False, serials=serials)) if p.suffix == ".npz" else
            _shared_record(p, raw, logins, keep, serials or ()) if p.suffix == ".json" else
            _shared_old_log(p, raw, logins, keep, serials or ()) if p.suffix == ".jsonl" else None)
    if data is _LEFT_OUT:
        return False
    if data is None:
        data = raw
    if not keep and p.suffix != ".npz" and _holds(p, data, serials):
        return False
    if data is None:
        z.write(p, arcname)
    else:
        z.writestr(info or zipfile.ZipInfo.from_file(p, arcname), data, compress_type=zipfile.ZIP_DEFLATED)
    return True


def _project_logins(files: Sequence["_Taken"]) -> List[str]:
    """The sign-in names (recorded_logins) the logs of a project as taken (_Taken) record: its project file's log and
    its older logs (log.old*.jsonl) together, so a line whose Continue was turned over into an older log is put out as
    well (the program's own rule)."""
    texts: List[str] = []
    for t in files:
        parts = Path(t.info.filename).parts
        if t.raw is None or len(parts) != 2:
            continue
        try:
            if parts[1] in (PROJECT_FILE, LEGACY_FILE):
                d = json.loads(t.raw.decode("utf-8"))
                entries = d.get("log") if isinstance(d, dict) else None
            elif parts[1].startswith("log.old") and parts[1].endswith(".jsonl"):
                entries = [json.loads(ln) for ln in t.raw.decode("utf-8").splitlines() if ln.strip()]
            else:
                continue
        except (UnicodeDecodeError, ValueError, RecursionError):
            continue
        texts += [e.get("text") for e in entries or [] if isinstance(e, dict)]
    return recorded_logins(texts)


def _archive_serials(files: Sequence["_Taken"], known: Sequence[str]) -> List[str]:
    """`known` with the analyzer serials the JSON files and older logs taken (_Taken) record (recorded_serials)."""
    out = [str(x) for x in known if x]
    for t in files:
        if t.raw is None or not t.info.filename.endswith((".json", ".jsonl")):
            continue
        try:
            text = t.raw.decode("utf-8")
            vals = [json.loads(text)] if t.info.filename.endswith(".json") else \
                [json.loads(ln) for ln in text.splitlines() if ln.strip()]
        except (UnicodeDecodeError, ValueError, RecursionError):
            continue
        out += recorded_serials(vals)
    return sorted(set(out), key=len, reverse=True)


class PrefsLeft(Exception):
    """Preferences that can't be used could not be kept aside either: nothing is written over them."""


class _Taken(NamedTuple):
    """One file of a project as an archive takes it while the project is held still (Store.take_project, take_runs):
    every file read whole then, but a kept capture (rNNNN.npz), which is written once under a new number and is only
    ever moved or deleted (and those wait for the archive), read when the archive is written. The program's own
    arrangement: the archive is one state of the project, written without the controller's lock."""
    path: Path
    info: object                                       # its zipfile.ZipInfo, as it lay when taken
    raw: Optional[bytes]                               # its bytes then; None for a kept capture, or one to read (seen)
    seen: Optional[tuple] = None                       # a file listed but not yet read: which it was then (_file_seen)


def _recipe_seen(name: str, st: os.stat_result) -> tuple:
    """Which sequence file a name holds, as it stood: its name, the file itself (device and inode: a file put in its
    place by moving another there is another file), its length, modified time and status-change time (the time of the
    last write to it or its inode, which no program can set back). A file replaced by one of the same size and
    modified time is read again (0.31.0: it served the earlier defaults until restart)."""
    return name, st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def not_sequences(folder: Path) -> List[str]:
    """What is in the folder of sequences that the app does not write there, by name. It writes its list of the built-in ones and a
    file for each sequence (either may be left as a write cut short), and never a folder or a link. A file that the app does
    not list as a sequence (RC.listed) is somebody's own."""
    canned_ids = set(canned.ids()) | {r["id"] for r in RC.PLANNED}

    def ours(e: os.DirEntry) -> bool:
        if not e.is_file(follow_symlinks=False):
            return False
        name = re.sub(r"\.[0-9a-f]{16}\.tmp$", "", e.name)
        if name == BUILTIN_LIST or (name != e.name and name.endswith(".json") and RC.ID_RE.match(name[:-len(".json")])):
            return True
        if e.name.startswith(".") or not e.name.endswith(".json"):
            return False
        what, held = Store._read_recipe_file(Path(e.path), canned_ids)
        if what == "user":
            RC.listed(held, e.name[:-len(".json")])    # (raises where it can't be listed)
        return what != "bad"

    def taken(e: os.DirEntry) -> bool:
        try:
            return ours(e)
        except Exception:                              # noqa: BLE001  (whatever is wrong with one file, it is not the app's)
            return False
    return sorted(e.name for e in os.scandir(folder) if not taken(e))


def _file_seen(st: os.stat_result) -> tuple:
    """Which file a path names, as it stood: the program rewrites a file by moving a new one into its place
    (_replace_with) and only adds to the end of an older log, so the same file, length and time means the same bytes."""
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns


def read_taken(files: List[_Taken]) -> Optional[List[_Taken]]:
    """The files taken but not yet read (seen), read without the controller's lock: None if any is no longer the file
    listed (rewritten, added to or moved meanwhile), so they are taken again; the archive stays one state of the
    project. The program's own arrangement."""
    out = []
    for t in files:
        if t.seen is None:
            out.append(t)
            continue
        try:
            raw = t.path.read_bytes()
            now = _file_seen(t.path.stat())
        except FileNotFoundError:
            return None
        if now != t.seen or len(raw) != t.seen[2]:
            return None
        out.append(t._replace(raw=raw, seen=None))
    return out


def read_kept(path) -> Tuple[Raw, Optional[dict]]:
    """A kept capture and, when it is there, the record beside it (rNNNN.json next to rNNNN.npz: the settings the run
    was made and analysed with, its results and verdict, a JSON file in the program's own layout); None when the
    capture stands alone [design F10 step 1, 4]. Its results as Session.run_record reads them, in today's words; the file
    itself is never rewritten."""
    p = Path(path)
    raw = read_capture(p)
    rec = None
    j = p.with_suffix(".json")
    if j.is_file():
        with open(j, encoding="utf-8") as f:
            rec = json.load(f)
        if not isinstance(rec, dict):
            rec = None
        else:
            DF.today(rec.get("results"))
    return raw, rec


DAMAGED_WORDS = "can't be opened: its project file was changed or damaged."
RUN_ID, REFERENCE_ID = re.compile(r"r\d{1,9}"), re.compile(r"x\d{1,9}")      # the only names a run's and a curve's files have


def _newer(data: dict) -> bool:
    """Whether a project file is of a version this one doesn't read. SessionUnreadable where its version is no number."""
    try:
        return int(data.get("version", 1)) > SESSION_VERSION
    except (TypeError, ValueError, OverflowError):
        raise SessionUnreadable(DAMAGED_WORDS) from None


def check_project(data) -> None:
    """A project file's contents, checked for all that opening (Controller._switch) and the state the window is drawn from
    take without looking: NotAProject where it isn't one, SessionUnreadable where it is of a newer version, where
    something of it is of the wrong kind, a run doesn't say which measurement it is of, or a run or a curve is named by
    anything but its number (those names are where its files are looked for, moved and deleted). What may be missing is at its
    default: the settings, the lists. The words are what follows "The project at ..."."""
    if not isinstance(data, dict):
        raise NotAProject("isn't a Timbrescope project: its project file has no project settings.")
    if _newer(data):
        raise SessionUnreadable(f"was written by a newer version of the app (format {data['version']}); this one reads format {SESSION_VERSION}.")
    s = data.get("settings") or {}
    if (not isinstance(s, dict) or not isinstance(s.get("session", {}), dict)
            or any(not isinstance(data.get(k, []), list) for k in ("runs", "trash", "references", "log"))
            or not isinstance(data.get("recipeRuns") or [], list) or not isinstance(data.get("logCount", 0), (int, float))
            or any(isinstance(e, dict) and not isinstance(e.get("meas"), str) for e in data.get("runs", []))):
        raise SessionUnreadable(DAMAGED_WORDS)
    for key, what in (("runs", RUN_ID), ("trash", RUN_ID), ("references", REFERENCE_ID)):
        for e in data.get(key, []):
            if not isinstance(e, dict) or not isinstance(e.get("id"), str) or not what.fullmatch(e["id"]):
                raise SessionUnreadable(DAMAGED_WORDS)


def is_this_apps(folder: Path, data) -> bool:
    """Whether a folder with a project file is a project of this app's, not another program's folder whose file has the same
    name: by the folder's own ending, or by what every version wrote into the file as it made the project, and only then
    (`created`; a file opened since has the lists too). Only such a folder is listed, and deleted."""
    return folder.suffix.lower() == PROJECT_EXT or (isinstance(data, dict) and "version" in data and isinstance(data.get("created"), str)
                                                    and isinstance(data.get("runs"), list) and isinstance(data.get("log"), list))


def _project_file(folder: Path) -> Path:
    """Where the project file of a folder is, or would be: under its name, or the one it had before projects."""
    return folder / PROJECT_FILE if (folder / PROJECT_FILE).exists() else folder / LEGACY_FILE


def read_project(path) -> "Session":
    """A project folder read as it is on disk, with nothing else done: not put on the recent list, not marked in use
    (Store.open_project does both). For reading its runs from a script or the command line while no app has it open
    [design F10 step 1, 2]. Its file is checked first (check_project)."""
    p = Path(path).expanduser().absolute()
    if not p.is_dir():
        raise KeyError(str(p))
    f = _project_file(p)
    if not f.exists():
        raise SessionUnreadable(f"{p} isn't a project: there is no {PROJECT_FILE} in it.")
    try:
        with open(f, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as e:
        raise SessionUnreadable(f"The project at {p} can't be read: {e}") from None
    try:
        check_project(data)
    except SessionUnreadable as e:
        raise type(e)(f"The project at {p} {e}") from None
    data.setdefault("runs", [])
    data.setdefault("log", [])
    return Session(p, data, f.name)


def _lock(fd: int, how: str) -> bool:
    try:
        import fcntl
    except ImportError:                                # no advisory locks here: nothing can be told
        return how == "un"
    try:
        fcntl.flock(fd, {"ex": fcntl.LOCK_EX | fcntl.LOCK_NB, "un": fcntl.LOCK_UN}[how])
        return True
    except OSError:
        return False


# The in-use holds of this process, one descriptor per project folder however many sessions of it are open: a second
# descriptor's flock would conflict with the first (BSD locks belong to the open file description), so a project closed
# and opened again here, or opened twice, shares the one hold. {folder: [descriptor, sessions holding it]}
_HELD: Dict[str, list] = {}
_HELD_LOCK = threading.Lock()
# Folders whose session went (its finalizer ran) and whose hold is still to be let go. A finalizer never waits for
# _HELD_LOCK: the collector may run it in a thread that is inside hold() or release() with the lock taken, and waiting
# there would stop that thread for good. It leaves the folder here instead, and whoever has the lock lets it go
# before leaving (_leave). The program's own arrangement.
_LET_GO: "collections.deque[str]" = collections.deque()


def _drop(key: str) -> None:
    """One session fewer holds the folder; the last one closes the descriptor, which lets go of the lock. Called with
    _HELD_LOCK taken."""
    got = _HELD.get(key)
    if got is None:
        return
    got[1] -= 1
    if got[1] > 0:
        return
    del _HELD[key]
    try:
        os.close(got[0])                               # closing lets go of the lock
    except OSError:
        pass


def _leave() -> None:
    """Leave _HELD_LOCK, letting go first of what finalizers left in _LET_GO. Looked at once more after the lock is
    released: a finalizer that found the lock taken just before may have left its folder after the last look, and
    it relies on this to be seen (a finalizer that finds the lock free lets go itself)."""
    while True:
        try:
            while _LET_GO:
                _drop(_LET_GO.popleft())
        finally:
            _HELD_LOCK.release()
        if not _LET_GO or not _HELD_LOCK.acquire(blocking=False):
            return


def identity(data: dict, folder: os.stat_result) -> str:
    """Which project this is, whatever is saved in it: when it was made, by its own file, and the folder itself. Another
    one made since at the same place, under the same name, has another. An opaque text: compared, never read."""
    who = [data.get("created"), data.get("createdUtc"), folder.st_dev, folder.st_ino]
    return hashlib.sha256(json.dumps(who, default=str).encode()).hexdigest()[:24]


def _held_key(path) -> str:
    return os.path.realpath(str(path))


def project_in_use(path) -> bool:
    """Whether a process holds the project open (the app, through Store.open_project): told by the advisory lock on
    the project's in-use file, which the system lets go of when that process closes the project or ends, so a crash
    leaves nothing stale. False where nothing holds it, or where the folder can't be told (no such file). The
    program's own arrangement."""
    f = Path(path) / IN_USE_FILE
    if not f.exists():
        return False
    try:
        fd = os.open(f, os.O_RDONLY)
    except OSError:
        return False
    try:
        if _lock(fd, "ex"):
            _lock(fd, "un")
            return False
        return True
    finally:
        os.close(fd)


def resampler_in_use() -> Optional[str]:
    """Which resampler a digital run's analysis uses in this process: "compiled" (dac.native) or "NumPy reference"
    (the library can't be built here, or TIMBRESCOPE_NATIVE is off); None where the DAC package can't be imported.
    The two are the one resampler of [design 8.2] and agree to rounding [design F10 step 1, 3]."""
    try:
        from dac import native as N
        return "compiled" if N.available() else "NumPy reference"
    except Exception:                                  # noqa: BLE001
        return None


class Session:
    """An open project (named Session before projects; the class keeps the name)."""

    def __init__(self, path: Path, data: dict, file: str = PROJECT_FILE):
        self.path = path
        self.data = data
        self.file = file
        self._raw_cache: "collections.OrderedDict[str, Raw]" = collections.OrderedDict()
        self._raw_lock = threading.Lock()              # the cache's own: recordings are read off the app's lock (app.reads)
        self._raw_loading: Dict[str, dict] = {}        # a recording being read: a second miss waits for it and takes it
        # Set by whoever keeps the project open (the controller): a log line then marks the file as behind (dirty) and
        # calls this, which writes it a little later with the lines that follow, rather than the whole file at each line.
        # None: each line is written at once.
        self.log_later: Optional[Callable[[], None]] = None
        self.dirty = False
        self._in_use: Optional[str] = None             # the folder's key in _HELD while this session holds it, or None

    def hold(self) -> bool:
        """Mark the project in use by this process (project_in_use tells another process so), for as long as this
        session is open: until release(), or this object goes, or the process ends. Another session of the same folder
        in this process shares the hold (the project closed and opened again while the last session is still referred
        to). Best effort: False, and nothing held, where another process holds it already or the folder takes no file."""
        key = _held_key(self.path)
        _HELD_LOCK.acquire()
        try:
            if self._in_use is not None:               # looked at under the lock: two holds at once count once
                return True
            got = _HELD.get(key)
            if got is not None:
                got[1] += 1
                self._in_use = key
                return True
            try:
                fd = os.open(self.path / IN_USE_FILE, os.O_RDWR | os.O_CREAT, 0o644)
            except OSError:
                try:                                   # one that is there but can't be written to is locked all the same
                    fd = os.open(self.path / IN_USE_FILE, os.O_RDONLY)
                except OSError:
                    return False
            if not _lock(fd, "ex"):
                os.close(fd)
                return False
            _HELD[key] = [fd, 1]
            self._in_use = key
            return True
        finally:
            _leave()

    def reread(self) -> None:
        """The project file read again from disk: called once the hold is taken, so that runs another process kept
        before it let go are in the index before this one keeps any."""
        fresh = read_project(self.path)
        self.data, self.file = fresh.data, fresh.file
        with self._raw_lock:
            self._raw_cache.clear()

    def release(self) -> None:
        """No longer in use by this session (the project closed): the lock is let go when no session of this process
        holds the folder."""
        _HELD_LOCK.acquire()
        try:
            key, self._in_use = self._in_use, None
            if key is not None:
                _drop(key)
        finally:
            _leave()

    def __del__(self):
        # Never waits for _HELD_LOCK (see _LET_GO): the folder is left for whoever has the lock, and let go here only
        # when the lock is free.
        try:
            key, self._in_use = self._in_use, None
            if key is None:
                return
            _LET_GO.append(key)
            if _HELD_LOCK.acquire(blocking=False):
                _leave()
        except Exception:                              # noqa: BLE001  (at interpreter exit, anything may be gone)
            pass

    @property
    def name(self) -> str:
        return (self.data.get("settings") or {}).get("session", {}).get("name") or self.path.stem

    @property
    def id(self) -> str:
        return self.path.name

    @property
    def who(self) -> Optional[str]:
        """The project's identity (identity()), as the list of projects gives it; None where its folder is not there."""
        try:
            return identity(self.data, self.path.stat())
        except OSError:
            return None

    @property
    def runs(self) -> List[dict]:
        return self.data["runs"]

    def _file(self, folder: str, rid: str, ext: str, moving: bool = False) -> Path:
        """Where a run's file (folder "runs" or "trash") or a curve's ("refs") is, by its id: KeyError for an id that
        isn't a number of this program's. `moving`: it is to be moved or deleted, so it must lie inside the project's
        folder: OutsideProject where that folder leads elsewhere (a link). Every read, move and delete of one goes by this."""
        if not isinstance(rid, str) or not (REFERENCE_ID if folder == "refs" else RUN_ID).fullmatch(rid):
            raise KeyError(rid)
        d = self.path / folder
        if moving and self.path.resolve() not in d.resolve().parents:
            raise OutsideProject(f"“{folder}” in the project's folder is a link to another folder")
        return d / f"{rid}.{ext}"

    def save(self) -> None:
        """The project file, written whole: without indentation, as it is rewritten often and grows with the runs."""
        _dump(self.path / self.file, self.data, indent=None)
        self.dirty = False

    def flush(self) -> None:
        """The project file written if log lines are waiting to go into it."""
        if self.dirty:
            self.save()

    def log(self, kind: str, text: str, **extra) -> dict:
        entry = dict({"n": self.data.get("logCount", 0) + 1, "at": _now(), "kind": kind, "text": text}, **extra)
        self.data["logCount"] = entry["n"]
        self.data["log"].append(entry)
        if len(self.data["log"]) > LOG_KEEP:           # the oldest go to a file beside the project, not away
            cut = len(self.data["log"]) - LOG_KEEP + LOG_KEEP // 5
            self._archive_log(self.data["log"][:cut])
            del self.data["log"][:cut]
        if self.log_later is None:
            self.save()
        else:
            self.dirty = True
            self.log_later()
        return entry

    def _archive_log(self, entries: List[dict]) -> None:
        """Older log entries, a line of JSON each, in log.old.jsonl; that file turned over (log.old.1.jsonl is the one
        before, up to LOG_FILES of them) when it passes LOG_BYTES."""
        p = self.path / "log.old.jsonl"
        try:
            if p.exists() and p.stat().st_size > LOG_BYTES:
                for k in range(LOG_FILES - 1, 0, -1):
                    older = self.path / f"log.old.{k}.jsonl"
                    if older.exists():
                        older.replace(self.path / f"log.old.{k + 1}.jsonl") if k + 1 < LOG_FILES else older.unlink()
                p.replace(self.path / "log.old.1.jsonl")
            with open(p, "a", encoding="utf-8") as f:
                for e in entries:
                    f.write(json.dumps(e, ensure_ascii=False, default=_json_default) + "\n")
        except OSError:
            pass                                       # a log that can't be archived mustn't stop a measurement

    def archived_log(self) -> List[dict]:
        """The entries moved out of the project file, oldest first."""
        out: List[dict] = []
        files = [self.path / f"log.old.{k}.jsonl" for k in range(LOG_FILES - 1, 0, -1)] + [self.path / "log.old.jsonl"]
        for p in files:
            try:
                with open(p, encoding="utf-8") as f:
                    for ln in f:
                        try:
                            e = json.loads(ln)
                        except ValueError:
                            continue
                        if isinstance(e, dict) and "n" in e:
                            out.append(e)
            except OSError:
                continue
        return out

    def add_run(self, meas: str, settings: dict, raw: Raw, results: dict, verdict: Optional[dict], extra: Optional[dict] = None,
                recording_of: Optional[str] = None) -> dict:
        """Keep a run: its recording (rNNNN.npz) and its record (rNNNN.json: settings, results, verdict, and the
        version of the program that made it). recording_of: a run of this project whose recording this one is (a run
        analysed again and kept): its file is copied byte for byte rather than written again from `raw`, so the
        original is never altered [design F10 step 1, 2]."""
        n = self.data.get("runCount", 0) + 1
        rid = f"r{n:04d}"
        runs_dir = self.path / "runs"
        runs_dir.mkdir(exist_ok=True)
        if recording_of is not None:                   # the number is used only once the copy is made
            shutil.copyfile(runs_dir / f"{recording_of}.npz", runs_dir / f"{rid}.npz")
        self.data["runCount"] = n
        if recording_of is None:
            arrays = {k: np.asarray(v) for k, v in raw.arrays.items()}
            np.savez_compressed(runs_dir / f"{rid}.npz", __meta__=np.array(json.dumps(raw.meta, default=_json_default)),
                                __fs__=np.array(raw.fs), __meas__=np.array(raw.meas), **arrays)
        record = {"id": rid, "meas": meas, "created": _now(), "createdUtc": _now_utc(), "appVersion": APP_VERSION,
                  "settings": settings, "results": results, "verdict": verdict}
        if extra:
            record.update(extra)
        if (raw.meta or {}).get("source") == "dac" and "resampler" not in record:
            # which resampler made a digital run's figures: the compiled one and its NumPy reference agree to rounding,
            # not bit for bit, so a re-analysis on a machine with the other one says so [design F10 step 1, 3]
            record["resampler"] = resampler_in_use()
        from .engine import run_flags_all, FLAGS_KEPT
        every = run_flags_all(meas, results)
        flags = every[:FLAGS_KEPT]
        if flags:                                      # what makes the run suspect: with it wherever it is listed
            record["flags"] = flags
        if every[FLAGS_KEPT:]:                         # (those past them: one takes the place of a flag that becomes quiet)
            record["flagsMore"] = every[FLAGS_KEPT:]
        _dump(runs_dir / f"{rid}.json", record)
        info = {"id": rid, "meas": meas, "created": record["created"], "summary": results.get("summary", ""),
                "verdict": _listed_verdict(verdict, settings), "limitsOn": _limits_on(verdict, settings), "wiring": _wiring_text(settings),
                "dut": settings.get("session", {}).get("dut"), "device": settings.get("session", {}).get("device", ""),
                **_listed_part(verdict, settings)}
        if isinstance(results.get("dac"), dict):       # a run the DAC played: said so in its history, whatever is set later
            info["dac"] = True
        if extra:
            info.update({k: v for k, v in extra.items() if k in ("live", "sequence", "nest", "load", "repeat", "reanalysedFrom",
                                                                  "incomplete")})
            if isinstance(extra.get("recipe"), dict):  # a recipe's step: which recipe run, step and pass, in short
                info["recipe"] = {k: extra["recipe"][k] for k in ("id", "run", "step", "pass", "level", "marginal") if k in extra["recipe"]}
        if flags:
            info["flags"] = flags
        self.data["runs"].append(info)
        with self._raw_lock:
            self._raw_cache[rid] = raw
        self._trim()
        self.save()
        return info

    def import_run(self, record: dict, npz: bytes, origin: dict, read: Optional[Callable[[str], dict]] = None) -> dict:
        """A run from somewhere else (another project, an archive) as a new run of this project: the next number, its
        own date, settings, results, note and name kept, and where it came from. That a sequence's step made it goes with it
        (`ofSequence`), found while the runs beside it can still be read (`read`: a record of the source by its number)."""
        n = self.data.get("runCount", 0) + 1
        self.data["runCount"] = n
        rid = f"r{n:04d}"
        runs_dir = self.path / "runs"
        runs_dir.mkdir(exist_ok=True)
        (runs_dir / f"{rid}.npz").write_bytes(npz)
        rec = dict(record, id=rid)
        if isinstance(rec.get("recipe"), dict):        # a recipe run of the source's: its id means another here, so it goes with
            origin = dict(origin, recipe=rec.pop("recipe"))   # where the run came from
        rec["importedFrom"] = origin
        if of_sequence(record, read or {}.__getitem__):
            rec["ofSequence"] = True
        _dump(runs_dir / f"{rid}.json", rec)
        settings, results, verdict = rec.get("settings") or {}, rec.get("results") or {}, rec.get("verdict")
        info = {"id": rid, "meas": rec["meas"], "created": rec.get("created", _now()), "summary": results.get("summary", ""),
                "verdict": _listed_verdict(verdict, settings), "limitsOn": _limits_on(verdict, settings), "wiring": _wiring_text(settings),
                "dut": settings.get("session", {}).get("dut"), "device": settings.get("session", {}).get("device", ""),
                "importedFrom": origin, **_listed_part(verdict, settings)}
        if isinstance(results.get("dac"), dict):
            info["dac"] = True
        info.update({k: rec[k] for k in ("live", "sequence", "nest", "load", "repeat", "name", "note", "flags", "annotations") if rec.get(k)})
        self.data["runs"].append(info)
        self.save()
        return info

    def update_run(self, rid: str, **fields) -> dict:
        """Change fields of a run's record (annotations, a note): in its own file and in the project's index."""
        p = self._file("runs", rid, "json")
        rec = self._stored_record(rid)                  # (what it holds kept as it was written)
        rec.update(fields)
        _dump(p, rec)
        for info in self.data["runs"]:
            if info["id"] == rid:
                info.update(fields)
        self.save()
        return rec

    def _trim(self) -> None:
        with self._raw_lock:
            while len(self._raw_cache) > 8:
                self._raw_cache.popitem(last=False)

    def run_record(self, rid: str) -> dict:
        """A run's record as today's program reads it: settings keys renamed since the version that kept it under their
        new names (settings.renamed_keys), a run of DSD test files without the DoP wording of versions before 0.79.0
        (app.dsdfiles.today); the file itself is never rewritten for it."""
        rec = self._stored_record(rid)
        if isinstance(rec, dict) and isinstance(rec.get("settings"), dict):
            rec["settings"] = ST.renamed_keys(rec["settings"])
        if isinstance(rec, dict):
            DF.today(rec.get("results"))
        return rec

    def of_sequence(self, record: Optional[dict]) -> bool:
        """Whether a test sequence's step made the run of this project (of_sequence), also where the run that it was recalculated
        from is in the trash."""
        return of_sequence(record, self._any_record)

    def origin_record(self, rid: str) -> Optional[dict]:
        """The record of the run that run `rid` was recalculated from, from the trash where it went there, or None where there
        is none to read: purged, or in another project (an imported run names a run of its own). Its `id` is its number."""
        rec = self._any_record(rid)
        was = rec.get("reanalysedFrom") or {}
        if rec.get("importedFrom") or not was.get("id"):
            return None
        try:
            got = self._any_record(str(was["id"]))
        except (OSError, ValueError, KeyError):
            return None
        return dict(got, id=str(was["id"])) if isinstance(got, dict) and got.get("created") == was.get("created") else None

    def _any_record(self, rid: str) -> dict:
        """A run's record as its file holds it, here or in the trash."""
        p = self._file("runs", rid, "json")
        with open(p if p.exists() else self._file("trash", rid, "json"), encoding="utf-8") as f:
            return json.load(f)

    def _stored_record(self, rid: str) -> dict:
        """A run's record exactly as its file holds it."""
        p = self._file("runs", rid, "json")
        if not p.exists():
            raise KeyError(rid)
        with open(p, encoding="utf-8") as f:
            return json.load(f)

    def raw(self, rid: str) -> Raw:
        """A run's recording, kept in a small cache. Read off the app's lock (app.reads): one reader a recording (a
        second miss waits for the first and takes what it read), and nothing cached for a run no longer there (gone to
        the Trash meanwhile)."""
        path = self._file("runs", rid, "npz")
        with self._raw_lock:
            if rid in self._raw_cache:
                self._raw_cache.move_to_end(rid)
                return self._raw_cache[rid]
            load = self._raw_loading.get(rid)
            mine = load is None
            if mine:
                load = self._raw_loading[rid] = {"done": threading.Event(), "raw": None, "error": None}
        if not mine:
            load["done"].wait(120.0)
            if load["error"] is not None:
                raise load["error"]
            if load["raw"] is None:
                raise KeyError(rid)
            return load["raw"]
        try:
            load["raw"] = read_capture(path)
        except KeyError:
            load["error"] = KeyError(rid)
            raise KeyError(rid) from None
        except BaseException as e:                     # noqa: BLE001  (said to whoever waited for it too)
            load["error"] = e
            raise
        finally:
            with self._raw_lock:
                self._raw_loading.pop(rid, None)
                if load["raw"] is not None and path.is_file():     # (moved to the Trash while it was read: not kept)
                    self._raw_cache[rid] = load["raw"]
            load["done"].set()
        self._trim()
        return load["raw"]

    def delete_run(self, rid: str) -> dict:
        """Into the trash: the run's files move to trash/, its line in the index to the trash's, ready to come back."""
        info = next((r for r in self.data["runs"] if r["id"] == rid), None)
        if info is None:
            raise KeyError(rid)
        moves = [(self._file("runs", rid, ext, True), self._file("trash", rid, ext, True)) for ext in ("json", "npz")]     # (first: nothing done if refused)
        self.data["runs"] = [r for r in self.data["runs"] if r["id"] != rid]
        (self.path / "trash").mkdir(exist_ok=True)
        for p, to in moves:
            if p.exists():
                p.replace(to)
        with self._raw_lock:
            self._raw_cache.pop(rid, None)
        entry = dict(info, deletedAt=_now())
        self.data.setdefault("trash", []).append(entry)
        self._mark_recipe_steps(rid, True)
        self.save()
        return entry

    RECIPE_RUNS_KEPT = 200                             # recipe runs kept in the project file: the oldest go first, a series whole

    def add_recipe_run(self, entry: dict) -> List[dict]:
        """Keep a recipe run (not yet saved): the newest RECIPE_RUNS_KEPT are kept, and past that the oldest go, but never
        part of a series (a run at every level in turn: its rounds share a `job` and carry `series`): the cut moves on to
        the end of a series it would split, so the oldest series goes whole. What went is returned."""
        runs = self.data.setdefault("recipeRuns", [])
        runs.append(entry)
        return cap_recipe_runs(runs, self.RECIPE_RUNS_KEPT)

    def _mark_recipe_steps(self, rid: str, trashed: bool) -> None:
        """A step of a kept recipe run whose run went to the trash says so (`trashed`), so its run isn't offered to open;
        back from the trash, the mark goes."""
        for run in self.data.get("recipeRuns") or []:
            for st in run.get("steps") or []:
                if st.get("runId") == rid:
                    if trashed:
                        st["trashed"] = True
                    else:
                        st.pop("trashed", None)

    # -- reference curves (LTspice): an index here, the curves in refs/ ------------------------------------------------
    @property
    def references(self) -> List[dict]:
        return self.data.get("references", [])

    def add_reference(self, name: str, source: str, traces: List[dict], kind: str = "ac") -> dict:
        n = self.data.get("refCount", 0) + 1
        self.data["refCount"] = n
        rid = f"x{n:04d}"
        (self.path / "refs").mkdir(exist_ok=True)
        _dump(self.path / "refs" / f"{rid}.json", {"id": rid, "traces": traces})
        info = {"id": rid, "name": name, "source": source, "made": _now(), "shown": True, "kind": kind,
                "traces": [{"name": t["name"], "step": t.get("step"), "points": len(t["f"])} for t in traces] if kind == "ac" else
                          [{k: t.get(k) for k in ("name", "step", "points", "f0", "dbv", "thd", "thdPct", "cycles")} for t in traces]}
        self.data.setdefault("references", []).append(info)
        self.save()
        return info

    def reference(self, rid: str) -> dict:
        info = next((r for r in self.references if r["id"] == rid), None)
        p = self._file("refs", rid, "json")
        if info is None or not p.exists():
            raise KeyError(rid)
        with open(p, encoding="utf-8") as f:
            return dict(info, traces=json.load(f)["traces"])

    def update_reference(self, rid: str, **fields) -> dict:
        info = next((r for r in self.references if r["id"] == rid), None)
        if info is None:
            raise KeyError(rid)
        info.update(fields)
        self.save()
        return info

    def delete_reference(self, rid: str) -> None:
        if not any(r["id"] == rid for r in self.references):
            raise KeyError(rid)
        p = self._file("refs", rid, "json", True)
        self.data["references"] = [r for r in self.references if r["id"] != rid]
        if p.exists():
            p.unlink()
        self.save()

    @property
    def trash(self) -> List[dict]:
        return self.data.get("trash", [])

    def restore_run(self, rid: str) -> dict:
        """Out of the trash, back where it was among the runs (in order of its number)."""
        entry = next((r for r in self.trash if r["id"] == rid), None)
        if entry is None:
            raise KeyError(rid)
        for p, to in [(self._file("trash", rid, ext, True), self._file("runs", rid, ext, True)) for ext in ("json", "npz")]:
            if p.exists():
                p.replace(to)
        self.data["trash"] = [r for r in self.trash if r["id"] != rid]
        info = {k: v for k, v in entry.items() if k != "deletedAt"}
        self.data["runs"].append(info)
        self.data["runs"].sort(key=lambda r: int(r["id"][1:]))
        self._mark_recipe_steps(rid, False)
        self.save()
        return info

    def empty_trash(self) -> int:
        """Delete what's in the trash for good. Nothing at all where one of its files would be outside the project."""
        n = len(self.trash)
        for p in [self._file("trash", entry["id"], ext, True) for entry in self.trash for ext in ("json", "npz")]:
            if p.exists():
                p.unlink()
        self.data["trash"] = []
        self.save()
        return n

    def reports_dir(self) -> Path:
        d = self.path / "reports"
        d.mkdir(exist_ok=True)
        return d


def _listed_verdict(verdict: Optional[dict], settings: dict) -> Optional[bool]:
    """A run's pass or fail as the runs list keeps it: only a verdict in force (graded with limits on), else None. The
    run's record keeps its verdict as graded."""
    from . import limits as LM
    return verdict.get("pass") if LM.in_force(verdict, (settings or {}).get("limits")) else None


def _listed_part(verdict: Optional[dict], settings: dict) -> dict:
    """{passOn: the channels a pass covers} where a verdict in force passes some channels only (IMD, Crosstalk: one
    whose range straddles the limit isn't graded, the verdict's unsure), so its card says "PASS on R"; else {}."""
    from . import limits as LM
    from .engine import partly_graded
    part = partly_graded(verdict) if LM.in_force(verdict, (settings or {}).get("limits")) else None
    return {"passOn": part[0]} if part else {}


def _limits_on(verdict: Optional[dict], settings: dict) -> bool:
    """Whether limits were on when the run was graded: the verdict says, or the run's own settings, on where neither
    says (limits.in_force's rule, the one rule for an older record everywhere)."""
    from . import limits as LM
    return LM.in_force(verdict if isinstance(verdict, dict) else {}, (settings or {}).get("limits"))


def _wiring_text(settings: dict) -> str:
    p = settings.get("path") or {}
    mode = p.get("mode", "")
    if mode == "Mixed":
        mode = f"out {p.get('out', '').lower()}, in {p.get('in', '').lower()}"
    else:
        mode = mode.lower()
    chan = {"Left": "left only", "Right": "right only", "Both": "stereo"}.get(p.get("chan", ""), "")
    if (settings.get("session") or {}).get("dut") == "jig":
        chan = ""                                      # (a part on the impedance jig: no channel named)
    pad = float(p.get("pad") or 0.0) if (settings.get("session") or {}).get("dut") != "jig" else 0.0
    return f"{mode}, {chan}".strip(", ") + (f", through a {pad:g} dB attenuator" if pad > 0 else "")


class Store:
    def __init__(self, root: Optional[Path] = None, config_dir: Optional[Path] = None, trash: Optional[Path] = None):
        self.root = Path(root) if root else DEFAULT_ROOT
        self.trash = Path(trash) if trash else None                    # None: this computer's Trash (to_trash)
        self.root.mkdir(parents=True, exist_ok=True)
        self.config_dir = Path(config_dir) if config_dir else None     # None: recent list and preferences in memory
        self._mem: Dict[str, object] = {"recent": [], "prefs": dict(DEFAULT_PREFS), "templates": {}, "presets": {}, "recipes": {}, "baselines": {}, "parts": {}}
        # the recipe folder: the user's recipes, one file each, beside read-only copies of the built-in ones (None: in memory)
        self.recipe_dir: Optional[Path] = self.config_dir / RECIPE_FOLDER if self.config_dir else None
        self._recipe_cache: Dict[str, tuple] = {}       # file name -> (_recipe_seen, what it was read as)
        self._seen_at: Optional[tuple] = None           # who_is_at's last look: (what the files were, what it read)
        self._mem_rev = 0                               # in memory: counts the changes to the user's recipes
        self.recipe_sync = self.sync_recipes()
        self.prefs_mended = self._mend_prefs()[0] or self._odd_prefs()      # what was done about preferences that can't be read, for the log

    # -- projects -----------------------------------------------------------------------------------------------------
    def default_location(self, name: str) -> Path:
        return self.root / project_folder_name(name)

    @staticmethod
    def _place(location, name: str, root: Path) -> Path:
        path = Path(location).expanduser().absolute() if location else root / project_folder_name(name)      # kept whole: a relative one breaks from elsewhere
        if path.suffix != PROJECT_EXT:
            path = path.with_name(path.name + PROJECT_EXT)
        if path.exists():
            raise ProjectExists(f"There is already something at {path}: choose another name or place.")
        return path

    def new_project(self, name: str, settings: dict, location=None, beside: Optional[dict] = None) -> Session:
        """A new project's folder and file. `beside`: what its file holds beside its settings from the start."""
        path = self._place(location, name, self.root)
        (path / "runs").mkdir(parents=True)
        settings = copy.deepcopy(settings)
        settings["session"]["name"] = name
        data = {"version": SESSION_VERSION, "created": _now(), "createdUtc": _now_utc(), "settings": settings, "runs": [],
                "runCount": 0, "log": [], "logCount": 0, **copy.deepcopy(beside or {})}
        s = Session(path, data)
        s.hold()
        s.log("project", "Project created")
        self.remember(s)
        return s

    def open_project(self, path) -> Session:
        """The project at `path`, held in use by this process (a script that would add runs to it can tell) and read
        again under the hold. ProjectInUse when another running process holds it. A folder that takes no lock file
        is opened unheld, as before."""
        s = read_project(path)
        for _ in range(2):                             # a second try: whoever held it may have let go since the first
            if s.hold():
                s.reread()
                break
            if project_in_use(s.path):
                raise ProjectInUse(f"The project at {s.path} is in use by another running process (another Timbrescope, "
                                   "or a command saving a run in it): close it there, or wait for the command to end, "
                                   "then open it here.")
        if not s.path.is_dir():                        # moved to the Trash by another process since it was read
            raise KeyError(str(s.path))
        self.remember(s)
        return s

    def save_as(self, sess: Session, location, name: str, include_runs: bool = True) -> Session:
        """A copy of the project, to continue in: with its runs and reports, or (include_runs False) its settings and
        fields alone, a template for the next unit of the same design. The original is left as it was."""
        dest = self._place(location, name, self.root)
        data = copy.deepcopy(sess.data)
        data["settings"]["session"]["name"] = name
        data.update(created=_now(), createdUtc=_now_utc())
        if include_runs:
            shutil.copytree(sess.path, dest)
            for old in (dest / LEGACY_FILE, dest / PROJECT_FILE):
                if old.exists():
                    old.unlink()
        else:
            (dest / "runs").mkdir(parents=True)
            # a template starts with an empty trash too, and no recipe runs (their steps would name this copy's own runs);
            # the levels each recipe is to run at (recipeLevels) are settings, and stay
            data.update(runs=[], runCount=0, log=[], logCount=0, trash=[], recipeRuns=[], recipeRunCount=0)
            data.pop("jobCount", None)
            # the reference curves (LTspice: the design's, not this unit's) go with their index, their files too; one
            # whose file is gone isn't listed (it couldn't be drawn)
            if (sess.path / "refs").is_dir():
                shutil.copytree(sess.path / "refs", dest / "refs")
            data["references"] = [r for r in data.get("references") or [] if (dest / "refs" / f"{r.get('id')}.json").exists()]
        new = Session(dest, data)
        new.hold()
        new.log("project", f"Saved as a copy of {sess.name} ({sess.path})" + ("" if include_runs else ", without its runs"))
        self.remember(new)
        return new

    @contextlib.contextmanager
    def held_to_delete(self, path, who: Optional[str] = None, held: Optional[Session] = None):
        """The project at `path`, checked and held in use by this process for as long as the block lasts, so that no other
        process opens it between the check and the move: a folder, not a link, whose project file is its own, not a link
        either, one that opening would take and this app's (is_this_apps), with no other project anywhere inside it, open
        nowhere (but in `held`, the session it is open in here), and, with `who`, the project of that identity still.
        NotDeletable otherwise."""
        path = Path(path)
        if path.is_symlink() or not path.is_dir():
            raise NotDeletable("not_a_project", "it is a link to another folder" if path.is_symlink() else "its folder is not there")

        def read(fn):
            try:
                got = fn()
            except (KeyError, NotAProject):
                raise NotDeletable("not_a_project", "its folder does not contain a project") from None
            except SessionUnreadable:
                raise NotDeletable("not_a_project", "this version can't read its project file. You can delete its folder in the Finder") from None
            s = got or sess
            if (path / s.file).is_symlink():
                raise NotDeletable("not_a_project", "its project file is a link to another file")
            if not is_this_apps(path, s.data):
                raise NotDeletable("not_a_project", "its project file was not made by this app. You can delete its folder in the Finder")
            return s
        sess = read(lambda: read_project(path))        # (before the hold: nothing is put in a folder that is no project)
        if held is None and project_in_use(path):
            raise NotDeletable("project_in_use", "it is open in another running program")
        if not sess.hold():
            raise NotDeletable("project_in_use", "it is open in another running program") if project_in_use(path) else \
                NotDeletable("not_deleted", "its folder can't be written to")
        try:
            read(sess.reread)                          # (what is there now, the hold taken)
            if who is not None and who != self.identity(path):
                raise NotDeletable("project_changed", "its folder now contains a different project")
            inside = self._project_inside(path)
            if inside is not None:
                raise NotDeletable("holds_a_project", f"another project, {inside.stem}, is inside its folder")
            yield sess
        finally:
            sess.release()

    def _project_inside(self, path: Path) -> Optional[Path]:
        """A project's folder somewhere inside `path`, or None: each folder in it asked as opening asks (a volume that ignores
        case finds Project.json too). One whose project file is a link holds no project of its own. NotDeletable where a
        folder of it can't be looked into."""
        def unread(e: OSError):
            raise NotDeletable("not_deleted", f"{Path(e.filename or path).name} in its folder can't be read")
        for d, _, _ in os.walk(path, onerror=unread):
            p = Path(d)
            try:
                if p != path and not _project_file(p).is_symlink() and self.describe(p) is not None:
                    return p
            except OSError as e:
                unread(e)
        return None

    @staticmethod
    def identity(path) -> Optional[str]:
        """The identity (identity()) of the project at `path`; None where none can be read."""
        p = Path(path)
        try:
            with open(_project_file(p), encoding="utf-8") as fh:
                return identity(json.load(fh), p.stat())
        except (OSError, ValueError, AttributeError):
            return None

    def delete_project(self, path) -> None:
        """A project's folder, runs and all, moved to the Trash and taken off the recent list: what is checked and held
        first is held_to_delete's. OSError where it can't be moved. Once it is moved it is deleted, whether or not the
        recent list could be written (its folder gone, the project is not listed)."""
        to_trash(path, self.trash)
        try:
            self.forget(str(path))
        except OSError:
            pass

    def known_projects(self) -> List[dict]:
        """Every project the app knows, the one opened last first: those in the projects folder, and any other on the recent
        list whose folder is there. As describe() gives each, `opened` from the recent list where it is on it."""
        def at(x) -> str:
            try:
                return str(Path(x).resolve())
            except OSError:
                return str(x)
        out, place = {at(e["path"]): e for e in self.list_projects()}, {}
        for i, r in enumerate(self.recent()):
            k = at(r["path"])
            place[k] = -i                              # (opened within one second: as the recent list has them)
            e = out.get(k) or (self.describe(Path(r["path"])) if r["exists"] else None)
            if e:
                out[k] = dict(e, opened=r.get("opened") or e.get("opened"))
        order = sorted(out, key=lambda k: (str(out[k].get("opened") or out[k].get("created") or ""), place.get(k, -RECENT_MAX)), reverse=True)
        return [out[k] for k in order]

    def describe(self, p: Path) -> Optional[dict]:
        """What the welcome screen shows of a project folder, or None for a folder that isn't one, a file of another
        program's named like a project's in it or not (is_this_apps). `who`: its identity; None where its file can't be read."""
        f = _project_file(p)
        if not f.exists():
            return None
        try:
            with open(f, encoding="utf-8") as fh:
                d = json.load(fh)
            who = identity(d, p.stat()) if isinstance(d, dict) else None
        except (OSError, ValueError):                  # listed, not hidden: the folder is still there
            return {"id": p.name, "path": str(p), "name": p.stem, "who": None, "created": None, "opened": None, "runs": 0, "error": "The project file cannot be read."}
        if not is_this_apps(p, d):
            return None
        why, newer = None, False
        try:
            newer = isinstance(d, dict) and _newer(d)
            check_project(d)
        except NotAProject:
            return None
        except SessionUnreadable:
            why = f"written by a newer version of the app (format {d['version']})" if newer else "The project file was changed or damaged."
        # when it was last opened, by its own log: the last line that says so, else its last line of any kind
        log = d.get("log") if isinstance(d.get("log"), list) else []
        log = [e for e in log if isinstance(e, dict)]
        opened = next((e.get("at") for e in reversed(log) if e.get("kind") == "project" and e.get("text") in ("Opened", "Project created")), None)
        entry = {"id": p.name, "path": str(p), "name": _project_name(d, p.stem), "who": who,
                 "created": d.get("created"), "opened": opened or (log[-1].get("at") if log else None),
                 "runs": len(d["runs"]) if isinstance(d.get("runs"), list) else 0}
        if why:
            entry["error"] = why
        return entry

    def list_projects(self) -> List[dict]:
        """The projects in the projects folder, newest first."""
        out = [self.describe(p) for p in self.root.iterdir() if p.is_dir()]
        return sorted((e for e in out if e), key=lambda e: e.get("created") or "", reverse=True)

    # -- recent projects and preferences -------------------------------------------------------------------------------
    def _read(self, key: str):
        if self.config_dir is None:
            return copy.deepcopy(self._mem[key])
        f = self.config_dir / f"{key}.json"
        try:
            with open(f, encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, json.JSONDecodeError):
            return copy.deepcopy(self._mem[key])

    def _write(self, key: str, value) -> None:
        if self.config_dir is None:
            self._mem[key] = copy.deepcopy(value)
            return
        self.config_dir.mkdir(parents=True, exist_ok=True)
        _dump(self.config_dir / f"{key}.json", value)

    # -- templates: named setups to start a project from ---------------------------------------------------------------
    def templates(self) -> Dict[str, dict]:
        t = self._read("templates")
        return t if isinstance(t, dict) else {}

    def save_template(self, name: str, setup: dict) -> None:
        t = self.templates()
        t[name] = setup
        self._write("templates", t)

    def delete_template(self, name: str) -> None:
        t = self.templates()
        if name not in t:
            raise KeyError(name)
        del t[name]
        self._write("templates", t)

    # -- runs between projects -----------------------------------------------------------------------------------------
    def export_runs(self, sess: "Session", run_ids: List[str], dest: Path, app_version: str = "",
                    serials: Optional[Sequence[str]] = None) -> Path:
        """The named runs, records and recordings, as one zip another project can import from (serials: write_runs)."""
        return self.write_runs(self.take_runs(sess, run_ids, app_version), dest, serials)

    def take_runs(self, sess: "Session", run_ids: List[str], app_version: str = "",
                  read: bool = True) -> Tuple[dict, List["_Taken"]]:
        """The named runs as export_runs archives them, taken while the project is held still (_Taken); write_runs
        writes them. read=False: the records only listed, to be read later (read_taken)."""
        import zipfile
        infos = {r["id"]: r for r in sess.runs}
        manifest = {"format": RUNS_FORMAT, "version": 1, "app": app_version, "made": _now(), "from": sess.name,
                    "runs": copy.deepcopy([infos[r] for r in run_ids])}
        files = []
        for rid in run_ids:
            for ext in ("json", "npz"):
                p = sess.path / "runs" / f"{rid}.{ext}"
                info = zipfile.ZipInfo.from_file(p, f"runs/{rid}.{ext}")
                if ext == "npz":
                    files.append(_Taken(p, info, None))
                else:
                    files.append(_Taken(p, info, p.read_bytes()) if read else _Taken(p, info, None, _file_seen(p.stat())))
        return manifest, files

    @staticmethod
    def write_runs(taken: Tuple[dict, List["_Taken"]], dest: Path, serials: Optional[Sequence[str]] = None,
                   place: Callable = contextlib.nullcontext) -> Path:
        """The archive of runs take_runs took, written to dest (named .qa403runs.zip unless it ends in .zip). serials:
        None, the analyzer's serial goes as the runs keep it; else it is left out (_put_shared, with these and those
        the runs record)."""
        import zipfile
        dest = Path(dest)
        if not dest.name.lower().endswith(".zip"):
            dest = dest.with_name(dest.name + ".qa403runs.zip")
        manifest, files = taken
        if serials is not None:
            serials = _archive_serials(files, serials)

        def write(f):                                  # written beside dest and moved into place (_replace_with): two
            with zipfile.ZipFile(f, "w", zipfile.ZIP_DEFLATED) as z:    # archives to one place never write over each other
                shown = _shared_json(manifest) if serials is None else _unserialed(_shared_json(manifest), serials)
                z.writestr("runs.json", json.dumps(shown, default=_json_default, ensure_ascii=False, indent=1))
                for t in files:
                    _put_shared(z, t.path, t.info.filename, t.raw, t.info, serials=serials)
        _replace_with(dest, write, place)
        return dest

    def runs_source(self, src: Path) -> "RunsSource":
        return RunsSource(Path(src))

    # -- presets: named settings of one measurement, kept with the app ---------------------------------------------------
    def presets(self) -> Dict[str, dict]:
        """Every measurement's saved setups, each one's settings under today's keys (settings.renamed_group: a setup an
        earlier version saved is read in, its file not rewritten until the setups are saved)."""
        t = self._read("presets")
        if not isinstance(t, dict):
            return {}
        return {m: ({n: (dict(p, settings=ST.renamed_group(m, p["settings"])) if isinstance(p, dict) and isinstance(p.get("settings"), dict) else p)
                     for n, p in ps.items()} if isinstance(ps, dict) else ps) for m, ps in t.items()}

    def save_presets(self, presets: Dict[str, dict]) -> None:
        self._write("presets", presets)

    # -- recipes: one file each in the recipe folder, kept with the app, for every project --------------------------------
    @staticmethod
    def _marked(p: Path) -> bool:
        """Whether a file in the recipe folder carries the built-in marker ("builtin": true), read as JSON. A file that
        isn't JSON any more (a copy edited by hand and broken) counts as unmarked, so the app never writes over or
        removes it: it is moved aside if it stands in a built-in recipe's way, and listed as unreadable."""
        try:
            d = json.loads(p.read_bytes().decode("utf-8"))
        except (OSError, UnicodeDecodeError, ValueError, RecursionError):
            return False
        return isinstance(d, dict) and d.get("builtin") is True

    @staticmethod
    def _write_file(p: Path, data: bytes, mode: int) -> None:
        _replace_with(p, lambda f: f.write(data))
        os.chmod(p, mode)

    def sync_recipes(self) -> dict:
        """At every start: the recipe folder made, the old recipes.json moved into it once, a file of the user's in the
        way of a built-in recipe moved aside, the built-in recipes written into it read-only (with the marker), and those
        this version no longer ships removed (only files the app itself put there, by its own list). Reports what it
        did: {migrated: [[old id, new id]], migratedTo, moved: [[old, new]], rewritten: [id], removed: [id], errors}.
        Nothing without the marker is ever deleted or overwritten; a marked copy whose bytes already match is only made
        read-only again if its mode was changed (deliberate: the app owns those files); the built-in recipes are served
        from the package whatever happens here."""
        rep: dict = {"migrated": [], "migratedTo": None, "moved": [], "rewritten": [], "removed": [], "errors": []}
        d = self.recipe_dir
        if d is None:
            return rep
        try:
            d.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            rep["errors"].append(f"The sequence folder {d} can't be made: {e}")
            return rep
        try:
            self._migrate_recipes(rep)
        except OSError as e:
            rep["errors"].append(f"recipes.json couldn't be moved into the sequence folder: {e}")
        ids = canned.ids()
        for rid in ids:                                    # a file of the user's where a built-in recipe goes: moved aside
            p = d / f"{rid}.json"
            try:
                if p.exists() and not self._marked(p):
                    k = 2
                    while (d / f"{rid}-{k}.json").exists():
                        k += 1
                    os.rename(p, d / f"{rid}-{k}.json")
                    rep["moved"].append([p.name, f"{rid}-{k}.json"])
            except OSError as e:
                rep["errors"].append(f"{p.name} couldn't be moved aside for the built-in sequence of that name: {e}")
        for rid in ids:                                    # the built-in recipes, as this version ships them
            p = d / f"{rid}.json"
            try:
                new = canned.raw_bytes(rid)
                if p.exists():
                    if not self._marked(p):
                        rep["errors"].append(f"{p.name} isn't the built-in sequence's (it has no marker): left as it is")
                        continue
                    if p.read_bytes() == new:
                        if (p.stat().st_mode & 0o777) != 0o444:
                            os.chmod(p, 0o444)
                        continue
                    rep["rewritten"].append(rid)
                self._write_file(p, new, 0o444)
            except OSError as e:
                rep["errors"].append(f"The built-in sequence {rid}.json couldn't be written into the sequence folder: {e}")
        listed = d / BUILTIN_LIST
        try:
            if listed.exists():                            # those it put there that this version no longer ships
                for rid in [x.strip() for x in listed.read_text(encoding="utf-8").splitlines()]:
                    p = d / f"{rid}.json"
                    if rid and RC.ID_RE.match(rid) and rid not in ids and p.exists() and self._marked(p):
                        p.unlink()
                        rep["removed"].append(rid)
            self._write_file(listed, "".join(f"{rid}\n" for rid in ids).encode("utf-8"), 0o644)
        except OSError as e:
            rep["errors"].append(f"The list of the built-in sequences in the sequence folder couldn't be saved: {e}")
        return rep

    def _migrate_recipes(self, rep: dict) -> None:
        """The user's recipes of earlier versions, kept as one file ({id: recipe}, ~/.timbrescope/recipes.json): each
        written into the recipe folder as a file of its own, then the old file renamed recipes.json.migrated. Nothing
        is deleted; a file that can't be read is left where it is."""
        old = self.config_dir / "recipes.json"
        if not old.exists():
            return
        try:
            data = json.loads(old.read_text(encoding="utf-8"))
        except RecursionError:
            rep["errors"].append("recipes.json can't be read: it is nested too deeply (left as it is)")
            return
        except (OSError, UnicodeDecodeError, ValueError) as e:
            rep["errors"].append(f"recipes.json can't be read: {e} (left as it is)")
            return
        if not isinstance(data, dict):
            rep["errors"].append("recipes.json can't be read: it isn't an object of sequences (left as it is)")
            return
        d = self.recipe_dir
        canned_ids = set(canned.ids()) | {r["id"] for r in RC.PLANNED}
        for rid in sorted(data):
            rec = data[rid]
            if not isinstance(rec, dict):
                rep["errors"].append(f"recipes.json: {rid!r} isn't a sequence: left out")
                continue
            body = {"format": canned.FORMAT, "version": canned.VERSION}
            body.update({k: v for k, v in rec.items() if k not in ("format", "version", "builtin", "id", "kind", "order", "file")})
            text = canned.dumps(body).encode("utf-8")
            same = [p.stem for p in sorted(d.glob("*.json")) if p.is_file() and p.read_bytes() == text]
            if same:                                       # written by an earlier start that didn't finish: not again
                continue
            if RC.ID_RE.match(str(rid)) and rid not in canned_ids and not (d / f"{rid}.json").exists():
                new = str(rid)
            else:
                new = RC.slug(rec.get("name") or rid, canned_ids | {p.stem for p in d.glob("*.json")})
            self._write_file(d / f"{new}.json", text, 0o644)
            rep["migrated"].append([str(rid), new])
        dest, k = self.config_dir / "recipes.json.migrated", 2
        while dest.exists():
            dest, k = self.config_dir / f"recipes.json.migrated.{k}", k + 1
        os.rename(old, dest)
        rep["migratedTo"] = dest.name

    @staticmethod
    def _read_recipe_file(p: Path, canned_ids: set) -> tuple:
        """("builtin", None) for a built-in recipe's copy, ("user", content) for one of the user's, ("bad", why)."""
        try:
            if p.stat().st_size > RECIPE_MAX:
                return ("bad", "it is over 1 MB: not a sequence")
            d = jsonin.loads(p.read_text(encoding="utf-8"))
        except RecursionError:
            return ("bad", NESTED_WORDS)
        except jsonin.TwiceError as e:
            return ("bad", f"{e}")
        except (OSError, UnicodeDecodeError, ValueError) as e:
            return ("bad", f"it isn't JSON ({e})")
        if not isinstance(d, dict):
            return ("bad", "it isn't a sequence: a sequence file holds one object")
        try:
            RC.sound(d)                                # NaN, Infinity or nested too deep: nothing below could copy or send it
        except RC.RecipeError as e:
            return ("bad", str(e))
        if d.get("format", canned.FORMAT) != canned.FORMAT:
            return ("bad", f"it isn't a sequence file (format {d.get('format')!r})")
        v = d.get("version", canned.VERSION)
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return ("bad", "its version isn't a number")
        if v > canned.VERSION:
            return ("bad", f"written by a newer version of the app (sequence file version {v:g})")
        stem = p.name[:-len(".json")]
        if d.get("builtin") is True:
            return ("builtin", None) if stem in canned_ids else ("bad", MARKER_WORDS)
        if not RC.ID_RE.match(stem):
            return ("bad", "its name isn't a sequence's id: letters, digits, - and _ only (80 at most), then .json")
        if stem in canned_ids:
            return ("bad", "a built-in sequence has that file name: rename the file to read it as one of yours")
        return ("user", d)

    def user_recipes(self) -> Tuple[Dict[str, dict], List[dict]]:
        """The user's recipes, {id: the file's content}, and the files in the folder that can't be read as one,
        [{file, error}]. Files carrying the built-in marker are never read as the user's (the built-in recipes come
        from the package). A file is parsed again only when it changed."""
        if self.recipe_dir is None:
            return copy.deepcopy(self._mem["recipes"]), []
        canned_ids = set(canned.ids()) | {r["id"] for r in RC.PLANNED}
        own: Dict[str, dict] = {}
        bad: List[dict] = []
        seen = set()
        try:
            entries = sorted(os.scandir(self.recipe_dir), key=lambda e: e.name)
        except OSError as e:
            why = (e.strerror or str(e)).strip()
            return {}, [{"file": str(self.recipe_dir), "error": f"the sequence folder can't be read ({why[:1].lower() + why[1:]})"}]
        for e in entries:
            if e.name.startswith(".") or not e.name.endswith(".json"):
                continue
            try:
                if not e.is_file():
                    if e.is_symlink():                     # a link to a file that has gone: listed, so it can be seen and removed
                        bad.append({"file": e.name, "error": DANGLING_WORDS})
                    continue
                st = e.stat()
            except OSError as x:                           # a link that can't be followed (one that leads back to itself)
                if e.is_symlink():
                    bad.append({"file": e.name, "error": f"it is a link that can't be followed ({x.strerror or x})"})
                continue
            key = _recipe_seen(e.name, st)
            hit = self._recipe_cache.get(e.name)
            if hit is None or hit[0] != key:
                try:
                    read = self._read_recipe_file(Path(e.path), canned_ids)
                except Exception as x:                     # noqa: BLE001  (one file, whatever is wrong with it, never stops the listing)
                    read = ("bad", f"it can't be read as a sequence ({type(x).__name__}: {x})")
                hit = (key, read)
                self._recipe_cache[e.name] = hit
            seen.add(e.name)
            what, val = hit[1]
            if what == "user":
                own[e.name[:-len(".json")]] = copy.deepcopy(val)
            elif what == "bad":
                bad.append({"file": e.name, "error": val})
        for name in [n for n in self._recipe_cache if n not in seen]:
            del self._recipe_cache[name]
        return own, bad

    def recipes(self) -> Dict[str, dict]:
        """The user's recipes: {id: the file's content}."""
        return self.user_recipes()[0]

    def recipes_stamp(self):
        """Something that changes whenever the user's recipes may have: each file's name, time and size, or a count of
        the changes made in memory. A file that can't be looked at (a link to nothing) is in it as its name and why, and
        a folder that can't be read as why: the stamp stays the same for as long as they stay as they are, so a listing
        isn't worked out again, and the window woken, at every look."""
        if self.recipe_dir is None:
            return ("memory", self._mem_rev)
        try:
            out = []
            for e in os.scandir(self.recipe_dir):
                if e.name.endswith(".json") and not e.name.startswith("."):
                    try:
                        st = e.stat()
                        out.append(_recipe_seen(e.name, st))
                    except OSError as x:
                        out.append((e.name, -1, x.errno or 0))
            return tuple(sorted(out))
        except OSError as x:
            return ("folder unreadable", x.errno or 0)

    def save_user_recipe(self, rid: str, stored: dict, through: bool = False) -> None:
        """Write one of the user's recipes as <id>.json (in its place, if a file of that name is there: the caller has
        asked first). Never a built-in recipe's id. `through`: the file there is listed as one of the user's recipes;
        if it is a link to a file elsewhere, that file takes the recipe, keeping its mode, and the link stays. Any other
        link (to nothing, to a file that isn't read as a recipe, to a built-in recipe's marked copy) is replaced by a
        file of its own, as any unreadable file in the way, and what it pointed to is left as it was. OSError when the
        file can't be written."""
        if not RC.ID_RE.match(str(rid)) or rid in set(canned.ids()):
            raise KeyError(rid)
        if self.recipe_dir is None:
            self._mem["recipes"][rid] = copy.deepcopy(stored)
            self._mem_rev += 1
            return
        self.recipe_dir.mkdir(parents=True, exist_ok=True)
        self._recipe_cache.pop(f"{rid}.json", None)
        p = self.recipe_dir / f"{rid}.json"
        data = canned.dumps(stored).encode("utf-8")
        if through and p.is_symlink() and p.is_file():
            target = Path(os.path.realpath(p))       # written through, the link kept (and the file's mode)
            try:
                self._write_file(target, data, target.stat().st_mode & 0o777)
            except PermissionError:                  # its folder takes no file beside it: the file itself is written over
                with open(target, "r+b") as f:
                    f.write(data)
                    f.truncate()
            return
        self._write_file(p, data, 0o644)

    def delete_user_recipe(self, rid: str) -> None:
        """Delete one of the user's recipe files (never one carrying the built-in marker): KeyError if there is none."""
        if self.recipe_dir is None:
            if rid not in self._mem["recipes"]:
                raise KeyError(rid)
            del self._mem["recipes"][rid]
            self._mem_rev += 1
            return
        p = self.recipe_dir / f"{rid}.json"
        if not RC.ID_RE.match(str(rid)) or not p.is_file() or self._marked(p):
            raise KeyError(rid)
        p.unlink()
        self._recipe_cache.pop(p.name, None)

    def parts(self) -> dict:
        """The bench's own parts, kept with the app: {"loads": [{name, ohms, watts}], "dividers": [{name, db, maxV}]}."""
        t = self._read("parts")
        t = t if isinstance(t, dict) else {}
        return {"loads": list(t.get("loads") or []), "dividers": list(t.get("dividers") or [])}

    def save_parts(self, parts: dict) -> None:
        self._write("parts", parts)

    def baselines(self) -> Dict[str, dict]:
        """The analyzers' own readings, kept by "Analyzer baseline": {serial: {"rate|wiring": baseline}}."""
        t = self._read("baselines")
        return t if isinstance(t, dict) else {}

    def save_baselines(self, baselines: Dict[str, dict]) -> None:
        self._write("baselines", baselines)

    # -- a whole project as one file -------------------------------------------------------------------------------------
    def export_project(self, sess: "Session", dest: Path, serials: Optional[Sequence[str]] = None) -> Path:
        """The project's folder, runs, trash and reports, as a zip whose one top folder is the project's: not a
        diagnostics bundle the program wrote into its reports (DIAGNOSTICS_FILE), and each kept capture without the
        folder an earlier test-file run named (_shared_capture). serials: write_project."""
        return self.write_project(self.take_project(sess), dest, serials)

    def take_project(self, sess: "Session", read: bool = True) -> List["_Taken"]:
        """The project's files as export_project archives them, taken while the project is held still (_Taken): the
        project file written first, so the log lines not yet in it go with it; write_project writes them. read=False:
        only the project file read, the others listed to be read later (read_taken)."""
        import zipfile
        sess.flush()                                   # the log lines not yet written go with it
        reports = sess.path / "reports"
        files = []
        diagnostics = sess.path / "diagnostics"
        for p in sorted(sess.path.rglob("*")):
            if p.parent == reports and DIAGNOSTICS_FILE.fullmatch(p.name):
                continue
            if diagnostics in p.parents:
                continue                               # this computer's own evidence (failed plays' records): never shared
            if p.is_file() and p.name != IN_USE_FILE:
                info = zipfile.ZipInfo.from_file(p, Path(sess.path.name) / p.relative_to(sess.path))
                if p.suffix == ".npz":
                    files.append(_Taken(p, info, None))
                elif read or p == sess.path / sess.file:
                    files.append(_Taken(p, info, p.read_bytes()))
                else:
                    files.append(_Taken(p, info, None, _file_seen(p.stat())))
        return files

    @staticmethod
    def write_project(files: List["_Taken"], dest: Path, serials: Optional[Sequence[str]] = None,
                      place: Callable = contextlib.nullcontext) -> Path:
        """The project's archive of what take_project took, written to dest (named .zip if it isn't). serials: None,
        the analyzer's serial goes as the project keeps it; else it is left out (_put_shared, with these and those the
        project records), and so are the reports, which name the analyzer by its serial in a form not rewritten here
        (a PDF)."""
        import zipfile
        dest = Path(dest)
        if dest.suffix.lower() != ".zip":
            dest = dest.with_name(dest.name + ".zip")
        logins = _project_logins(files)
        if serials is not None:
            serials = _archive_serials(files, serials)

        def write(f):                                  # beside dest and moved into place, as write_runs
            with zipfile.ZipFile(f, "w", zipfile.ZIP_DEFLATED) as z:
                for t in files:
                    if serials is not None and Path(t.info.filename).parts[1:2] == ("reports",):
                        continue
                    _put_shared(z, t.path, t.info.filename, t.raw, t.info, logins, serials)
        _replace_with(dest, write, place)
        return dest

    def import_project(self, src: Path, folder: Optional[Path] = None) -> Path:
        """unpack_project's, its folder alone."""
        return self.unpack_project(src, folder)[0]

    def unpack_project(self, src: Path, folder: Optional[Path] = None) -> Tuple[Path, tuple]:
        """A project zip unpacked into the projects folder (or `folder`), under a name of its own if that one is taken: its
        folder, and which folder that is (take_back). It is unpacked beside its place, in a folder of its own, checked there
        as opening checks it, and only then moved: an archive that is no project (ValueError) leaves nothing."""
        import zipfile
        src, base = Path(src), Path(folder) if folder else self.root
        with zipfile.ZipFile(src) as z:
            names = [n for n in z.namelist() if n and not n.endswith("/")]
            tops = {n.split("/")[0] for n in names}
            for n in names:                            # nothing may land outside the folder it unpacks into
                if n.startswith("/") or ".." in Path(n).parts:
                    raise ValueError(f"the archive holds an unsafe path: {n}")
            top = tops.pop() if len(tops) == 1 else ""
            if top in ("", ".") or not any(f"{top}/{f}" in names for f in (PROJECT_FILE, LEGACY_FILE)):
                raise ValueError("not a project archive: it should hold one project folder (Name.qa403) with its project file")
            new = [d for d in (base, *base.parents) if not d.exists()]      # (the folders made for it: gone again if it fails)
            base.mkdir(parents=True, exist_ok=True)
            tmp = Path(tempfile.mkdtemp(prefix=".import-", dir=base))
            try:
                got = tmp / top
                for n in names:
                    out = got / Path(n).relative_to(top)
                    out.parent.mkdir(parents=True, exist_ok=True)
                    with z.open(n) as fi, open(out, "wb") as fo:
                        shutil.copyfileobj(fi, fo)
                try:
                    read_project(got)
                except (KeyError, SessionUnreadable) as e:
                    raise ValueError(str(e).replace(f"The project at {got}", "the project in it")) from None
                dest, k = base / top, 2
                while os.path.lexists(dest):
                    dest = base / f"{Path(top).stem} ({k}){Path(top).suffix}"
                    k += 1
                st = got.stat()
                got.rename(dest)
            except BaseException:
                shutil.rmtree(tmp, ignore_errors=True)
                for d in new:
                    with contextlib.suppress(OSError):
                        d.rmdir()
                raise
            tmp.rmdir()
        return dest, (st.st_dev, st.st_ino)

    def take_back(self, dest: Path, made: tuple) -> None:
        """What unpack_project put at `dest` removed again, as it could not be opened, and off the recent list. Only that folder
        (`made`): another one there by now is left."""
        with contextlib.suppress(OSError):
            st = os.lstat(dest)
            if (st.st_dev, st.st_ino) == tuple(made):
                shutil.rmtree(dest, ignore_errors=True)
                self.forget(str(dest))

    def recent(self) -> List[dict]:
        """The projects opened most recently, up to ten, each saying whether it is still where it was."""
        out = []
        for e in self._read("recent") or []:
            out.append(dict(e, exists=self.is_project(e.get("path", ""))))
        return out

    @staticmethod
    def is_project(path) -> bool:
        """Whether a project's folder is there, with its project file in it. Not where its folder can't be looked into."""
        p = Path(path)
        try:
            return (p / PROJECT_FILE).exists() or (p / LEGACY_FILE).exists()
        except OSError:
            return False

    def who_is_at(self, path) -> Optional[dict]:
        """Which project is at `path`: {who (when it was made and the folder itself: the same for as long as it is that
        project in that folder, whatever is saved in it), name}; None where there is none, or it can't be read. The file is
        read again only where it has changed since the last look, so this may be asked at every state."""
        p = Path(path)
        f = p / PROJECT_FILE if (p / PROJECT_FILE).exists() else p / LEGACY_FILE
        try:
            d, st = p.stat(), f.stat()
            seen = (str(p), d.st_dev, d.st_ino, st.st_ino, st.st_mtime_ns, st.st_size)
            if self._seen_at is not None and self._seen_at[0] == seen:
                return dict(self._seen_at[1])
            with open(f, encoding="utf-8") as fh:
                data = json.load(fh)
            got = {"who": [data.get("created"), data.get("createdUtc"), d.st_dev, d.st_ino], "name": _project_name(data, p.stem)}
        except (OSError, ValueError, AttributeError):
            return None
        self._seen_at = (seen, got)
        return dict(got)

    def remember(self, sess: Session) -> None:
        lst = [e for e in (self._read("recent") or []) if e.get("path") != str(sess.path)]
        lst.insert(0, {"path": str(sess.path), "name": sess.name, "opened": _now()})
        self._write("recent", lst[:RECENT_MAX])

    def forget(self, path: str) -> bool:
        """Take a project off the recent list; nothing on disk is touched. The path as listed, or one that comes to the
        same place (a relative one taken from this process's working folder, as a project opened by it is kept). False:
        nothing on the list is there."""
        def where(x) -> str:
            try:
                return str(Path(x).expanduser().resolve())
            except (OSError, RuntimeError, ValueError):
                return str(x)
        path = str(path)
        lst = self._read("recent") or []
        if path.strip():
            at = where(path)
            keep = [e for e in lst if e.get("path") != path and where(e.get("path", "")) != at]
        else:
            keep = lst
        if len(keep) == len(lst):
            return False
        self._write("recent", keep)
        return True

    def _saved_prefs(self) -> Tuple[dict, str]:
        """The preferences as saved, and why they can't be used ("": they can, or nothing was saved). Then the one that lets GitHub be
        asked for a newer release is off: it may have been turned off."""
        if self.config_dir is None:
            return self._mem["prefs"], ""
        try:
            saved = json.loads((self.config_dir / "prefs.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}, ""
        except OSError as e:
            return {"checkForRelease": False}, e.strerror or str(e)
        except RecursionError:
            return {"checkForRelease": False}, "it is nested too deeply"
        except ValueError as e:                            # (no JSON, or not UTF-8)
            return {"checkForRelease": False}, f"it is damaged: {e}"
        try:
            json.dumps(saved, allow_nan=False)             # (the state could not be sent with it)
        except RecursionError:
            return {"checkForRelease": False}, "it is nested too deeply"
        except ValueError:
            return {"checkForRelease": False}, "it contains a number that is not finite"
        return (saved, "") if isinstance(saved, dict) else ({"checkForRelease": False}, "it contains no preferences")

    def _mend_prefs(self) -> Tuple[str, str]:
        """Preferences that can't be used are kept aside under a name of their own, never over another file, and the defaults take
        their place, with the question for a newer release off. What was done, for the log ("": nothing to do), and why the file
        was left as it is ("": it wasn't)."""
        why = self._saved_prefs()[1]
        if not why:
            return "", ""
        at, k = self.config_dir / "prefs.json", 2
        to = at.with_name("prefs.unreadable.json")
        while os.path.lexists(to):
            to, k = at.with_name(f"prefs.unreadable-{k}.json"), k + 1
        said = f"The preferences ({at.name}) can't be read: {why}. "
        left = said + "The file was not changed. The default preferences are used, and GitHub is not asked for a newer release."
        try:
            _replace_with(to, lambda f: f.write(at.read_bytes()))
        except OSError as e:
            return left, e.strerror or str(e)
        try:
            self._write("prefs", {**DEFAULT_PREFS, "checkForRelease": False})
        except OSError as e:
            with contextlib.suppress(OSError):         # (the copy: one too many does no harm)
                to.unlink()
            return left, e.strerror or str(e)
        return said + (f"The file was saved as {to.name}, and the default preferences are used. Check at startup is off until you turn "
                       "it on again."), ""

    def _odd_prefs(self) -> str:
        """The saved preferences whose value is of another type than their default's, for the log ("": none)."""
        odd = [k for k, v in self._saved_prefs()[0].items() if k in DEFAULT_PREFS and type(v) is not type(DEFAULT_PREFS[k])]
        return f"The preferences file (prefs.json) has a value of the wrong type for {', '.join(odd)}: " + ", ".join(
            f"{k} is off" if k == "checkForRelease" else f"{k} is at its default" for k in odd) + "." if odd else ""

    def prefs(self) -> dict:
        def fit(k, v):
            """A value of another type, or a choice that this version doesn't know: the default, as the window shows it. Only the
            question for a newer release is off then: it may have been turned off."""
            if type(v) is not type(DEFAULT_PREFS.get(k, v)):
                return False if k == "checkForRelease" else DEFAULT_PREFS[k]
            return DEFAULT_PREFS[k] if k in PREF_CHOICES and v not in PREF_CHOICES[k] else v
        return {k: fit(k, v) for k, v in {**DEFAULT_PREFS, **self._saved_prefs()[0]}.items()}

    def asks_for_release(self) -> bool:
        """Whether the preference lets GitHub be asked for a newer release (app/releases.py): on where nothing was ever saved,
        and off where what was saved can't be read, or says anything but on."""
        return self.prefs()["checkForRelease"] is True

    def set_prefs(self, patch: dict) -> dict:
        left = self._mend_prefs()[1]                       # (damaged while the app ran: kept aside before it is written over)
        if left:
            raise PrefsLeft(f"The preferences were not changed. {self.config_dir / 'prefs.json'} is damaged or can't be read, and "
                            f"Timbrescope could not save a copy of it ({left}). Move that file to another folder, then make the "
                            "change again.")
        p = self.prefs()
        for k, v in patch.items():
            if k not in DEFAULT_PREFS or not isinstance(v, type(DEFAULT_PREFS[k])):
                raise ValueError(f"preference {k!r}: expected one of {sorted(DEFAULT_PREFS)} with a "
                                 f"{type(DEFAULT_PREFS.get(k, '')).__name__} value")
            if k in PREF_CHOICES and v not in PREF_CHOICES[k]:
                raise ValueError(f"preference {k!r}: expected one of {', '.join(map(repr, PREF_CHOICES[k]))}, not {v!r}")
            p[k] = v
        self._write("prefs", p)
        return p
