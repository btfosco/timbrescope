"""The sanity check: a minute or less that shows a small change (a version, a word, a doc) broke nothing basic.

    .venv/bin/python scripts/sanity.py [--jobs N]

It compiles every Python file of the program, then runs a short list of fast tests on four workers (or on N): the version, the
settings, every API route answering, the API's main paths and edges, the documents against the code, the brand, the
DAC settings and API. It is not the full check: a change to how anything is measured, analysed or run gets the whole
suite and the self-test."""
import argparse
import compileall
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = ["test_version", "test_app_settings", "test_docs", "test_brand", "test_dac_settings",
         "test_api_edges", "test_dac_api", "test_app_api", "test_every_route"]


def parse(argv=None) -> argparse.Namespace:
    """The options, read before anything runs: --help and an option it does not know print the usage and end there."""
    ap = argparse.ArgumentParser(description="Compile the program and run the short list of fast tests.")
    ap.add_argument("--jobs", type=workers, default=4, metavar="N", help="how many tests run at once (default: 4)")
    return ap.parse_args(argv)


def workers(text: str) -> int:
    n = int(text)
    if n < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return n


def main(argv=None) -> int:
    jobs = parse(argv).jobs
    t0 = time.monotonic()
    for pkg in ("app", "dac", "qa403", "scripts"):
        if not compileall.compile_dir(str(ROOT / pkg), quiet=1, force=False):
            print(f"sanity: {pkg} does not compile")
            return 1
    env = dict(os.environ)
    env.setdefault("TIMBRESCOPE_NATIVE_DIR", str(Path(tempfile.gettempdir()) / "timbrescope-sanity-native"))
    cmd = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-n", str(jobs),
           *[str(ROOT / "tests" / f"{t}.py") for t in TESTS]]
    r = subprocess.run(cmd, cwd=ROOT, env=env, timeout=240)
    print(f"sanity: {'passed' if r.returncode == 0 else 'FAILED'} in {time.monotonic() - t0:.0f} s")
    return r.returncode


if __name__ == "__main__":
    sys.exit(main())
