"""A DSD harmonic under the noise whose stream line could not be read: the "<" is on what was read, and the reading's
standing says so, and that it is no bound on the DAC's own harmonic [design 5.5, 11.2]: the stream's line adds to the
DAC's as a vector and may cancel it. The figures are the ones read, whatever the words.

The parts are tests/test_fix_dac-pathcheck_dop.py's: a rendered stream played to a simulated DAC; without a C compiler
the file is skipped."""
import importlib

import pytest

from dac.meas import dsd as D
from dac.model import MeasInput

_DOP = importlib.import_module("test_fix_dac-pathcheck_dop")
native, streams = _DOP.native, _DOP.streams           # the module's fixtures


def _inp(part):
    return MeasInput(parts={part.name: part}, settings={"dac": {"bandEdge": 20000.0, "notchQ": 3.0},
                                                        "mainsHz": 50.0, "path": {"extL": 0.0, "extR": 0.0}})


def _harmonics(part, ch="L"):
    return [r for r in D._harmonics(_inp(part), part, ch) if not r.key.endswith("Sent")]


@pytest.fixture(scope="module")
def noisy(streams):
    """0 dB SA-CD through a DAC whose noise (1 mV) hides the harmonics."""
    return _DOP.Player(_DOP._dac(noise_v=1e-3)).part("dsd:t0", streams["dsd:t0"])


def test_the_bound_is_said_to_be_on_what_was_read_and_not_on_the_dac(noisy, monkeypatch):
    monkeypatch.setattr(D, "_stream_line_dbc", lambda *a: (None, False))
    rs = _harmonics(noisy)
    under = [r for r in rs if r.bound == "<"]
    assert under, [(r.key, r.value, r.bound) for r in rs]
    for r in under:
        words = r.standing.text
        assert r.standing.word == "not judged" and r.interval is None
        assert '"<"' in words and "the level read is under the noise" in words, words                       # what the sign is on
        assert "not a bound on the DAC's own" in words, words                           # and what it is not
        assert "no bound" not in words, words                                           # beside a "<", never "no bound"


def test_the_words_move_no_figure(noisy, monkeypatch):
    """The control: with the stream's line read, the same harmonics are bounds on the DAC's own, the stream's line
    allowed for, and no such words are said."""
    read = _harmonics(noisy)
    for r in read:
        assert r.bound != "<" or "not a bound on the DAC's own" not in r.standing.text, r.standing.text
    monkeypatch.setattr(D, "_stream_line_dbc", lambda *a: (None, False))
    unread = _harmonics(noisy)
    assert [(r.key, r.value, r.bound) for r in unread] == [(r.key, r.value, r.bound) for r in read]
    assert [r.key for r in read if r.bound == "<"], [(r.key, r.value, r.bound) for r in read]


def test_the_document_says_the_same():
    from pathlib import Path
    text = " ".join((Path(__file__).resolve().parents[1] / "docs" / "api.md").read_text(encoding="utf-8").split())
    at = text.index("stream line could not be read is `not judged`")
    said = text[at:at + 330]
    assert "with no bound" not in said and "`<`" in said and "not a bound on the DAC's own" in said, said
