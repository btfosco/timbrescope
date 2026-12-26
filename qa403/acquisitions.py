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
    again: Tuple[Callable[[Any], bool], ...] = ()
    before: Tuple[Callable[[], Any], ...] = ()
    kept: bool = True
    counts: bool = True
    tally: Optional["Tally"] = None


_NOW = _Doing()


class Account:
    """What the count holds of one record: it goes with it (Recording.account), so that it can be taken back."""

    def __init__(self, losses: List[dict], repeated: bool, of: Any, rate: int):
        self.losses, self.repeated, self.of, self.rate = list(losses), bool(repeated), of, int(rate)


class Tally(dict):
    """{"repeated": how many of the records that the program goes on with were made anew for a loss, "withLosses": how many
    of them may have lost frames all the same, "losses": what was lost in those, entries of Recording.losses, each with `of`:
    which acquisition it is in, and `rate`: its sample rate}."""

    def __init__(self):
        super().__init__(repeated=0, withLosses=0, losses=[])
        self.accounts: List[Account] = []

    def _sum(self) -> None:
        lossy = [a for a in self.accounts if a.losses]
        self.update(repeated=sum(a.repeated for a in self.accounts), withLosses=len(lossy),
                    losses=[dict(e, of=a.of, rate=a.rate) for a in lossy for e in a.losses])

    def add(self, a: Account) -> None:
        self.accounts.append(a)
        self._sum()

    def drop(self, a: Account) -> None:
        self.accounts = [b for b in self.accounts if b is not a]
        self._sum()


def _no(rec: Any) -> bool:
    return False


@contextlib.contextmanager
def acquiring(what: Any = None, again: Union[None, bool, Callable[[Any], bool]] = None, kept: Optional[bool] = None,
              counts: Optional[bool] = None, before: Optional[Callable[[], Any]] = None) -> Iterator[None]:
    """For the acquisitions made within. `what`: which they are, kept with their losses (None: as outside; else the tone
    played, or that a waveform or nothing did).

    `again`: whether one whose record lost frames may be taken again: asked with that record, before anything more plays, and
    it only answers. False where the second would not be the first over again, since something else plays in step with it, it
    is timed from a change just made, or it is one of a series whose members have to follow on each other; and for a record
    after which the run would have stopped or played something else. Every one told, outside and in, has to say yes.
    `before`: what the second one needs first, done right before it is made, once everything has said yes.

    `kept` False: what they read is thrown away, or only waited by, so a loss in it is none of the run's: never taken again
    for it, and not counted. `counts` False: what they read only sets the input range or says whether the run may go on: taken
    again as any other, and not counted."""
    was = _NOW.what, _NOW.again, _NOW.before, _NOW.kept, _NOW.counts
    if what is not None:
        _NOW.what = what
    if again is not None and again is not True:
        _NOW.again = _NOW.again + (again or _no,)
    if before is not None:
        _NOW.before = _NOW.before + (before,)
    if kept is not None:
        _NOW.kept = _NOW.kept and kept
    if counts is not None:
        _NOW.counts = _NOW.counts and counts
    try:
        yield
    finally:
        _NOW.what, _NOW.again, _NOW.before, _NOW.kept, _NOW.counts = was


@contextlib.contextmanager
def counted() -> Iterator[Tally]:
    """The count of the acquisitions within, filled as they are made. One within another takes its own, and the outer one
    has nothing of them: a loss is said once, by whoever took it."""
    was, _NOW.tally = _NOW.tally, Tally()
    try:
        yield _NOW.tally
    finally:
        _NOW.tally = was


def used() -> bool:
    """Whether what the acquisitions read now is used."""
    return _NOW.kept


def may_repeat(rec: Any) -> bool:
    """Whether the acquisition just made, whose record rec lost frames, may be taken again."""
    return all(f(rec) for f in reversed(_NOW.again))


def prepare() -> None:
    """The second one follows at once."""
    for f in _NOW.before:
        f()


def made(rec: Any, of: Any) -> None:
    """The program goes on with this record: counted where it was made anew or has losses. `of`: what it is where nobody
    said."""
    if not (rec.losses or rec.repeated) or not (_NOW.kept and _NOW.counts):
        return
    rec.account = Account(rec.losses, rec.repeated, of if _NOW.what is None else _NOW.what, rec.fs)
    if _NOW.tally is not None:
        rec.tally = _NOW.tally
        rec.tally.add(rec.account)


def lossy(rec: Any) -> bool:
    """Whether this record may have lost frames."""
    return bool(getattr(rec, "losses", None))


def replaced(*recs: Any) -> None:
    """These records (Recordings, or None) are not used after all, thrown away for one on another range or at another level:
    what they lost, and that they were made anew, is none of the run's. Each is taken off once, however often it is told."""
    for rec in recs:
        account, tally = getattr(rec, "account", None), getattr(rec, "tally", None)
        if account is not None and tally is not None:
            tally.drop(account)


def recount(rec: Any) -> None:
    """rec's losses were worked out anew (Recording.part): the count follows."""
    account, tally = getattr(rec, "account", None), getattr(rec, "tally", None)
    if account is not None:
        account.losses = list(rec.losses)
        if tally is not None:
            tally._sum()
