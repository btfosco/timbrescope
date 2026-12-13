"""The word length, the offsets and analysing again, met end to end in one demo project: the DAC check at 24 bits
through a path that keeps 16 bits finds the word length by its toggles [AES17 6.7.3]; a later run with no stated
length is dithered at the bits the check found and records them [AES17 5.1.3, 3.7; design errata E8]; a stated
dac.inputBits wins and reaches the stimulus and the record; an offset part plays with its DC stated before it
[design 10.2 X8]; and each kept run analysed again over the API gives its stored figures digit for digit
[design F10 step 1, 3]. The expected figures are the planted path's (16 bits kept) and the run's own stored ones.

A demo Controller over the simulated analyzer and the simulated DAC (the audio-device route's simulated sink, nothing
played to the computer's audio devices), the path's word length planted as a sim fault, each plan cut to a few short
parts; an AppServer on port 0 and its Client; every folder the test's own."""
import dac.thresholds as _T
import time

import pytest

import dac.native as N
from app import dacanalyse as DA
from app import dacsource as DS
from app.client import Client
from app.controller import Controller
from app.server import AppServer
from app.store import Store
from dac.run import Plan
from dac.sim.faults import fault
from dac.sink import simulated as SS

DEVICE = "sim-slow-filter"
KEPT = 16                                          # the bits the planted path keeps of the 24-bit stream
STATED = 18                                        # dac.inputBits stated for the second run
PART_S = 0.25


@pytest.fixture(autouse=True)
def _native(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


def through(c, m):
    j = c.run(m, show=False)
    end = time.monotonic() + 120
    while True:
        j = c.job_info(j["id"])
        if j["state"] == "waiting":
            c.continue_job(j["id"], by="the test")
        elif j["state"] in ("done", "failed", "cancelled"):
            break
        assert time.monotonic() < end, j
        time.sleep(0.02)
    assert j["state"] == "done", (m, j)
    return j["runIds"][0]


@pytest.fixture
def bench(tmp_path, monkeypatch):
    monkeypatch.setattr(Controller, "DAC_GUARD", False)
    made = DS.sink_from_settings

    def keeping(*a, **kw):                         # the path between the computer and the DAC keeps 16 bits
        sink = made(*a, **kw)
        sink.faults = SS._faults([fault("keep-bits", keep=KEPT, rule="floor")])
        return sink
    monkeypatch.setattr(DS, "sink_from_settings", keeping)
    plans = DS.plans

    def few(meas, s, *, l1_dbfs=None, input_bits=None):     # the parts this test needs, short, on one range
        ps = plans(meas, s, l1_dbfs=l1_dbfs, input_bits=input_bits)
        if meas == "dac":
            keep = [p for p in ps if p.name == "left" or (p.name.startswith("toggle:") and _T.WORDLEN_FROM_BITS <= int(p.name[7:]) <= KEPT + 1)]
        elif meas == "lowlevel":
            keep = [p for p in ps if p.name.startswith("offset:")][:1]
        else:
            keep = ps
        return [Plan(p.name, p.spec, seconds=PART_S, ranges="one", pilots=p.pilots) for p in keep]
    monkeypatch.setattr(DS, "plans", few)
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    srv = AppServer(c, port=0, api_file=tmp_path / "api.json").start()
    try:
        c.new_project("Chain")
        c.patch_settings({"analyzer": {"settle": 0.1}})
        c.connect()
        c.patch_settings({"dac": {"source": "Audio device", "device": DEVICE, "bits": 24, "acquisitionS": PART_S,
                                  "checks": "All", "zero": "Dither alone (AES17)"},
                          "lowlevel": {"what": "Tone on an offset"}})
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")
        yield c, Client(srv.url, srv.token)
    finally:
        srv.stop()
        c.shutdown()


def parts_bits(c, rid):
    return {p["name"]: p["spec"]["bits"] for p in c.session.raw(rid).meta["parts"]}


def test_the_checks_word_length_and_a_stated_one_reach_the_stimulus_and_the_record_and_analyse_again_exactly(bench):
    c, api = bench
    check = through(c, "dac")
    toggle = next(p for p in c.run_record(check)["results"]["dac"]["paths"] if p["name"] == "word length (toggle)")
    assert toggle["word"] == "failed" and toggle["figures"]["bitsInUse"] == KEPT, toggle
    with c.lock:
        assert c._dac_levels()["bitsInUse"] == KEPT
    # no length stated: the run plays its dithered parts at the bits the check found, and records them
    carried = through(c, "noise")
    rec = c.run_record(carried)["results"]["dac"]["record"]
    assert rec["bitsInUse"] == KEPT and "inputBits" not in rec
    assert parts_bits(c, carried) == {"zero": KEPT, "t60": KEPT}
    assert c.session.raw(carried).meta["bitsInUse"] == KEPT
    # a stated length wins over the toggle's, in the stimulus and the record (the toggle's figure is still recorded);
    # an offset part: its DC said before it plays and kept with the run
    c.patch_settings({"dac": {"inputBits": STATED}})
    stated = through(c, "lowlevel")
    rec = c.run_record(stated)["results"]["dac"]["record"]
    assert rec["inputBits"] == STATED and rec["bitsInUse"] == KEPT
    (name, bits), = parts_bits(c, stated).items()
    assert name.startswith("offset:") and bits == STATED
    meta = c.session.raw(stated).meta
    assert set(meta["dcWords"]) == {name} and "DC offset" in meta["dcWords"][name]
    # each kept run analysed again over the API, from its capture with its own settings: the same figures exactly
    for rid in (check, carried, stated):
        DA.clear_cache()                            # from the capture, not from the analysis kept in this process
        again = api.analyse_run(rid, graph=False)
        assert again["sameAsKept"] is True and again["differenceCount"] == 0 and again["assumed"] == [], (rid, again["differences"])
