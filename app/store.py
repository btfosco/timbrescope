"""Sessions on disk. A session is a folder under the data directory (default ~/Documents/QA403):

    <data>/<session-id>/session.json      the session's fields, settings, limits, run index and event log
    <data>/<session-id>/runs/r0001.json   one run: the settings it was taken with, its results, its verdict
    <data>/<session-id>/runs/r0001.npz    the run's raw recordings, for analysing it again later
    <data>/<session-id>/reports/          PDF and CSV reports

Everything is written as it happens, so nothing is lost if the app quits."""
from __future__ import annotations

import collections
import datetime as _dt
import json
import os
import re
import shutil
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np

from .engine import Raw

DEFAULT_ROOT = Path.home() / "Documents" / "QA403"
SESSION_VERSION = 1             # session.json format; a newer one is refused rather than misread


class SessionUnreadable(Exception):
    """A session folder whose session.json can't be read, or was written by a newer version of the app."""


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
    def __init__(self, path: Path, data: dict):
        self.path = path
        self.data = data
        self._raw_cache: "collections.OrderedDict[str, Raw]" = collections.OrderedDict()

    @property
    def id(self) -> str:
        return self.path.name

    @property
    def runs(self) -> List[dict]:
        return self.data["runs"]

    def save(self) -> None:
        _dump(self.path / "session.json", self.data)

    def log(self, kind: str, text: str, **extra) -> dict:
        entry = dict({"n": self.data.get("logCount", 0) + 1, "at": _now(), "kind": kind, "text": text}, **extra)
        self.data["logCount"] = entry["n"]
        self.data["log"].append(entry)
        del self.data["log"][:-500]
        self.save()
        return entry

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
        _dump(runs_dir / f"{rid}.json", record)
        info = {"id": rid, "meas": meas, "created": record["created"], "summary": results.get("summary", ""),
                "verdict": None if verdict is None else verdict.get("pass"), "wiring": _wiring_text(settings),
                "dut": settings.get("session", {}).get("dut"), "device": settings.get("session", {}).get("device", "")}
        if extra:
            info.update({k: v for k, v in extra.items() if k in ("live", "sequence")})
        self.data["runs"].append(info)
        self._raw_cache[rid] = raw
        self._trim()
        self.save()
        return info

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

    def delete_run(self, rid: str) -> None:
        before = len(self.data["runs"])
        self.data["runs"] = [r for r in self.data["runs"] if r["id"] != rid]
        if len(self.data["runs"]) == before:
            raise KeyError(rid)
        for ext in ("json", "npz"):
            p = self.path / "runs" / f"{rid}.{ext}"
            if p.exists():
                p.unlink()
        self._raw_cache.pop(rid, None)
        self.save()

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
    return f"{mode}, {chan}".strip(", ")


class Store:
    def __init__(self, root: Optional[Path] = None):
        self.root = Path(root) if root else DEFAULT_ROOT
        self.root.mkdir(parents=True, exist_ok=True)

    def new_session(self, fields: dict, settings: dict) -> Session:
        stamp = _dt.datetime.now().strftime("%Y-%m-%d_%H%M%S")
        path = self.root / f"{stamp}_{_slug(fields.get('name', 'session'))}"
        k = 1
        while path.exists():
            k += 1
            path = self.root / f"{stamp}-{k}_{_slug(fields.get('name', 'session'))}"
        (path / "runs").mkdir(parents=True)
        data = {"version": SESSION_VERSION, "created": _now(), "createdUtc": _now_utc(), "settings": settings, "runs": [],
                "runCount": 0, "log": [], "logCount": 0}
        s = Session(path, data)
        s.log("session", "Session started")
        s.save()
        return s

    def list_sessions(self) -> List[dict]:
        out = []
        for p in sorted(self.root.iterdir(), reverse=True):
            f = p / "session.json"
            if not f.exists():
                continue
            try:
                with open(f, encoding="utf-8") as fh:
                    d = json.load(fh)
            except (OSError, json.JSONDecodeError) as e:      # listed, not hidden: the folder is still there
                out.append({"id": p.name, "name": p.name, "created": None, "runs": 0, "error": f"unreadable: {e}"})
                continue
            entry = {"id": p.name, "name": d.get("settings", {}).get("session", {}).get("name", p.name),
                     "created": d.get("created"), "runs": len(d.get("runs", []))}
            if int(d.get("version", 1)) > SESSION_VERSION:
                entry["error"] = f"written by a newer version of the app (format {d.get('version')})"
            out.append(entry)
        return out

    def open_session(self, sid: str) -> Session:
        p = self.root / sid
        if "/" in sid or ".." in sid or not (p / "session.json").exists():
            raise KeyError(sid)
        try:
            with open(p / "session.json", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError) as e:
            raise SessionUnreadable(f"Session {sid} can't be read: {e}") from None
        if int(data.get("version", 1)) > SESSION_VERSION:
            raise SessionUnreadable(f"Session {sid} was written by a newer version of the app (format "
                                    f"{data.get('version')}); this one reads format {SESSION_VERSION}.")
        data.setdefault("runs", [])
        data.setdefault("log", [])
        return Session(p, data)

    def delete_session(self, sid: str) -> None:
        p = self.root / sid
        if "/" in sid or ".." in sid or not (p / "session.json").exists():
            raise KeyError(sid)
        shutil.rmtree(p)
