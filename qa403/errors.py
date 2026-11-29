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


class NotConnected(QA403Error):
    pass


class NotArmed(QA403Error):
    """A tone was asked for before the output was armed (arming comes after the hookup is confirmed)."""


class CaptureOnly(QA403Error):
    """Something was to play at 384 kHz, where the analyzer only captures."""


class AboveCeiling(QA403Error):
    """A tone would exceed the output ceiling."""


class Silenced(QA403Error):
    """A stream stopped part way because its signal lost its authorisation (the outputs disarmed): the rest of it was
    not handed to the analyzer."""
