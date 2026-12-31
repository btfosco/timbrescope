"""The compiled inner loops [design 5.5, 8.2 "Speed", 14; design Decision 10]: the 1-bit modulators (matching
dac.dsd.reference bit for bit; the loops and the papers they come from are cited there) and the resampler's row kernel
(a Kaiser-windowed sinc read from a table, as dac.clock.resample defines it). Building, caching and checking the
library are the program's own.

The C source, ``dacnative.c``, ships beside this file as package data; the library built from it is never committed.
On first use it is looked for in the cache and, when absent, built there with the system's C compiler:

- the cache is ``$TIMBRESCOPE_NATIVE_DIR`` when that is set, else ``~/Library/Caches/Timbrescope/native`` on macOS
  or ``~/.cache/timbrescope/native`` elsewhere (never under ``~/.timbrescope``);
- the file is ``libdacnative-<first 12 hex of the source's sha256>-<machine>.dylib`` (``.so`` elsewhere), so a
  changed source gets a new library and an old one is never loaded for it. The compiler's flags are written in the
  source's first comment, so they are covered by the hash too. ``<machine>`` is the running Python's processor
  (``arm64``, ``x86_64``), so an Apple silicon Python and an Intel one under Rosetta sharing the cache each keep their
  own library instead of rebuilding each other's;
- it is compiled into a temporary name in the same folder and moved into place with ``os.replace``, so several
  processes building at once never load a half-written file;
- the compiler is ``$TIMBRESCOPE_NATIVE_CC`` when set, else the first of ``cc``, ``clang``, ``gcc`` on the path;
- a missing compiler or a failed build makes ``available()`` False, with the reason kept for the notice
  (``unavailable_reason()``), never an exception; ``TIMBRESCOPE_NATIVE=off`` forces the plain references;
- the file's name ties it to the source, not to this program's build of it: so each build keeps the built file's
  SHA-256 in a record of its own, in a folder inside the cache (``<cache>/digests``, so the folder the variable names
  holds everything the program writes there), and a cached file is loaded only when its bytes give that digest. A
  missing record or a mismatch (a file altered or planted under the right name) means build again, never load. A library that loads
  then runs one short known-answer check against the plain-Python references (the modulators, the dither generator
  and the resampler's rows) before anything is computed with it; a library that fails it is not used. Building a new
  library removes those left in the cache for other versions of the source, with their records, when each is still
  the file that was built (a regular file whose bytes give its record's digest); anything else under such a name stays,
  and a build that could not take the cache's lock removes nothing.

In the installed app (Timbrescope.app from the disk image, scripts/make_installer.py) none of that happens: the library
was compiled when the app was built and lies beside this module (``BUILT_IN``). It is loaded from there, held to the same
known-answer check, and nothing is looked for in the cache, compiled or written; ``TIMBRESCOPE_NATIVE_DIR`` and
``TIMBRESCOPE_NATIVE_CC`` mean nothing there, and ``TIMBRESCOPE_NATIVE=off`` forces the plain references as ever.

Tests set ``TIMBRESCOPE_NATIVE_DIR`` to their own temporary folder (``monkeypatch.setenv``) before anything here can
build, so the suite never writes outside temporary folders.

``-ffp-contract=off`` matters: clang fuses ``a * b + c`` into one rounding by default (on arm64 especially) and the
bits would then differ from the Python reference; ``-ffast-math`` (reassociation) is never used for the same reason.
"""
from __future__ import annotations

import ctypes
import hashlib
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Dict, Optional, Tuple

import numpy as np

from dac.errors import DacError

SOURCE = Path(__file__).with_name("dacnative.c")
ABI = 4                                 # dacnative_abi() of the source this module binds
ENV_DIR = "TIMBRESCOPE_NATIVE_DIR"
ENV_SWITCH = "TIMBRESCOPE_NATIVE"       # "off" forces the plain references
ENV_CC = "TIMBRESCOPE_NATIVE_CC"
COMPILERS = ("cc", "clang", "gcc")
# The flags are also written in dacnative.c's first comment (a test holds the two together), so the file's hash
# names the flags as well as the code.
CFLAGS = ("-O2", "-std=c99", "-fPIC", "-ffp-contract=off", "-fno-fast-math")
BUILD_TIMEOUT_S = 120.0
EXT = ".dylib" if sys.platform == "darwin" else ".so"
BUILT_IN = Path(__file__).with_name("libdacnative" + EXT)      # the installed app's library, compiled when it was built
_MAX_POS = float(2 ** 62)               # an output position beyond this cannot be a frame number
DIGESTS_NAME = "digests"                # the folder inside the cache that keeps each built library's SHA-256
DIGEST_SUFFIX = ".sha256"               # a library's record in it: <library name>.sha256, the hex digest
LOAD_TRIES = 3                          # a library replaced by another process between its check and its load: again
# The names build() gives libraries: only such files are ever removed from the cache as left by another source.
_LIB_NAME = re.compile(r"libdacnative-([0-9a-f]{12})-([a-z0-9_]+)(\.dylib|\.so)")
KNOWN_ANSWER_N = 256                    # samples the known-answer check runs through each modulator at load


class BuildFailed(DacError):
    """The library could not be built (no compiler, or the compiler failed); the message says why."""


class NativeUnavailable(DacError):
    """A compiled loop was asked for and the library is not available; the message says why."""


class SlowFallback(RuntimeWarning):
    """The notice that the plain-Python (or NumPy) reference runs because the compiled library is not available."""


_lock = threading.RLock()
_loaded: Dict[str, ctypes.CDLL] = {}            # library path -> the loaded library
_failed: Dict[Tuple[str, str], str] = {}        # (library path, compiler asked for) -> why it is not available
_hash_cache: Dict[Tuple[int, int], str] = {}    # (source mtime_ns, size) -> sha256 hex
_built: Dict[str, str] = {}                     # library path -> sha256 of the file this process built there


# --- where the library lives ---------------------------------------------------------------------------------------

def installed_app() -> bool:
    """This is the installed app (packaged with its own Python), not a checkout."""
    return bool(getattr(sys, "frozen", False))


def source_hash() -> str:
    """The sha256 (hex) of dacnative.c as it is now."""
    st = SOURCE.stat()
    key = (st.st_mtime_ns, st.st_size)
    h = _hash_cache.get(key)
    if h is None:
        h = hashlib.sha256(SOURCE.read_bytes()).hexdigest()
        _hash_cache.clear()
        _hash_cache[key] = h
    return h


def machine() -> str:
    """The running Python's processor as a file-name word (arm64, x86_64; "unknown" when it does not say)."""
    m = re.sub(r"[^a-z0-9_]+", "_", (platform.machine() or "").strip().lower()).strip("_")
    return m or "unknown"


def library_name() -> str:
    """libdacnative-<first 12 hex of the source's sha256>-<machine>.dylib (.so elsewhere)."""
    return f"libdacnative-{source_hash()[:12]}-{machine()}{EXT}"


def cache_dir() -> Path:
    """$TIMBRESCOPE_NATIVE_DIR, else the platform's per-user cache folder for the program."""
    env = os.environ.get(ENV_DIR, "").strip()
    if env:
        return Path(env).expanduser()
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "Timbrescope" / "native"
    return Path.home() / ".cache" / "timbrescope" / "native"


def digest_dir(dest: Optional[Path] = None) -> Path:
    """The folder that keeps the built libraries' SHA-256 records: inside the cache folder (``<cache>/digests``), so
    a folder named by TIMBRESCOPE_NATIVE_DIR holds all the program writes for it (removing it removes them), and the
    records go wherever the libraries can. Its name is not a library's, so nothing removes it as one."""
    d = Path(dest) if dest is not None else cache_dir()
    return d / DIGESTS_NAME


def record_path(lib_path: Path) -> Path:
    """The SHA-256 record of the library at lib_path."""
    p = Path(lib_path)
    return digest_dir(p.parent) / (p.name + DIGEST_SUFFIX)


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def recorded_sha256(lib_path: Path) -> Optional[str]:
    """The digest kept in the record when the library at lib_path was built, or None. Only a regular file is read
    (opened without waiting, so a FIFO or a device under the record's name is no record, never a hang)."""
    try:
        fd = os.open(record_path(lib_path), os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
        with os.fdopen(fd, "rb") as fh:
            if not stat.S_ISREG(os.fstat(fh.fileno()).st_mode):
                return None
            text = fh.read(256).decode("ascii").strip()
    except (OSError, ValueError, BuildFailed):
        return None
    return text if re.fullmatch(r"[0-9a-f]{64}", text) else None


@contextmanager
def _cache_lock(dest: Path):
    """An exclusive lock (flock) on the cache's records while a library is put in place with its record, or checked
    and loaded, so two processes never pair one's library with the other's record. Best effort: a records folder that
    can't be made means no lock (a mismatch then only means build again). Yields whether the lock is held."""
    fd = None
    try:
        import fcntl
        d = digest_dir(dest)
        d.mkdir(parents=True, exist_ok=True)
        fd = os.open(d / ".lock", os.O_RDWR | os.O_CREAT, 0o644)
        fcntl.flock(fd, fcntl.LOCK_EX)
    except (OSError, ImportError, BuildFailed):
        if fd is not None:
            os.close(fd)
        fd = None
    try:
        yield fd is not None
    finally:
        if fd is not None:
            os.close(fd)                # closing the descriptor lets the flock go


def _keep_record(final: Path, digest: str) -> None:
    """Write the library's SHA-256 record atomically; a record that can't be written leaves only this process able
    to load it (the next one builds again)."""
    try:
        rp = record_path(final)
        rp.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".rec-", suffix=".tmp", dir=str(rp.parent))
        with os.fdopen(fd, "w", encoding="ascii") as fh:
            fh.write(digest + "\n")
        os.replace(tmp, rp)
    except (OSError, BuildFailed):
        pass


def _remove_old(dest: Path, final: Path) -> None:
    """Remove the libraries (and their records) left in the cache for other versions of the source; this source's
    library for another processor is kept (a Python under Rosetta shares the cache), and nothing else is touched.
    A name is not proof of a build, so only a regular file (not a link) whose bytes give the digest in its record is
    removed; one changed since its build, one without a record, and a link stay, with their records. Called only with
    the cache lock held. The file removed is the one whose bytes were checked: one put under the name meanwhile (a
    different file, size or time) stays; what is replaced between that last look and the unlink cannot be told."""
    want = _LIB_NAME.fullmatch(final.name)
    try:
        names = os.listdir(dest)
    except OSError:
        return
    for name in names:
        m = _LIB_NAME.fullmatch(name)
        if m is None or name == final.name or (want is not None and m.group(1) == want.group(1)):
            continue
        old = Path(dest) / name
        try:
            before = os.lstat(old)
            if not stat.S_ISREG(before.st_mode):
                continue
            recorded = recorded_sha256(old)
            if recorded is None or file_sha256(old) != recorded:
                continue
            after = os.lstat(old)
            if ((after.st_mode, after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns)
                    != (before.st_mode, before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns)):
                continue
        except OSError:
            continue
        for p in (old, record_path(old)):
            try:
                p.unlink()
            except (OSError, BuildFailed):
                pass


def switched_off() -> bool:
    return os.environ.get(ENV_SWITCH, "").strip().lower() in ("off", "0", "no", "false")


# --- the compiler and the build ------------------------------------------------------------------------------------

def find_compiler(cc: Optional[str] = None) -> Tuple[Optional[str], str]:
    """(the compiler's path, "") or (None, why there is none). ``cc`` (else $TIMBRESCOPE_NATIVE_CC) names one;
    otherwise the first of cc, clang, gcc on the path."""
    asked = cc if cc is not None else os.environ.get(ENV_CC, "").strip() or None
    names = (asked,) if asked else COMPILERS
    found = None
    for name in names:
        if os.sep in name or (os.altsep and os.altsep in name):
            p = Path(name).expanduser()
            if p.is_file() and os.access(p, os.X_OK):
                found = str(p)
        else:
            found = shutil.which(name)
        if found:
            break
    if not found:
        what = f"no C compiler at {asked}" if asked else "no C compiler (cc, clang or gcc) on the path"
        return None, what
    if sys.platform == "darwin" and found.startswith("/usr/bin/") and not _developer_tools():
        # /usr/bin/cc without the command line developer tools only offers to install them, in a dialog
        return None, "the command line developer tools are not installed, so there is no C compiler"
    return found, ""


def _developer_tools() -> bool:
    try:
        r = subprocess.run(["/usr/bin/xcode-select", "-p"], capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0 and bool(r.stdout.strip())


def compile_command(cc: str, out: Path) -> list:
    link = ["-dynamiclib"] if sys.platform == "darwin" else ["-shared"]
    libs = [] if sys.platform == "darwin" else ["-lm"]
    return [cc, *CFLAGS, *link, "-o", str(out), str(SOURCE), *libs]


def build(dest_dir: Optional[Path] = None, cc: Optional[str] = None) -> Path:
    """Compile dacnative.c into ``dest_dir`` (default: the cache) under its hashed name and return its path.

    Built into a temporary name in the same folder and moved into place atomically. Raises BuildFailed saying why
    when there is no compiler or the compiler fails (``available()`` catches it and keeps the reason)."""
    if installed_app():
        raise BuildFailed("the installed app has its compiled library built in and compiles nothing")
    compiler, why = find_compiler(cc)
    if compiler is None:
        raise BuildFailed(why)
    if not SOURCE.is_file():
        raise BuildFailed(f"the C source is missing ({SOURCE})")
    dest = Path(dest_dir) if dest_dir is not None else cache_dir()
    try:
        dest.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=".libdacnative-", suffix=".tmp" + EXT, dir=str(dest))
        os.close(fd)
    except OSError as e:
        raise BuildFailed(f"cannot write to {dest}: {e.strerror or e}")
    tmp = Path(tmp_name)
    final = dest / library_name()
    try:
        try:
            r = subprocess.run(compile_command(compiler, tmp), capture_output=True, text=True,
                               timeout=BUILD_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            raise BuildFailed(f"the C compiler took longer than {BUILD_TIMEOUT_S:.0f} s")
        except OSError as e:
            raise BuildFailed(f"the C compiler {compiler} could not be run: {e.strerror or e}")
        if r.returncode != 0:
            said = (r.stderr or r.stdout or "").strip().splitlines()
            tail = " ".join(said[-3:])[:400] if said else "no message"
            raise BuildFailed(f"the C compiler {compiler} failed (exit {r.returncode}): {tail}")
        if not tmp.is_file() or tmp.stat().st_size == 0:
            raise BuildFailed(f"the C compiler {compiler} wrote no library")
        digest = file_sha256(tmp)
        with _cache_lock(dest) as locked:      # the library and its record go into place together
            os.replace(tmp, final)
            _built[str(final)] = digest
            _keep_record(final, digest)
            if locked:                         # removing others' files only where no other build can be at work
                _remove_old(dest, final)
    finally:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            pass
    return final


# --- loading -------------------------------------------------------------------------------------------------------

_D = ctypes.POINTER(ctypes.c_double)
_U8 = ctypes.POINTER(ctypes.c_uint8)
_I64 = ctypes.POINTER(ctypes.c_int64)
_F = ctypes.POINTER(ctypes.c_float)


class ChainState(ctypes.Structure):
    """dacnative.c's chain_state: what a chain loop carries from piece to piece besides its states and clip counts."""
    _fields_ = [("rng", ctypes.c_uint64), ("index", ctypes.c_int64), ("overloads", ctypes.c_int64),
                ("q_max", ctypes.c_double), ("max_state", ctypes.c_double), ("block_max", ctypes.c_double)]


def _bind(lib: ctypes.CDLL) -> None:
    i64, u64, dbl = ctypes.c_int64, ctypes.c_uint64, ctypes.c_double
    lib.dacnative_abi.restype = ctypes.c_int
    lib.dacnative_abi.argtypes = []
    lib.dacnative_trace_block.restype = ctypes.c_int
    lib.dacnative_trace_block.argtypes = []
    lib.dacnative_splitmix.restype = None
    lib.dacnative_splitmix.argtypes = [u64, i64, _D]
    lib.dacnative_error_feedback.restype = ctypes.c_int
    lib.dacnative_error_feedback.argtypes = [_D, i64, _D, i64, dbl, dbl, dbl, u64, _U8, _D, _D, _D, _I64, _D, _D]
    lib.dacnative_chain.restype = ctypes.c_int
    lib.dacnative_chain.argtypes = [_D, i64, _D, _D, _D, i64, dbl, dbl, dbl, u64, _U8, _D, _D, _I64, _I64, _D, _D]
    lib.dacnative_chain_state_size.restype = ctypes.c_int
    lib.dacnative_chain_state_size.argtypes = []
    lib.dacnative_chain_piece.restype = i64
    lib.dacnative_chain_piece.argtypes = [_D, i64, _D, _D, _D, i64, dbl, dbl, dbl, _U8, _D, _D, _I64,
                                          ctypes.POINTER(ChainState), ctypes.c_int]
    lib.dacnative_resample_rows.restype = ctypes.c_int
    lib.dacnative_resample_rows.argtypes = [_D, i64, _D, i64, _D, i64, i64, ctypes.c_int, _D]
    vp = ctypes.c_void_p
    lib.dacnative_ring_new.restype = vp
    lib.dacnative_ring_new.argtypes = [i64, i64]
    lib.dacnative_ring_free.restype = None
    lib.dacnative_ring_free.argtypes = [vp]
    lib.dacnative_ring_space.restype = i64
    lib.dacnative_ring_space.argtypes = [vp]
    lib.dacnative_ring_write.restype = i64
    lib.dacnative_ring_write.argtypes = [vp, _F, i64]
    lib.dacnative_ring_end.restype = None
    lib.dacnative_ring_end.argtypes = [vp]
    lib.dacnative_ring_counts.restype = None
    lib.dacnative_ring_counts.argtypes = [vp, _I64]
    lib.dacnative_ring_pull.restype = i64
    lib.dacnative_ring_pull.argtypes = [vp, _F, i64, i64]
    lib.dacnative_ring_overload.restype = None
    lib.dacnative_ring_overload.argtypes = [vp, ctypes.c_uint32]
    u32p = ctypes.POINTER(ctypes.c_uint32)
    lib.dacnative_ring_layout.restype = ctypes.c_int
    lib.dacnative_ring_layout.argtypes = [vp, i64, u32p]
    lib.dacnative_ring_set_listening.restype = None
    lib.dacnative_ring_set_listening.argtypes = [vp, i64]
    lib.dacnative_ioproc_test.restype = ctypes.c_int
    lib.dacnative_ioproc_test.argtypes = [vp, i64, u32p, u32p, ctypes.POINTER(_F)]


def _load(path: Path) -> ctypes.CDLL:
    from dac.dsd.reference import TRACE_BLOCK
    lib = ctypes.CDLL(str(path))
    _bind(lib)
    if (lib.dacnative_abi() != ABI or lib.dacnative_trace_block() != TRACE_BLOCK
            or lib.dacnative_chain_state_size() != ctypes.sizeof(ChainState)):
        raise BuildFailed(f"the library at {path} does not match this program (interface "
                          f"{lib.dacnative_abi()}, block {lib.dacnative_trace_block()})")
    return lib


def _known_answer(lib: ctypes.CDLL) -> None:
    """One short check of a library just loaded against the plain-Python references: both modulator forms, dithered,
    bit for bit with their counts; the dither generator; the resampler's rows at a few positions, in both orders of
    interpolation. BuildFailed saying
    which differs, so a library that is not this program's (or a compiler that builds it wrong) is never used."""
    from dac.dsd import reference as R
    from dac.dsd.referees import FIFTH_ORDER_FF, SEVENTH_ORDER
    n = KNOWN_ANSWER_N
    x = 0.4 * np.sin(2.0 * np.pi * 997.0 / 2822400.0 * np.arange(n))
    x[:8] = 0.0                                   # the quantiser meets an exact zero too
    dither = R.Dither(pp=0.3, seed=12345)
    for name, loop, fn in (("error-feedback", SEVENTH_ORDER, _mod_error_feedback),
                           ("chain", FIFTH_ORDER_FF, _mod_chain)):
        a, b = R.run(x, loop, dither), fn(lib, x, loop, dither)
        if not (np.array_equal(a.bits, b.bits) and a.clips == b.clips and a.overloads == b.overloads
                and a.max_state == b.max_state and a.q_max == b.q_max
                and np.array_equal(a.state_trace_max, b.state_trace_max)):
            raise BuildFailed(f"the compiled {name} modulator does not give the reference's bits, so it is not used")
    whole, cut = _mod_chain(lib, x, FIFTH_ORDER_FF, dither), ChainRun(FIFTH_ORDER_FF, dither, lib)
    bits = np.concatenate([cut.piece(x[:100]), cut.piece(x[100:], last=True)])
    got = cut.result(bits)
    if not (np.array_equal(whole.bits, bits) and whole.max_state == got.max_state and whole.q_max == got.q_max
            and np.array_equal(whole.state_trace_max, got.state_trace_max)):
        raise BuildFailed("the compiled chain modulator does not give the same bits in pieces, so it is not used")
    s, want = 7, []
    for _ in range(16):
        s, u = R.splitmix64_uniform(s)
        want.append(u)
    if not np.array_equal(_splitmix(lib, 7, 16), np.asarray(want)):
        raise BuildFailed("the compiled dither generator does not give the reference's numbers, so it is not used")
    n_frac, reach = 4, 2
    table = np.cos(np.arange((n_frac + 4) * 2 * reach, dtype=np.float64)).reshape(n_frac + 4, 2 * reach)
    xs = np.sin(np.arange(16, dtype=np.float64) * 0.7)
    pos = np.array([-0.5, 0.0, 2.3, 7.75, 14.9, 16.5])
    got = {order: _resample_rows(lib, xs, pos, table, n_frac, reach, order) for order in (1, 3)}
    for o, p in enumerate(pos):                   # resample_rows' definition, linear or cubic between the table's rows
        i = int(np.floor(p))
        sfrac = (p - i) * n_frac
        r = int(np.floor(sfrac))
        t = sfrac - r
        cubic = (-t * (t - 1) * (t - 2) / 6, (t + 1) * (t - 1) * (t - 2) / 2, -(t + 1) * t * (t - 2) / 2, (t + 1) * t * (t - 1) / 6)
        idx = i - reach + 1 + np.arange(2 * reach)
        ok = (idx >= 0) & (idx < xs.size)
        for order, k in ((1, (1 - t) * table[r + 1] + t * table[r + 2]), (3, sum(w * table[r + m] for m, w in enumerate(cubic)))):
            want_o = float(np.sum(xs[idx[ok]] * k[ok]))
            if abs(got[order][o] - want_o) > 1e-12 * max(1.0, float(np.sum(np.abs(xs[idx[ok]] * k[ok])))):
                raise BuildFailed("the compiled resampler does not give the definition's sums, so it is not used")
    ring = Ring(8, 2, lib)
    try:
        frames = np.arange(24, dtype=np.float32).reshape(12, 2) / 64.0
        put = ring.write(frames)
        back = ring.pull(5, 2)
        if put != 8 or not np.array_equal(back, frames[:5]) or ring.counts()["delivered"] != 5:
            raise BuildFailed("the compiled audio ring does not give back what was put in, so it is not used")
    finally:
        ring.close()


def _load_checked(path: Path) -> Optional[ctypes.CDLL]:
    """The library at path, loaded only when its bytes give the digest kept when it was built (None when there is no
    record or they don't: build again), then held to the known-answer check (BuildFailed when it fails)."""
    with _cache_lock(path.parent):            # record and file read, and loaded, with nothing put in place meanwhile
        # the record, or this process's own build where the record could not be written
        wants = {w for w in (recorded_sha256(path), _built.get(str(path))) if w}
        if not wants or file_sha256(path) not in wants:
            return None
        lib = _load(path)
    _known_answer(lib)
    return lib


def _built_in() -> Tuple[Optional[ctypes.CDLL], Optional[Path], str]:
    """_library() in the installed app: the library built into it, or why it can't be used. Nothing is compiled."""
    key = (str(BUILT_IN), "")
    with _lock:
        lib = _loaded.get(str(BUILT_IN))
        if lib is None and key not in _failed:
            try:
                found = _load(BUILT_IN)
                _known_answer(found)
                lib = _loaded[str(BUILT_IN)] = found
            except Exception as e:           # missing, damaged or not this program's: use the references
                _failed[key] = f"the app’s compiled library could not be used ({e})"
        return (lib, BUILT_IN, "") if lib is not None else (None, None, _failed[key])


def _library() -> Tuple[Optional[ctypes.CDLL], Optional[Path], str]:
    """(library, its path, "") when available, else (None, None, why not). Never raises."""
    if switched_off():
        return None, None, f"the compiled library is turned off ({ENV_SWITCH}=off)"
    if installed_app():
        return _built_in()
    try:
        path = cache_dir() / library_name()
    except Exception as e:           # no source to hash, or no home folder for the cache
        return None, None, f"the compiled library has no place or no source: {e}"
    key = (str(path), os.environ.get(ENV_CC, ""))
    lib = _loaded.get(str(path))
    if lib is not None:
        return lib, path, ""
    why = _failed.get(key)           # read once: a reset() between a look and a read must not raise
    if why is not None:
        return None, None, why
    with _lock:
        lib = _loaded.get(str(path))
        if lib is not None:
            return lib, path, ""
        why = _failed.get(key)
        if why is not None:
            return None, None, why
        try:
            lib = None
            for attempt in range(LOAD_TRIES):
                if path.is_file():
                    try:
                        # only the file this program built (its kept digest): one altered, planted or damaged under
                        # the right name is built again (atomically), never loaded
                        lib = _load_checked(path)
                    except OSError:
                        lib = None
                if lib is not None:
                    break
                if attempt + 1 == LOAD_TRIES:
                    raise BuildFailed(f"the library at {path} kept changing in the cache while it was loaded")
                build(path.parent)
        except BuildFailed as e:
            _failed[key] = str(e)
            return None, None, str(e)
        except Exception as e:       # anything else still only means "use the references"
            why = f"the compiled library could not be loaded: {e}"
            _failed[key] = why
            return None, None, why
        _loaded[str(path)] = lib
        return lib, path, ""


def available() -> bool:
    """The library is found or built, and loads; TIMBRESCOPE_NATIVE=off forces False. Never raises."""
    return _library()[0] is not None


def library_path() -> Optional[Path]:
    """The library's path when it is available, else None (building it first if needed)."""
    return _library()[1]


def unavailable_reason() -> Optional[str]:
    """Why the library is not available, in words for the notice; None when it is."""
    lib, _, why = _library()
    return None if lib is not None else why


def reset() -> None:
    """Forget what was found and what failed, so the next call looks again (as a new process would)."""
    with _lock:
        _loaded.clear()
        _failed.clear()
        _built.clear()


def _require() -> ctypes.CDLL:
    lib, _, why = _library()
    if lib is None:
        raise NativeUnavailable(why)
    return lib


# --- the bindings --------------------------------------------------------------------------------------------------

def _ptr(a: np.ndarray, kind):
    return a.ctypes.data_as(kind)


def _input(x) -> np.ndarray:
    a = np.asarray(x, dtype=np.float64)       # as dac.dsd.reference takes it: a scalar is refused, not made a vector
    if a.ndim != 1:
        raise ValueError(f"the modulator runs one channel: x must be one-dimensional, not of shape {a.shape}")
    if a.size and not np.all(np.isfinite(a)):
        raise ValueError("the modulator's input must be finite")
    return np.ascontiguousarray(a)


def _seed(dither) -> int:
    from dac.dsd.reference import MASK64
    return int(dither.seed) & MASK64


def _trace_len(n: int) -> int:
    from dac.dsd.reference import TRACE_BLOCK
    return (n + TRACE_BLOCK - 1) // TRACE_BLOCK


def mod_error_feedback(x, loop, dither=None):
    """dac.dsd.reference.run for an ErrorFeedbackLoop, compiled [design 5.5; design Decision 10]: the same bits and
    counts (ModResult.q is None)."""
    from dac.dsd.reference import Dither, ErrorFeedbackLoop
    if dither is None:
        dither = Dither()
    if not isinstance(loop, ErrorFeedbackLoop):
        raise ValueError("mod_error_feedback needs an ErrorFeedbackLoop")
    if not isinstance(dither, Dither):
        raise ValueError("dither must be a Dither")
    return _mod_error_feedback(_require(), x, loop, dither)


def _mod_error_feedback(lib, x, loop, dither):
    from dac.dsd.reference import ModResult
    xa = _input(x)
    n = xa.size
    sos = np.ascontiguousarray(np.asarray(loop.sos, dtype=np.float64).reshape(-1))
    ns = len(loop.sos)
    bits = np.zeros(n, dtype=np.uint8)
    trace = np.zeros(_trace_len(n), dtype=np.float64)
    s1 = np.zeros(ns, dtype=np.float64)
    s2 = np.zeros(ns, dtype=np.float64)
    overloads = ctypes.c_int64(0)
    max_state = ctypes.c_double(0.0)
    q_max = ctypes.c_double(0.0)
    rc = lib.dacnative_error_feedback(_ptr(xa, _D), n, _ptr(sos, _D), ns, loop.gain, loop.step, dither.pp,
                                      _seed(dither), _ptr(bits, _U8), _ptr(trace, _D), _ptr(s1, _D), _ptr(s2, _D),
                                      ctypes.byref(overloads), ctypes.byref(max_state), ctypes.byref(q_max))
    if rc != 0:
        raise ValueError("the compiled error-feedback loop refused its arguments")
    return ModResult(bits=bits, clips=[], overloads=int(overloads.value), max_state=float(max_state.value),
                     q_max=float(q_max.value), state_trace_max=trace)


def mod_chain(x, loop, dither=None):
    """dac.dsd.reference.run for a ChainLoop, compiled [design 5.5; design Decision 10]: the same bits and counts
    (ModResult.q is None)."""
    from dac.dsd.reference import ChainLoop, Dither
    if dither is None:
        dither = Dither()
    if not isinstance(loop, ChainLoop):
        raise ValueError("mod_chain needs a ChainLoop")
    if not isinstance(dither, Dither):
        raise ValueError("dither must be a Dither")
    return _mod_chain(_require(), x, loop, dither)


def _mod_chain(lib, x, loop, dither):
    from dac.dsd.reference import ModResult
    xa = _input(x)
    n = xa.size
    order = loop.order
    c = np.ascontiguousarray(loop.c, dtype=np.float64)
    g = np.ascontiguousarray(loop.g, dtype=np.float64)
    clip = np.ascontiguousarray(loop.clip, dtype=np.float64)
    bits = np.zeros(n, dtype=np.uint8)
    trace = np.zeros(_trace_len(n), dtype=np.float64)
    s = np.zeros(order + 1, dtype=np.float64)
    clips = np.zeros(order, dtype=np.int64)
    overloads = ctypes.c_int64(0)
    max_state = ctypes.c_double(0.0)
    q_max = ctypes.c_double(0.0)
    rc = lib.dacnative_chain(_ptr(xa, _D), n, _ptr(c, _D), _ptr(g, _D), _ptr(clip, _D), order, loop.b0, loop.step,
                             dither.pp, _seed(dither), _ptr(bits, _U8), _ptr(trace, _D), _ptr(s, _D),
                             _ptr(clips, _I64), ctypes.byref(overloads), ctypes.byref(max_state), ctypes.byref(q_max))
    if rc != 0:
        raise ValueError("the compiled chain loop refused its arguments")
    return ModResult(bits=bits, clips=[int(v) for v in clips], overloads=int(overloads.value),
                     max_state=float(max_state.value), q_max=float(q_max.value), state_trace_max=trace)


class ChainRun:
    """A ChainLoop run in pieces from the zero state, compiled: call `piece(x, last)` with each stretch of the input in
    turn (any lengths), `last` on the final one. The bits, trace and counts are those of the whole run in one call
    (dac.dsd.reference.ChainRun is the definition)."""

    def __init__(self, loop, dither=None, lib: Optional[ctypes.CDLL] = None):
        from dac.dsd.reference import ChainLoop, Dither
        if dither is None:
            dither = Dither()
        if not isinstance(loop, ChainLoop):
            raise ValueError("a run in pieces needs a ChainLoop")
        if not isinstance(dither, Dither):
            raise ValueError("dither must be a Dither")
        self._lib = _require() if lib is None else lib
        self.loop, self.dither = loop, dither
        self._c = np.ascontiguousarray(loop.c, dtype=np.float64)
        self._g = np.ascontiguousarray(loop.g, dtype=np.float64)
        self._clip = np.ascontiguousarray(loop.clip, dtype=np.float64)
        self._s = np.zeros(loop.order + 1, dtype=np.float64)
        self._clips = np.zeros(loop.order, dtype=np.int64)
        self._st = ChainState(rng=_seed(dither))
        self._trace: list = []
        self.ended = False

    def piece(self, x, last: bool = False) -> np.ndarray:
        """The bits (uint8) of the next stretch of the input."""
        if self.ended:
            raise ValueError("the run has ended")
        xa = _input(x)
        n = xa.size
        bits = np.zeros(n, dtype=np.uint8)
        trace = np.zeros(_trace_len(n) + 1, dtype=np.float64)
        lp = self.loop
        nt = self._lib.dacnative_chain_piece(
            _ptr(xa, _D), n, _ptr(self._c, _D), _ptr(self._g, _D), _ptr(self._clip, _D), lp.order, lp.b0, lp.step,
            self.dither.pp, _ptr(bits, _U8), _ptr(trace, _D), _ptr(self._s, _D), _ptr(self._clips, _I64),
            ctypes.byref(self._st), int(bool(last)))
        if nt < 0:
            raise ValueError("the compiled chain loop refused its arguments")
        self._trace.append(trace[:nt])
        self.ended = bool(last)
        return bits

    def result(self, bits):
        """The run's ModResult, once it has ended, with the bits the caller gathered (or None)."""
        from dac.dsd.reference import ModResult
        if not self.ended:
            raise ValueError("the run has not ended")
        return ModResult(bits=bits, clips=[int(v) for v in self._clips], overloads=int(self._st.overloads),
                         max_state=float(self._st.max_state), q_max=float(self._st.q_max),
                         state_trace_max=np.concatenate(self._trace) if self._trace else np.zeros(0))


def splitmix(seed: int, n: int) -> np.ndarray:
    """n uniforms from the compiled SplitMix64 started at ``seed`` (for the test against reference.splitmix64_uniform;
    the generator is Steele, Lea and Flood's, "Fast splittable pseudorandom number generators", 2014, which has no
    key)."""
    return _splitmix(_require(), seed, n)


def _splitmix(lib, seed: int, n: int) -> np.ndarray:
    from dac.dsd.reference import MASK64
    out = np.zeros(int(n), dtype=np.float64)
    lib.dacnative_splitmix(int(seed) & MASK64, out.size, _ptr(out, _D))
    return out


def resample_rows(x: np.ndarray, positions: np.ndarray, table: np.ndarray, n_frac: int, reach: int,
                  order: int) -> np.ndarray:
    """The resampler's row kernel [design 8.2 "Speed"], compiled: for each position p (fractional frames of ``x``), sum
    over j < 2 reach of x[floor(p) - reach + 1 + j] K(p - floor(p), j), x outside [0, len) taken as zero, K read from
    ``table`` ([n_frac + 4, 2 reach], row r at fraction (r - 1) / n_frac) linearly (order 1) or by four-point Lagrange
    interpolation (order 3; a textbook formula). Raises NativeUnavailable when the library is not available
    (dac.clock.resample then runs its NumPy reference)."""
    n_frac, reach, order = int(n_frac), int(reach), int(order)
    if order not in (1, 3):
        raise ValueError(f"order must be 1 (linear) or 3 (Lagrange), not {order}")
    if n_frac < 1 or reach < 1:
        raise ValueError(f"n_frac and reach must be 1 or more, not {n_frac} and {reach}")
    xa = np.ascontiguousarray(x, dtype=np.float64)
    if xa.ndim != 1:
        raise ValueError(f"x must be one-dimensional, not of shape {xa.shape}")
    pos = np.ascontiguousarray(positions, dtype=np.float64)
    if pos.ndim != 1:
        raise ValueError(f"positions must be one-dimensional, not of shape {pos.shape}")
    if pos.size and not (np.all(np.isfinite(pos)) and float(np.max(np.abs(pos))) < _MAX_POS):
        raise ValueError("positions must be finite frame numbers")
    tab = np.ascontiguousarray(table, dtype=np.float64)
    if tab.shape != (n_frac + 4, 2 * reach):
        raise ValueError(f"the table must have shape ({n_frac + 4}, {2 * reach}), not {tab.shape}")
    return _resample_rows(_require(), xa, pos, tab, n_frac, reach, order)


def _resample_rows(lib, xa, pos, tab, n_frac: int, reach: int, order: int) -> np.ndarray:
    xa = np.ascontiguousarray(xa, dtype=np.float64)
    pos = np.ascontiguousarray(pos, dtype=np.float64)
    tab = np.ascontiguousarray(tab, dtype=np.float64)
    out = np.zeros(pos.size, dtype=np.float64)
    rc = lib.dacnative_resample_rows(_ptr(xa, _D), xa.size, _ptr(pos, _D), pos.size, _ptr(tab, _D), n_frac, reach,
                                     order, _ptr(out, _D))
    if rc != 0:
        raise ValueError("the compiled resampler refused its arguments")
    return out


# --- the audio device's ring (dacnative.c part 3) ------------------------------------------------------------------

RING_COUNTS = ("written", "read", "delivered", "silent", "underruns", "overloads", "callbacks", "ended", "faults",
               "listening")
OVERLOAD = 0x6F766572                   # 'over': the overload property the listener is added for


class Ring:
    """The native ring an audio device's callback plays from: `capacity` frames of `channels` float32 samples,
    written here ahead of the callback (write; end), read by the native callback (or by pull, the same code, for the
    suite and the fake device). `ptr` is handed to the callback as its client data; `ioproc` and `listener` are the
    addresses of the native callback and overload listener. close() frees it: only once nothing can call the callback
    any more (the device stopped and its callback let go of)."""

    def __init__(self, capacity: int, channels: int, lib: Optional[ctypes.CDLL] = None):
        self._lib = lib if lib is not None else _require()
        self.capacity, self.channels = int(capacity), int(channels)
        p = self._lib.dacnative_ring_new(self.capacity, self.channels)
        if not p:
            raise ValueError(f"a ring of {capacity} frames of {channels} channels could not be made")
        self.ptr = ctypes.c_void_p(p)
        self.ioproc = ctypes.cast(self._lib.dacnative_ioproc, ctypes.c_void_p)
        self.listener = ctypes.cast(self._lib.dacnative_overload_listener, ctypes.c_void_p)

    def space(self) -> int:
        return int(self._lib.dacnative_ring_space(self.ptr))

    def write(self, frames: np.ndarray) -> int:
        """Write interleaved float32 frames [n, channels]; how many went in (as many as there is room for)."""
        a = np.ascontiguousarray(frames, dtype=np.float32)
        if a.ndim != 2 or a.shape[1] != self.channels:
            raise ValueError(f"frames are [n, {self.channels}], not of shape {a.shape}")
        return int(self._lib.dacnative_ring_write(self.ptr, a.ctypes.data_as(_F), a.shape[0]))

    def end(self) -> None:
        """No more frames: silence after the last is not an underrun."""
        self._lib.dacnative_ring_end(self.ptr)

    def pull(self, frames: int, channels: int) -> np.ndarray:
        """One callback's worth, as the native callback takes it, into [frames, channels] (for the suite and the
        fake device)."""
        out = np.zeros((int(frames), int(channels)), dtype=np.float32)
        self._lib.dacnative_ring_pull(self.ptr, out.ctypes.data_as(_F), int(frames), int(channels))
        return out

    def overload(self, selector: int = OVERLOAD) -> None:
        """The native listener called for property `selector` (it counts the overload property only), for the fake
        device and the suite."""
        self._lib.dacnative_ring_overload(self.ptr, int(selector))

    def layout(self, chans) -> None:
        """The buffer layout the callback is started for: the channels of each buffer."""
        arr = (ctypes.c_uint32 * max(1, len(chans)))(*[int(c) for c in chans])
        if self._lib.dacnative_ring_layout(self.ptr, len(chans), arr) != 0:
            raise ValueError(f"a callback layout of {list(chans)} can't be used")

    def set_listening(self, on: bool) -> None:
        self._lib.dacnative_ring_set_listening(self.ptr, 1 if on else 0)

    def callback(self, chans, nbytes, missing=()) -> list:
        """The native callback handed buffers as Core Audio would (for the suite and the fake device): chans[b]
        channels and nbytes[b] bytes each, buffer b NULL when in `missing`; the float arrays it wrote."""
        bufs = [np.full(max(1, int(nb) // 4), 9.0, dtype=np.float32) for nb in nbytes]
        ptrs = (_F * len(bufs))(*[None if i in missing else b.ctypes.data_as(_F) for i, b in enumerate(bufs)])
        c = (ctypes.c_uint32 * len(chans))(*[int(x) for x in chans])
        n = (ctypes.c_uint32 * len(nbytes))(*[int(x) for x in nbytes])
        self._lib.dacnative_ioproc_test(self.ptr, len(bufs), c, n, ptrs)
        return bufs

    def counts(self) -> Dict[str, int]:
        out = (ctypes.c_int64 * len(RING_COUNTS))()
        self._lib.dacnative_ring_counts(self.ptr, out)
        return {k: int(v) for k, v in zip(RING_COUNTS, out)}

    def close(self) -> None:
        p, self.ptr = self.ptr, None
        if p is not None and p.value:
            self._lib.dacnative_ring_free(p)


def ring(capacity: int, channels: int) -> Ring:
    """A native ring (NativeUnavailable when the library is not available)."""
    return Ring(capacity, channels)
