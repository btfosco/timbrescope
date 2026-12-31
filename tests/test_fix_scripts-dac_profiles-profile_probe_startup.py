"""The level search of scripts/dac_profiles/measure_levels.py runs on the input render() gives the modulator (faded
in, divided by the loop's signal transfer, corrected by the level read from the stream [design 5.5 "Start and stop",
"Level accuracy"]), so a profile's highest level is measured with the signal as used [design 5.5 "The modulators"].

The compiled loop and the probe are built in a temporary folder of this module's own; the file is skipped, saying why,
without a C compiler."""
import importlib
import sys
from pathlib import Path

import numpy as np
import pytest

from conftest import need_native

from dac import model as M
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


def test_search_runs_are_the_rendered_streams_bits_from_the_same_start(mods):
    ml = mods["measure_levels"]
    prof = P.profile(*CHEAP)
    db, seed, seconds = 3.1, 4, 0.2
    r = ml.runs(prof, db, [seed], seconds, bits=True)[0]
    st = R.render(M.spec("sine", prof.rate, bits=1, fmt="dsd", level=db, seed=seed, profile=prof.name),
                  seconds=seconds)
    lead, fade, n_sig = R._sections(prof.rate, seconds)
    made = st.bits[lead:lead + fade + n_sig + fade, 0]              # the modulated section of the left channel
    assert r["void_i"] == -1 and r["done"] == made.size
    assert np.array_equal(r["bits"], made)


def test_search_input_starts_from_silence_as_the_rendered_stream_does(mods):
    pr = mods["profile_probe"]
    prof = P.profile(*CHEAP)
    x = pr.production_sine(prof, 3.1, 0.2, 1)
    _, fade, _ = R._sections(prof.rate, 0.2)
    assert fade > 0 and abs(x[0]) < 1e-6 and abs(x[-1]) < 1e-6
    assert 0.7 < float(np.abs(x[fade:-fade]).max()) < 0.72                # +3.1 dB SA-CD: 0.714 of full modulation
