"""Parts too weak to time the DAC's clock by their own lines, on the test-file route: every PCM part not planned between
pilots that plays under -40 dBFS (app.dacsource.CLOSING_PILOT_UNDER_DBFS) has its file end with a closing pilot, so the
header's pilot and that one time it where its own lines can't (the low-level noise modulation's tones, Level &
distortion's part 90 dB down, the gain linearity's lowest steps); where they can, the closing pilot is not waited for
when this computer plays. A part above that level has the bytes main wrote.

The route and the simulated analyzer are tests/test_dac_settle_files.py's. The values main gave were taken from version
0.19.1's source, unchanged; the figures and tolerances are this file's own."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import numpy as np
import pytest

from app import dacplayer as DP
from app import dacsource as DS
from app import settings as ST
from dac.sink.files import write_set

from test_dac_settle_files import WAIT, _Run, _digest, _native_dir, _settings  # noqa: F401


# ------------------------------------------------------------------------------------------------ noise modulation

NMOD_WEAK = tuple(f"lowmod:{-k}" for k in range(50, 131, 10))


@pytest.fixture(scope="module")
def nmod(tmp_path_factory):
    """Low-level noise modulation on the route (the plain simulated analyzer, short readings), the wait at 0, as main
    ran it, and at 2 s with the part at -60 dB never heard."""
    class Deaf(DP.SimulatedPlayer):
        def play(self, path, **kw):
            # (the private copy it plays: the file's name, a number after it where one copy is already there)
            if re.search(r"-lowmod-60(-|$)", Path(path).stem):
                self.stop()
                return
            super().play(path, **kw)
    return {0.0: _Run(tmp_path_factory.mktemp("nm0"), "nmod", 0.0, fs=48000, coupled=False, readS=0.3),
            WAIT: _Run(tmp_path_factory.mktemp("nm2"), "nmod", WAIT, fs=48000, coupled=False, readS=0.3,
                       player_cls=Deaf)}


def _lowmod(run):
    nm = next(r for r in run.res["dac"]["results"] if r["procedure"] == "aes17more.noise_mod_low")
    return nm


def test_the_weak_tones_files_end_with_a_closing_pilot_and_are_timed_by_the_pilots(nmod):
    run = nmod[0.0]
    files = {f["name"]: f for f in json.loads((run.folder / "manifest.json").read_text(encoding="utf-8"))["files"]}
    assert "closingPilotAt" not in files["lowmod:-40"] and "closingPilotAt" in files["zero"]
    for n in NMOD_WEAK:
        assert files[n]["closingPilotAt"] >= files[n]["signalAt"] + files[n]["signalFrames"]
        m = run.rows[n]["meta"]
        assert m.get("closingPilot") and "pilots" not in m, (n, m.get("pilots"))
        assert run.parts[n].grid is not None and run.parts[n].grid.fit.source.startswith("pilots"), n
        # the reading ends before the closing pilot's idle starts: the span read never holds it
        assert m["playedFrom"] + len(run.raw.arrays[n + ":L"]) <= files[n]["signalFrames"]     # (captured at 48 kHz)


def test_noise_modulation_gives_its_low_level_figures_where_main_gave_none(nmod):
    # main read the -40 dB level alone ("fewer than two levels read"): every reading a dash
    nm = _lowmod(nmod[0.0])
    rec = nm["record"]["noiseModLow"]
    for c in "LR":
        assert rec[c]["belowIdle"] is True and rec[c]["levelsReadDb"][0] == -40.0, rec[c]
        assert len(rec[c]["levelsReadDb"]) > len(MAIN_NMOD_READ_DB), rec[c]["levelsReadDb"]
    assert all(rd.get("value") is not None for rd in nm["readings"]), [rd for rd in nm["readings"]
                                                                       if rd.get("value") is None][:2]


def test_the_figures_above_the_weak_tones_are_main_s(nmod):
    run = nmod[0.0]
    for n in ("zero", "lowmod:-40"):
        assert fingerprint_part(run, n) == MAIN_NMOD_PARTS[n], n
    rec = _lowmod(run)["record"]["noiseModLow"]
    for c in "LR":
        got = (rec[c]["idleDbv"], rec[c]["toneDbvByLevel"]["-40"], rec[c]["dof"])
        assert got == MAIN_NMOD_RECORD[c], (c, got)


def fingerprint_part(run, name):
    r = json.loads(json.dumps(run.rows[name], default=str))
    r["meta"].pop("play", None)
    return {"row": _digest(r), "L": hashlib.sha256(np.ascontiguousarray(run.raw.arrays[name + ":L"]).tobytes()).hexdigest()[:16]}


def test_with_the_wait_on_the_weak_tones_are_read_and_a_part_never_played_is_not_heard(nmod):
    run = nmod[WAIT]
    gone = {x["name"]: x for x in run.raw.meta.get("leftOut") or []}
    assert list(gone) == ["lowmod:-60"] and "not heard" in gone["lowmod:-60"]["words"], gone
    for n in NMOD_WEAK:
        if n == "lowmod:-60":
            continue
        assert run.parts[n].grid is not None and run.rows[n]["meta"]["settle"]["signalS"] >= WAIT - 1e-6, n


# main's: the zero and -40 dB parts' records (fingerprint_part), the idle noise, the -40 dB tone (dBV) and the
# degrees of freedom of the idle noise's bands, and the levels it read
MAIN_NMOD_PARTS = {
 "zero": {
  "row": "4ee2f5c5b12cb5bd",
  "L": "44596455c8206a59"
 },
 "lowmod:-40": {
  "row": "daa7b10bc407e29d",
  "L": "7f88aacbceef74a3"
 }
}
MAIN_NMOD_RECORD = {"L": (-110.40493320649254, -33.979399999581624, 172.3781029097485),
                    "R": (-110.37826381055757, -33.97939309656482, 172.3781029097485)}
MAIN_NMOD_READ_DB = [-40.0]


# ------------------------------------------------------------------------------------------------ the one rule

def _written(tmp_path, meas):
    s = ST.defaults()
    s["dac"].update(source="Test files", format="PCM", rate=48000, bits=24, readS=0.3, settleS=0)
    return {e.name: e for e in write_set(tmp_path / meas, DS.plans(meas, s)).files}


@pytest.mark.parametrize("meas", ("thd", "tvl"))
def test_every_part_under_the_level_gets_a_closing_pilot_and_every_other_has_main_s_bytes(tmp_path, meas):
    files = _written(tmp_path, meas)
    for name, e in files.items():
        level = (e.spec or {}).get("level")
        if name in MAIN_STRONG[meas]:
            assert e.file_digest == MAIN_STRONG[meas][name], name          # (a part between pilots had its own)
        elif level is not None and level < DS.CLOSING_PILOT_UNDER_DBFS:
            assert e.closing_pilot_at is not None, name
    assert files["t90" if meas == "thd" else "lin:-100"].closing_pilot_at is not None
    if meas == "thd":
        # (t60 keeps its longer reading and gains the flag: its plan is rebuilt with the reading's length)
        assert files["t60"].closing_pilot_at is not None and files["t60"].seconds == 2.0


@pytest.fixture(scope="module")
def weak(tmp_path_factory):
    """Level & distortion's lowest parts and the gain linearity's lowest steps on the route, the wait at 0."""
    s = _settings(0.0, 48000, readS=0.3)
    by = {p.name: p for m in ("thd", "tvl") for p in DS.plans(m, s)}
    ps = [by[n] for n in ("t60", "t90", "lin:-100", "lin:-110", "lin:-120")]
    spans = {}
    real = DS._FileListener.part

    def part(listener, plan, entry, sent):
        t0 = float(listener.qa.transport.source_time_s)
        out = real(listener, plan, entry, sent)
        spans[plan.name] = (t0, float(listener.qa.transport.source_time_s), entry)
        return out
    mp = pytest.MonkeyPatch()
    mp.setattr(DS._FileListener, "part", part)
    try:
        run = _Run(tmp_path_factory.mktemp("weak"), "tvl", 0.0, ps, fs=48000, coupled=False, analyse=False,
                   readS=0.3)
    finally:
        mp.undo()
    run.spans = spans
    return run


@pytest.mark.parametrize("name", ("t90", "lin:-100", "lin:-110", "lin:-120"))
def test_a_part_too_weak_to_time_itself_is_timed_by_its_pilots_and_read(weak, name):
    m = weak.rows[name]["meta"]
    assert m.get("closingPilot") and "pilots" not in m, (name, m.get("pilots"))
    assert weak.parts[name].grid is not None and weak.parts[name].grid.fit.source.startswith("pilots"), name


def test_a_part_that_times_itself_is_not_held_for_its_closing_pilot(weak):
    t0, t1, entry = weak.spans["t60"]
    m = weak.rows["t60"]["meta"]
    assert entry.closing_pilot_at is not None and "closingPilot" not in m
    assert weak.parts["t60"].grid.fit.source.startswith("tone"), weak.parts["t60"].grid.fit.source
    # the part ended before its file's closing pilot would have begun to play
    assert t1 - t0 < entry.closing_pilot_at / float(entry.rate), (t1 - t0, entry.closing_pilot_at / entry.rate)


# main's file digests of the parts at or over the level (version 0.19.1's source, 48 kHz 24-bit, readings of 0.3 s)
MAIN_STRONG = {
 "thd": {
  "t1": "sha256:9df5861bc735e157e8dc272e09916f957a66a0544ebe8ba5b3415a0507adab78",
  "t0": "sha256:3ccc05cba31076d3574fc61a12c3fa2ba6eb857e4bf1ede15b0496f9934e6abd",
  "t20": "sha256:e5ceae0cd78c418e184ee5e3e63143f95b835924d84db5210351bd4f2160a33e",
  "pol:two-tone": "sha256:9da119bb310ee64103f79a288a25d9748c6dbd8e2d40b217ef516458af61cd88",
  "pol:burst": "sha256:23ea9d5056becf5dc11fc613ec7a8ae49226e6d9d837bbb0c41d334fecd7afbc",
  "known:0": "sha256:fc88cc23b12624ba66a1528a99b61b5b446409d31805d8e7b32cf3c86885eae7",
  "known:90": "sha256:f19fff5131c7db6b0e2e975b9047825839c35dc9572a01caeb4eabf1c15beeee",
  "known:180": "sha256:f14af80292899e3dc5b01930a3b9c5aad96d3d6930a82d4e0af6c38e335793c4",
  "known:270": "sha256:eea87695c681e74ae4649e65d2376868ecd27b88f06bcc5f9ce3b4aa3420a153"
 },
 "tvl": {
  "lvl:0": "sha256:3ccc05cba31076d3574fc61a12c3fa2ba6eb857e4bf1ede15b0496f9934e6abd",
  "lvl:-10": "sha256:437a6ca482c789d2ddf7ea2f4c6e368829386e9ff3853e5e72463fc28757bffa",
  "lvl:-20": "sha256:d2b17923e44322390abefc87fa10301d58ab7d833a084567e98429a05fadacac",
  "lvl:-30": "sha256:d766306a7544ecc205b37db634394a37e00d99f0a15b83b589c7d12edb23a49f",
  "lvl:-40": "sha256:f2c6a5ca34415beb13054dd8c02ba7af1e5541e3fd60b8d4d516943634e779b1",
  "lin:-5": "sha256:224aa21671079a6d7854006732c6eab0b282ab5df5109a97f3253ea498c3403a",
  "lin:-10": "sha256:135e8700077c88fccfc496fee3003609be916f02a5cfa8a0af45cbeef239c065",
  "lin:-15": "sha256:478031cd18c10f07ca6c46e2659e0ee1d517faf323afc0a7c87d36ac594f0d2c",
  "lin:-20": "sha256:69e6589c5bb80bad45655c3e55fa3dc369dadecbcdd6378b46e61ad550f37ccc",
  "lin:-25": "sha256:57a2e908472b71fcaf0b65e7f3f9477e347d912624fa8dc2c3890f77dbbecfc3",
  "lin:-30": "sha256:60d9f171db7de51764a8460cc48d1bf8d162f62175d2347b1ce0b1c2ec5fcce9",
  "lin:-35": "sha256:a32c6d10c22516c9329df39f71cd84db248f2889ffccfc3d41ef633e94f8eb44",
  "lin:-40": "sha256:99b41e5d0ffbf23ee311e9e7d05ecda23fc66aa86f52c3d0ab5fad5f2cb53fcd"
 }
}
