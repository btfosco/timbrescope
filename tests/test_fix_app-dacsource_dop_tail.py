"""The demo's player carries a DSD file whole by DoP: a last word the file fills only in part keeps the file's bits
and has the rest filled with the silence pattern, on the pattern's own byte grid [DoP 1.1 §2; DSF 1.01 Annotation 2;
DSDIFF 1.5 §3.3]. The player is given a stand-in DAC that keeps what it is asked to play."""
from types import SimpleNamespace

import numpy as np
import pytest

from app import dacsource as DS
from dac.files import manifest as MF
from dac.files.dsdiff import write_dsdiff
from dac.files.dsf import write_dsf

DSD64 = 2822400


class _Dac:
    def __init__(self):
        self.played = None

    def stop(self, t):
        pass

    def play(self, **kw):
        self.played = kw


def _bits(data: bytes, n: int) -> np.ndarray:
    """n bits in time order from bytes read most significant bit first, the same on two channels."""
    b = np.unpackbits(np.frombuffer(data, dtype=np.uint8))[:n]
    return np.repeat(b[:, None], 2, axis=1).astype(np.uint8)


def _payloads(tmp_path, monkeypatch, container, bits):
    path = tmp_path / ("t." + container)
    (write_dsf if container == "dsf" else write_dsdiff)(path, bits, DSD64)
    entry = SimpleNamespace(path=path.name, container=container)
    monkeypatch.setattr(MF.Manifest, "read", staticmethod(lambda folder: SimpleNamespace(entry=lambda n: entry)))
    dac = _Dac()
    DS.demo_player(tmp_path, dac, now=lambda: 0.0)(1)
    words = dac.played["frames"](0, 4)
    return [int(w) & 0xFFFF for w in words[:, 0]], [int(w) & 0xFFFF for w in words[:, 1]]


@pytest.mark.parametrize("container", ["dsf", "dsdiff"])
def test_a_last_partial_word_is_played(tmp_path, monkeypatch, container):
    left, right = _payloads(tmp_path, monkeypatch, container, _bits(b"\x12\x34\xAB", 24))
    assert left[:3] == [0x1234, 0xAB69, 0x6969] and right == left


def test_a_dsf_tail_that_ends_within_a_byte(tmp_path, monkeypatch):
    # twenty bits: 0x12, 0x34 and the first four of 0xAB; the pattern 0x69 goes on from its own bit five
    left, _ = _payloads(tmp_path, monkeypatch, "dsf", _bits(b"\x12\x34\xAB", 20))
    assert left[:3] == [0x1234, 0xA969, 0x6969]
