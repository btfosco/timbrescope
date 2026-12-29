"""Errors, each saying what to do about it."""
from __future__ import annotations


class QA403Error(Exception):
    """Base class for everything this package raises on purpose."""


class AnalyzerNotFound(QA403Error):
    pass


class AnalyzerBusy(QA403Error):
    pass


class Unplugged(QA403Error):
    pass


class TransferError(QA403Error):
    pass


class ShortRead(TransferError):
    """A transfer of a continuous stream that came back with fewer bytes than asked for: `data` is what it brought. The
    stream itself goes on: the next get() has the next transfer."""

    def __init__(self, message: str, data: bytes):
        super().__init__(message)
        self.data = data


class NotConnected(QA403Error):
    pass


class NotArmed(QA403Error):
    """A tone was asked for before the output was armed (arming comes after the hookup is confirmed)."""


class CaptureOnly(QA403Error):
    """Something was to play at 384 kHz, where the analyzer only captures."""


class AboveCeiling(QA403Error):
    """A tone would exceed the output ceiling."""


class OtherUnit(QA403Error):
    """The analyzer opened is not the one expected (another serial, or none readable): closed again, with only the
    stop command written to it, which opening any analyzer sends."""


class Silenced(QA403Error):
    """A stream stopped part way because its signal lost its authorisation (the outputs disarmed): the rest of it was
    not handed to the analyzer."""
