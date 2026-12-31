"""What the profile scripts share: the chain-loop probe (chainprobe.c, built and loaded here), the 1 kHz sines the
profiles were measured with (bare, and as render() gives it to the modulator), and a temporary folder for the compiled
libraries.

The probe is compiled into a temporary folder with the program's own compiler and flags (dac.native.find_compiler,
dac.native.CFLAGS); when TIMBRESCOPE_NATIVE_DIR is not set, the program's compiled loop goes into a temporary folder
too, so the scripts leave nothing behind. Not imported by the program.
"""
from __future__ import annotations

import atexit
import ctypes
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Sequence

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SOURCE = Path(__file__).with_name("chainprobe.c")
_SCRATCH: Optional[Path] = None
_LIB: Optional[ctypes.CDLL] = None


class ProbeRun(ctypes.Structure):
    """chainprobe.c's probe_run: what a run carries from piece to piece, and its counts."""
    _fields_ = [("s", ctypes.c_double * 64), ("smax", ctypes.c_double * 64), ("clips", ctypes.c_int64 * 64),
                ("rng", ctypes.c_uint64), ("index", ctypes.c_int64), ("first_i", ctypes.c_int64),
                ("first_k", ctypes.c_int64), ("void_i", ctypes.c_int64), ("overloads", ctypes.c_int64)]


def scratch() -> Path:
    """A temporary folder for this process, removed when it exits."""
    global _SCRATCH
    if _SCRATCH is None:
        _SCRATCH = Path(tempfile.mkdtemp(prefix="dac-profiles-"))
        atexit.register(shutil.rmtree, str(_SCRATCH), True)
    return _SCRATCH


def native_dir() -> None:
    """Point the program's compiled loop at a temporary folder unless the caller chose one: call before anything
    imports and runs dac.native."""
    if not os.environ.get("TIMBRESCOPE_NATIVE_DIR"):
        os.environ["TIMBRESCOPE_NATIVE_DIR"] = str(scratch() / "native")


def _build() -> ctypes.CDLL:
    from dac import native as N
    cc, why = N.find_compiler()
    if cc is None:
        raise RuntimeError(f"no C compiler for the probe: {why}")
    out = scratch() / ("chainprobe" + N.EXT)
    link = ["-dynamiclib"] if sys.platform == "darwin" else ["-shared"]
    libs = [] if sys.platform == "darwin" else ["-lm"]
    r = subprocess.run([cc, *N.CFLAGS, *link, "-o", str(out), str(SOURCE), *libs], capture_output=True, text=True,
                       timeout=N.BUILD_TIMEOUT_S)
    if r.returncode != 0:
        raise RuntimeError(f"the probe did not build: {r.stderr.strip()}")
    lib = ctypes.CDLL(str(out))
    D, U = ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_uint8)
    lib.chainprobe.restype = ctypes.c_int64
    lib.chainprobe.argtypes = [D, ctypes.c_int64, D, D, D, ctypes.c_int64, ctypes.c_double, ctypes.c_double,
                               ctypes.c_double, ctypes.c_int64, U, ctypes.POINTER(ProbeRun)]
    lib.chainprobe_size.restype = ctypes.c_int
    lib.chainprobe_size.argtypes = []
    if lib.chainprobe_size() != ctypes.sizeof(ProbeRun):
        raise RuntimeError("the probe's run does not match this script")
    return lib


def lib() -> ctypes.CDLL:
    global _LIB
    if _LIB is None:
        _LIB = _build()
    return _LIB


def run(x: np.ndarray, loop: Any, pp: float, seed: int, early: int,
        clip: Optional[Sequence[float]] = None) -> Dict[str, Any]:
    """One channel through the chain loop `loop` from the zero state, dither `pp` steps peak-to-peak seeded `seed`
    (a SplitMix64 seed, as dac.native takes it), stopping at the first clip on one of the first `early` states. `clip`
    replaces the loop's clip levels. Returns the bits run, each state's largest magnitude (smax), the clips per
    state, the first clip's sample and state (first_i, first_k; -1 when none), the first early clip's sample (void_i;
    -1 when the run is not void) and the quantiser overloads."""
    x = np.ascontiguousarray(x, dtype=np.float64)
    return run_source(lambda a, b: x[a:b], x.size, loop, pp, seed, early, clip, keep_bits=True)


def run_source(source: Callable[[int, int], np.ndarray], n: int, loop: Any, pp: float, seed: int, early: int,
               clip: Optional[Sequence[float]] = None, *, keep_bits: bool = False,
               piece: Optional[int] = None) -> Dict[str, Any]:
    """run() for an input of n samples given a stretch at a time (dac.dsd.pieces.Source), so that a long run is never
    held whole: the same counts, whatever the pieces. The bits are left out unless keep_bits."""
    from dac.dsd.pieces import PIECE_SAMPLES
    from dac.dsd.reference import MASK64
    n, order, piece = int(n), int(loop.order), PIECE_SAMPLES if piece is None else int(piece)
    if n < 0 or piece < 1:
        raise ValueError(f"a run has 0 samples or more in pieces of 1 or more, not {n} in pieces of {piece}")
    c = np.ascontiguousarray(loop.c, dtype=np.float64)
    g = np.ascontiguousarray(loop.g, dtype=np.float64)
    cl = np.ascontiguousarray(loop.clip if clip is None else clip, dtype=np.float64)
    for what, a in (("c", c), ("g", g), ("clip", cl)):
        if a.shape != (order,):                          # (the probe reads `order` of each)
            raise ValueError(f"a loop of order {order} has {order} values of {what}, not an array of shape {a.shape}")
    bits = np.zeros(n, np.uint8) if keep_bits else None
    st = ProbeRun(rng=int(seed) & MASK64, first_i=-1, first_k=-1, void_i=-1)
    D, U = ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_uint8)
    for a in range(0, n, piece):
        x = np.ascontiguousarray(source(a, min(n, a + piece)), dtype=np.float64)
        if x.size != min(n, a + piece) - a:
            raise ValueError("the source gave another number of samples than it was asked for")
        done = lib().chainprobe(x.ctypes.data_as(D), x.size, c.ctypes.data_as(D), g.ctypes.data_as(D),
                                cl.ctypes.data_as(D), order, float(loop.b0), float(loop.step), float(pp), int(early),
                                None if bits is None else bits[a:].ctypes.data_as(U), ctypes.byref(st))
        if done < 0:
            raise ValueError("the probe refused its arguments")
        if st.void_i >= 0:
            break
    out = {"smax": np.array(st.smax[:order]), "clips": list(st.clips[:order]), "first_i": st.first_i,
           "first_k": st.first_k, "void_i": st.void_i, "overloads": st.overloads, "done": int(st.index)}
    if bits is not None:
        out["bits"] = bits[:st.index]
    return out


def sine(rate: int, db: float, seconds: float) -> np.ndarray:
    """A bare 1 kHz sine at `db` dB SA-CD (0 dB SA-CD is a peak of half full modulation), at full level from its first
    sample: on the PCM family's loop (dac.grid.loop_length), its phase formed exactly in integers. The swings are
    taken on it; the highest levels are measured on production_sine."""
    return sine_source(rate, db)(0, int(seconds * rate))


def sine_source(rate: int, db: float) -> Callable[[int, int], np.ndarray]:
    """sine() a stretch at a time (dac.dsd.pieces.Source)."""
    from dac import grid as G
    from dac.dsd import render as R
    fam = R.family_rate(rate)
    n, k = G.loop_length(fam, 1000.0)
    per = n * (rate // fam)

    def source(start: int, stop: int) -> np.ndarray:
        i = np.arange(start, stop, dtype=np.int64)
        return 0.5 * 10 ** (db / 20.0) * np.cos(2 * np.pi * ((k * i) % per) / per)
    return source


def production_source(prof: Any, db: float, seconds: float, seed: int) -> Any:
    """The input render() gives the left channel's modulator for a 1 kHz sine at `db` dB SA-CD, `seconds` long, seed
    `seed`, through the profile `prof`, a stretch at a time (dac.dsd.render.channel_source; its length is `.n`): faded
    in from silence and out again, divided by the loop's signal transfer and corrected by the level read from the
    stream, so that a run of it with the dither seed dac.dsd.render.channel_seed(seed, 0) is the rendered stream's
    left channel bit for bit [design 5.5]. It costs one run of the loop (the level's reading) besides the run it is made
    for."""
    from dac import model as M
    from dac.dsd import render as R
    spec = M.spec("sine", prof.rate, bits=1, fmt="dsd", level=float(db), seed=int(seed), profile=prof.name)
    return R.channel_source(spec, seconds=seconds, channel=0, prof=prof)


def production_sine(prof: Any, db: float, seconds: float, seed: int) -> np.ndarray:
    """production_source's whole input in one array."""
    x = production_source(prof, db, seconds, seed)
    return x(0, x.n)


def keys(args: Sequence[str]) -> list:
    """Profile keys from NAME@RATE arguments, or every profile when there are none. A loop still to be measured
    (profiles.DESIGNS_TO_MEASURE) runs only when it is named."""
    from dac.dsd import profiles as P
    if not args:
        return list(P.PROFILES)
    out = []
    for a in args:
        name, rate = a.split("@")
        P.to_measure(name, int(rate))                   # refuses an unknown one
        out.append((name, int(rate)))
    return out
