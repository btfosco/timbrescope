"""The fixtures that import scripts/dac_profiles/ leave the test process's modules as they found them when they skip
(no compiled loop): the scripts are not imported before the skip, and a module of that name imported before them is
still the one bound afterwards.

Each file is run in a pytest of its own (a child process) with the compiled loop turned off (TIMBRESCOPE_NATIVE=off),
so every one of its tests skips; a plugin records sys.modules before and after (the program's own harness)."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FILES = ("tests/test_dac_profile_scripts.py", "tests/test_fix_scripts-dac_profiles-profile_probe_margin.py",
         "tests/test_fix_scripts-dac_profiles-profile_probe_startup.py")
NAMES = ("profile_probe", "design_loops", "swings", "measure_levels", "profile_checks")

PLUGIN = '''
import json, os, sys
NAMES = %r
_seen = {}

def pytest_sessionstart(session):
    if os.environ["FIXTURE_CHECK_MODE"] == "prior":
        sys.path.insert(0, os.path.join(%r, "scripts", "dac_profiles"))
        import profile_probe
        sys.path.pop(0)
    _seen["before"] = {n: id(sys.modules[n]) for n in NAMES if n in sys.modules}

def pytest_sessionfinish(session, exitstatus):
    after = {n: id(sys.modules[n]) for n in NAMES if n in sys.modules}
    with open(os.environ["FIXTURE_CHECK_OUT"], "w") as f:
        json.dump({"before": _seen["before"], "after": after}, f)
''' % (NAMES, str(ROOT))


@pytest.mark.parametrize("mode", ["clean", "prior"])
@pytest.mark.parametrize("name", FILES)
def test_a_skipped_script_fixture_leaves_sys_modules_as_it_found_them(tmp_path, name, mode):
    (tmp_path / "fixture_check_plugin.py").write_text(PLUGIN, encoding="utf-8")
    out = tmp_path / "seen.json"
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(ROOT), str(tmp_path)]), TIMBRESCOPE_NATIVE="off",
               TIMBRESCOPE_NATIVE_DIR=str(tmp_path / "native"), FIXTURE_CHECK_MODE=mode,
               FIXTURE_CHECK_OUT=str(out))
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:xdist", "-p",
                        "fixture_check_plugin", "-rs", name], cwd=str(ROOT), env=env, capture_output=True, text=True,
                       timeout=300)
    assert r.returncode == 0 and "skipped" in r.stdout and "passed" not in r.stdout, r.stdout + r.stderr
    seen = json.loads(out.read_text(encoding="utf-8"))
    assert seen["after"] == seen["before"], seen
    if mode == "prior":
        assert list(seen["before"]) == ["profile_probe"]
