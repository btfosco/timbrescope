"""Check a disk image that scripts/make_installer.py made: what it holds, and that its app starts and measures on a Mac
that has nothing for it.

    python scripts/check_installer.py dist/Timbrescope-<version>-arm64.dmg [--out <folder for what the app wrote>]

The app runs with no window (--demo --headless) on the simulated analyzer, with its sound off, on a free port, from an
empty home folder of its own, and in a sandbox of macOS that hides what another Mac would not have: Homebrew, /usr/local,
this checkout, the developer tools and the real home folder's Timbrescope. In the sandbox it can write only under its
empty home folder, and it can reach no USB device. Through the API it then takes one Level & distortion run and one DAC
check, which uses the DAC measurements' compiled library, makes a report, and quits.

It opens no window, so it says nothing about the window: a person looks at that (docs/testing.md). Exits 0 if all is well."""
from __future__ import annotations

import argparse
import os
import plistlib
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

BY = "the simulated analyzer: no bench to ask"
START_S = 30.0              # the longest a start may take; a first start on this Mac's own disk takes a few seconds
APP_PORT = 8403             # the port of a person's own Timbrescope: never this one


class Wrong(Exception):
    """What is not as it should be."""


def need(ok, text: str) -> None:
    print(("ok    " if ok else "WRONG ") + text, flush=True)
    if not ok:
        raise Wrong(text)


def profile(home: Path) -> str:
    """The sandbox: everything allowed but for what the app must do without."""
    hidden = ["/opt/homebrew", "/opt/local", "/usr/local", "/Library/Developer", "/Applications/Xcode.app", str(ROOT),
              str(Path.home() / ".timbrescope"), str(Path.home() / "Library" / "Caches" / "Timbrescope")]
    tools = ["/usr/bin/" + x for x in ("cc", "clang", "gcc", "git", "xcrun", "xcode-select")]
    return "\n".join(["(version 1)", "(allow default)", "(deny iokit-open)", "(deny file-write*)",
                      f'(allow file-write* (subpath "{home}") (subpath "/dev"))',
                      "(deny file-read* " + " ".join(f'(subpath "{x}")' for x in hidden) + ")",
                      "(deny process-exec " + " ".join(f'(literal "{x}")' for x in tools) + ")"])


def take_out(image: Path, work: Path) -> Path:
    """The image attached (out of the Finder's sight), looked at, and the app copied out of it as a person would."""
    at = work / "image"
    at.mkdir()
    subprocess.run(["hdiutil", "attach", "-quiet", "-nobrowse", "-readonly", "-noautoopen", "-mountpoint", str(at), str(image)], check=True)
    try:
        held = sorted(p.name for p in at.iterdir() if not p.name.startswith("."))
        need(held == ["Applications", "Timbrescope.app"], f"the image holds {', '.join(held)}")
        need(os.readlink(at / "Applications") == "/Applications", "its Applications is a link to /Applications")
        app = work / "Timbrescope.app"
        subprocess.run(["ditto", str(at / "Timbrescope.app"), str(app)], check=True)
    finally:
        subprocess.run(["hdiutil", "detach", "-quiet", str(at)], check=False)
    return app


def free_port() -> int:
    while True:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            if s.getsockname()[1] != APP_PORT:
                return s.getsockname()[1]


def measure(c, api: Path, program: Path, env: dict, sandbox: list, pid: int) -> None:
    """The runs, through the API."""
    from app import APP_VERSION
    index, status = c.index(), c.status()
    need(status["demo"] is True and status["connected"], "the simulated analyzer is connected")      # (before anything is asked of it)
    need(index["version"] == APP_VERSION, f"version {index['version']}, build {index.get('build')}")
    c.new_project("Installer check")
    c.confirm_hookup(by=BY, key=c.hookup()["key"])
    job = c.run("thd", wait=True)
    need(job["state"] == "done", f"Level & distortion: {job['state']} {job.get('error') or ''}")
    c.set(analyzer={"settle": 0.1}, dac={"source": "Audio device", "device": "sim-slow-filter", "checks": "Rate, level and continuity",
                                         "acquisitionS": 0.25})
    c.confirm_hookup(by=BY, key=c.hookup()["key"])
    job = c.dac_check(wait=True, timeout=900)
    need(job["state"] == "done", f"DAC check on a simulated DAC: {job['state']} {job.get('error') or ''}")
    held = subprocess.run(["ps", "-axo", "ppid=,command="], capture_output=True, text=True).stdout.splitlines()
    guards = [x for x in held if x.split(None, 1)[0] == str(pid) and " -m dac.sink.guard " in x]
    need(guards and str(program) in guards[0], "the guard of the DAC's settings runs, from the app's own program")
    runs = c.runs()
    need(len(runs) == 2, "saved runs: " + ", ".join(f"{r['id']} {r['meas']}" for r in runs))
    record = c.run_record(next(r["id"] for r in runs if r["meas"] == "dac"))
    need(record.get("resampler") == "compiled", f"the DAC run's resampler: {record.get('resampler')}")
    maps = subprocess.run(["lsof", "-p", str(pid), "-Fn"], capture_output=True, text=True).stdout.splitlines()
    libs = sorted({x[1:] for x in maps if "libdacnative" in x})
    inside = str(program.parents[1].resolve())
    need(len(libs) == 1 and libs[0].startswith(inside), f"the compiled library loaded: {', '.join(libs) or 'none'}")
    files = [Path(p) for p in c.report("both")["files"]]
    need({".pdf", ".csv"} <= {p.suffix for p in files} and all(p.stat().st_size for p in files), "report: " + ", ".join(f"{p.name} ({p.stat().st_size} bytes)" for p in files))
    page = c.request("GET", "/", raw=True)
    need(b"app.css" in page and len(c.request("GET", "/ui/js/main.js", raw=True)) > 100000, "the window's page and scripts are served")
    r = subprocess.run([*sandbox, str(program), "-m", "app.client", "quit"], env=env, capture_output=True, text=True, timeout=60)
    need(r.returncode == 0, "asked to quit with the app's own -m app.client")


def check_start(app: Path, home: Path) -> None:
    from app.client import Client
    program, api = app / "Contents" / "MacOS" / "Timbrescope", home / ".timbrescope" / "api.json"
    tmp, called = home / "tmp", home / "compiler-called"
    tmp.mkdir(parents=True)
    # a compiler that only says it was called, where the program would take one
    cc = home / "cc"
    cc.write_text(f'#!/bin/sh\necho "$@" >>"{called}"\nexit 1\n')
    cc.chmod(0o755)
    env = {"HOME": str(home), "PATH": "/usr/bin:/bin", "TMPDIR": str(tmp), "TIMBRESCOPE_AUDIO_LAYER": "off", "TIMBRESCOPE_NATIVE_CC": str(cc),
           "TIMBRESCOPE_FINDER": "off", "TIMBRESCOPE_TRASH": str(home / "trash")}
    sandbox = ["/usr/bin/sandbox-exec", "-p", profile(home)]
    t0 = time.monotonic()
    proc = subprocess.Popen([*sandbox, str(program), "--demo", "--headless", "--port", str(free_port())], env=env, cwd=home,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        while not api.exists() and proc.poll() is None and time.monotonic() - t0 < START_S:
            time.sleep(0.2)
        need(api.exists() and proc.poll() is None, f"started in {time.monotonic() - t0:.1f} s, with an empty home folder")
        c = Client(api_file=api)
        while not c.status()["connected"] and time.monotonic() - t0 < START_S:
            time.sleep(0.2)
        measure(c, api, program, env, sandbox, proc.pid)
        need(proc.wait(60) == 0, "it ended with exit 0")
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(20)
            except subprocess.TimeoutExpired:
                proc.kill()
        log = home / ".timbrescope" / "app.log"
        print("---- app.log\n" + (log.read_text(encoding="utf-8", errors="replace") if log.exists() else "(none)") + "----", flush=True)
    need(not called.exists(), "no compiler was called")
    need(not (home / "Library" / "Caches" / "Timbrescope").exists(), "no compiled library was written")
    need(not list(tmp.iterdir()), "nothing is left in the temporary folder: " + (", ".join(p.name for p in tmp.iterdir()) or "empty"))
    print("It wrote:", *sorted(str(p.relative_to(home)) for p in home.rglob("*") if p.is_file()), sep="\n  ")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("image", help="the disk image")
    ap.add_argument("--out", help="the empty home folder to start the app from, with all that it writes: a folder that does not exist yet (default: a temporary one, removed at the end)")
    args = ap.parse_args(argv)
    from make_installer import check_app, macos_needed, program_files
    image = Path(args.image).resolve()
    with tempfile.TemporaryDirectory(prefix="timbrescope-installer-check-") as t:
        work = Path(t).resolve()
        home = Path(args.out).resolve() if args.out else work / "home"
        if home.exists():
            print(f"{home} is there already: name a folder that is not.", file=sys.stderr)
            return 1
        try:
            app = take_out(image, work)
            files = program_files(app)
            wrong = check_app(app)
            need(not wrong, f"{len(files)} program files, all for arm64, signed ad hoc and loading only from the app and macOS" + "".join("\n      " + w for w in wrong))
            info = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
            need(info["LSMinimumSystemVersion"] == macos_needed(files), f"it says it needs macOS {info['LSMinimumSystemVersion']}, as its files do")
            home.mkdir(parents=True)
            check_start(app, home)
        except Wrong:
            print("INSTALLER CHECK FAILED")
            return 1
        finally:
            shutil.rmtree(work / "Timbrescope.app", ignore_errors=True)
    print("INSTALLER CHECK PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
