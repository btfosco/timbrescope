"""A Stop is heard while a DSD signal is made, between its pieces: a signal takes up to minutes at DSD1024. One given up
leaves no stream in the store and no half set of files, and one made to its end is the same, asked about or not."""
import threading
from pathlib import Path

import numpy as np
import pytest

from conftest import need_native

from app import dacsource as DS
from app import engine as E
from app import reads as RD
from app import settings as ST
from dac import model as M
from dac.dsd import pieces as PC
from dac.dsd import render as R
from dac.dsd import watch as W
from dac.run import Plan
from dac.sink import files as FS

RATE = 2822400                                                     # (a piece is a second and a half of DSD64)


class Enough(Exception):
    pass


def sine(level=-20.0):
    return M.spec("sine", RATE, bits=1, fmt="dsd", profile="quiet", level=level, freq=1000.0, dither="tpdf", zero="dither", seed=1)


@pytest.fixture(autouse=True)
def _loop():
    need_native("the compiled modulator loop")


def after(n):
    """A check that raises from its n-th question on, and how often it was asked."""
    asked = []

    def check():
        asked.append(1)
        if len(asked) >= n:
            raise Enough()
    return check, asked


def test_a_stream_is_the_same_asked_about_or_not(tmp_path):
    plain = R.render(sine(), seconds=4.0)
    check, asked = after(10 ** 9)
    with W.asking(check):
        got = R.render(sine(), seconds=4.0)
    assert got.digest == plain.digest and np.array_equal(got.bits, plain.bits) and got.figures == plain.figures
    assert len(asked) >= 2 * 3                                      # each channel's run, piece by piece
    W.ask()                                                         # (outside: nobody asks)
    assert len(asked) < 10 ** 9


@pytest.mark.parametrize("n", (1, 2, 5))
def test_a_signal_given_up_leaves_nothing_in_the_store(tmp_path, n):
    check, asked = after(n)
    with W.asking(check), pytest.raises(Enough):
        R.render(sine(), seconds=4.0, cache_dir=tmp_path / "cache")
    assert len(asked) == n and not list(tmp_path.rglob("*.*"))
    R.render(sine(), seconds=4.0, cache_dir=tmp_path / "cache")
    assert len(list(tmp_path.rglob("*.npz"))) == 1


def test_a_set_given_up_half_way_is_the_set_that_was_there(tmp_path, monkeypatch):
    short = [Plan(f"dsd:{k}", sine(-20.0 - k), seconds=0.3, ranges="one") for k in range(2)]
    FS.write_set(tmp_path / "set", short, "dsf", cache_dir=tmp_path / "cache")
    was = {p.name: p.read_bytes() for p in (tmp_path / "set").iterdir() if p.is_file()}
    stored = sorted((tmp_path / "cache").iterdir())
    make, begun = R._make, []

    def counted(*a, **k):
        begun.append(1)
        return make(*a, **k)
    monkeypatch.setattr(R, "_make", counted)

    def check():
        if len(begun) == 2:                                         # in the second signal
            raise Enough()
    long = [Plan(f"dsd:{k}", sine(-30.0 - k), seconds=s, ranges="one") for k, s in enumerate((0.3, 4.0))]
    with W.asking(check), pytest.raises(Enough):
        FS.write_set(tmp_path / "set", long, "dsf", cache_dir=tmp_path / "cache")
    assert {p.name: p.read_bytes() for p in (tmp_path / "set").iterdir() if p.is_file()} == was
    assert not [p for p in tmp_path.rglob("*") if p.name.startswith(".part-")]
    assert len(sorted((tmp_path / "cache").iterdir())) == len(stored) + 1       # the first, which was whole


@pytest.mark.parametrize("route", ("Test files", "Audio device"))
def test_a_run_stopped_while_its_signal_is_made_ends_there(tmp_path, monkeypatch, route):
    from dac.sim.presets import files_dac
    from qa403.analyzer import QA403
    from qa403.fake import FakeAnalyzer
    every = DS.plans
    monkeypatch.setattr(DS, "plans", lambda *a, **k: [p for p in every(*a, **k) if p.name == "dsd:t0"])
    s = ST.defaults()
    s["dac"].update(format="DSD", source=route, device="sim-dsd", acquisitionS=4.0)
    qa = QA403(FakeAnalyzer(realtime=False, seed=5), sample_rate=192000, settle_s=0.02, relock_s=0.0)
    qa.connect()
    make, stop = R._make, threading.Event()

    def pressed(*a, **k):
        stop.set()                                                  # Stop, as the signal begins to be made
        return make(*a, **k)
    monkeypatch.setattr(R, "_make", pressed)
    ctx = E.Ctx(qa=qa, settings=s, should_stop=stop.is_set)
    ctx.dac_state_dir, ctx.dac_files_dir, ctx.dac_cache_dir = tmp_path / "state", tmp_path / "files", tmp_path / "cache"
    ctx.dac_player = DS.file_player(s, qa, sim_dac=files_dac("sim-dsd", True)[1]()) if route == "Test files" else None
    with pytest.raises(E.Cancelled):
        DS.acquire(ctx, "thd")
    assert stop.is_set() and not list(Path(tmp_path).rglob("*.npz")) and not list(Path(tmp_path).rglob("*.dsf"))
    assert W._CHECK.get() is None


def test_a_read_whose_place_is_taken_gives_up_the_signal_it_makes_again():
    lock = threading.RLock()
    reads = RD.Reads(lock, changed=lambda: None)
    begun, wrote = threading.Event(), []

    def work():
        def source(a, b):
            begun.set()
            threading.Event().wait(0.02)
            return np.zeros(b - a)
        PC.modulate(source, 400 * PC.PIECE_SAMPLES, R._P.profile("quiet", RATE).loop, keep_bits=False)
        wrote.append("whole")
    with lock:
        old = reads.start(("analysis", "thd"), 1, "thd", "r0001", "analysis", work)
    assert begun.wait(20.0)
    with lock:
        new = reads.start(("analysis", "thd"), 2, "thd", "r0002", "analysis", lambda: "new")
    assert RD.wait(new, 20.0).state == "done" and old.state == "superseded" and not wrote
