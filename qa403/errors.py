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


class AboveCeiling(QA403Error):
    """A tone would exceed the output ceiling."""
