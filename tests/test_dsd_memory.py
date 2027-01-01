"""What the analysis and the store of rendered streams hold of DSD: the analysed parts kept are bounded by the bytes of
their streams too, a stream read back takes no second copy of itself, and too little memory to read one is said, not taken
for a stream that is missing."""
import tracemalloc
from types import SimpleNamespace

import numpy as np
import pytest

from conftest import need_native

from app import dacanalyse as DA
from dac import model as M
from dac import run as RUN
from dac.dsd import render as R


def _part(name, samples):
    sent = SimpleNamespace(bits=None if samples is None else RUN.PackedBits(np.zeros((samples, 2), dtype=np.uint8)))
    return SimpleNamespace(name=name, sent=sent)


@pytest.fixture
def kept(monkeypatch):
    monkeypatch.setattr(DA, "_CACHE", type(DA._CACHE)())
    return DA._CACHE


def _names(cache):
    return [v[0].name for v in cache.values()]


def test_the_parts_kept_are_bounded_by_the_bytes_of_their_streams(kept, monkeypatch):
    monkeypatch.setattr(DA, "CACHE_STREAM_BYTES", 3000)             # (8000 stereo samples are 2000 bytes, packed)
    DA._keep_part(("pcm",), (_part("pcm", None), None, True))
    for k in range(4):
        DA._keep_part((k,), (_part(f"dsd{k}", 4000), None, True))   # 1000 bytes each: the latest three
    assert _names(kept) == ["pcm", "dsd1", "dsd2", "dsd3"]
    shared = _part("same stream", None)
    shared.sent = kept[(3,)][0].sent                                # (one stream in two parts is held once)
    DA._keep_part(("again",), (shared, None, True))
    assert _names(kept) == ["pcm", "dsd1", "dsd2", "dsd3", "same stream"]
    DA._keep_part(("big",), (_part("big", 40000), None, True))      # past the bound by itself: the newest always stays
    assert _names(kept) == ["pcm", "big"]
    assert DA.CACHE_PARTS == 48


def test_the_bound_is_a_gibibyte():
    assert DA.CACHE_STREAM_BYTES == 1 << 30


@pytest.fixture
def stored(tmp_path):
    need_native("the compiled modulator loop")
    spec = M.spec("sine", 2822400, bits=1, fmt="dsd", profile="quiet", level=-20.0, freq=1000.0, dither="tpdf", zero="dither", seed=1)
    st = R.render(spec, seconds=1.0, cache_dir=tmp_path)
    return spec, st, tmp_path


def test_a_stream_read_back_takes_no_second_copy_and_one_stored_none_of_its_file(stored):
    spec, st, folder = stored
    path = next(folder.glob("*.npz"))
    tracemalloc.start()
    try:
        got = R._load(path, spec)
        read = tracemalloc.get_traced_memory()[1]
        tracemalloc.reset_peak()
        before = tracemalloc.get_traced_memory()[0]
        R._save(folder / "again.npz", st)
        wrote = tracemalloc.get_traced_memory()[1] - before
    finally:
        tracemalloc.stop()
    size = st.bits.size
    assert got.digest == st.digest and np.array_equal(got.bits, st.bits)
    assert read < 1.5 * size, read / size                           # the bits and, packed, an eighth of them
    assert wrote < 0.3 * size, wrote / size                         # the packed bits and what the writer holds at a time
    assert (folder / "again.npz").stat().st_size == path.stat().st_size
    assert R._load(folder / "again.npz", spec).digest == st.digest


def test_too_little_memory_to_read_a_stream_is_no_missing_stream(stored, monkeypatch):
    spec, st, folder = stored
    made = []
    monkeypatch.setattr(R, "_make", lambda *a, **k: made.append(1) or st)

    def full(*a, **k):
        raise MemoryError("Unable to allocate 1.0 GiB")
    unpack = np.unpackbits
    monkeypatch.setattr(R.np, "unpackbits", full)
    with pytest.raises(MemoryError):
        R.render(spec, seconds=1.0, cache_dir=folder)
    assert not made
    monkeypatch.setattr(R.np, "unpackbits", unpack)
    p = next(folder.glob("*.npz"))
    p.write_bytes(p.read_bytes()[:-400])                             # (a damaged file is made again, as before)
    R.render(spec, seconds=1.0, cache_dir=folder)
    assert made == [1]
