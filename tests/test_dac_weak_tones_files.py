"""Parts too weak to time the DAC's clock by their own lines, on the test-file route: every PCM part not planned between
pilots whose lines the clock is timed by are under -40 dBFS, or that has none (dac.sink.files.weak_tone), has its file
end with a closing pilot where this computer plays the files, so the header's pilot and that one time it where its own
lines can't (the low-level noise modulation's tones, Level & distortion's part 90 dB down, the gain linearity's lowest
steps, the toggles and offset tones); where they can, the closing pilot is not waited for. Every other part, and every
file the person plays, has the bytes main wrote.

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

from test_dac_settle_files import WAIT, _Run, _digest, _native_dir, _settings, fingerprint  # noqa: F401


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
    return {0.0: _Run(tmp_path_factory.mktemp("nm0"), "nmod", 0.0, fs=48000, coupled=False, acquisitionS=0.3),
            WAIT: _Run(tmp_path_factory.mktemp("nm2"), "nmod", WAIT, fs=48000, coupled=False, acquisitionS=0.3,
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

MEAS = ("dac", "nmod", "oob", "lowlevel", "jtest", "thd", "noise", "tvf", "tvl", "xtalk", "imd", "trend")
# main's file of every part of every DAC measurement's plans (PCM 48 kHz 24-bit, readings of 0.3 s; Noise modulation
# both kinds, every part of out-of-band and low-level): [its fileDigest's first 16 hex digits, frames, closingPilotAt],
# from version 0.19.1's source by app.dacsource._write_files
MAIN_FILES = json.loads((Path(__file__).resolve().parent / "fixtures" / "settle" / "main_files.json").read_text())
# a part added to a set since (0.50.0: Three-tone, the last of the Intermodulation set, the default tones): its file as
# first written, the same whoever plays it, its tones being strong enough to time it
MAIN_FILES["imd"] = {**MAIN_FILES["imd"], "threetone": ["2e43a62875e2f3cc", 289280, None]}


def _files(tmp_path, meas, player):
    s = ST.defaults()
    s["dac"].update(source="Test files", player=player, format="PCM", rate=48000, bits=24, acquisitionS=0.3, settleS=0)
    if meas == "nmod":
        s["nmod"]["what"] = "Both"
    if meas in ("oob", "lowlevel"):
        s[meas]["what"] = "All"
    ps = DS.plans(meas, s)
    _, written = DS._write_files(tmp_path / meas, DS.dac_settings(s), ps, None)
    return [(p, e, sent) for p, (e, sent) in zip(ps, written)]


@pytest.mark.parametrize("meas", MEAS)
def test_with_the_person_playing_every_file_is_main_s(tmp_path, meas):
    got = {e.name: [e.file_digest[7:23], e.frames, e.closing_pilot_at] for _, e, _ in _files(tmp_path, meas,
                                                                                               "I play them")}
    assert got == MAIN_FILES[meas]


# the parts whose files differ from main's with the wait at 0, this computer playing (readings of 0.3 s, captured at
# 192 kHz): each gains one closing pilot, being too weak to time by its own lines (dac.sink.files.weak_tone). Each gave
# no figure on main in simulation, but toggle:16, whose 12 kHz line lies near the rule's figure: it timed itself in one
# simulated run and not in another (where it does, its closing pilot is never waited for, and its figure is main's)
DIFFER_AT_0 = {
    "dac": {f"toggle:{n}" for n in range(16, 25)},
    "nmod": {f"lowmod:{-k}" for k in range(50, 131, 10)},
    "thd": {"t90"},
    "tvl": {"lvl:-70", "lvl:-80"} | {f"lin:{-k}" for k in range(70, 126, 5)},
}


@pytest.mark.parametrize("meas", MEAS)
def test_with_this_computer_playing_only_the_parts_too_weak_to_time_themselves_differ_from_main(tmp_path, meas):
    from dac.files import header as H
    closing = int(round(H.IDLE_S * 48000)) + int(round(H.PILOT_S * 48000))
    differ = set()
    for plan, e, sent in _files(tmp_path, meas, "This computer"):
        main = MAIN_FILES[meas][e.name]
        if [e.file_digest[7:23], e.frames, e.closing_pilot_at] != main:
            differ.add(e.name)
            # one closing pilot added, nothing else: the header, the signal, the header's idle and its pilot
            assert main[2] is None and not plan.pilots and e.frames == main[1] + closing, e.name
            assert e.closing_pilot_at == e.header_frames + e.signal_frames + int(round(H.IDLE_S * 48000))
    assert differ == DIFFER_AT_0.get(meas, set()), sorted(differ ^ DIFFER_AT_0.get(meas, set()))


def test_a_part_with_no_line_the_capture_can_time_by_gets_the_closing_pilot(tmp_path):
    """A 384 kHz filter sweep's part at 153.6 kHz, -20 dBFS: captured at 192 kHz the fit can't time by a line over
    about 94 kHz (dac.clock.fit.can_time_by), so its file has the closing pilot; captured at 384 kHz it times itself."""
    got = {}
    for capture in (192000, 384000):
        s = ST.defaults()
        s["dac"].update(source="Test files", player="This computer", format="PCM", rate=384000, bits=24, acquisitionS=0.3,
                        settleS=0, capture=capture)
        s["oob"]["what"] = "Filter response"
        plan = next(p for p in DS.plans("oob", s) if p.name == "filter:153600")
        _, written = DS._write_files(tmp_path / str(capture), DS.dac_settings(s), [plan], None)
        got[capture] = written[0][0].closing_pilot_at
    assert got[192000] is not None and got[384000] is None, got


def test_a_set_written_for_this_computer_is_not_played_by_the_person(tmp_path):
    """A set exported while this computer played (its weak parts with closing pilots), the person playing now, the
    wait at 0: the set is passed over, and the run writes and reads main's files."""
    s = _settings(0.0, 48000, acquisitionS=0.3)
    by = {p.name: p for m in ("thd", "tvl") for p in DS.plans(m, s)}
    ps = [by["t90"], by["lin:-100"]]
    write_set(tmp_path / "export", ps, weak_pilots=True, capture_hz=48000)

    def exported(run):
        run.ctx.dac_export_dirs = [tmp_path / "export"]
    run = _Run(tmp_path / "run", "tvl", 0.0, ps, fs=48000, coupled=False, analyse=False, person=True,
               player="I play them", acquisitionS=0.3, before=exported)
    assert fingerprint(run) == MAIN_PERSON_WEAK


def test_with_the_person_playing_a_weak_part_is_read_as_on_main(tmp_path):
    s = _settings(WAIT, 48000, acquisitionS=0.3, player="I play them")
    by = {p.name: p for m in ("thd", "tvl") for p in DS.plans(m, s)}
    run = _Run(tmp_path, "tvl", WAIT, [by["t90"], by["lin:-100"]], fs=48000, coupled=False, analyse=False,
               person=True, player="I play them", acquisitionS=0.3)
    assert fingerprint(run) == MAIN_PERSON_WEAK


@pytest.fixture(scope="module")
def weak(tmp_path_factory):
    """Level & distortion's lowest parts and the gain linearity's lowest steps on the route, the wait at 0."""
    s = _settings(0.0, 48000, acquisitionS=0.3)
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
                   acquisitionS=0.3)
    finally:
        mp.undo()
    run.spans = spans
    return run


@pytest.mark.parametrize("name", ("t90", "lin:-100", "lin:-110", "lin:-120"))
def test_a_part_too_weak_to_time_itself_is_timed_by_its_pilots_and_read(weak, name):
    m = weak.rows[name]["meta"]
    assert m.get("closingPilot") and "pilots" not in m, (name, m.get("pilots"))
    assert weak.parts[name].grid is not None and weak.parts[name].grid.fit.source.startswith("pilots"), name


def test_a_part_that_times_itself_is_not_held_for_its_closing_pilot(tmp_path, monkeypatch):
    # t60 times itself by its longer reading: its file is main's, with no closing pilot
    s = _settings(0.0, 48000, acquisitionS=0.3)
    t60 = next(p for p in DS.plans("thd", s) if p.name == "t60")
    from dac.sink import files as FS
    monkeypatch.setattr(FS, "weak_tone", lambda *a, **k: True)       # (here given one all the same)
    spans = {}
    real = DS._FileListener.part

    def part(listener, plan, entry, sent):
        t0 = float(listener.qa.transport.source_time_s)
        out = real(listener, plan, entry, sent)
        spans[plan.name] = (t0, float(listener.qa.transport.source_time_s), entry)
        return out
    monkeypatch.setattr(DS._FileListener, "part", part)
    run = _Run(tmp_path, "thd", 0.0, [t60], fs=48000, coupled=False, analyse=False, acquisitionS=0.3)
    t0, t1, entry = spans["t60"]
    assert entry.closing_pilot_at is not None and "closingPilot" not in run.rows["t60"]["meta"]
    assert run.parts["t60"].grid.fit.source.startswith("tone"), run.parts["t60"].grid.fit.source
    # the part ended before its file's closing pilot would have begun to play
    assert t1 - t0 < entry.closing_pilot_at / float(entry.rate), (t1 - t0, entry.closing_pilot_at / entry.rate)


# fingerprint() of the person playing t90 and lin:-100, from version 0.19.1's source
MAIN_PERSON_WEAK = {
 "files": [
  [
   "0001-t90.wav",
   "sha256:c3f8f4421fab89fcd5ca3df4761ff8bb456ba402d98d293e0ef365bb9277652d",
   445056,
   334656,
   None
  ],
  [
   "0002-lin-100.wav",
   "sha256:8e480776bd5c6d07eb499f247251afe75e2365b2540b911095f4962e0865d3dd",
   317952,
   207552,
   None
  ]
 ],
 "arrays": {
  "t90:L": "d1567775baa4069d",
  "t90:R": "5674a38afdc4d7a6",
  "t90@up:L": "5c5224e5db4c80d9",
  "t90@up:R": "6a3aee60e7cadca6",
  "t90@again:L": "507d9fee52bb50fe",
  "t90@again:R": "da0e88013d70016f",
  "lin:-100:L": "56c2212bd536936b",
  "lin:-100:R": "298a5789aacd07b1",
  "L": "d1567775baa4069d",
  "R": "5674a38afdc4d7a6"
 },
 "rows": {
  "t90": "79d48604e7d1994b",
  "lin:-100": "ed30feee45a68c97"
 }
}
