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
