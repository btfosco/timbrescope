"""A loop whose tables are still to be made (dac.dsd.profiles.DESIGNS_TO_MEASURE): the scripts can run it, and nothing is
made for a person from it [design 5.5]. No loop waits today, so the tests put the two of DSD512 back among the waiting,
as they stood before they were measured."""
import dataclasses
import importlib
import json
import math
import sys
from pathlib import Path

import numpy as np
import pytest

from conftest import need_native, run_native_dir

from dac import model as M
from dac import thresholds as T
from dac.dsd import ntf as NT
from dac.dsd import profiles as P
from dac.dsd import render as R

FOLDER = Path(__file__).resolve().parents[1] / "scripts" / "dac_profiles"
MODULES = ("profile_probe", "exact_loops", "design_loops", "swings", "measure_levels", "profile_checks")
WAITING = [("high-level", 22579200), ("quiet", 22579200)]
ABOVE = sorted(key for key in P.DESIGNS if key[1] > 12288000)


@pytest.fixture
def waiting(monkeypatch):
    """The loops of WAITING as a new design stands: designed, with clip levels, not measured, its rate not offered."""
    for key in WAITING:
        monkeypatch.setitem(P.DESIGNS_TO_MEASURE, key, P.DESIGNS[key])
        for table in (P.DESIGNS, P.MEASURED, P.PROFILES):
            monkeypatch.delitem(table, key)
    monkeypatch.setattr(T, "DSD_RATES", tuple(r for r in T.DSD_RATES if r != WAITING[0][1]))


@pytest.fixture(scope="module")
def scripts(tmp_path_factory):
    prior = {n: sys.modules.get(n) for n in MODULES}
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("TIMBRESCOPE_NATIVE_DIR", str(run_native_dir()))
        from dac import native as N
        N.reset()
        need_native("the compiled modulator loop")
        mp.syspath_prepend(str(FOLDER))
        got = {n: importlib.import_module(n) for n in MODULES}
        mp.setattr(got["profile_probe"], "_SCRATCH", tmp_path_factory.mktemp("scripts"))
        mp.setattr(got["profile_probe"], "_LIB", None)
        yield got
        N.reset()
    for n, m in prior.items():
        if m is None:
            sys.modules.pop(n, None)
        else:
            sys.modules[n] = m


def test_a_loop_waits_or_is_a_profile_never_both():
    assert not set(P.DESIGNS_TO_MEASURE) & (set(P.DESIGNS) | set(P.MEASURED) | set(P.PROFILES))
    assert set(P.DESIGNS) == set(P.MEASURED) == set(P.PROFILES) == {(n, r) for n in P.NAMES for r in T.DSD_RATES}
    for name, rate in P.DESIGNS_TO_MEASURE:
        assert name in P.NAMES and rate not in T.DSD_RATES


@pytest.mark.parametrize("key", sorted(P.DESIGNS))
def test_a_design_without_all_of_its_tables_is_never_a_profile(monkeypatch, key):
    """The table is built as the program starts, so a loop moved among the profiles too early stops it there."""
    assert P._build().keys() == P.DESIGNS.keys()
    whole = P.MEASURED[key]
    for lost in [None, *whole]:
        for value in ("gone", float("nan"), float("inf")):
            m = {} if lost is None else {k: v for k, v in whole.items() if k != lost}
            if lost and value != "gone":
                m[lost] = value
            monkeypatch.setitem(P.MEASURED, key, m)
            with pytest.raises(ValueError, match=f"{key[1]} Hz is in DESIGNS without its measured .*{lost or 'snr_db'}"):
                P._build()
    monkeypatch.delitem(P.MEASURED, key)
    with pytest.raises(ValueError, match="belongs in DESIGNS_TO_MEASURE"):
        P._build()
    monkeypatch.setitem(P.MEASURED, key, whole)
    for table in ("clip", "swing"):
        with monkeypatch.context() as mp:
            mp.setitem(P.DESIGNS, key, dataclasses.replace(P.DESIGNS[key], **{table: ()}))
            with pytest.raises(ValueError, match=table):
                P._build()


@pytest.mark.parametrize("key", WAITING)
def test_no_stream_is_made_from_a_loop_that_waits(monkeypatch, waiting, key):
    name, rate = key
    monkeypatch.setattr(R, "_plan", lambda *a: pytest.fail("a signal was planned for a loop that is refused"))
    with pytest.raises(ValueError, match="not measured yet"):
        P.profile(name, rate)
    for kind in R.KINDS:
        for prof in (name, None):
            sp = M.spec(kind, rate, bits=1, fmt="dsd", profile=prof, params={"name": "hf"} if kind == "pair" else {})
            with pytest.raises(ValueError, match="not measured yet"):
                R.render(sp, seconds=0.2, allow_unstable=True)
    p = P.to_measure(name, rate)
    assert p.highest_db_sacd == -math.inf and p.highest_amp == 0.0 and p.max_state == math.inf
    assert "not measured yet" in p.about


@pytest.mark.parametrize("key", ABOVE)
def test_a_loop_above_dsd256_is_the_design_scripts_own_and_stable(scripts, key):
    got = scripts["design_loops"].design(*key)
    d = P.DESIGNS[key]
    assert scripts["design_loops"].differences(key, got) == []
    assert tuple(got["c"]) == d.c and tuple(got["g"]) == d.g      # exact arithmetic: the same on every machine
    assert NT.accept_loop(P.to_measure(*key).loop)[0]
    assert d.clip_from_db == P.FORMAT_HIGHEST_DB
    assert scripts["swings"].clip_levels(d.swing) == d.clip


def test_the_scripts_run_a_waiting_loop_and_leave_no_trace(scripts, monkeypatch, waiting, tmp_path, capsys):
    probe, sw, ml, pc = (scripts[n] for n in ("profile_probe", "swings", "measure_levels", "profile_checks"))
    name, rate = WAITING[0]
    arg = f"{name}@{rate}"
    assert probe.keys([arg]) == [(name, rate)]
    assert (name, rate) not in probe.keys([])                     # "every profile" is the measured ones
    with pytest.raises(ValueError):
        probe.keys([f"{name}@{rate + 1}"])
    s = sw.swings(name, rate, runs=1, seconds=0.02)
    assert s["runsClipped"] == 0 and all(math.isfinite(v) for v in s["clip"])
    # without clip levels the measurement does not start; with them it runs through render()
    d = P.DESIGNS_TO_MEASURE[(name, rate)]
    monkeypatch.setitem(P.DESIGNS_TO_MEASURE, (name, rate), dataclasses.replace(d, clip=(), swing=()))
    with pytest.raises(ValueError, match="no clip levels"):
        ml.measure(name, rate)
    monkeypatch.setitem(P.DESIGNS_TO_MEASURE, (name, rate), dataclasses.replace(d, clip=s["clip"], swing=s["swing"]))
    monkeypatch.setattr(P, "RUNS", 1)
    monkeypatch.setattr(P, "CONFIRM_RUNS", 1)
    monkeypatch.setattr(P, "RUN_S", 0.02)
    monkeypatch.setattr(ml, "START_DB", {name: 3.6})
    monkeypatch.setattr(ml, "SNR_SEEDS", (1,))
    full = R.render
    monkeypatch.setattr(ml.R, "render", lambda sp, seconds: full(sp, seconds=0.1))
    m = ml.measure(name, rate)
    assert set(ml.FIELDS) <= set(m) and m["highest_db_sacd"] <= P.FORMAT_HIGHEST_DB
    assert (name, rate) not in P.PROFILES                          # gone again
    assert f'("{name}", {rate})' in ml.literal(name, rate, m)
    # the checks need the measured figures, and take them from the file
    with pytest.raises(SystemExit):
        pc.main(["--out", str(tmp_path / "c"), arg])
    (tmp_path / f"measured_{arg}.json").write_text(json.dumps(m), encoding="utf-8")
    seen = {}

    def run_all(p, quick, only):
        seen["p"] = p
        return {"profile": p.name, "rate": p.rate, "quick": quick, "word": "confirmed", "words": {}, "outcomes": []}
    monkeypatch.setattr(pc.C, "run_all", run_all)
    assert pc.main(["--out", str(tmp_path / "c"), "--measured", str(tmp_path), arg]) == 0
    assert seen["p"].highest_db_sacd == m["highest_db_sacd"] and seen["p"].max_state == m["max_state"]
    assert seen["p"].loop.clip == s["clip"]


def test_a_measured_profile_is_the_same_to_the_scripts():
    for key, p in P.PROFILES.items():
        assert P.to_measure(*key) is p and P.design(*key) is P.DESIGNS[key]
    with pytest.raises(ValueError):
        P.design("quiet", 1)
