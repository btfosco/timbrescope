"""Long runs of a 1-bit modulator without holding them whole [design 5.5 "Whole-stream stability", Decision 10].

A ten-second run at DSD1024 is 490 million samples: 4 GB for the input alone at 8 bytes a sample, and several times that
while it is made and read. Here the input is asked for in pieces, the loop goes on from piece to piece
(dac.dsd.reference.ChainRun is the definition, dac.native.ChainRun the compiled one, the same bits), and a stream is
decimated in pieces that overlap by the filters' length. Nothing is approximated: the bits, the counts, the trace and
the decimated samples are those of the run held whole, bit for bit (tests/test_dsd_pieces.py). The arrangement is the
program's own.
"""
from __future__ import annotations

import warnings
from typing import Callable, Optional

import numpy as np

from dac.dsd import figures as _F
from dac.dsd import reference as _R
from dac.dsd import watch as _W
from dac.dsd.reference import TRACE_BLOCK, ChainLoop, Dither, ModResult

PIECE_SAMPLES = 1 << 22            # a piece: 32 MB of input. A whole number of trace blocks, and of any vector unit's
                                   # width, so that numpy's sine and cosine meet the same groups of samples as in one
                                   # array
DECIMATED_PIECE = 1 << 12          # decimated samples made at a time

Source = Callable[[int, int], np.ndarray]     # source(start, stop): that stretch of the input, float64


def _chain_run(loop: ChainLoop, dither: Dither, native: Optional[bool]):
    if native is False:
        return _R.ChainRun(loop, dither)
    from dac import native as N
    if N.available():
        return N.ChainRun(loop, dither)
    why = N.unavailable_reason() or "the compiled library is not available"
    if native is True:
        raise N.NativeUnavailable(why)
    warnings.warn(f"The compiled modulator is not available ({why}); the plain-Python reference runs instead, "
                  f"which is slow.", N.SlowFallback, stacklevel=3)
    return _R.ChainRun(loop, dither)


def modulate(source: Source, n: int, loop: ChainLoop, dither: Dither = Dither(), *, keep_bits: bool = True,
             piece: int = PIECE_SAMPLES, native: Optional[bool] = None) -> ModResult:
    """dac.dsd.modulate.modulate for an input of n samples given by `source`, asked for in order in pieces of `piece`
    samples (a whole number of TRACE_BLOCK): the same bits, counts and trace. With keep_bits False the result's bits
    are None and nothing of the run's length is held but the trace. `native` as dac.dsd.modulate has it. Between two
    pieces it is asked whether the run is still wanted (dac.dsd.watch)."""
    n, piece = int(n), int(piece)
    if n < 0:
        raise ValueError(f"a run has no fewer than 0 samples, not {n}")
    if piece < 1 or piece % TRACE_BLOCK:
        raise ValueError(f"a piece is a whole number of {TRACE_BLOCK} samples, not {piece}")
    run = _chain_run(loop, dither, native)
    bits = np.empty(n, dtype=np.uint8) if keep_bits else None
    at = 0
    while True:
        _W.ask()
        end = min(n, at + piece)
        x = source(at, end)
        if np.shape(x) != (end - at,):
            raise ValueError(f"the input's stretch from {at} to {end} came as an array of shape {np.shape(x)}")
        got = run.piece(x, last=end == n)
        if bits is not None:
            bits[at:end] = got
        at = end
        if at == n:
            return run.result(bits)


def _piece(piece: int) -> int:
    if int(piece) < 1:
        raise ValueError(f"a piece is 1 sample or more, not {piece!r}")
    return int(piece)


def _margin(rate: int, out_rate: int, pass_hz: float) -> int:
    return _F.edge_samples(rate, out_rate, pass_hz) + 1


def decimate(bits_ch: np.ndarray, rate: int, out_rate: int, *, pass_hz: Optional[float] = None,
             piece: int = DECIMATED_PIECE) -> np.ndarray:
    """dac.dsd.figures.decimate made `piece` output samples at a time, each piece from the stretch of the stream it
    depends on: the same samples, holding only the output and one stretch as floating-point numbers."""
    rate, out_rate, piece = int(rate), int(out_rate), _piece(piece)
    p = _F.PASS_SHARE * out_rate if pass_hz is None else float(pass_hz)
    m = rate // out_rate
    n = len(bits_ch) // m
    if n <= piece:
        return _F.decimate(bits_ch, rate, out_rate, pass_hz=p)
    e = _margin(rate, out_rate, p)
    out = np.empty(n)
    for a in range(0, n, piece):
        _W.ask()
        b = min(n, a + piece)
        lo, hi = max(0, a - e), min(n, b + e)
        stop = len(bits_ch) if hi == n else hi * m
        out[a:b] = _F.decimate(bits_ch[lo * m:stop], rate, out_rate, pass_hz=p)[a - lo:b - lo]
    return out


def reduced(bits_ch: np.ndarray, rate: int, band_hi: float, unit: int = 1):
    """(stream, rate) to hand dac.dsd.figures' in-band readings in place of a long stream: its first decimator stages
    already run, in pieces, as far as leaves the reading as it is. `unit`: a number of samples (a signal's period) that
    must stay whole at the lower rate. The readings choose the same output rate, run the stages that are left and drop
    the same samples at the ends, so they give the same figures; where they would not, the stream comes back as it
    is."""
    rate = int(rate)
    fo = _F.out_rate_for(rate, band_hi)
    p = _F.PASS_SHARE * fo
    r = 4 * fo
    while r < rate:
        m = rate // r
        if int(unit) % m == 0 and len(bits_ch) % m == 0 and _F.out_rate_for(r, band_hi) == fo \
                and _F.edge_samples(r, fo) == _F.edge_samples(rate, fo):
            return decimate(bits_ch, rate, r, pass_hz=p), r
        r *= 2
    return bits_ch, rate


def modulation_peak(bits_ch: np.ndarray, piece: int = PIECE_SAMPLES) -> float:
    """dac.dsd.figures.modulation_peak over a long stream, in stretches that overlap by one window less a bit."""
    n, w, piece = len(bits_ch), _F.MOD_WINDOW, _piece(piece)
    if n <= piece + w:
        return _F.modulation_peak(bits_ch)
    return max(_F.modulation_peak(bits_ch[a:min(n, a + piece + w - 1)]) for a in range(0, n - w + 1, piece))
