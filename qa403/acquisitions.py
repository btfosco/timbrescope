"""What the program is doing as it takes single acquisitions (QA403.record, record_waveform): what each one is, whether one
that lost frames may be taken again, whether what it reads is used, and the count of those that lost some. Told round the
calls, by whoever makes them, for the acquisitions of the same thread; the driver reads it (QA403._play). Nothing here
talks to the analyzer."""
from __future__ import annotations

import contextlib
import threading
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple, Union


class _Doing(threading.local):
    what: Any = None
    again: Tuple[Callable[[], bool], ...] = ()
    kept: bool = True
    tallies: Tuple[Dict[str, Any], ...] = ()


_NOW = _Doing()


def _no() -> bool:
    return False


@contextlib.contextmanager
def acquiring(what: Any = None, again: Union[None, bool, Callable[[], bool]] = None, kept: Optional[bool] = None) -> Iterator[None]:
    """For the acquisitions made within. `what`: which they are, kept with their losses (None: as outside; else the tone
    played, or that a waveform or nothing did). `again`: whether one whose record lost frames may be taken again, or what is
    asked right before it is (it may do what the second one needs first); False where the second would not be the first over
    again, since something else plays in step with it, or it is timed from a change just made. Every one told, outside and
    in, has to say yes. `kept` False: what they read is thrown away, or only waited by, so a loss in it is none of the
    run's: never taken again for it, and not counted."""
    was = _NOW.what, _NOW.again, _NOW.kept
    if what is not None:
        _NOW.what = what
    if again is not None and again is not True:
        _NOW.again = _NOW.again + (again or _no,)
    if kept is not None:
        _NOW.kept = _NOW.kept and kept
    try:
        yield
    finally:
        _NOW.what, _NOW.again, _NOW.kept = was


@contextlib.contextmanager
def counted() -> Iterator[Dict[str, Any]]:
    """{"repeated": how many of the acquisitions within were taken again for a loss, "withLosses": how many records the
    program went on with had one all the same, "losses": what was lost in those, entries of Recording.losses, each with
    `of`: which acquisition it is in, and `rate`: its sample rate}, filled as they are made."""
    tally: Dict[str, Any] = {"repeated": 0, "withLosses": 0, "losses": []}
    was = _NOW.tallies
    _NOW.tallies = was + (tally,)
    try:
        yield tally
    finally:
        _NOW.tallies = was


def used() -> bool:
    """Whether what the acquisitions read now is used."""
    return _NOW.kept


def may_repeat() -> bool:
    """Whether the acquisition just made may be taken again (asked right before it is)."""
    return all(f() for f in _NOW.again)


def repeated() -> None:
    for t in _NOW.tallies:
        t["repeated"] += 1


def with_losses(losses: List[dict], of: Any, rate: int) -> None:
    """A record that the program goes on with has these losses. `of`: what it is where nobody said."""
    of = of if _NOW.what is None else _NOW.what
    for t in _NOW.tallies:
        t["withLosses"] += 1
        t["losses"] += [dict(e, of=of, rate=int(rate)) for e in losses]


def replaced(rec: Any) -> None:
    """The last record counted, rec (a Recording, or None), was thrown away after all, for one on another range or at
    another level: what it lost is none of the run's."""
    n = len(getattr(rec, "losses", None) or [])
    if n and _NOW.kept:
        for t in _NOW.tallies:
            t["withLosses"] -= 1
            del t["losses"][-n:]
