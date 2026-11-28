"""The test-file route with the program playing its own files, further [design 4.3]: what a play must give before a
part is taken from it (a header read whole, of the part asked for; a reading that lies wholly in the settled signal),
the hookup and the DAC check following who plays the files, a part left out never standing as a whole run, and the
player's own failures and housekeeping.

Nothing here plays a sound: as in test_dac_file_player, the computer's player is given stand-ins for its subprocess
and timer, and the demo's player plays through a simulated DAC into the simulated analyzer (unpaced), its waits for
the input relays run on the DAC's time base where a test says so."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from app import dacplayer as DP
from app import dacsource as DS
from dac.files import header as H
from dac.files.wav import read_wav, write_wav

from tests.test_dac_file_player import (_Deaf, _analyzer, _ctx, _dac, _native_dir, _only, _settings,  # noqa: F401
                                        _settling, _silent_outputs)


class _Garbled(DP.SimulatedPlayer):
    """The demo's player, playing for the plays listed in `garbled` (from 1), or for every play of a file whose name
    begins with one of `files`, a copy of it whose header symbols are silent: its pilot is whole, so the header reader
    finds a start and a fit, but no number."""

    def __init__(self, sim, qa, garbled=(), files=(), **kw):
        super().__init__(sim, qa, **kw)
        self.garbled, self.files, self.n = set(garbled), tuple(files), 0

    def _begin(self, src, after_s, gen):
        self.n += 1
        if self.n in self.garbled or (self.files and Path(src).name.startswith(self.files)):
            codes, rate, bits = read_wav(src)
            a, _ = H.symbol_span(0, rate)
            _, b = H.symbol_span(H.SYMBOLS - 1, rate)
            codes = np.array(codes, dtype=np.int64)
            codes[a:b] = 0
            out = Path(src).with_name(Path(src).stem + "-garbled.wav")
            write_wav(out, codes, rate, bits)
            src = out
        super()._begin(src, after_s, gen)


# ---- A: a part the program played is taken only from its own header, read whole ---------------------------------

def test_a_play_whose_header_is_not_read_is_played_again_never_named_by_the_user(tmp_path, monkeypatch):
    fake, qa = _analyzer()
    s = _settings()
    _only(monkeypatch, "thd", ("t60",), s)
    ctx = _ctx(qa, s, tmp_path)
    ctx.dac_player = _Garbled(_dac(), qa, garbled=(1,))
    raw = DS.acquire(ctx, "thd")
    row = raw.meta["parts"][0]
    play = row["meta"]["play"]
    assert play["tries"] == 2, play
    assert play["missed"][0]["kind"] == "header" and "not the header's symbols" in play["missed"][0]["why"]
    assert row["meta"]["namedBy"] == "header" and row["meta"]["header"]["number"] == 1
    assert "namedByWords" not in row["meta"]
    _silent_outputs(fake)


def test_a_play_never_identified_leaves_the_part_out(tmp_path, monkeypatch):
    fake, qa = _analyzer()
    s = _settings()
    _only(monkeypatch, "thd", ("t0", "t60"), s)
    monkeypatch.setattr(DS, "LEAD_INS", (("", 0.0), ("noise", 0.5)))
    monkeypatch.setattr(DS, "PLAYED_TRIES", 2)
    ctx = _ctx(qa, s, tmp_path)
    ctx.dac_player = _Garbled(_dac(), qa, files=("0002",))        # every play of the second part
    raw = DS.acquire(ctx, "thd")
    assert [r["name"] for r in raw.meta["parts"]] == ["t0"]
    assert raw.meta["leftOut"][0]["name"] == "t60"
    assert all(m["kind"] == "header" for m in raw.meta["leftOut"][0]["missed"])
    _silent_outputs(fake)


# ---- B: who plays the files is part of the hookup and of the DAC check it counts under ---------------------------------

from tests.test_dac_controller import checked, confirm, ctl  # noqa: E402,F401  (ctl: the fixture)


def test_switching_who_plays_the_files_withdraws_the_hookup(ctl):
    ctl.patch_settings({"dac": {"source": "Test files", "player": "I play them"}})
    person = ctl.hookup_info()["key"]
    assert person.startswith("dac|Test files|test-files|PCM|") and "|player I play them" in person
    confirm(ctl)
    assert ctl.hookup_info()["confirmed"]
    ctl.patch_settings({"dac": {"player": "This computer"}})
    info = ctl.hookup_info()
    assert not info["confirmed"] and info["key"] != person and "|player This computer" in info["key"]
    assert "who plays the files, from I play them to This computer" in ctl.log()[-1]["text"]
    assert "this computer's sound output" in " ".join(info["checks"])
    # the audio-device route names no player: its key is as it was
    ctl.patch_settings({"dac": {"source": "Audio device"}})
    assert "player" not in ctl.hookup_info()["key"]


def test_a_dac_check_made_with_the_other_player_is_not_this_ones(ctl):
    ctl.patch_settings({"dac": {"source": "Test files", "player": "I play them"}})
    rid = checked(ctl, l1=-0.5, l2=1.99)
    with ctl.lock:
        assert ctl._dac_last()[0] == rid
    ctl.patch_settings({"dac": {"player": "This computer"}})
    with ctl.lock:
        assert ctl._dac_last() is None
        assert "with the files played by you" in (ctl._dac_checked_otherwise() or "")
    assert ctl.dac_info()["l1Dbfs"] is None


def test_a_kept_check_with_no_player_counts_as_played_by_the_person(ctl):
    ctl.patch_settings({"dac": {"source": "Test files", "player": "I play them"}})
    with ctl.lock:
        old = {k: (dict(v) if isinstance(v, dict) else v) for k, v in ctl.settings.items()}
    old["dac"].pop("player")                    # a check kept before who plays the files was a setting
    with ctl.lock:
        assert ctl._dac_key(old) == ctl._dac_key(ctl.settings)
        ctl.settings["dac"]["player"] = "This computer"
        assert ctl._dac_key(old) != ctl._dac_key(ctl.settings)


# ---- C: every reading lies wholly in the settled signal, placed on the acquisition clock ------------------------------

def _plans_as_planned(monkeypatch, meas, names, s):
    """The measurement's own plans for these parts, as it makes them (their seconds and their ranges, "two" for the
    harmonics' parts), and no others."""
    keep = [p for p in DS.plans(meas, s) if p.name in names]
    monkeypatch.setattr(DS, "plans", lambda meas, s, l1_dbfs=None, **kw: keep)
    return keep


def _quarters_db(x, fs, hz):
    """The tone's level at hz in each quarter of a capture, dB re 1 V (a fit of a sine and cosine at hz)."""
    x = np.asarray(x, float)
    out = []
    for q in np.array_split(x, 4):
        t = np.arange(len(q)) / fs
        a = 2.0 * np.mean(q * np.cos(2 * np.pi * hz * t))
        b = 2.0 * np.mean(q * np.sin(2 * np.pi * hz * t))
        out.append(20 * np.log10(max(np.hypot(a, b), 1e-12)))
    return out


def _all_steady(raw, row, hz=997.0, fs=48000):
    """Every capture of the part (its own, one range up, the first again) holds the steady tone throughout: no quarter
    of it lies in the header's idle, the closing pilot or the silence after the file."""
    got = {}
    for tag in ("", "@up", "@again"):
        key = row["name"] + tag + ":L"
        if key in raw.arrays:
            q = _quarters_db(raw.arrays[key], fs, hz)
            got[tag or "first"] = q
            assert max(q) - min(q) < 0.5, (row["name"], tag, q)
    return got


@pytest.mark.parametrize("settle", [0.3, 1.5, 2.0])     # 1.5 s: settle_s with no release time kept
@pytest.mark.parametrize("known", [True, False])
def test_readings_on_the_normal_range_sequence_lie_in_the_settled_signal(tmp_path, monkeypatch, settle, known):
    """Level & distortion's t60 on its own plan (the range, one up, the first again), the analyzer waiting `settle`
    for its relays at each change while the DAC plays on: each reading taken is the steady tone throughout, and one
    that can't be placed whole in the signal is not taken (said so), never taken past the file's end. With the DAC's
    level not known the header is recorded on the highest range and every reading is a further record."""
    from tests.test_dac_file_player import _analyzer as mk
    fake, qa = mk(settle_s=settle, gap_s=0.1, settling=True)
    s = _settings(readS=0.5)
    plan = _plans_as_planned(monkeypatch, "thd", ("t60",), s)[0]
    assert plan.ranges == "two"
    ctx = _ctx(qa, s, tmp_path)
    if known:
        ctx.dac_levels = {"l1Dbfs": 0.0, "l2V": 2.0}
    ctx.dac_player = DP.SimulatedPlayer(_dac(), qa)
    raw = DS.acquire(ctx, "thd")
    row = raw.meta["parts"][0]
    got = _all_steady(raw, row)
    assert "first" in got
    notes = " ".join(row["meta"].get("notes") or [])
    if not row["up"]:
        assert "was not taken" in notes
    if row["up"] and not row["again"]:
        assert "The first range read again (7.2 item 3) was not taken" in notes
    _silent_outputs(fake)


def test_a_reading_whose_header_ended_late_is_not_taken_from_the_header_idle(tmp_path, monkeypatch):
    """The player starting late: the header is read near the end of the span, the reading taken after it on its own
    range lies in the signal, not in the half second of dither after the symbols."""
    from tests.test_dac_file_player import _analyzer as mk
    fake, qa = mk(settle_s=0.3, gap_s=0.1, settling=True)
    s = _settings(readS=0.5)
    _plans_as_planned(monkeypatch, "thd", ("t60",), s)
    monkeypatch.setattr(DS, "PLAY_AFTER_S", 0.6)          # the player sounds late in the span's allowance
    ctx = _ctx(qa, s, tmp_path)
    ctx.dac_player = DP.SimulatedPlayer(_dac(), qa)
    raw = DS.acquire(ctx, "thd")
    _all_steady(raw, raw.meta["parts"][0])
    _silent_outputs(fake)


# ---- D: a part left out never passes for a whole run ---------------------------------------------------------------

class _DeafTo(DP.SimulatedPlayer):
    """The demo's player, playing nothing for the files of the parts named (as a DAC that never woke for them)."""

    def __init__(self, sim, qa, parts=(), **kw):
        super().__init__(sim, qa, **kw)
        self.parts = tuple(parts)

    def play(self, path, **kw):
        name = Path(path).stem.split("-", 1)[1] if "-" in Path(path).stem else ""
        from dac.sink.files import _slug
        if any(name == _slug(p) for p in self.parts):
            self.stop()
            return
        super().play(path, **kw)


def _check_run(tmp_path, monkeypatch, gone, levels=None):
    """A DAC check of t20 and the ladder alone, the parts in `gone` never heard; analysed."""
    from app import dacanalyse as DA
    fake, qa = _analyzer()
    s = _settings(readS=0.3)
    names = ("t20",) + tuple(f"ladder:{x:g}" for x in DS.LADDER_DBFS)
    _plans_as_planned(monkeypatch, "dac", names, s)
    monkeypatch.setattr(DS, "LEAD_INS", (("", 0.0),))
    monkeypatch.setattr(DS, "PLAYED_TRIES", 1)
    ctx = _ctx(qa, s, tmp_path)
    if levels:
        ctx.dac_levels = levels
    ctx.dac_player = _DeafTo(_dac(), qa, parts=gone)
    raw = DS.acquire(ctx, "dac")
    assert sorted(x["name"] for x in raw.meta.get("leftOut") or []) == sorted(gone)
    return raw, DA.analyse(raw, s)


def test_a_ladder_step_left_out_is_never_interpolated_across(tmp_path, monkeypatch):
    raw, res = _check_run(tmp_path, monkeypatch, ("ladder:-3",))
    rec = res["dac"]["record"]
    # the sharp DAC reaches neither -40 dB THD+N nor the shortfall by full scale: with every step read, L1 is full
    # scale; with -3 dBFS missing nothing above -6 dBFS is known, so L1 is not known, and says why
    assert rec["l1Dbfs"] is None and "ladder:-3" in (rec.get("l1Why") or ""), rec.get("l1Why")
    assert "left out" in rec["l1Why"]
    # the path check that reads the ladder names the step it did not see, and does not read "confirmed" for the run
    level = next(p for p in res["dac"]["paths"] if p["name"] == "level")
    assert level["word"] != "confirmed" and "ladder:-3" in level["detail"], level


def test_a_check_whose_ladder_was_left_out_hands_on_no_earlier_levels(tmp_path, monkeypatch):
    gone = tuple(f"ladder:{x:g}" for x in DS.LADDER_DBFS)
    raw, res = _check_run(tmp_path, monkeypatch, gone, levels={"l1Dbfs": -0.5, "l2V": 1.99})
    rec = res["dac"]["record"]
    assert rec["l1Dbfs"] is None and rec["l2V"] is None, (rec.get("l1Dbfs"), rec.get("l2V"))
    assert "left out" in (rec.get("l1Why") or "")


def test_continuity_says_which_parts_it_did_not_see(tmp_path, monkeypatch):
    raw, res = _check_run(tmp_path, monkeypatch, ("ladder:-10",))
    cont = next(p for p in res["dac"]["paths"] if p["name"] == "continuity")
    assert cont["word"] != "confirmed", cont
    assert "ladder:-10" in cont["detail"] and "left out" in cont["detail"]
    assert cont["figures"]["leftOut"] == ["ladder:-10"]
