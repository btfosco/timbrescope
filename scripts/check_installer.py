"""Check a disk image that scripts/make_installer.py made: what it holds, and that its app starts and measures on a Mac
that has nothing for it.

    python scripts/check_installer.py dist/Timbrescope-<version>-arm64.dmg [--out <folder for what the app wrote>]

The app runs with no window (--demo --headless) on the simulated analyzer, with its sound off, on a free port, from an
empty home folder of its own, and in a sandbox of macOS that hides what another Mac would not have: Homebrew, /usr/local,
this checkout, the developer tools and the real home folder's Timbrescope. In the sandbox it can write only under its
empty home folder, and it can reach no USB device. It is started three times:

1. Through the API it takes one Level & distortion run and one DAC check, which uses the DAC measurements' compiled
   library, makes a report, and quits. A stand-in for GitHub on 127.0.0.1 names a newer release, which the app must say.
2. The stand-in names this version: the app must say nothing.
3. The question is turned off: the stand-in must hear nothing. No request can uninstall the app.

At the end this script itself, not the app, moves the app and what it saved to a folder in the Trash's place, with the app's own
function for it (app/uninstall.py): they must be there, and the project where it was. The question in a window, and the app
moving itself, are for a person to try: without a window there is no such command.

GitHub itself is never asked. The app opens no window, so it says nothing about the window: a person looks at that (docs/testing.md). Exits 0 if all is well."""
from __future__ import annotations

import argparse
import contextlib
import http.server
import json
import os
import plistlib
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from make_installer import CannotBuild, _version, attached, built_for, check_app, load_commands, macos_needed, program_files, too_new  # noqa: E402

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
    with attached(image, work / "image") as at:
        held = sorted(p.name for p in at.iterdir() if not p.name.startswith("."))
        need(held == ["Applications", "Timbrescope.app"], f"the image holds {', '.join(held)}")
        need(os.readlink(at / "Applications") == "/Applications", "its Applications is a link to /Applications")
        app = work / "Timbrescope.app"
        subprocess.run(["ditto", str(at / "Timbrescope.app"), str(app)], check=True)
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
    need(c.state()["app"]["slow"] is None, "its compiled library is in use: no word of slow calculations")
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


class Releases(http.server.ThreadingHTTPServer):
    """GitHub's part, on 127.0.0.1: it answers the question for the latest release with `version`, and notes who asked what."""

    def __init__(self):
        self.version, self.asked = "", []

        class Answer(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.server.asked.append((self.path, {k: v for k, v in self.headers.items() if k not in ("Host", "Connection", "Accept-Encoding")}))
                from app.releases import REPOSITORY
                # (a link of its own, which the app must not take)
                raw = json.dumps({"tag_name": "v" + self.server.version, "draft": False, "prerelease": False, "html_url": "https://example.com/"}).encode()
                self.send_response(200 if self.path == f"/repos/{REPOSITORY}/releases/latest" else 404)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *a):
                pass
        super().__init__(("127.0.0.1", 0), Answer)
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"


@contextlib.contextmanager
def started(app: Path, home: Path, releases: str):
    """The app running in the sandbox: (its client, its process, its program, its environment, the sandbox). It must have ended
    by itself, with exit 0, when the block ends."""
    from app.client import Client
    program, api = app / "Contents" / "MacOS" / "Timbrescope", home / ".timbrescope" / "api.json"
    env = {"HOME": str(home), "PATH": "/usr/bin:/bin", "TMPDIR": str(home / "tmp"), "TIMBRESCOPE_AUDIO_LAYER": "off",
           "TIMBRESCOPE_NATIVE_CC": str(home / "cc"), "TIMBRESCOPE_FINDER": "off", "TIMBRESCOPE_TRASH": str(home / "trash"),
           "TIMBRESCOPE_UPDATE_CHECK": releases}
    sandbox = ["/usr/bin/sandbox-exec", "-p", profile(home)]
    api.unlink(missing_ok=True)
    t0 = time.monotonic()
    proc = subprocess.Popen([*sandbox, str(program), "--demo", "--headless", "--port", str(free_port())], env=env, cwd=home,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        while not api.exists() and proc.poll() is None and time.monotonic() - t0 < START_S:
            time.sleep(0.2)
        need(api.exists() and proc.poll() is None, f"started in {time.monotonic() - t0:.1f} s")
        c = Client(api_file=api)
        while not c.status()["connected"] and time.monotonic() - t0 < START_S:
            time.sleep(0.2)
        yield c, proc, program, env, sandbox
        need(proc.wait(60) == 0, "it ended with exit 0")
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(20)
            except subprocess.TimeoutExpired:
                proc.kill()


def release_line(home: Path) -> str:
    """What the app's log says of the last question for a newer release (waited for up to 10 s)."""
    until = time.monotonic() + 10
    while time.monotonic() < until:
        log = home / ".timbrescope" / "events.log"
        said = [x for x in (log.read_text(encoding="utf-8") if log.exists() else "").splitlines() if "New release: " in x]
        if said:
            return said[-1].split("New release: ")[1]
        time.sleep(0.2)
    return ""


def check_start(app: Path, home: Path) -> None:
    from app import APP_NAME, APP_VERSION
    from app.uninstall import ITEMS
    called = home / "compiler-called"
    (home / "tmp").mkdir(parents=True)
    # a compiler that only says it was called, where the program would take one
    cc = home / "cc"
    cc.write_text(f'#!/bin/sh\necho "$@" >>"{called}"\nexit 1\n')
    cc.chmod(0o755)
    gh = Releases()
    major, minor = APP_VERSION.split(".")[:2]
    log = home / ".timbrescope" / "app.log"
    try:
        gh.version = f"{major}.{int(minor) + 1}.0"
        with started(app, home, gh.url) as (c, proc, program, env, sandbox):
            need(release_line(home) == f"{gh.version} is available", f"a newer release is found: {release_line(home)}")
            told = c.state()["newRelease"]
            need(told == {"version": gh.version, "url": f"https://github.com/btfosco/timbrescope/releases/tag/v{gh.version}", "have": APP_VERSION}, f"the window is told: {told}")
            measure(c, home / ".timbrescope" / "api.json", program, env, sandbox, proc.pid)
        need(gh.asked == [("/repos/btfosco/timbrescope/releases/latest", {"User-Agent": f"{APP_NAME}/{APP_VERSION}"})], f"asked once, and told nothing more: {gh.asked}")
        need(not called.exists(), "no compiler was called")
        need(not (home / "Library" / "Caches" / "Timbrescope").exists(), "no compiled library was written")
        need(not list((home / "tmp").iterdir()), "nothing is left in the temporary folder: " + (", ".join(p.name for p in (home / "tmp").iterdir()) or "empty"))
        print("It wrote:", *sorted(str(p.relative_to(home)) for p in home.rglob("*") if p.is_file() and app not in p.parents), sep="\n  ")

        gh.version, gh.asked[:] = APP_VERSION, []
        (home / ".timbrescope" / "events.log").unlink()
        with started(app, home, gh.url) as (c, *_):
            need(release_line(home) == f"none newer (the latest is {APP_VERSION})" and c.state()["newRelease"] is None and len(gh.asked) == 1, f"this version is the latest: nothing is said ({release_line(home)})")
            c.quit()

        gh.asked.clear()
        with started(app, home, "off") as (c, *_):
            need(c.state()["newRelease"] is None, "no newer release is said")
            need(not_there(c, "GET") and not_there(c, "POST"), "no request can uninstall it")
            c.quit()
        need(not gh.asked, "with the question turned off, nothing was asked")
        check_uninstall(app, home, [x[0] for x in ITEMS])
    finally:
        gh.shutdown()
        for at in (log, home / "trash" / ".timbrescope" / "app.log"):
            if at.exists():
                print("---- app.log\n" + at.read_text(encoding="utf-8", errors="replace") + "----", flush=True)


def not_there(c, method: str) -> bool:
    from app.client import ClientError
    try:
        c.request(method, "/api/v1/uninstall", {} if method == "POST" else None)
    except ClientError as e:
        return e.status == 404
    return False


def check_uninstall(app: Path, home: Path, items: list) -> None:
    """The app's own function for it, on what the app left in its empty home. What the web view would have saved is laid out
    by hand, as no window opens here, and so are things of other programs beside it, which must stay."""
    from app import uninstall
    lib = home / "Library"
    for place in [x for x in items if x.startswith("Library/")]:
        at = home / place
        at.parent.mkdir(parents=True, exist_ok=True)
        if at.suffix in (".plist", ".binarycookies"):
            at.write_text("x")
        else:
            at.mkdir()
            (at / "x").write_text("x")
    others = [lib / "WebKit" / "org.python.python" / "x", lib / "Preferences" / "com.example.plist", home / ".matplotlib" / "x"]
    for p in others:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x")
    projects = home / "Documents" / "Timbrescope"
    before = sorted(str(p.relative_to(home)) for p in projects.rglob("*"))
    need(len(before) > 5, f"{len(before)} files and folders of the project are there")
    done = uninstall.carry_out(uninstall.check(home, False, [projects], home / "trash", uninstall.started(app / "Contents" / "MacOS" / "Timbrescope")))
    need(uninstall.done_words(done) is None and done.moved[0] == app, f"{len(done.moved)} files and folders moved, the app first" + "".join(f"; left: {p}: {why}" for p, why in done.left))
    trash = home / "trash"
    need((trash / app.name / "Contents" / "MacOS").is_dir() and len(list(trash.iterdir())) == len(items) + 1, "in the Trash's place: " + ", ".join(sorted(p.name for p in trash.iterdir())))
    need(not app.exists() and not [x for x in items if (home / x).exists()], "the app and all that it saved for itself are gone from where they were")
    need(all(p.exists() for p in others) and sorted(str(p.relative_to(home)) for p in projects.rglob("*")) == before, "the project is as it was, and so are other programs' files")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("image", help="the disk image")
    ap.add_argument("--out", help="the empty home folder to start the app from, with all that it writes: a folder that does not exist yet (default: a temporary one, removed at the end)")
    args = ap.parse_args(argv)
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
            macos = info["LSMinimumSystemVersion"]
            need(macos == macos_needed(files) and not too_new(files, macos), f"it says it needs macOS {macos}, and no program file needs a newer one: "
                 + ", ".join(f"{n} for {v}" for v, n in sorted(Counter(max(built_for(load_commands(p)), key=_version) for p in files).items())))
            # (into the empty home folder, where the app can move itself to the Trash's place)
            (home / "Applications").mkdir(parents=True)
            check_start(Path(shutil.move(str(app), str(home / "Applications"))), home)
        except (Wrong, CannotBuild) as e:
            if isinstance(e, CannotBuild):              # (what is Wrong is said already)
                print(e)
            print("INSTALLER CHECK FAILED")
            return 1
        finally:
            shutil.rmtree(work / "Timbrescope.app", ignore_errors=True)
    print("INSTALLER CHECK PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
