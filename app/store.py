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
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np

from . import canned
from . import jsonin
from . import recipes as RC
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
RECIPE_FOLDER = "recipes"       # the recipe folder, in the app's own folder: the user's recipe files and the built-in ones' copies
BUILTIN_LIST = ".builtin-ids"   # in it: the built-in recipes the app put there at its last start, one id per line
RECIPE_MAX = 1_000_000          # a recipe file bigger than this isn't read
NESTED_WORDS = "it is nested too deeply to be a recipe"
DANGLING_WORDS = "it is a link that points to nothing"
MARKER_WORDS = ("carries the built-in marker (\"builtin\": true), so it isn't read as one of yours: take that line out to "
                "make the file yours")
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
            out.append({"id": rid, "meas": rec.get("meas"), "created": rec.get("created"), "summary": (rec.get("results") or {}).get("summary", ""),
                        "name": rec.get("name") or "", "note": rec.get("note") or "", "verdict": _listed_verdict(rec.get("verdict"), rec.get("settings") or {}),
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


def _dump(path: Path, obj, indent: Optional[int] = 1) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=indent, default=_json_default)
    os.replace(tmp, path)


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


class Session:
    """An open project (named Session before projects; the class keeps the name)."""

    def __init__(self, path: Path, data: dict, file: str = PROJECT_FILE):
        self.path = path
        self.data = data
        self.file = file
        self._raw_cache: "collections.OrderedDict[str, Raw]" = collections.OrderedDict()
        # Set by whoever keeps the project open (the controller): a log line then marks the file as behind (dirty) and
        # calls this, which writes it a little later with the lines that follow, rather than the whole file at each line.
        # None: each line is written at once.
        self.log_later: Optional[Callable[[], None]] = None
        self.dirty = False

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
                "verdict": _listed_verdict(verdict, settings), "limitsOn": _limits_on(verdict, settings), "wiring": _wiring_text(settings),
                "dut": settings.get("session", {}).get("dut"), "device": settings.get("session", {}).get("device", ""),
                **_listed_part(verdict, settings)}
        if extra:
            info.update({k: v for k, v in extra.items() if k in ("live", "sequence", "nest", "load", "repeat")})
            if isinstance(extra.get("recipe"), dict):  # a recipe's step: which recipe run, step and pass, in short
                info["recipe"] = {k: extra["recipe"][k] for k in ("id", "run", "step", "pass", "level", "marginal") if k in extra["recipe"]}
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
        rec = dict(record, id=rid)
        if isinstance(rec.get("recipe"), dict):        # a recipe run of the source's: its id means another here, so it goes with
            origin = dict(origin, recipe=rec.pop("recipe"))   # where the run came from
        rec["importedFrom"] = origin
        _dump(runs_dir / f"{rid}.json", rec)
        settings, results, verdict = rec.get("settings") or {}, rec.get("results") or {}, rec.get("verdict")
        info = {"id": rid, "meas": rec["meas"], "created": rec.get("created", _now()), "summary": results.get("summary", ""),
                "verdict": _listed_verdict(verdict, settings), "limitsOn": _limits_on(verdict, settings), "wiring": _wiring_text(settings),
                "dut": settings.get("session", {}).get("dut"), "device": settings.get("session", {}).get("device", ""),
                "importedFrom": origin, **_listed_part(verdict, settings)}
        info.update({k: rec[k] for k in ("live", "sequence", "nest", "load", "repeat", "name", "note", "flags", "annotations") if rec.get(k)})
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
        self._mark_recipe_steps(rid, False)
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
    """Whether limits were on when the run was graded: the verdict says, or the run's own settings."""
    if isinstance(verdict, dict) and "limitsOn" in verdict:
        return bool(verdict["limitsOn"])
    return bool(((settings or {}).get("limits") or {}).get("on"))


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
        # the recipe folder: the user's recipes, one file each, beside read-only copies of the built-in ones (None: in memory)
        self.recipe_dir: Optional[Path] = self.config_dir / RECIPE_FOLDER if self.config_dir else None
        self._recipe_cache: Dict[str, tuple] = {}       # file name -> ((name, mtime_ns, size), what it was read as)
        self._mem_rev = 0                               # in memory: counts the changes to the user's recipes
        self.recipe_sync = self.sync_recipes()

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
        p = Path(path).expanduser().absolute()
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
        tmp = p.with_name(p.name + ".tmp")
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, p)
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
            rep["errors"].append(f"The recipe folder {d} can't be made: {e}")
            return rep
        try:
            self._migrate_recipes(rep)
        except OSError as e:
            rep["errors"].append(f"recipes.json couldn't be moved into the recipe folder: {e}")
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
                rep["errors"].append(f"{p.name} couldn't be moved aside for the built-in recipe of that name: {e}")
        for rid in ids:                                    # the built-in recipes, as this version ships them
            p = d / f"{rid}.json"
            try:
                new = canned.raw_bytes(rid)
                if p.exists():
                    if not self._marked(p):
                        rep["errors"].append(f"{p.name} isn't the built-in recipe's (it has no marker): left as it is")
                        continue
                    if p.read_bytes() == new:
                        if (p.stat().st_mode & 0o777) != 0o444:
                            os.chmod(p, 0o444)
                        continue
                    rep["rewritten"].append(rid)
                self._write_file(p, new, 0o444)
            except OSError as e:
                rep["errors"].append(f"The built-in recipe {rid}.json couldn't be written into the recipe folder: {e}")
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
            rep["errors"].append(f"The list of the built-in recipes in the recipe folder couldn't be kept: {e}")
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
            rep["errors"].append("recipes.json can't be read: it isn't an object of recipes (left as it is)")
            return
        d = self.recipe_dir
        canned_ids = set(canned.ids()) | {r["id"] for r in RC.PLANNED}
        for rid in sorted(data):
            rec = data[rid]
            if not isinstance(rec, dict):
                rep["errors"].append(f"recipes.json: {rid!r} isn't a recipe: left out")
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

    def _read_recipe_file(self, p: Path, canned_ids: set) -> tuple:
        """("builtin", None) for a built-in recipe's copy, ("user", content) for one of the user's, ("bad", why)."""
        try:
            if p.stat().st_size > RECIPE_MAX:
                return ("bad", "it is over 1 MB: not a recipe")
            d = jsonin.loads(p.read_text(encoding="utf-8"))
        except RecursionError:
            return ("bad", NESTED_WORDS)
        except jsonin.TwiceError as e:
            return ("bad", f"{e}")
        except (OSError, UnicodeDecodeError, ValueError) as e:
            return ("bad", f"it isn't JSON ({e})")
        if not isinstance(d, dict):
            return ("bad", "it isn't a recipe: a recipe file holds one object")
        try:
            RC.sound(d)                                # NaN, Infinity or nested too deep: nothing below could copy or send it
        except RC.RecipeError as e:
            return ("bad", str(e))
        if d.get("format", canned.FORMAT) != canned.FORMAT:
            return ("bad", f"it isn't a recipe file (format {d.get('format')!r})")
        v = d.get("version", canned.VERSION)
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return ("bad", "its version isn't a number")
        if v > canned.VERSION:
            return ("bad", f"written by a newer version of the app (recipe file version {v:g})")
        stem = p.name[:-len(".json")]
        if d.get("builtin") is True:
            return ("builtin", None) if stem in canned_ids else ("bad", MARKER_WORDS)
        if not RC.ID_RE.match(stem):
            return ("bad", "its name isn't a recipe's id: letters, digits, - and _ only (80 at most), then .json")
        if stem in canned_ids:
            return ("bad", "a built-in recipe has that file name: rename the file to read it as one of yours")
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
            return {}, [{"file": str(self.recipe_dir), "error": f"the recipe folder can't be read ({why[:1].lower() + why[1:]})"}]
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
            key = (e.name, st.st_mtime_ns, st.st_size)
            hit = self._recipe_cache.get(e.name)
            if hit is None or hit[0] != key:
                try:
                    read = self._read_recipe_file(Path(e.path), canned_ids)
                except Exception as x:                     # noqa: BLE001  (one file, whatever is wrong with it, never stops the listing)
                    read = ("bad", f"it can't be read as a recipe ({type(x).__name__}: {x})")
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
                        out.append((e.name, st.st_mtime_ns, st.st_size))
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
        sess.flush()                                   # the log lines not yet written go with it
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
