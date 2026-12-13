"""A level that fails the confirmation in scripts/dac_profiles/measure_levels.py is a failing level: the highest level
is taken again MARGIN_DB under it, and it is the failing level recorded (dac.dsd.profiles.MEASURED_HOW: the highest
level is MARGIN_DB under the lowest at which any run was void).

The compiled loop and the probe are built in a temporary folder of this module's own; the file is skipped, saying why,
without a C compiler."""
import importlib
import sys
from pathlib import Path

import numpy as np
import pytest

from conftest import need_native

from dac.dsd import profiles as P
from conftest import run_native_dir  # noqa: E402

FOLDER = Path(__file__).resolve().parents[1] / "scripts" / "dac_profiles"
SCRIPTS = ("profile_probe", "measure_levels")
CHEAP = ("high-level", 2822400)


@pytest.fixture(scope="module")
def mods(tmp_path_factory):
    folder = Path(run_native_dir())
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("TIMBRESCOPE_NATIVE_DIR", str(folder))
        mp.syspath_prepend(str(FOLDER))
        from dac import native as N
        N.reset()
        # skipped before any script is imported, so a skip leaves the process's modules as they were
        need_native("the compiled modulator loop")
        prior = {name: sys.modules.get(name) for name in SCRIPTS}
        out = {name: importlib.import_module(name) for name in SCRIPTS}
        # (the probe built in a folder of this module's own: it compiles and loads in place, with no lock; only the
        # compiled library's folder is the run's)
        mp.setattr(out["profile_probe"], "_SCRATCH", tmp_path_factory.mktemp("probe"))
        mp.setattr(out["profile_probe"], "_LIB", None)
        yield out
        N.reset()
        for name in SCRIPTS:                                        # a module bound before is bound again
            if prior[name] is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = prior[name]


class _CannedRuns:
    """Stands in for measure_levels.runs: each seed's made-up run is void when `void(db, seed)` says so."""

    def __init__(self, void):
        self.void, self.calls = void, []

    def __call__(self, prof, db, seeds, seconds):
        seeds = list(seeds)
        self.calls.append((round(db, 2), seeds))
        return [{"void_i": 5 if self.void(round(db, 2), s) else -1, "first_i": -1, "first_k": 0,
                 "clips": [0] * (prof.early + 2), "overloads": 0, "smax": np.array([1000.0 + s, 1.0]),
                 "done": int(seconds * prof.rate)} for s in seeds]      # the samples a run modulated: the rates a second divide by them


def test_a_failed_confirmation_sets_the_highest_level_its_margin_under_that_failure(mods, monkeypatch):
    ml = mods["measure_levels"]
    # the search first fails at +3.5 (seed 7); confirming seed 25 fails at +3.1, nothing fails under it
    canned = _CannedRuns(lambda db, s: (db >= 3.5 and s == 7) or (db >= 3.1 and s == P.RUNS + 5))
    monkeypatch.setattr(ml, "runs", canned)
    monkeypatch.setattr(ml, "snr_db", lambda name, rate: (97.4, [97.4] * 3))
    monkeypatch.setattr(ml, "one_second", lambda name, rate, level: {"overloads": 0, "void": False,
                                                                     "watch": {"ok": True}, "clips": []})
    m = ml.measure(*CHEAP)
    assert m["first_fail_db"] == 3.1
    assert m["highest_db_sacd"] == 2.7 == ml.highest_from(m["first_fail_db"])
    assert [(lw["db"], lw["voids"]) for lw in m["lowered"]] == [(3.1, 1)]
    confirmed = [c[0] for c in canned.calls if c[1][0] == P.RUNS + 1]
    assert confirmed == [3.1, 2.7]
    assert m["highest_db_sacd"] <= m["first_fail_db"] - P.MARGIN_DB + 1e-9
