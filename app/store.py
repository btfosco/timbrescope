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
import copy
import datetime as _dt
import json
import os
import re
import shutil
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np

from .engine import Raw

from . import APP_NAME, CONFIG_DIR, LEGACY_PROJECTS_DIR       # noqa: E402,F401 (CONFIG_DIR is taken from here by others)

# The projects folder: ~/Documents/Timbrescope, or the folder of the app's first name where that is the one in use
DEFAULT_ROOT = (LEGACY_PROJECTS_DIR if LEGACY_PROJECTS_DIR.is_dir() and not (Path.home() / "Documents" / APP_NAME).exists()
                else Path.home() / "Documents" / APP_NAME)
SESSION_VERSION = 1             # project.json format; a newer one is refused rather than misread
PROJECT_EXT = ".qa403"
PROJECT_FILE = "project.json"
LEGACY_FILE = "session.json"    # before projects
RECENT_MAX = 10
DEFAULT_PREFS = {"openLastAtStart": False,
                 "followRuns": True}       # the window goes to a measurement when something starts it running


LOG_KEEP = 500                  # log entries kept in the project file; older ones go to log.old.jsonl beside it
LOG_BYTES = 2 * 2 ** 20         # ... which is turned over at this size,
LOG_FILES = 4                   # keeping this many files in all
RUNS_FORMAT = "qa403-runs"
RUN_FILE = re.compile(r"(?:^|/)runs/(r[0-9]{4,})[.](json|npz)$")
MAX_RECORD, MAX_RECORDING = 60 * 2 ** 20, 600 * 2 ** 20


def _project_name(data: dict, fallback: str) -> str:
    """A project's name from its project file (as Session.name has it), or the folder's."""
    try:
        return str(((data.get("settings") or {}).get("session") or {}).get("name") or fallback)
    except AttributeError:
        return fallback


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
            v = rec.get("verdict")
            out.append({"id": rid, "meas": rec.get("meas"), "created": rec.get("created"), "summary": (rec.get("results") or {}).get("summary", ""),
                        "name": rec.get("name") or "", "note": rec.get("note") or "", "verdict": None if not v else v.get("pass"),
                        "device": (rec["settings"].get("session") or {}).get("device", "")})
        return out

    def close(self) -> None:
        if self.zip is not None:
            self.zip.close()


class SessionUnreadable(Exception):
    """A project folder whose project.json can't be read, or was written by a newer version of the app."""


class ProjectExists(Exception):
    """Something is already at the place a new project would go."""


def project_folder_name(name: str) -> str:
    """The project's name as a folder name: what a file system can't take replaced, and .qa403 after it."""
    clean = re.sub(r"\s*[/:\\\x00-\x1f]+\s*", " - ", (name or "").strip()).strip(" .-")[:80]
    return (clean or "Untitled") + PROJECT_EXT


def _now() -> str:
    return _dt.datetime.now().isoformat(timespec="seconds")


def _now_utc() -> str:
    """The same moment in UTC, to the millisecond: `created` is local time for display; this one is unambiguous."""
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _slug(text: str) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "-", text.strip()).strip("-").lower()
    return s[:40] or "session"


def _dump(path: Path, obj) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1, default=_json_default)
    os.replace(tmp, path)


def _json_default(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    raise TypeError(f"not JSON: {type(o)}")


class Session:
    """An open project (named Session before projects; the class keeps the name)."""

    def __init__(self, path: Path, data: dict, file: str = PROJECT_FILE):
        self.path = path
        self.data = data
        self.file = file
        self._raw_cache: "collections.OrderedDict[str, Raw]" = collections.OrderedDict()

    @property
    def name(self) -> str:
        return (self.data.get("settings") or {}).get("session", {}).get("name") or self.path.stem

    @property
    def id(self) -> str:
        return self.path.name

    @property
    def runs(self) -> List[dict]:
        return self.data["runs"]

    def save(self) -> None:
        _dump(self.path / self.file, self.data)

    def log(self, kind: str, text: str, **extra) -> dict:
        entry = dict({"n": self.data.get("logCount", 0) + 1, "at": _now(), "kind": kind, "text": text}, **extra)
        self.data["logCount"] = entry["n"]
        self.data["log"].append(entry)
        if len(self.data["log"]) > LOG_KEEP:           # the oldest go to a file beside the project, not away
            cut = len(self.data["log"]) - LOG_KEEP + LOG_KEEP // 5
            self._archive_log(self.data["log"][:cut])
            del self.data["log"][:cut]
        self.save()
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

    def add_run(self, meas: str, settings: dict, raw: Raw, results: dict, verdict: Optional[dict], extra: Optional[dict] = None) -> dict:
        n = self.data.get("runCount", 0) + 1
        self.data["runCount"] = n
        rid = f"r{n:04d}"
        runs_dir = self.path / "runs"
        runs_dir.mkdir(exist_ok=True)
        arrays = {k: np.asarray(v) for k, v in raw.arrays.items()}
        np.savez_compressed(runs_dir / f"{rid}.npz", __meta__=np.array(json.dumps(raw.meta, default=_json_default)),
                            __fs__=np.array(raw.fs), __meas__=np.array(raw.meas), **arrays)
        record = {"id": rid, "meas": meas, "created": _now(), "createdUtc": _now_utc(), "settings": settings,
                  "results": results, "verdict": verdict}
        if extra:
            record.update(extra)
        from .engine import run_flags
        flags = run_flags(meas, results)
        if flags:                                      # what makes the run suspect: with it wherever it is listed
            record["flags"] = flags
        _dump(runs_dir / f"{rid}.json", record)
        info = {"id": rid, "meas": meas, "created": record["created"], "summary": results.get("summary", ""),
                "verdict": None if verdict is None else verdict.get("pass"), "wiring": _wiring_text(settings),
                "dut": settings.get("session", {}).get("dut"), "device": settings.get("session", {}).get("device", "")}
        if extra:
            info.update({k: v for k, v in extra.items() if k in ("live", "sequence", "nest", "load", "repeat")})
        if flags:
            info["flags"] = flags
        self.data["runs"].append(info)
        self._raw_cache[rid] = raw
        self._trim()
        self.save()
        return info

    def import_run(self, record: dict, npz: bytes, origin: dict) -> dict:
        """A run from somewhere else (another project, an archive) as a new run of this project: the next number, its
        own date, settings, results, note and name kept, and where it came from."""
        n = self.data.get("runCount", 0) + 1
        self.data["runCount"] = n
        rid = f"r{n:04d}"
        runs_dir = self.path / "runs"
        runs_dir.mkdir(exist_ok=True)
        (runs_dir / f"{rid}.npz").write_bytes(npz)
        rec = dict(record, id=rid, importedFrom=origin)
        _dump(runs_dir / f"{rid}.json", rec)
        settings, results, verdict = rec.get("settings") or {}, rec.get("results") or {}, rec.get("verdict")
        info = {"id": rid, "meas": rec["meas"], "created": rec.get("created", _now()), "summary": results.get("summary", ""),
                "verdict": None if verdict is None else verdict.get("pass"), "wiring": _wiring_text(settings),
                "dut": settings.get("session", {}).get("dut"), "device": settings.get("session", {}).get("device", ""),
                "importedFrom": origin}
        info.update({k: rec[k] for k in ("live", "sequence", "nest", "load", "repeat", "name", "note", "flags") if rec.get(k)})
        self.data["runs"].append(info)
        self.save()
        return info

    def update_run(self, rid: str, **fields) -> dict:
        """Change fields of a run's record (annotations, a note): in its own file and in the project's index."""
        p = self.path / "runs" / f"{rid}.json"
        rec = self.run_record(rid)
        rec.update(fields)
        _dump(p, rec)
        for info in self.data["runs"]:
            if info["id"] == rid:
                info.update(fields)
        self.save()
        return rec

    def _trim(self) -> None:
        while len(self._raw_cache) > 8:
            self._raw_cache.popitem(last=False)

    def run_record(self, rid: str) -> dict:
        p = self.path / "runs" / f"{rid}.json"
        if not p.exists():
            raise KeyError(rid)
        with open(p, encoding="utf-8") as f:
            return json.load(f)

    def raw(self, rid: str) -> Raw:
        if rid in self._raw_cache:
            self._raw_cache.move_to_end(rid)
            return self._raw_cache[rid]
        p = self.path / "runs" / f"{rid}.npz"
        if not p.exists():
            raise KeyError(rid)
        with np.load(p, allow_pickle=False) as z:
            meta = json.loads(str(z["__meta__"]))
            raw = Raw(str(z["__meas__"]), int(z["__fs__"]), {k: z[k] for k in z.files if not k.startswith("__")}, meta)
        self._raw_cache[rid] = raw
        self._trim()
        return raw

    def delete_run(self, rid: str) -> dict:
        """Into the trash: the run's files move to trash/, its line in the index to the trash's, ready to come back."""
        info = next((r for r in self.data["runs"] if r["id"] == rid), None)
        if info is None:
            raise KeyError(rid)
        self.data["runs"] = [r for r in self.data["runs"] if r["id"] != rid]
        trash = self.path / "trash"
        trash.mkdir(exist_ok=True)
        for ext in ("json", "npz"):
            p = self.path / "runs" / f"{rid}.{ext}"
            if p.exists():
                p.replace(trash / p.name)
        self._raw_cache.pop(rid, None)
        entry = dict(info, deletedAt=_now())
        self.data.setdefault("trash", []).append(entry)
        self.save()
        return entry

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
        p = self.path / "refs" / f"{rid}.json"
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
        self.data["references"] = [r for r in self.references if r["id"] != rid]
        p = self.path / "refs" / f"{rid}.json"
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
        for ext in ("json", "npz"):
            p = self.path / "trash" / f"{rid}.{ext}"
            if p.exists():
                p.replace(self.path / "runs" / p.name)
        self.data["trash"] = [r for r in self.trash if r["id"] != rid]
        info = {k: v for k, v in entry.items() if k != "deletedAt"}
        self.data["runs"].append(info)
        self.data["runs"].sort(key=lambda r: int(r["id"][1:]))
        self.save()
        return info

    def empty_trash(self) -> int:
        """Delete what's in the trash for good."""
        n = len(self.trash)
        for entry in self.trash:
            for ext in ("json", "npz"):
                p = self.path / "trash" / f"{entry['id']}.{ext}"
                if p.exists():
                    p.unlink()
        self.data["trash"] = []
        self.save()
        return n

    def reports_dir(self) -> Path:
        d = self.path / "reports"
        d.mkdir(exist_ok=True)
        return d


def _wiring_text(settings: dict) -> str:
    p = settings.get("path") or {}
    mode = p.get("mode", "")
    if mode == "Mixed":
        mode = f"out {p.get('out', '').lower()}, in {p.get('in', '').lower()}"
    else:
        mode = mode.lower()
    chan = {"Left": "left only", "Right": "right only", "Both": "stereo"}.get(p.get("chan", ""), "")
    pad = float(p.get("pad") or 0.0) if (settings.get("session") or {}).get("dut") != "jig" else 0.0
    return f"{mode}, {chan}".strip(", ") + (f", through a {pad:g} dB attenuator" if pad > 0 else "")


class Store:
    def __init__(self, root: Optional[Path] = None, config_dir: Optional[Path] = None):
        self.root = Path(root) if root else DEFAULT_ROOT
        self.root.mkdir(parents=True, exist_ok=True)
        self.config_dir = Path(config_dir) if config_dir else None     # None: recent list and preferences in memory
        self._mem: Dict[str, object] = {"recent": [], "prefs": dict(DEFAULT_PREFS), "templates": {}, "presets": {}, "recipes": {}, "baselines": {}, "parts": {}}

    # -- projects -----------------------------------------------------------------------------------------------------
    def default_location(self, name: str) -> Path:
        return self.root / project_folder_name(name)

    @staticmethod
    def _place(location, name: str, root: Path) -> Path:
        path = Path(location).expanduser() if location else root / project_folder_name(name)
        if path.suffix != PROJECT_EXT:
            path = path.with_name(path.name + PROJECT_EXT)
        if path.exists():
            raise ProjectExists(f"There is already something at {path}: choose another name or place.")
        return path

    def new_project(self, name: str, settings: dict, location=None) -> Session:
        path = self._place(location, name, self.root)
        (path / "runs").mkdir(parents=True)
        settings = copy.deepcopy(settings)
        settings["session"]["name"] = name
        data = {"version": SESSION_VERSION, "created": _now(), "createdUtc": _now_utc(), "settings": settings, "runs": [],
                "runCount": 0, "log": [], "logCount": 0}
        s = Session(path, data)
        s.log("project", "Project created")
        self.remember(s)
        return s

    def open_project(self, path) -> Session:
        p = Path(path).expanduser()
        if not p.is_dir():
            raise KeyError(str(p))
        f = p / PROJECT_FILE if (p / PROJECT_FILE).exists() else p / LEGACY_FILE
        if not f.exists():
            raise SessionUnreadable(f"{p} isn't a project: there is no {PROJECT_FILE} in it.")
        try:
            with open(f, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, json.JSONDecodeError) as e:
            raise SessionUnreadable(f"The project at {p} can't be read: {e}") from None
        if int(data.get("version", 1)) > SESSION_VERSION:
            raise SessionUnreadable(f"The project at {p} was written by a newer version of the app (format "
                                    f"{data.get('version')}); this one reads format {SESSION_VERSION}.")
        data.setdefault("runs", [])
        data.setdefault("log", [])
        s = Session(p, data, f.name)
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
            data.update(runs=[], runCount=0, log=[], logCount=0, trash=[])   # a template starts with an empty trash too
        new = Session(dest, data)
        new.log("project", f"Saved as a copy of {sess.name} ({sess.path})" + ("" if include_runs else ", without its runs"))
        self.remember(new)
        return new

    def delete_project(self, sess: Session) -> None:
        shutil.rmtree(sess.path)
        self.forget(str(sess.path))

    def describe(self, p: Path) -> Optional[dict]:
        """What the welcome screen shows of a project folder, or None for a folder that isn't one."""
        f = p / PROJECT_FILE if (p / PROJECT_FILE).exists() else p / LEGACY_FILE
        if not f.exists():
            return None
        try:
            with open(f, encoding="utf-8") as fh:
                d = json.load(fh)
        except (OSError, json.JSONDecodeError) as e:      # listed, not hidden: the folder is still there
            return {"id": p.name, "path": str(p), "name": p.stem, "created": None, "runs": 0, "error": f"unreadable: {e}"}
        entry = {"id": p.name, "path": str(p), "name": d.get("settings", {}).get("session", {}).get("name", p.stem),
                 "created": d.get("created"), "runs": len(d.get("runs", []))}
        if int(d.get("version", 1)) > SESSION_VERSION:
            entry["error"] = f"written by a newer version of the app (format {d.get('version')})"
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
    def export_runs(self, sess: "Session", run_ids: List[str], dest: Path, app_version: str = "") -> Path:
        """The named runs, records and recordings, as one zip another project can import from."""
        import zipfile
        dest = Path(dest)
        if not dest.name.lower().endswith(".zip"):
            dest = dest.with_name(dest.name + ".qa403runs.zip")
        infos = {r["id"]: r for r in sess.runs}
        manifest = {"format": RUNS_FORMAT, "version": 1, "app": app_version, "made": _now(), "from": sess.name,
                    "runs": [infos[r] for r in run_ids]}
        with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("runs.json", json.dumps(manifest, default=_json_default, ensure_ascii=False, indent=1))
            for rid in run_ids:
                for ext in ("json", "npz"):
                    z.write(sess.path / "runs" / f"{rid}.{ext}", f"runs/{rid}.{ext}")
        return dest

    def runs_source(self, src: Path) -> "RunsSource":
        return RunsSource(Path(src))

    # -- presets: named settings of one measurement, kept with the app ---------------------------------------------------
    def presets(self) -> Dict[str, dict]:
        t = self._read("presets")
        return t if isinstance(t, dict) else {}

    def save_presets(self, presets: Dict[str, dict]) -> None:
        self._write("presets", presets)

    # -- recipes of the user's own: {id: recipe}, kept with the app, for every project -----------------------------------
    def recipes(self) -> Dict[str, dict]:
        t = self._read("recipes")
        return t if isinstance(t, dict) else {}

    def save_recipes(self, recipes: Dict[str, dict]) -> None:
        self._write("recipes", recipes)

    def parts(self) -> dict:
        """The bench's own parts, kept with the app: {"loads": [{name, ohms, watts}], "dividers": [{name, db, maxV}]}."""
        t = self._read("parts")
        t = t if isinstance(t, dict) else {}
        return {"loads": list(t.get("loads") or []), "dividers": list(t.get("dividers") or [])}

    def save_parts(self, parts: dict) -> None:
        self._write("parts", parts)

    def baselines(self) -> Dict[str, dict]:
        """The analyzers' own readings, kept by "Check the analyzer": {serial: {"rate|wiring": baseline}}."""
        t = self._read("baselines")
        return t if isinstance(t, dict) else {}

    def save_baselines(self, baselines: Dict[str, dict]) -> None:
        self._write("baselines", baselines)

    # -- a whole project as one file -------------------------------------------------------------------------------------
    def export_project(self, sess: "Session", dest: Path) -> Path:
        """The project's folder, runs, trash and reports, as a zip whose one top folder is the project's."""
        import zipfile
        dest = Path(dest)
        if dest.suffix.lower() != ".zip":
            dest = dest.with_name(dest.name + ".zip")
        with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
            for p in sorted(sess.path.rglob("*")):
                if p.is_file():
                    z.write(p, Path(sess.path.name) / p.relative_to(sess.path))
        return dest

    def import_project(self, src: Path, folder: Optional[Path] = None) -> Path:
        """A project zip unpacked into the projects folder (or `folder`), under a name of its own if that one is taken."""
        import zipfile
        src = Path(src)
        with zipfile.ZipFile(src) as z:
            names = [n for n in z.namelist() if n and not n.endswith("/")]
            tops = {n.split("/")[0] for n in names}
            if len(tops) != 1 or not any(n.split("/", 1)[-1] in (PROJECT_FILE, LEGACY_FILE) for n in names):
                raise ValueError("not a project archive: it should hold one project folder (Name.qa403) with its project file")
            for n in names:                            # nothing may land outside the folder it unpacks into
                if n.startswith("/") or ".." in Path(n).parts:
                    raise ValueError(f"the archive holds an unsafe path: {n}")
            top = tops.pop()
            base = Path(folder) if folder else self.root
            dest = base / top
            k = 2
            while dest.exists():
                dest = base / f"{Path(top).stem} ({k}){Path(top).suffix}"
                k += 1
            dest.mkdir(parents=True)
            for n in names:
                out = dest / Path(n).relative_to(top)
                out.parent.mkdir(parents=True, exist_ok=True)
                with z.open(n) as fi, open(out, "wb") as fo:
                    shutil.copyfileobj(fi, fo)
        return dest

    def recent(self) -> List[dict]:
        """The projects opened most recently, up to ten, each saying whether it is still where it was."""
        out = []
        for e in self._read("recent") or []:
            p = Path(e.get("path", ""))
            out.append(dict(e, exists=(p / PROJECT_FILE).exists() or (p / LEGACY_FILE).exists()))
        return out

    def remember(self, sess: Session) -> None:
        lst = [e for e in (self._read("recent") or []) if e.get("path") != str(sess.path)]
        lst.insert(0, {"path": str(sess.path), "name": sess.name, "opened": _now()})
        self._write("recent", lst[:RECENT_MAX])

    def forget(self, path: str) -> None:
        """Take a project off the recent list; nothing on disk is touched."""
        self._write("recent", [e for e in (self._read("recent") or []) if e.get("path") != str(path)])

    def prefs(self) -> dict:
        return dict(DEFAULT_PREFS, **(self._read("prefs") or {}))

    def set_prefs(self, patch: dict) -> dict:
        p = self.prefs()
        for k, v in patch.items():
            if k not in DEFAULT_PREFS or not isinstance(v, type(DEFAULT_PREFS[k])):
                raise ValueError(f"preference {k!r}: expected one of {sorted(DEFAULT_PREFS)} with a "
                                 f"{type(DEFAULT_PREFS.get(k, '')).__name__} value")
            p[k] = v
        self._write("prefs", p)
        return p
