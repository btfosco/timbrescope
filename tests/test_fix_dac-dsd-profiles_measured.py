"""MEASURED in dac/dsd/profiles.py is what scripts/dac_profiles/measure_levels.py gives now that it runs on the input
render() gives the modulator (faded in, divided by the loop's signal transfer, its level corrected [design 5.5 "Start
and stop", "Level accuracy"]), not on a bare sine.

The full remake is hours of work, so here the cheapest profile's largest state is remade from the one confirming run
that reaches it (seed 46 of the 60 at +3.10 dB SA-CD, found by running all 60 once), and the module's account of the
confirmation and of the first failing level is checked against what the script does.

The compiled loop and the probe are built in a temporary folder of this module's own; the file is skipped, saying why,
without a C compiler."""
import importlib
import sys
from pathlib import Path

import pytest

from conftest import need_native

from dac.dsd import profiles as P
from conftest import run_native_dir  # noqa: E402

FOLDER = Path(__file__).resolve().parents[1] / "scripts" / "dac_profiles"
SCRIPTS = ("profile_probe", "measure_levels")
CHEAP = ("high-level", 2822400)
LARGEST_SEED = 46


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


def test_cheapest_profiles_max_state_is_the_largest_state_on_the_rendered_input(mods):
    ml = mods["measure_levels"]
    m = P.MEASURED[CHEAP]
    prof = P.profile(*CHEAP)
    confirming = list(range(P.RUNS + 1, P.RUNS + 1 + P.CONFIRM_RUNS)) + list(range(1, P.RUNS + 1))
    assert LARGEST_SEED in confirming
    r = ml.runs(prof, ml.highest_from(m["first_fail_db"]), [LARGEST_SEED], P.RUN_S)[0]
    assert r["void_i"] == -1
    assert float("%.6g" % float(r["smax"].max())) == m["max_state"] == 19923.5


def test_the_docstring_says_how_the_script_measures_now():
    doc = " ".join(P.__doc__.split())
    assert "lowered a step" not in doc
    assert "as render() gives it to the modulator" in doc and "not a bare sine" in doc
    assert "that level would be the lowest failing level" in doc
    src = Path(P.__file__).read_text(encoding="utf-8")
    assert "the lowest level that failed in the search or its confirmation" in src
