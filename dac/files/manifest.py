"""A test-file set's manifest [design 4.3]: every file with its number, its digest, its signal's description and its
"as sent" figures [design 5.1], kept as JSON beside the files. The layout is the program's own.

The person plays the files on a player the program doesn't drive; the program hears each file's header (its number,
dac.files.header) and finds here what that file holds. When the header isn't heard, the manifest's order is what the
person is asked to name a file from.

Three digests per file, each "sha256:" and hex:
- `digest`: the signal's own (PcmSignal.digest or DsdStream.digest, dac.model.digest): what a capture of it carries;
- `framesDigest`: dac.model.digest of the signal as the file holds it after the header (PCM codes in the signal's
  own word length, DSD bits), so a file read back can be checked against its description;
- `fileDigest`: of the file's bytes, so a file changed on disk (or by a tool that "tidies" audio) is caught.

Positions are in frames of the file at its rate (DSD: samples at the DSD rate), counted from the header's first:
`headerFrames` frames of header, the file's signal from there, and its signal proper (after a DSD stream's fade-in)
from `signalAt`. A PCM file whose part is timed by pilots [design 8.5] ends with a closing pilot after its signal (the
header's idle, then its pilot), from `closingPilotAt`; a file without one has no such key. A PCM file written for a wait for the analyzer's input to
settle (dac.settleS) holds that much more signal for each reading taken from one play of it, and says so in
`settleS`; a file written with no wait has no such key, and a run with another wait writes its set again.

A file whose signal is played and read once from end to end (the sweep of the impulse and step response,
dac.signals.response) carries `layout`: its level, the sweep's lowest and highest frequencies, its length and
direction (Up or Down), the number of sweeps, and where its marks, sweeps and silences lie, and the quiet stretch in the
middle of each silence, in seconds from `signalAt`. No other file has the key.
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

from dac import model as _M
from dac import text as _X
from dac import thresholds as _T

MANIFEST_NAME = "manifest.json"
MANIFEST_VERSION = 1
CONTAINERS = ("wav", "dsf", "dsdiff")
_CONTAINER_WORDS = {"wav": "WAV", "dsf": "DSF", "dsdiff": "DSDIFF"}


def file_digest(path: Union[str, Path]) -> str:
    """"sha256:" and the hex of a file's bytes."""
    h = hashlib.sha256()
    with open(os.fspath(path), "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return "sha256:" + h.hexdigest()


def format_words(container: str, rate: int, bits: int) -> str:
    """The file's format in words: "PCM 48 kHz 24-bit WAV", "DSD64 (2.8224 MHz) DSF"."""
    if container not in CONTAINERS:
        raise ValueError(f"a test file is one of {', '.join(CONTAINERS)}, not {container!r}")
    rate = int(rate)
    if container == "wav":
        return f"PCM {_X.num(rate / 1000.0, 'kHz', n=6)} {int(bits)}-bit {_CONTAINER_WORDS[container]}"
    fam = 44100 if rate % 44100 == 0 else 48000
    return f"DSD{rate // fam} ({_X.num(rate / 1e6, 'MHz', n=6)}) {_CONTAINER_WORDS[container]}"


def header_layout() -> Dict[str, Any]:
    """The header every file of a set starts with [design 4.3], as the manifest records it."""
    from dac.files import header as _H
    return {"pilotHz": float(_H.PILOT_HZ), "pilotDbfs": float(_H.PILOT_DBFS), "pilotS": float(_H.PILOT_S),
            "tonesHz": [float(f) for f in _H.TONES_HZ], "symbolS": float(_H.SYMBOL_S), "symbols": int(_H.SYMBOLS),
            "idleS": float(_H.IDLE_S), "rampS": float(_H.RAMP_S), "numberBits": int(_H.NUMBER_BITS),
            "checkBits": int(_H.CHECK_BITS), "seconds": float(_H.header_seconds())}


@dataclass
class FileEntry:
    """One file of a set. number: the header's file number. path: relative to the manifest's folder. spec: the
    SignalSpec's JSON (None for codes given as a bare array). seconds: the longest reading to be taken from it (the
    file holds at least that much signal). format: in words; container "wav", "dsf" or "dsdiff". rate and bits: the
    file's (DSD: the DSD rate, 1 bit); signalBits: the signal's own word length (a 17-bit signal travels in a 24-bit
    WAV, shifted left). frames: the whole file. as_sent: dac.assent.as_sent(...).to_json() for PCM, the stream's own
    figures (DsdStream.figures) for DSD; None with a note when they could not be read. closing_pilot_at: where the
    closing pilot starts [design 8.5], for a file whose part is timed by pilots; None when the file has none. settle_s:
    the wait for the input to settle the file was written for (dac.sink.files.play_seconds), 0 for none. layout: what a
    signal played once holds and where (dac.signals.response.Layout.to_json); None for any other."""
    number: int
    name: str
    path: str
    digest: str
    frames_digest: str
    file_digest: str
    spec: Optional[Dict[str, Any]]
    seconds: float
    format: str
    container: str
    rate: int
    bits: int
    signal_bits: int
    frames: int
    header_frames: int
    signal_at: int
    signal_frames: int
    as_sent: Optional[Dict[str, Any]] = None
    notes: Tuple[str, ...] = ()
    closing_pilot_at: Optional[int] = None
    settle_s: float = 0.0
    layout: Optional[Dict[str, Any]] = None

    def __post_init__(self):
        if self.container not in CONTAINERS:
            raise ValueError(f"a test file is one of {', '.join(CONTAINERS)}, not {self.container!r}")
        self.notes = tuple(self.notes)

    @property
    def file_seconds(self) -> float:
        return self.frames / float(self.rate)

    def signal_spec(self) -> Optional[_M.SignalSpec]:
        return None if self.spec is None else _M.SignalSpec.from_json(self.spec)

    def to_json(self) -> Dict[str, Any]:
        out = {"number": int(self.number), "name": self.name, "path": self.path, "digest": self.digest,
                "framesDigest": self.frames_digest, "fileDigest": self.file_digest, "spec": self.spec,
                "seconds": float(self.seconds), "fileSeconds": float(self.file_seconds), "format": self.format,
                "container": self.container, "rate": int(self.rate), "bits": int(self.bits),
                "signalBits": int(self.signal_bits), "frames": int(self.frames),
                "headerFrames": int(self.header_frames), "signalAt": int(self.signal_at),
                "signalFrames": int(self.signal_frames), "asSent": _M._plain(self.as_sent),
                "notes": list(self.notes)}
        if self.closing_pilot_at is not None:
            out["closingPilotAt"] = int(self.closing_pilot_at)
        if self.settle_s:
            out["settleS"] = float(self.settle_s)
        if self.layout is not None:
            out["layout"] = _M._plain(self.layout)
        return out

    @staticmethod
    def from_json(d: Dict[str, Any]) -> "FileEntry":
        return FileEntry(number=int(d["number"]), name=d.get("name", ""), path=d["path"], digest=d.get("digest", ""),
                         frames_digest=d.get("framesDigest", ""), file_digest=d.get("fileDigest", ""),
                         spec=d.get("spec"), seconds=float(d.get("seconds", 0.0)), format=d.get("format", ""),
                         container=d["container"], rate=int(d["rate"]), bits=int(d["bits"]),
                         signal_bits=int(d.get("signalBits", d["bits"])), frames=int(d["frames"]),
                         header_frames=int(d["headerFrames"]), signal_at=int(d["signalAt"]),
                         signal_frames=int(d["signalFrames"]), as_sent=d.get("asSent"),
                         notes=tuple(d.get("notes") or ()),
                         closing_pilot_at=None if d.get("closingPilotAt") is None else int(d["closingPilotAt"]),
                         settle_s=float(d.get("settleS") or 0.0), layout=d.get("layout"))


@dataclass
class Manifest:
    """A set of test files, in the order written (the order the person is asked to play them in)."""
    files: List[FileEntry] = field(default_factory=list)
    header: Dict[str, Any] = field(default_factory=header_layout)
    version: int = MANIFEST_VERSION
    made: str = ""              # when the set was written, as the writer gives it (left empty in tests)

    def entry(self, number: int) -> FileEntry:
        """The file with that number; ValueError when the set has none."""
        for f in self.files:
            if f.number == int(number):
                return f
        raise ValueError(f"the set has no file numbered {number}")

    def has(self, number: int) -> bool:
        return any(f.number == int(number) for f in self.files)

    def by_name(self, name: str) -> FileEntry:
        for f in self.files:
            if f.name == name:
                return f
        raise ValueError(f"the set has no file named {name!r}")

    def order(self) -> List[int]:
        """The file numbers in the order written."""
        return [f.number for f in self.files]

    def next_number(self, first: int = 1) -> int:
        return max([int(first) - 1] + [f.number for f in self.files]) + 1

    def add(self, entry: FileEntry) -> None:
        if self.has(entry.number):
            raise ValueError(f"the set already has a file numbered {entry.number}")
        self.files.append(entry)

    def verify(self, folder: Union[str, Path]) -> List[str]:
        """Sentences for every file missing from `folder` or changed since it was written (its bytes no longer give
        its fileDigest); [] when every file is as written."""
        out = []
        for f in self.files:
            p = Path(folder) / f.path
            if not p.is_file():
                out.append(f"File {f.number} ({f.path}) is missing.")
            elif f.file_digest and file_digest(p) != f.file_digest:
                out.append(f"File {f.number} ({f.path}) has changed since it was written.")
        return out

    def to_json(self) -> Dict[str, Any]:
        return {"version": int(self.version), "made": self.made, "header": _M._plain(self.header),
                "readS": float(_T.ACQUISITION_S_DEFAULT), "files": [f.to_json() for f in self.files]}

    @staticmethod
    def from_json(d: Dict[str, Any]) -> "Manifest":
        v = int(d.get("version", MANIFEST_VERSION))
        if v > MANIFEST_VERSION:
            raise ValueError(f"the manifest is version {v}; this program reads up to version {MANIFEST_VERSION}")
        return Manifest(files=[FileEntry.from_json(f) for f in d.get("files") or []],
                        header=dict(d.get("header") or header_layout()), version=v, made=d.get("made", ""))

    def write(self, path: Union[str, Path]) -> Path:
        """Write the manifest as JSON, atomically: `path` is the file, or a folder (then MANIFEST_NAME in it)."""
        p = _manifest_path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(self.to_json(), indent=1, ensure_ascii=False, allow_nan=False)
        fd, tmp = tempfile.mkstemp(dir=str(p.parent), prefix=".manifest-", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(text)
                fh.write("\n")
            os.replace(tmp, p)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        return p

    @staticmethod
    def read(path: Union[str, Path]) -> "Manifest":
        """Read a manifest: `path` is the file, or the folder holding MANIFEST_NAME. ValueError when it is not one."""
        p = _manifest_path(path)
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            raise ValueError(f"the manifest {p} is not JSON: {e.msg}") from None
        if not isinstance(d, dict) or not isinstance(d.get("files", []), list):
            raise ValueError(f"the manifest {p} doesn't list files")
        return Manifest.from_json(d)


def _manifest_path(path: Union[str, Path]) -> Path:
    p = Path(path)
    return p / MANIFEST_NAME if p.is_dir() or p.suffix.lower() != ".json" else p
