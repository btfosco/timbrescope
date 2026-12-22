"""Errors and refusals.

Bad arguments and malformed files raise ValueError. A refusal the user must see (a condition of [design 6.1] failed, a
signal over full scale, a level above a profile's highest, a format not offered, DoP not locked, a part the program
does not have) raises a subclass of Refused: `code` is a short machine word, `words` one plain sentence naming the
condition, `details` anything else worth recording. A refusal is never returned as a sentinel. The scheme is the
program's own."""
from __future__ import annotations

from typing import Any, Dict, Optional


class DacError(Exception):
    """The base of every error the dac package raises on purpose."""


class Refused(DacError):
    """A refusal a person reads: Refused(code, words, **details).

    Subclasses with a fixed code (NotLocked, NotBuilt) may be given the words alone: NotBuilt("Native DSD waits for
    the bench.")."""

    default_code: Optional[str] = None

    def __init__(self, code: str, words: Optional[str] = None, **details: Any):
        if words is None:
            if self.default_code is None:
                raise TypeError(f"{type(self).__name__} needs a code and its words")
            code, words = self.default_code, code
        if not code or not words:
            raise ValueError("a refusal needs a code and a sentence saying why")
        super().__init__(words)
        self.code = str(code)
        self.words = str(words)
        self.details: Dict[str, Any] = dict(details)

    def __str__(self) -> str:
        return self.words

    def to_json(self) -> Dict[str, Any]:
        return {"code": self.code, "words": self.words, "kind": type(self).__name__,
                "details": {k: v for k, v in self.details.items() if isinstance(v, (str, int, float, bool, type(None)))}}


class SignalRefused(Refused):
    """A signal that will not be made: codes "over_full_scale" ([design 5.1]), "exact_submultiple" ([design 5.2]),
    "above_profile_level", "unknown_kind", "unstable" (a DSD stream that fails its modulator's watch, [design 5.5])."""


class OpenRefused(Refused):
    """A device that will not be opened as asked [design 6.1]: codes "rate", "format", "volume", "sole_use",
    "transport", "busy", "gone", "not_offered"."""


class NotLocked(Refused):
    """A DAC that did not lock to a DoP stream [design 4.4; DoP 1.1 §4]."""

    default_code = "dop_not_locked"


class NotBuilt(Refused):
    """A part of the design that waits for bench work with a real DAC (the macOS backend of the sink, [design 4.2,
    15.2]) or a procedure the program does not have."""

    default_code = "not_built"


class NotStopped(DacError):
    """(N1) A stream whose stop could not be confirmed: its callback may still play. `words` say what failed."""

    def __init__(self, words: str):
        super().__init__(words)
        self.words = str(words)
