"""The DSD64 case of test_dac_run_waits runs only with the compiled modulator loop.

Without it the stream would go through the plain-Python reference modulator (dac.dsd.reference), millions of samples a
channel, before the runner even plays. The case is skipped, before anything is rendered, where no C compiler is found
or TIMBRESCOPE_NATIVE=off turns the library off; where a compiler is found but the library does not build or load, the
case fails, also before rendering. Each way is run in a pytest of its own, with a plugin that makes the renderer's entry
(dac.dsd.render.render) fail loudly, so a case that reaches it shows. The guard is the program's own test policy."""
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CASE = "tests/test_dac_run_waits.py::test_a_dsd64_part_through_the_runner"
ENTERED = "THE DSD RENDERER WAS ENTERED"

PLUGIN = textwrap.dedent('''
    import dac.dsd.render as R
    import dac.native as N

    MODE = {mode!r}


    def pytest_configure(config):
        def entered(*a, **k):
            raise AssertionError({entered!r})
        R.render = entered
        if MODE == "no_compiler":
            N.find_compiler = lambda cc=None: (None, "no C compiler (cc, clang or gcc) on the path")
        elif MODE == "broken_build":
            N.find_compiler = lambda cc=None: ("/nowhere/cc", "")

            def broken(dest_dir=None, cc=None):
                raise N.BuildFailed("the C compiler /nowhere/cc failed (exit 1): planted")
            N.build = broken
''')


def _run(tmp_path, mode, switch=None):
    (tmp_path / "guardplug.py").write_text(PLUGIN.format(mode=mode, entered=ENTERED))
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST_", "TIMBRESCOPE_NATIVE"))}
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT), str(tmp_path)])
    env["TIMBRESCOPE_NATIVE_DIR"] = str(tmp_path / "native")
    if switch is not None:
        env["TIMBRESCOPE_NATIVE"] = switch
    r = subprocess.run([sys.executable, "-m", "pytest", CASE, "-q", "-rsf", "-p", "no:cacheprovider",
                        "-p", "guardplug"], cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=300)
    return r.returncode, r.stdout + r.stderr


@pytest.mark.parametrize("mode,switch", [("no_compiler", None), ("none", "off")], ids=["no-compiler", "native-off"])
def test_the_dsd_case_is_skipped_before_rendering_without_the_compiled_loop(tmp_path, mode, switch):
    code, out = _run(tmp_path, mode, switch)
    assert ENTERED not in out, out
    assert code == 0 and "1 skipped" in out, out


def test_the_dsd_case_fails_before_rendering_when_a_compiler_is_there_but_the_build_fails(tmp_path):
    code, out = _run(tmp_path, "broken_build")
    assert ENTERED not in out, out
    assert code != 0 and "1 failed" in out and "planted" in out, out
