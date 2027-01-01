"""Asking between the pieces of a long DSD signal whether it is still wanted.

Making ten seconds of DSD1024 takes a minute or more, in pieces (dac.dsd.pieces). Whoever makes one can have a question
asked between two pieces: `with asking(check):` calls check() there, in this thread alone, and whatever it raises ends the
work at once. Nothing of the signal is handed to it and nothing it returns is read, so a signal that is made to its end is
the same, bit for bit, asked about or not. dac.dsd.render stores a stream only when it is whole, and the writers of test
files put an earlier set back when a new one fails, so a signal given up leaves nothing behind."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Callable, Iterator, Optional

from dac.errors import DacError

_CHECK: "ContextVar[Optional[Callable[[], None]]]" = ContextVar("dsd_signal_still_wanted", default=None)


class NotWanted(DacError):
    """The signal being made is no longer wanted: for a check() that has no error of its own to raise."""


@contextmanager
def asking(check: Optional[Callable[[], None]]) -> Iterator[None]:
    """Within it, every DSD signal made in this thread calls check() between its pieces."""
    token = _CHECK.set(check)
    try:
        yield
    finally:
        _CHECK.reset(token)


def ask() -> None:
    """Called between two pieces."""
    check = _CHECK.get()
    if check is not None:
        check()
