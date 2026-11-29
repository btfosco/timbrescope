"""Shared set-up for the whole test run.

The compiled library of dac.native is built on first use into a cache folder, which on a user's machine is under the
home folder. A test run must never write there: unless the caller has already said where the library goes, every
test process gets a temporary folder of its own for it, removed when the process ends.
"""
import atexit
import os
import shutil
import tempfile

if not os.environ.get("TIMBRESCOPE_NATIVE_DIR", "").strip():
    _native_dir = tempfile.mkdtemp(prefix="timbrescope-native-")
    os.environ["TIMBRESCOPE_NATIVE_DIR"] = _native_dir
    atexit.register(shutil.rmtree, _native_dir, True)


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


def char_confirm(c, level=0.0):
    """The characterisation's own confirmation at `level`, as the sheet sends it once the person at the bench has read
    its checks (fix round 2, D1: the only way to start one). c: a Controller or an app.client.Client."""
    hk = next(x for x in c.characterisation()["sheet"]["levels"] if x["dbv"] == level)["hookup"]
    return {"key": hk["key"], "checks": [True] * len(hk["checks"])}


def whole_characterisation(rate, wiring, firmware, noise_dbv=-118.0, **over):
    """A characterisation record that stands current for a unit on `firmware` (every required part, each range at each
    rate on both inputs, every harmonic of both inputs, both swap phases): what a DAC run is handed (fix round 2, B2)."""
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
