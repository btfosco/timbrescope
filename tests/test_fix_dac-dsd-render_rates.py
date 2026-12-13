"""The confirmation's rates a second (scripts/dac_profiles/measure_levels.py) divide the counts by the seconds the
counts were taken over: each run is the input render() gives the modulator, the signal faded in and out again
[design 5.5 "Start and stop"], so its counts cover both fades as well as the RUN_S seconds of steady signal, and the
seconds do too.

The compiled loop and the probe are built in a temporary folder of this module's own; the file is skipped, saying why,
without a C compiler."""
import importlib
import sys
from pathlib import Path

import numpy as np
import pytest

from conftest import need_native

from dac.dsd import profiles as P
from dac.dsd import render as R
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
        out = {name: importlib.import_module(name) for name in SCRIPTS}
        # (the probe built in a folder of this module's own: it compiles and loads in place, with no lock; only the
        # compiled library's folder is the run's)
        mp.setattr(out["profile_probe"], "_SCRATCH", tmp_path_factory.mktemp("probe"))
        mp.setattr(out["profile_probe"], "_LIB", None)
        need_native("the compiled modulator loop")
        yield out
        N.reset()
        for name in SCRIPTS:
            sys.modules.pop(name, None)


def test_a_search_run_spans_both_fades_and_the_steady_signal(mods):
    ml = mods["measure_levels"]
    prof = P.profile(*CHEAP)
    seconds = 0.2
    r = ml.runs(prof, 3.0, [1], seconds)[0]
    _, fade, n_sig = R._sections(prof.rate, seconds)
    assert fade > 0 and r["void_i"] == -1 and r["done"] == fade + n_sig + fade


def test_confirm_rates_count_the_fades_in_their_seconds(mods, monkeypatch):
    ml = mods["measure_levels"]
    prof = P.profile(*CHEAP)
    _, fade, n_sig = R._sections(prof.rate, P.RUN_S)
    n_run = fade + n_sig + fade                                   # what a run of RUN_S modulates, fades included

    def runs(p, db, seeds, seconds):
        assert seconds == P.RUN_S
        return [{"void_i": -1, "first_i": -1, "first_k": 0, "clips": [0] * p.early + [0, 4],
                 "overloads": 3, "smax": np.array([1000.0, 1.0]), "done": n_run} for _ in seeds]

    monkeypatch.setattr(ml, "runs", runs)
    c = ml.confirm(prof, 3.1)
    n = P.CONFIRM_RUNS + P.RUNS
    total_s = n * n_run / prof.rate
    assert total_s > n * P.RUN_S * 1.005                          # the fades add about 1 % to RUN_S
    assert c["overloads_per_s"] == round(3 * n / total_s, 3)
    assert c["later_clips_per_s"] == round(4 * n / total_s, 3)
