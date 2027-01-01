"""A run whose DSD test files are a set written earlier for a longer reading: its record says what was really rendered, so
the analysis has the stream that played, at once and after the program was started again."""
import copy
import shutil
import types
from pathlib import Path

import pytest

from conftest import need_native, run_native_dir
from dac import run as RUN
from dac.sink import files as FS

PARTS = ("dsd:t0", "dsd:t20", "dsd:t60")


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    """A run that took its files from a set written for readings twice as long and on two ranges, the streams it may hold
    in all too few for three parts: its raw record, settings, the set's manifest, the folder its streams were cached in,
    and what the analysis' store held when it ended."""
    from app import dacanalyse as DA
    from app import dacsource as DS
    from app import engine as E
    from app import settings as ST
    from dac import native as NA
    from dac.sim.presets import DEMO_DACS
    from qa403.analyzer import QA403
    from qa403.fake import FakeAnalyzer
    tmp = tmp_path_factory.mktemp("reused")
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("TIMBRESCOPE_NATIVE_DIR", run_native_dir())
        NA.reset()
        need_native("the compiled modulator loop")
        s = ST.defaults()
        s["dac"].update(format="DSD", dsdFile="DSF", source="Test files", player="I play them", device="sim-dsd",
                        dsdRate=2822400, acquisitionS=0.7, settleS=0.0)
        s["noise"]["mains"] = 50
        every = DS.plans
        mp.setattr(DS, "plans", lambda *a, **k: [p for p in every(*a, **k) if p.name in PARTS])
        mp.setattr(RUN.streams_past, "__defaults__", (1000,))
        plans = [RUN.Plan(p.name, p.spec, seconds=1.4, ranges="two") for p in DS.plans("thd", s)]
        assert [p.name for p in plans] == list(PARTS)
        man = FS.write_set(tmp / "set", plans, "dsf")
        qa = QA403(FakeAnalyzer(realtime=False, seed=5), sample_rate=192000, settle_s=0.02, relock_s=0.0)
        qa.connect()
        ctx = E.Ctx(qa=qa, settings=s)
        ctx.dac_state_dir, ctx.dac_files_dir, ctx.dac_cache_dir = tmp / "state", tmp / "files", tmp / "cache"
        ctx.dac_export_dirs = [tmp / "set"]
        player = DS.demo_player(ctx.dac_files_dir, next(m for v, m in DEMO_DACS if v.id == "sim-dsd")(), qa=qa,
                                stop_first=True)
        ctx.pause = lambda words, details: player(details["number"], Path(details["file"]).parent)
        DA.clear_cache()
        raw = DS.acquire(ctx, "thd")
        assert not list((tmp / "files").glob("*.dsf"))             # the set was taken, none written
        yield types.SimpleNamespace(raw=raw, s=s, man=man, cache=tmp / "cache", kept=dict(DA._SENT),
                                    looks=list(DA._STREAMS_IN))
    DA.clear_cache()
    NA.reset()


@pytest.fixture
def fresh(run):
    """The analysis as a program just started has it: nothing kept, and no folder told."""
    from app import dacanalyse as DA
    DA.clear_cache()
    yield DA
    DA.clear_cache()


def _bad(res):
    return [(c["reason"], c["part"]) for c in res["checks"] if c.get("id") == "part.unreadable"]


def _all_as_sent(run, res):
    rec = res["dac"]["record"]
    assert _bad(res) == [] and set(rec["signals"]) == set(PARTS)
    for e in run.man.files:
        assert rec["signals"][e.name]["digestOk"] is True and rec["signals"][e.name]["digest"] == e.digest
        assert rec["dsd"][e.name]["streamFigures"] == e.as_sent
    for p in run.raw.meta["parts"]:
        assert p["meta"]["dsdMade"] == {"seconds": 1.4, "ranges": "two"} and p["meta"]["plan"]["seconds"] == 0.7


def _no_loop(monkeypatch):
    from dac.dsd import render as R
    monkeypatch.setattr(R, "_make", lambda *a, **k: pytest.fail("a stream was rendered again"))


def test_a_reused_sets_streams_are_the_ones_analysed_at_once(run, fresh, monkeypatch):
    """Every part's stream was packed into the analysis' store before its bits were let go: none is made again."""
    assert len(run.kept) == 3 and run.looks == [run.cache]
    fresh._SENT.update(run.kept)
    _no_loop(monkeypatch)
    _all_as_sent(run, fresh.analyse(run.raw, run.s))


def test_a_stream_no_longer_kept_is_taken_from_the_runs_cache(run, fresh, monkeypatch):
    fresh.look_in(run.cache)
    _no_loop(monkeypatch)
    _all_as_sent(run, fresh.analyse(run.raw, run.s))


def test_a_program_just_started_finds_the_streams_an_earlier_session_rendered(run, fresh, monkeypatch, tmp_path):
    """The app's own start names the folder: a saved run analysed before any new run plays has its streams at once. A
    start makes no folder for it, and a store that saves nothing on disk names none."""
    from app.controller import Controller
    from app.store import Store
    Controller(Store(root=tmp_path / "none", trash=tmp_path / "trash"), demo=True, fake_realtime=False).shutdown()
    assert fresh._STREAMS_IN == []
    config = tmp_path / "config"
    Controller(Store(root=tmp_path / "p", config_dir=config, trash=tmp_path / "trash"), demo=True,
               fake_realtime=False).shutdown()
    assert fresh._STREAMS_IN == [config / "dac" / "cache"] and not (config / "dac" / "cache").exists()
    shutil.copytree(run.cache, config / "dac" / "cache")
    _no_loop(monkeypatch)
    _all_as_sent(run, fresh.analyse(run.raw, run.s))


def test_a_reused_sets_streams_are_made_again_as_they_were_in_a_fresh_process(run, fresh):
    fresh.look_in(run.cache / "gone")
    _all_as_sent(run, fresh.analyse(run.raw, run.s))
    assert not (run.cache / "gone").exists()


def test_nothing_is_read_against_a_stream_that_is_not_the_one_played(run, fresh):
    """One part's record names a digest that its description does not give any more."""
    fresh.look_in(run.cache)
    raw = copy.deepcopy(run.raw)
    part = next(p for p in raw.meta["parts"] if p["name"] == "dsd:t0")
    part["digest"] = "sha256:" + "0" * 64
    res = fresh.analyse(raw, run.s)
    assert _bad(res) == [("digest-differs", "dsd:t0")]
    said = next(c["text"] for c in res["checks"] if c.get("reason") == "digest-differs")
    assert said.startswith("Part dsd:t0 is left out: its signal could not be made again exactly as it was played (digest sha256:000")
    assert set(res["dac"]["record"]["signals"]) == set(res["dac"]["record"]["dsd"]) == {"dsd:t20", "dsd:t60"}
    for x in res["dac"]["results"]:
        assert "dsd:t0" not in (x["record"].get("streams") or {})


def test_a_record_that_does_not_say_what_was_rendered_is_read_as_it_was(run, fresh):
    """An earlier version's record of the same run: its readings are shown with the check that says why they may not
    stand."""
    fresh.look_in(run.cache)
    raw = copy.deepcopy(run.raw)
    for p in raw.meta["parts"]:
        del p["meta"]["dsdMade"]
    res = fresh.analyse(raw, run.s)
    assert _bad(res) == [("digest-differs", n) for n in PARTS]
    said = next(c["text"] for c in res["checks"] if c.get("reason") == "digest-differs")
    assert said.startswith("Part dsd:t0 was compared with a signal that is not exactly the one played: ") and "left out" not in said
    assert sum(r.get("value") is not None for x in res["dac"]["results"] for r in x["readings"]) > 100
