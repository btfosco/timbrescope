"""JSON as the app takes it in (a request's body, a recipe file): a key given twice in one object is refused, never read
last-wins, so a recipe naming a level twice can't have its first declaration replaced without a word."""
from __future__ import annotations

import json
from typing import Any, List, Tuple


class TwiceError(ValueError):
    """A key given twice in one JSON object; `key` says which."""

    def __init__(self, key: str):
        super().__init__(f"the key {json.dumps(key, ensure_ascii=False)} is given twice in one object: a key is given once")
        self.key = key


def _once(pairs: List[Tuple[str, Any]]) -> dict:
    out: dict = {}
    for k, v in pairs:
        if k in out:
            raise TwiceError(k)
        out[k] = v
    return out


def loads(text: Any) -> Any:
    """json.loads, refusing a key given twice in one object (TwiceError, a ValueError)."""
    return json.loads(text, object_pairs_hook=_once)
