"""Shared set-up for the whole test run.

The compiled library of dac.native is built on first use into a cache folder, which on a user's machine is under the
home folder. A test run must never write there: unless the caller has already said where the library goes, every
test process gets a temporary folder of its own for it, removed when the process ends.
"""
import atexit
import os
import shutil
import sys
import tempfile

import pytest

if not os.environ.get("TIMBRESCOPE_NATIVE_DIR", "").strip():
    _native_dir = tempfile.mkdtemp(prefix="timbrescope-native-")
    os.environ["TIMBRESCOPE_NATIVE_DIR"] = _native_dir
    atexit.register(shutil.rmtree, _native_dir, True)

# The suite never reaches the computer's audio devices: every app it starts (in this process or as a subprocess, a
# browser test's server among them) is told to start without the audio layer (app.__main__, TIMBRESCOPE_AUDIO_LAYER),
# and the session ends with a check that the real layer (dac.sink.coreaudio) was never loaded in this process.
os.environ["TIMBRESCOPE_AUDIO_LAYER"] = "off"

# Nor this computer's Trash: a project deleted in a test, or by an app a test starts, goes to a folder of the run's own
# (app.store.to_trash).
if not os.environ.get("TIMBRESCOPE_TRASH", "").strip():
    os.environ["TIMBRESCOPE_TRASH"] = tempfile.mkdtemp(prefix="timbrescope-trash-")
    atexit.register(shutil.rmtree, os.environ["TIMBRESCOPE_TRASH"], True)

# Nor the Finder: an app that a test starts as a process of its own opens nothing there (app.server.show_in_finder), and in
# this process the function is a stand-in for every test (no_finder, below).
os.environ["TIMBRESCOPE_FINDER"] = "off"

# Nor GitHub: no app that a test starts asks for a newer release (app/releases.py). The tests of that question answer it
# themselves, on 127.0.0.1.
os.environ["TIMBRESCOPE_UPDATE_CHECK"] = "off"

# The run's one folder for the compiled library, as the run began (the folder made above in the process that started
# the run, which pytest-xdist's workers inherit, or the caller's): the library is built there once and every test that
# only needs it uses it (run_native_dir()). A test about the build itself (tests/test_dac_native*.py,
# tests/test_fix_dac-native-*.py, the ones that switch it off, break the compiler or check the skip rule) keeps a fresh
# folder of its own, so that building from nothing is still what it tests.
RUN_NATIVE_DIR = os.environ["TIMBRESCOPE_NATIVE_DIR"]


@pytest.fixture(autouse=True)
def no_finder(monkeypatch):
    """The function that starts the Finder, replaced for every test: the list of the paths it was asked to show."""
    shown = []
    if "app.server" in sys.modules:
        monkeypatch.setattr(sys.modules["app.server"], "show_in_finder", shown.append)
    return shown


def run_native_dir() -> str:
    """The run's one folder for dac.native's compiled library (RUN_NATIVE_DIR). The library's name holds the hash of
    its source and flags, and it is put in place under a lock, so a changed dacnative.c is a new build there."""
    return RUN_NATIVE_DIR


def need_native(what="the compiled library"):
    """Returns when dac.native's compiled library is available. Skips only where it is turned off or no C compiler is
    found; with a compiler found, a build or known-answer check that fails is a failure, not a skip (the rule of
    tests/test_dac_resample.py and tests/test_dac_dsd_profiles.py). Test modules import it with
    ``from conftest import need_native``."""
    import pytest
    from dac import native as N
    if N.available():
        return
    if N.switched_off():
        pytest.skip(f"{what} is turned off: {N.unavailable_reason()}")
    compiler, why = N.find_compiler()
    if compiler is None:
        pytest.skip(f"{what} cannot be built here: {why}")
    pytest.fail(f"a C compiler ({compiler}) is here but {what} is not available: {N.unavailable_reason()}")


def quick_settle(c, **analyzer):
    """The simulated analyzer's wait after a change of input range short (0.1 s) on controller `c`, now and in every project
    made on it from here (a new project starts at the default, 1.5 s on a unit not characterised). `analyzer`: other
    settings of that group, for now only."""
    made = c.new_project

    def new_project(*a, **k):
        out = made(*a, **k)
        c.patch_settings({"analyzer": {"settle": 0.1}}, record=False)
        return out
    c.new_project = new_project
    c.patch_settings({"analyzer": {"settle": 0.1, **analyzer}})


def char_confirm(c, level=0.0):
    """The characterisation's own confirmation at `level`, as the sheet sends it once the person at the bench has read
    its checks (the only way to start one). c: a Controller or an app.client.Client."""
    hk = next(x for x in c.characterisation()["sheet"]["levels"] if x["dbv"] == level)["hookup"]
    return {"key": hk["key"], "checks": [True] * len(hk["checks"])}


def whole_characterisation(rate, wiring, firmware, noise_dbv=-118.0, **over):
    """A characterisation record that stands current for a unit on `firmware` (every required part, each range at each
    rate on both inputs, every harmonic of both inputs, both swap phases): what a DAC run is handed."""
    from app import characterise as CH
    from dac import capture as C
    made = "2026-11-01T10:00:00Z"
    noise = {f"{r}|{fs}": {"L": noise_dbv, "R": noise_dbv} for r in C.RANGES_DBV for fs in CH.CHAR_RATES}
    fig = {"noiseDbv": noise, "mainsDbv": {k: {} for k in noise},
           "harmonics": {f"{r}|2": {c: {str(h): -150.0 for h in CH.HARMONICS} for c in "LR"} for r in (0, 6, 12, 18)},
           "clipDbv": {"0": 0.55}, "clipByInputDbv": {"0": {"L": 0.55, "R": 0.56}}, "rangeStepsDb": {"0|6": 0.01},
           "rangeStepRepeatDb": {}, "channelDiff": {"levelDb": 0.01, "phaseDeg": {"997": 0.1, "20000": 0.2}},
           "polarityKnown": True, "polarity": {"L": "non-inverting", "R": "non-inverting"}, "made": made,
           "ceilingDbv": 16.5, "aboveCeiling": [], "rate": rate, "wiring": wiring,
           "stepsRun": ["shorted", "loopback", "swap", "polarity"], "notes": [],
           "parts": {k: {"made": made, "firmware": firmware, "ceilingDbv": 16.5 if k in ("loopback", "swap") else None,
                         "notes": [], "above": []} for k in ("shorted", "loopback", "swap", "polarity")}}
    fig.update(over)
    return fig


def pytest_sessionfinish(session, exitstatus):
    """The test process's shared Chrome and its driver (tests/browser.py), if it started them, stopped as the session
    ends (by their pids; at exit as well, should this not run)."""
    b = sys.modules.get("browser")
    if b is not None and hasattr(b, "_SHARED"):
        b._SHARED.stop()
    if "dac.sink.coreaudio" in sys.modules:
        session.exitstatus = 1
        sys.stderr.write("\nThe real audio layer (dac.sink.coreaudio) was loaded during the tests: no test may reach "
                         "the computer's audio devices.\n")
