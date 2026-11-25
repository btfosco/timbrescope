"""One channel through a 1-bit modulator loop: the compiled loop when it is available, else the reference
[design 5.5 "Speed", Decision 10]. Choosing between them is the program's own arrangement; the loops themselves are
defined, with their sources, in dac.dsd.reference.

``dac.native`` holds the compiled loops, which give the same bits and counts as ``dac.dsd.reference.run`` ([design
T28], bit for bit). When the library is not available (no C compiler, a failed build, or ``TIMBRESCOPE_NATIVE=off``) the
plain-Python reference runs instead, with a notice through ``warnings.warn`` (``dac.native.SlowFallback``) that it is
slow (tens of times slower than the compiled loop, which takes a few hundredths of a second per second of DSD64).

The compiled loops leave ``ModResult.q`` empty: a check that needs the quantiser's input per sample calls
``reference.run(..., keep_q=True)`` on a short run.

Tests set ``TIMBRESCOPE_NATIVE_DIR`` to their own temporary folder before calling this, since the first call may
build the library into the cache.
"""
from __future__ import annotations

import warnings
from typing import Optional

import numpy as np

from dac.dsd import reference
from dac.dsd.reference import ChainLoop, Dither, ErrorFeedbackLoop, ModResult


def modulate(x: np.ndarray, loop, dither: Dither = Dither(), *, native: Optional[bool] = None) -> ModResult:
    """Run ``x`` (one channel, at the DSD rate) through ``loop`` from the zero state.

    ``native`` None: the compiled loop when available, else the reference with a notice. True: the compiled loop or
    ``dac.native.NativeUnavailable`` saying why not. False: the reference, without a notice.
    """
    if not isinstance(dither, Dither):
        raise ValueError("dither must be a Dither")
    if not isinstance(loop, (ErrorFeedbackLoop, ChainLoop)):
        raise ValueError(f"unknown loop type {type(loop).__name__}")
    if native is False:
        return reference.run(x, loop, dither)
    from dac import native as N
    if N.available():
        if isinstance(loop, ErrorFeedbackLoop):
            return N.mod_error_feedback(x, loop, dither)
        return N.mod_chain(x, loop, dither)
    why = N.unavailable_reason() or "the compiled library is not available"
    if native is True:
        raise N.NativeUnavailable(why)
    warnings.warn(f"The compiled modulator is not available ({why}); the plain-Python reference runs instead, "
                  f"which is slow.", N.SlowFallback, stacklevel=2)
    return reference.run(x, loop, dither)
