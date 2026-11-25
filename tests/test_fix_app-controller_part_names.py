"""[design F10 step 1, 5]: a recording's parts are named from the arrays its run keeps, and a run imported from an
archive keeps whatever names that archive gave them. A part is offered for export only under a plain name of one
piece (letters, digits, "_" and "-"): a name holding a folder, "..", or a separator is never a part, so it never puts
the default destination outside the recordings folder, nor a path into the WAV's name and notes.

A demo Controller over the simulated analyzer, with a Store and config folder in the test's own temporary folder."""
import copy
import importlib

import pytest

from app.controller import ApiError

_PAIR = importlib.import_module("tests.test_fix_qa403-analyzer_export_pair")
_run, ctl = _PAIR._run, _PAIR.ctl                                # (ctl: that module's fixture)

BAD = ("../../escape", "sub/part", "..", "a\\b", ".hidden")


def _with_parts(ctl, monkeypatch, rid):
    real = ctl.session.raw

    def raw(r):
        got = real(r)
        if r != rid:
            return got
        got = copy.copy(got)
        got.arrays = dict(got.arrays)
        for name in BAD:
            got.arrays[name + "L"] = got.arrays["L"].copy()
            got.arrays[name + "R"] = got.arrays["R"].copy()
        return got
    monkeypatch.setattr(ctl.session, "raw", raw)


def test_a_path_bearing_part_is_never_offered_nor_written(ctl, monkeypatch, tmp_path):
    rid = _run(ctl)
    _with_parts(ctl, monkeypatch, rid)
    before = {p for p in ctl.session.path.parent.rglob("*")}
    _wav, info = ctl.run_audio(rid)
    assert not set(BAD) & set(info["parts"]), info["parts"]
    for name in BAD:
        with pytest.raises(ApiError) as e:
            ctl.run_audio(rid, part=name)                      # the download
        assert e.value.code == "bad_part", (name, e.value.code)
        with pytest.raises(ApiError) as e:
            ctl.export_run_audio(rid, part=name)               # to the recordings folder
        assert e.value.code == "bad_part", (name, e.value.code)
    rec = ctl.session.path / "recordings"
    made = {p for p in ctl.session.path.parent.rglob("*")} - before
    assert all(p == rec or p.parent == rec for p in made), sorted(map(str, made))
