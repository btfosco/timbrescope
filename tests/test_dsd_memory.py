"""Long DSD streams read, written and digested a stretch at a time: the figures, bytes and digests are to the last bit
those of the stream turned into numbers whole, and a set of files holds one stream beyond the one being written. A
second of stereo DSD1024 is 98 MB of bits and would be 0.7 GB of numbers."""
import dataclasses
import gc
import hashlib
import struct
import tracemalloc
import types
import weakref

import numpy as np
import pytest

from conftest import need_native, run_native_dir

from dac import levels as L
from dac import model as M
from dac import run as RUN
from dac import spectra as S
from dac.dsd import figures as F
from dac.dsd import ntf as NT
from dac.dsd import profiles as P
from dac.dsd.modulate import modulate
from dac.dsd.reference import MASK64, Dither
from dac.files import dop, dsdiff, dsf
from dac.files import header as H
from dac.sink import files as FS

DSD64 = 2822400
SPEC = M.spec("sine", DSD64, bits=1, fmt="dsd", profile="quiet")


@pytest.fixture
def native(monkeypatch):
    monkeypatch.setenv("TIMBRESCOPE_NATIVE_DIR", run_native_dir())
    from dac import native as NA
    NA.reset()
    need_native("the compiled modulator loop")
    yield
    NA.reset()


def _bits(n, ch=2, seed=1):
    return np.random.default_rng(seed).integers(0, 2, (n, ch), dtype=np.uint8)


def _stream(bits, rate=DSD64, spec=SPEC):
    return M.DsdStream(spec=spec, profile="quiet", rate=rate, bits=bits, lead=0, tail=0, period=0, lines=(), counts={},
                       figures={}, digest=M.digest(spec, bits))


# --- the digest ------------------------------------------------------------------------------------------------------

def test_a_digest_is_of_the_same_bytes_without_a_copy_of_them():
    pcm = M.spec("sine", 48000)
    b = _bits(4001)
    for spec, a, dt in ((SPEC, b, "<u1"), (SPEC, b[7:, ::-1], "<u1"), (SPEC, b[:, 0] > 0, "<u1"), (SPEC, b.astype(int), "<u1"),
                        (SPEC, b[:0], "<u1"), (pcm, np.arange(-9, 9).reshape(9, 2), "<i4"), (pcm, np.ones((5, 2)), "<f8"),
                        (pcm, np.asfortranarray(np.arange(12, dtype=np.int32).reshape(6, 2)), "<i4")):
        want = hashlib.sha256(spec.key().encode() + b"\0" + np.ascontiguousarray(a, dtype=dt).tobytes()).hexdigest()
        assert M.digest(spec, a) == "sha256:" + want
    with pytest.raises(ValueError, match="outside"):
        M.digest(SPEC, np.array([0, 300]))
    big = _bits(1 << 22)
    tracemalloc.start()
    M.digest(SPEC, big)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert peak < big.nbytes / 8


# --- the files -------------------------------------------------------------------------------------------------------

def _dsf_whole(b, rate):
    n, ch = b.shape
    per = -(-n // 8)
    blocks = -(-per // 4096)
    plane = np.zeros((ch, blocks * 4096), np.uint8)
    if n:
        plane[:, :per] = np.packbits(b.T, axis=1, bitorder="little")
    body = plane.reshape(ch, blocks, 4096).transpose(1, 0, 2).tobytes()
    return (b"DSD " + struct.pack("<QQQ", 28, 92 + len(body), 0)
            + b"fmt " + struct.pack("<QIIIIIIQII", 52, 1, 0, ch, ch, rate, 1, n, 4096, 0)
            + b"data" + struct.pack("<Q", 12 + len(body)) + body)


@pytest.mark.parametrize("ch", (1, 2))
def test_a_file_written_in_pieces_is_the_file_written_whole(tmp_path, monkeypatch, ch):
    step = 2 * 4096 * 8
    monkeypatch.setattr(dsf, "PIECE_BLOCKS", 2)
    monkeypatch.setattr(dsdiff, "PIECE_SAMPLES", 4096)
    for n in (0, 8, step - 8, step, step + 8, 3 * step + 4096 * 8 + 24):
        b = _bits(n, ch)
        for cuts in ((), (n // 3,), (0, n // 2, n)):
            parts = np.split(b, cuts) if cuts else b
            f = tmp_path / "a"
            assert dsf.write_dsf(f, parts, DSD64) == f.stat().st_size
            assert f.read_bytes() == _dsf_whole(b, DSD64)
            assert dsdiff.write_dsdiff(f, parts, DSD64) == f.stat().st_size
            sound = np.packbits(b.reshape(n // 8, 8, ch), axis=1).tobytes()
            raw = f.read_bytes()
            at = raw.index(b"DSD " + struct.pack(">Q", len(sound)), 16)
            assert raw[at + 12:at + 12 + len(sound)] == sound and len(raw) == at + 12 + len(sound) + len(sound) % 2
            if n:
                assert np.array_equal(dsdiff.read_dsdiff(f)[0], b)
    odd = _bits(step + 5, ch)                                            # DSF alone holds a part of a byte
    dsf.write_dsf(tmp_path / "o", odd, DSD64)
    assert (tmp_path / "o").read_bytes() == _dsf_whole(odd, DSD64)
    with pytest.raises(ValueError):
        dsf.write_dsf(tmp_path / "x", [_bits(8, 1), _bits(8, 2)], DSD64)
    with pytest.raises(ValueError, match="0 or 1"):
        dsf.write_dsf(tmp_path / "x", [_bits(8, 1), _bits(8, 1) + 1], DSD64)


# --- the header ------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("rate", (DSD64, 12288000))
def test_the_header_made_in_pieces_is_the_header_made_whole(native, rate):
    p = P.profile("quiet", rate)

    def stf(f):
        return NT.stf_of(p.loop, np.array([float(f)]), rate)[0]

    symbols = H.header_symbols(0xE94)
    whole = H._wave(rate, symbols, stf)
    n = H.header_frames(rate)
    a, b = H.symbol_span(3, rate)
    r = H._ramp_frames(rate)
    for lo, hi in ((0, 1), (0, 1000), (r - 3, r + 5), (a - 77, a + 31), (a + 1, a + r // 2), (b - r - 9, b - r // 3),
                   (b - 5, b + 5), (a + 12345, a + 100003), (n - 10, n), (0, n)):
        assert np.array_equal(H._wave(rate, symbols, stf, lo, hi), whole[lo:hi]), (lo, hi)
    x = whole * L.amp_of_sacd(H.PILOT_DBFS)
    got = H.header_dsd(0xE94, rate, "quiet", 5)
    for c in range(2):
        want = modulate(x, p.loop, Dither(p.dither.pp, H._dsd_seed(5, 0xE94, c) & MASK64)).bits
        assert np.array_equal(got[:, c], want)


# --- the figures -----------------------------------------------------------------------------------------------------

def _tone_bits(rate, seconds, db=-3.0):
    p = P.profile("quiet", rate)
    n = int(rate * seconds)
    x = L.amp_of_sacd(db) * np.sin(2 * np.pi * 1000.0 * np.arange(n) / rate)
    return modulate(x, p.loop, Dither(p.dither.pp, 9)).bits


@pytest.mark.parametrize("rate,seconds", ((DSD64, 1.7), (3072000, 0.31), (12288000, 0.9)))
def test_the_figures_of_a_stretch_at_a_time_are_those_of_the_whole(native, rate, seconds):
    b = _tone_bits(rate, seconds)
    x = b.astype(np.float64) * 2.0 - 1.0
    n = 1 << int(np.ceil(np.log2(rate / F.ABOVE_BIN_HZ)))
    want = S.power_average(x, float(rate), n, "hann", F.ABOVE_OVERLAP, detrend="none")
    got = F.above_band_spectrum(b, rate)
    assert np.array_equal(got.pwr, want.pwr) and np.array_equal(got.f, want.f)
    assert (got.n, got.averages, got.effective_averages, got.nbw_bins) == \
        (want.n, want.averages, want.effective_averages, want.nbw_bins)
    figs = F.stream_figures(b, rate, tone_hz=1000.0)
    assert figs["meanDc"] == float(np.mean(x)) and figs["peakModulation"] == F.modulation_peak(b)
    block = int(round(rate * F.LONG_TERM_STEP_S))
    pw = F._block_powers(x, float(rate), block)
    w = int(round(F.LONG_TERM_S / F.LONG_TERM_STEP_S))
    c = np.concatenate([[0.0], np.cumsum(pw)])
    best = float(np.mean(pw)) if len(pw) <= w else float(np.max((c[w:] - c[:-w]) / w))
    assert figs["longTermDbSacd"] == F.db_sacd(best)
    # in band: the decimated samples are the same (tests/test_dsd_pieces.py), so a float stream reads the same
    assert F.stream_figures(x, rate, tone_hz=1000.0) == figs


def test_a_long_stream_is_not_turned_into_numbers_whole(native):
    b = np.tile(_tone_bits(DSD64, 1.0), 6)
    F.stream_figures(b[:DSD64], DSD64, tone_hz=1000.0)              # the filters and windows made once
    tracemalloc.start()
    F.stream_figures(b, DSD64, tone_hz=1000.0)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert peak < 200e6 < 8 * len(b) * 2


def test_bits_that_are_not_bits_are_refused_wherever_they_stand():
    b = np.zeros(400000, np.uint8)
    b[-1] = 2
    for read in (F.above_band_spectrum, F.long_term_db, F.in_band_spectrum):
        with pytest.raises(ValueError, match="0 or 1"):
            read(b, DSD64)


# --- the streams held ------------------------------------------------------------------------------------------------

def test_the_latest_streams_are_held_as_far_as_the_analysis_keeps_them():
    from app import dacanalyse as DA
    assert RUN.STREAMS_KEEP_BYTES == DA.SENT_KEEP_BYTES
    st = [_stream(_bits(50, seed=k)) for k in range(4)]               # 100 bytes each
    assert RUN.streams_past(st, 1000) == [] and RUN.streams_past(st, 250) == [0, 1] and RUN.streams_past(st, 10) == [0, 1, 2]
    assert RUN.streams_past([None, st[0], object(), st[1]], 10) == [1]
    gone = RUN.let_bits_go(st[0])
    assert RUN.let_bits_go(gone) is gone and RUN.let_bits_go("pcm") == "pcm"
    assert np.shape(gone.bits) == (50, 2) and len(gone.bits) == 50 and gone.digest == st[0].digest
    assert gone.to_json() == st[0].to_json()
    assert RUN.streams_past([gone, st[1], st[2]], 100) == [1]
    for read in (lambda: np.asarray(gone.bits), lambda: gone.bits[:3], lambda: np.asarray(gone.bits, dtype=float)):
        with pytest.raises(ValueError, match="no longer held"):
            read()
    DA.clear_cache()
    DA.keep_sent(gone)
    assert not DA._SENT


def test_every_part_of_a_long_run_is_held_while_its_bits_fit(monkeypatch):
    """A run has up to twenty parts: what is held goes by the bytes alone, and the last one always is."""
    from app import dacanalyse as DA
    DA.clear_cache()
    st = [_stream(_bits(800, seed=k)) for k in range(20)]             # 200 bytes each, packed
    for s in st:
        DA.keep_sent(s)
    assert list(DA._SENT) == [s.digest for s in st]
    monkeypatch.setattr(DA, "SENT_KEEP_BYTES", 1000)
    DA.keep_sent(st[3])
    assert list(DA._SENT) == [s.digest for s in st[16:] + st[3:4]]
    monkeypatch.setattr(DA, "SENT_KEEP_BYTES", 10)
    DA.keep_sent(st[0])
    assert list(DA._SENT) == [st[0].digest]
    DA.clear_cache()


def test_the_streams_held_are_only_touched_under_the_lock(monkeypatch):
    """One run is played (its streams kept) while another is analysed (its streams looked for): each look and change is
    under the lock the other stores have."""
    from app import dacanalyse as DA
    seen = []

    def locked(name):
        def f(self, *a, **k):
            seen.append((name, DA._CACHE_LOCK.locked()))
            return getattr(DA.collections.OrderedDict, name)(self, *a, **k)
        return f
    names = ("__setitem__", "get", "move_to_end", "popitem", "values", "clear")
    monkeypatch.setattr(DA, "_SENT", type("Watched", (DA.collections.OrderedDict,), {n: locked(n) for n in names})())
    monkeypatch.setattr(DA, "SENT_KEEP_BYTES", 300)
    st = [_stream(_bits(800, seed=k)) for k in range(3)]
    for s in st:
        DA.keep_sent(s)
    assert DA._sent(st[2].spec, {"digest": st[2].digest}, 192000).digest == st[2].digest
    DA.clear_cache()
    assert {n for n, _ in seen} == set(names) and all(under for _, under in seen), seen


class _Bits(np.ndarray):
    pass                                                                # (an array a weak reference can follow)


@pytest.fixture
def counted(monkeypatch):
    """dac.sink.files' streams made here, each over the limit by itself, and the most that were alive at once."""
    alive, most = weakref.WeakValueDictionary(), [0]

    def make(spec, seconds, ranges="two", *, cache_dir=None):
        gc.collect()
        b = _bits(80000, seed=int(spec.seed)).view(_Bits)
        alive[id(b)] = b
        most[0] = max(most[0], len(alive))
        return M.DsdStream(spec=spec, profile="quiet", rate=DSD64, bits=b, lead=0, tail=0, period=0, lines=(), counts={},
                           figures={"peakDbSacd": -1.0}, digest=M.digest(spec, b))
    monkeypatch.setattr(FS, "dsd_stream", make)
    monkeypatch.setattr(H, "header_dsd", lambda number, r, profile="quiet", seed=1: np.ones((64, 2), np.uint8))
    monkeypatch.setattr(RUN, "STREAMS_KEEP_BYTES", 1000)
    monkeypatch.setattr(RUN.streams_past, "__defaults__", (1000,))
    return most


def _plans(n):
    return [RUN.Plan(f"dsd:t{k}", M.spec("sine", DSD64, bits=1, fmt="dsd", profile="quiet", seed=k), seconds=0.001,
                     ranges="one") for k in range(n)]


def test_a_set_of_files_holds_one_stream_beyond_the_one_being_written(counted, tmp_path, monkeypatch):
    from app import dacsource as DS
    d = {"format": "DSD", "dsdFile": "DSF"}
    _, out = DS._write_files(tmp_path / "a", d, _plans(5), None)
    assert counted[0] <= 2 and [isinstance(s.bits, RUN.BitsLetGo) for _, s in out] == [True] * 4 + [False]
    assert all(e.digest == s.digest for e, s in out)
    del out
    counted[0] = 0
    FS.write_set(tmp_path / "b", _plans(5), "dsf")
    assert counted[0] <= 2
    counted[0] = 0
    monkeypatch.setattr(FS, "play_seconds", lambda *a, **k: 0.001)
    found = DS._exported_set([tmp_path / "b"], d, _plans(5), None)
    assert found is not None and counted[0] <= 3                        # (a stream made for "two" ranges is tried first)
    assert [isinstance(s.bits, RUN.BitsLetGo) for _, s in found[2]] == [True] * 4 + [False]
    a, b = ([p.read_bytes() for p in sorted((tmp_path / k).glob("*.dsf"))] for k in "ab")
    assert a == b and len(a) == 5


def test_a_run_makes_an_earlier_parts_stream_again_when_it_is_asked_for(monkeypatch):
    from dac.dsd import render as R
    made = []

    def render(spec, seconds, cache_dir=None):
        made.append(int(spec.seed))
        return _stream(_bits(400, seed=int(spec.seed)), spec=spec)
    monkeypatch.setattr(R, "render", render)
    monkeypatch.setattr(RUN.streams_past, "__defaults__", (1000,))
    r = RUN.Runner(types.SimpleNamespace(sample_rate=48000), object())
    a, b = (M.spec("sine", DSD64, bits=1, fmt="dsd", profile="quiet", seed=k) for k in (1, 2))
    first = r.sent(a)
    assert r.sent(a) is first and r.sent(b) is r.sent(b) and made == [1, 2]
    again = r.sent(a)
    assert made == [1, 2, 1] and again is not first and again.digest == first.digest
    assert len(r._sent) == 1


@pytest.mark.parametrize("n", (1, 7, 8, 40001))
def test_the_analysis_holds_a_stream_packed_and_reads_the_same_bits(n):
    from app import dacanalyse as DA
    from dac.meas import dsd as D
    st = dataclasses.replace(_stream(_bits(n + 16)), lead=5, tail=11)
    held = RUN.pack_bits(st)
    assert held.bits.nbytes == -(-(n + 16) // 8) * 2 and len(held.bits) == n + 16 and held.bits.shape == st.bits.shape
    got = np.asarray(held.bits)
    assert got.dtype == st.bits.dtype and np.array_equal(got, st.bits) and held.to_json() == st.to_json()
    assert np.array_equal(held.bits[3:9], st.bits[3:9]) and M.digest(held.spec, held.bits) == M.digest(st.spec, st.bits)
    for c in (0, 1):
        assert np.array_equal(D._signal_bits(held, c), D._signal_bits(st, c))
    assert RUN.pack_bits(held) is held and RUN.pack_bits(None) is None
    gone = RUN.let_bits_go(st)
    assert RUN.pack_bits(gone) is gone
    DA.clear_cache()
    DA.keep_sent(st)
    kept = DA._SENT[st.digest]
    DA.clear_cache()
    assert isinstance(kept.bits, RUN.PackedBits) and np.array_equal(np.asarray(kept.bits), st.bits)
