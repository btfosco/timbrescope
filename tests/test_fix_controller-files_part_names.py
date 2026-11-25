"""[design F10 step 1, 5]: a part is offered for export only under a name of one plain piece, and every recording the
program itself keeps is one: a DAC run's parts ('<part>:L', '<part>:R') and their second-range and repeated captures
('<part>@up:L', '<part>@again:L') [app.dacsource._raw], for every part any DAC measurement plays, PCM and DSD. A part
that isn't offered, asked for by name, is 400 bad_part even when the run offers none at all.

A demo Controller over the simulated analyzer, with a Store and config folder in the test's own temporary folder."""
import copy
import importlib

import numpy as np
import pytest

from app import dacsource as DS
from app import engine as E
from app import settings as ST
from app.controller import ApiError, Controller

_PAIR = importlib.import_module("tests.test_fix_qa403-analyzer_export_pair")
_run, ctl = _PAIR._run, _PAIR.ctl                                # (ctl: that module's fixture)


def _every_part_name():
    names = set()
    for fmt in ("PCM", "DSD"):
        s = ST.defaults()
        s["dac"] = dict(s.get("dac") or {}, format=fmt, checks="All")
        for meas in ("dac",) + tuple(ST.MEASUREMENTS):
            try:
                ps = DS.plans(meas, s)
            except Exception:
                continue
            names |= {p.name for p in ps}
    assert {"t1", "ladder:-10", "toggle:12", "zero"} <= names, sorted(names)
    return sorted(names)


def test_every_part_a_dac_run_keeps_is_offered():
    arrays = {}
    want = set()
    tone = np.linspace(-0.5, 0.5, 64, dtype=np.float32)
    for name in _every_part_name():
        for key in (name, name + "@up", name + "@again"):
            arrays[key + ":L"] = tone
            arrays[key + ":R"] = tone
            want.add(key + ":")
    arrays["L"], arrays["R"] = tone, tone
    got = Controller._audio_parts(E.Raw("thd", 48000, arrays, {}))
    assert want - set(got) == set()


def test_a_second_range_capture_is_exported(ctl, monkeypatch):
    rid = _run(ctl)
    real = ctl.session.raw

    def raw(r):
        got = copy.copy(real(r))
        got.arrays = dict(got.arrays)
        for key in ("t1:", "t1@up:", "t1@again:"):
            got.arrays[key + "L"] = got.arrays["L"].copy()
            got.arrays[key + "R"] = got.arrays["R"].copy()
        return got
    monkeypatch.setattr(ctl.session, "raw", raw)
    _wav, info = ctl.run_audio(rid)
    assert {"t1@up:", "t1@again:"} <= set(info["parts"]), info["parts"]
    out = ctl.export_run_audio(rid, part="t1@up:")
    rec = ctl.session.path / "recordings"
    assert any(p.suffix == ".wav" and "t1@up" in p.name for p in rec.iterdir()), (out, list(rec.iterdir()))


def test_a_part_asked_for_on_a_run_offering_none_is_bad_part(ctl, monkeypatch):
    rid = _run(ctl)
    real = ctl.session.raw

    def raw(r):
        got = copy.copy(real(r))
        got.arrays = {"../x" + k: v for k, v in got.arrays.items()}   # every pair under a name no file can take
        return got
    monkeypatch.setattr(ctl.session, "raw", raw)
    with pytest.raises(ApiError) as e:
        ctl.run_audio(rid, part="../xmain")
    assert e.value.code == "bad_part", e.value.code
