"""The built-in recipes: one JSON file each in app/recipes/, the file's name its id.

Each file is a recipe as a user's recipe file is, with "builtin": true. The app serves these from the package, never
from the recipe folder: at every start the store mirrors them into ~/.timbrescope/recipes/ (read-only) for people to
read, copy and share, but what runs is what this version ships."""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import List, Optional

from . import jsonin

CANNED_DIR = Path(__file__).resolve().parent / "recipes"
FORMAT, VERSION = "timbrescope-recipe", 1
FILE_KEYS = ("format", "version", "builtin")          # what a file carries about itself, not part of the recipe

_cache: Optional[List[dict]] = None


def files() -> List[Path]:
    return sorted(CANNED_DIR.glob("*.json"))


def load() -> List[dict]:
    """Each built-in recipe as its file has it (levels, tokens and placeholders unresolved), its id the file's name,
    in the order they are offered ("order", then id). A copy: change it freely."""
    global _cache
    if _cache is None:
        out = []
        for p in files():
            d = jsonin.loads(p.read_text(encoding="utf-8"))
            if not isinstance(d, dict) or d.get("format") != FORMAT or d.get("builtin") is not True:
                raise ValueError(f"{p.name} isn't a built-in sequence file")
            for k in FILE_KEYS:
                d.pop(k, None)
            d["id"] = p.stem
            out.append(d)
        out.sort(key=lambda r: (int(r.get("order", 1000)), r["id"]))
        _cache = out
    return copy.deepcopy(_cache)


def ids() -> List[str]:
    return [r["id"] for r in load()]


def raw_bytes(rid: str) -> bytes:
    """The file exactly as shipped: what the store mirrors into the recipe folder."""
    return (CANNED_DIR / f"{rid}.json").read_bytes()


def dumps(obj: dict) -> str:
    """How every recipe file is written, built-in or the user's: one space of indent, the text as it is, a newline."""
    return json.dumps(obj, indent=1, ensure_ascii=False) + "\n"
