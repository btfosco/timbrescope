"""The release check in one command: the whole test suite, then the window's self-test in its shards, one line at the end.

    .venv/bin/python scripts/check.py --jobs 8 --out /some/folder [--lock DIR] [--durations] [-- extra pytest arguments]

What it runs:
  1. the whole suite: python -m pytest -q -n JOBS --dist load -p no:cacheprovider tests (the extra arguments after `--` replace
     `tests`), with a plugin (scripts/check_hooks/) that writes each test's outcome as it ends and each worker as it
     ends. It changes nothing a test sees.
  2. the 13 shards of the window's self-test (python -m app --smoke-shard NAME, the names read from app/__main__.py),
     each a process of its own: never more than JOBS heavy processes at once. A shard starts in the slot of a test
     worker that has finished (the suite's tail), or after the suite with --shards-after; once the suite has ended, JOBS
     shards at a time. The shards that watch the clock keep real time, as the program has them.

Where things go: everything in --out (a new temporary folder when not given, said at the start): suite.log (the
suite's whole output), outcomes.tsv (each test's outcome and id, sorted), shards/NAME.log and shards/NAME.json (each
shard's output and report), summary.json, and with --durations the suite's per-test times (in suite.log, and
timeline.tsv: each phase of each test, its worker and when it ended). Everything the check starts has HOME, the
compiled library's cache (TIMBRESCOPE_NATIVE_DIR) and Matplotlib's folder under --out, and PYTHONPATH this checkout.

The lock (--lock DIR): taken by making DIR (mkdir, which only one can do), with a file `owner` inside saying who and
since when; while another holds it, the check waits (saying so, and who holds it), for ever or --lock-wait seconds
(then it fails, leaving the lock as it was). It is given back at the end however the check ends, and only if it is the
check's own.

The end: one line, last: CHECK PASSED or CHECK FAILED, the suite's counts (passed, failed, skipped), the shards passed
of 13, and the seconds; then why, if it failed. Exit status 0 if passed, 1 otherwise. A failing or erring test, a suite
that did not finish or ended with no result, a shard that failed, wrote no report or did not end in its time, an
interruption (Ctrl-C, SIGTERM, SIGHUP: everything started is told to stop, then stopped) are all failures, named."""
from __future__ import annotations

import argparse
import ast
import json
import os
import shlex
import signal
import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOOKS = Path(__file__).resolve().parent / "check_hooks"
SHARD_TIMEOUT = 300.0          # seconds a shard may take (the program's own default for a shard), and then
SHARD_GRACE = 60.0             # this much longer to report and end before the check stops it
STOP_GRACE = 30.0              # seconds what was started has, once told to stop, before it is stopped
DIST = "load"                  # the suite's distribution over its workers: pytest-xdist's own default (worksteal measured
                               # the same; loadgroup slower, as it scatters every module over every worker)


class Stop(Exception):
    pass


def shard_names(root: Path = ROOT) -> list:
    """The self-test's shards, in the program's order: the keys of SMOKE_SHARDS in app/__main__.py, read without
    importing the program."""
    tree = ast.parse((root / "app" / "__main__.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "SMOKE_SHARDS" for t in node.targets):
            return [k.value for k in node.value.keys]
    raise SystemExit("check: SMOKE_SHARDS not found in app/__main__.py")


def child_env(out: Path, extra: dict | None = None) -> dict:
    env = dict(os.environ)
    for k, sub in (("HOME", "home"), ("TIMBRESCOPE_NATIVE_DIR", "native"), ("MPLCONFIGDIR", "mpl")):
        (out / sub).mkdir(parents=True, exist_ok=True)
        env[k] = str(out / sub)
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT), str(HOOKS)] + ([env["PYTHONPATH"]] if env.get("PYTHONPATH") else []))
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.update(extra or {})
    return env


# ---- the lock --------------------------------------------------------------------------------------------------------

def take_lock(lock: Path, wait: float | None, poll: float, say, held: dict) -> bool:
    """Makes `lock` (waiting while another holds it, for ever or `wait` seconds) and writes its owner file. True once
    taken; False if the wait ran out. held["lock"] is set the moment the folder is the check's own (so that a stop
    between making it and writing its owner still gives it back)."""
    t0 = time.monotonic()
    said = False
    while True:
        try:
            lock.mkdir()
            held["lock"] = True
            break
        except FileExistsError:
            if not said:
                try:
                    who = (lock / "owner").read_text(encoding="utf-8").strip() or "(no owner file yet)"
                except OSError:
                    who = "(no owner file yet)"
                say(f"waiting for the lock {lock}: held by {who}")
                said = True
            if wait is not None and time.monotonic() - t0 >= wait:
                return False
            time.sleep(poll)
    (lock / "owner").write_text(f"scripts/check.py, pid {os.getpid()} on {socket.gethostname()}, at commit {commit()}, "
                                f"since {datetime.now().isoformat(timespec='seconds')}\n", encoding="utf-8")
    return True


def give_lock(lock: Path) -> None:
    try:
        (lock / "owner").unlink()
    except OSError:
        pass
    try:
        lock.rmdir()
    except OSError:
        pass


def commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True,
                              timeout=10).stdout.strip() or "?"
    except (OSError, subprocess.SubprocessError):
        return "?"


# ---- reading what the suite left ---------------------------------------------------------------------------------------

def read_outcomes(path: Path) -> dict:
    got = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            what, _, nodeid = line.partition("\t")
            if nodeid:
                got[nodeid] = what
    return got


def count(outcomes: dict) -> dict:
    c = {"passed": 0, "failed": 0, "error": 0, "skipped": 0, "xfailed": 0, "xpassed": 0}
    for v in outcomes.values():
        c[v] = c.get(v, 0) + 1
    return c


def lines_in(path: Path) -> int:
    try:
        return len(path.read_text(encoding="utf-8").splitlines())
    except OSError:
        return 0


# ---- the check ---------------------------------------------------------------------------------------------------------

def stop_group(proc: subprocess.Popen, first=signal.SIGINT) -> None:
    """Tells a process started in a group of its own (and what it started) to stop, then stops them if they have not
    within STOP_GRACE."""
    if proc.poll() is not None:
        return
    try:
        os.killpg(proc.pid, first)
    except OSError:
        pass
    try:
        proc.wait(STOP_GRACE)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
        proc.wait()


def run(args) -> int:
    t0 = time.monotonic()
    out = Path(args.out).resolve() if args.out else Path(tempfile.mkdtemp(prefix="timbrescope-check-"))
    out.mkdir(parents=True, exist_ok=True)
    jobs = max(1, args.jobs)

    def say(msg):
        print(f"check [{time.monotonic() - t0:6.0f} s] {msg}", flush=True)

    def stopper(signum, frame):
        raise Stop({signal.SIGINT: "interrupted (Ctrl-C)", signal.SIGTERM: "stopped (SIGTERM)",
                    signal.SIGHUP: "stopped (SIGHUP)"}.get(signum, f"stopped (signal {signum})"))

    before = {s: signal.signal(s, stopper) for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}
    names = args.shard_names.split(",") if args.shard_names else shard_names()
    suite_dir = out / "suite"
    shard_dir = out / "shards"
    for d in (suite_dir, shard_dir):
        d.mkdir(parents=True, exist_ok=True)
        for f in d.iterdir():                 # (a folder used before: nothing of an earlier run read as this one's)
            if f.is_file():
                f.unlink()
    lock = Path(args.lock).resolve() if args.lock else None
    held = {"lock": False}
    suite = None
    shards = {}                                # name -> {proc, log, start, code, killed}
    pending = list(names)
    stopped = None
    why = []
    suite_code = None
    try:
        try:
            if lock is not None:
                if not take_lock(lock, args.lock_wait, args.lock_poll, say, held):
                    try:
                        who = (lock / "owner").read_text(encoding="utf-8").strip()
                    except OSError:
                        who = "?"
                    why.append(f"the lock {lock} was not given back within {args.lock_wait:g} s (held by {who})")
                    raise Stop("the lock was not free")
                say(f"lock {lock} taken")
            say(f"commit {commit()}, {jobs} jobs, logs in {out}")
            env = child_env(out, {"TIMBRESCOPE_CHECK_DIR": str(suite_dir)})
            if args.durations:
                env["TIMBRESCOPE_CHECK_TIMELINE"] = "1"
            cmd = [sys.executable, "-m", "pytest", "-q", "-n", str(jobs), "--dist", args.dist, "-p", "no:cacheprovider",
                   "-p", "timbrescope_check_hooks"]
            if args.durations:
                cmd += ["--durations=0", "--durations-min=0"]
            cmd += args.pytest_args or ["tests"]
            suite_log = open(out / "suite.log", "w", encoding="utf-8")
            suite_log.write("$ " + " ".join(shlex.quote(c) for c in cmd) + "\n")
            suite_log.flush()
            suite = subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=suite_log, stderr=subprocess.STDOUT,
                                     start_new_session=True)
            say(f"suite started on {jobs} workers (pid {suite.pid})")
            shard_env = child_env(out)
            while suite_code is None or pending or any("code" not in r for r in shards.values()):
                if suite_code is None and suite.poll() is not None:
                    suite_code = suite.returncode
                    suite_log.close()
                    say(f"suite ended (exit {suite_code})")
                if suite_code is None:
                    free = 0 if args.shards_after else min(jobs, lines_in(suite_dir / "nodes_down"))
                else:
                    free = jobs
                running = [n for n, r in shards.items() if "code" not in r]
                while pending and len(running) < free:
                    name = pending.pop(0)
                    log = open(shard_dir / f"{name}.log", "w", encoding="utf-8")
                    report = shard_dir / f"{name}.json"
                    if args.shard_cmd:
                        scmd = shlex.split(args.shard_cmd.format(name=name, report=report, timeout=args.shard_timeout))
                    else:
                        scmd = [sys.executable, "-m", "app", "--smoke", "--smoke-shard", name,
                                "--smoke-timeout", f"{args.shard_timeout:g}", "--smoke-report", str(report)]
                    shards[name] = {"proc": subprocess.Popen(scmd, cwd=ROOT, env=shard_env, stdout=log,
                                                             stderr=subprocess.STDOUT, start_new_session=True),
                                    "log": log, "start": time.monotonic()}
                    running.append(name)
                    say(f"shard {name} started" + ("" if suite_code is not None else " (in a finished worker's slot)"))
                for name in running:
                    r = shards[name]
                    code = r["proc"].poll()
                    if code is None and time.monotonic() - r["start"] > args.shard_timeout + args.shard_grace:
                        stop_group(r["proc"], signal.SIGTERM)
                        code, r["killed"] = r["proc"].wait(), True
                    if code is not None:
                        r["code"], r["seconds"] = code, time.monotonic() - r["start"]
                        r["log"].close()
                        say(f"shard {name} ended in {r['seconds']:.0f} s (exit {code})")
                time.sleep(args.poll)
        except Stop as e:
            stopped = str(e)
            for s in before:                        # told again while stopping: no more waiting than STOP_GRACE allows
                signal.signal(s, signal.SIG_IGN)
            if suite is not None and suite.poll() is None:
                say(f"{stopped}: stopping the suite")
                stop_group(suite, signal.SIGINT)
            for name, r in shards.items():
                if "code" not in r:
                    say(f"{stopped}: stopping shard {name}")
                    stop_group(r["proc"], signal.SIGTERM)
                    r["code"], r["seconds"], r["stopped"] = r["proc"].wait(), time.monotonic() - r["start"], True
                    r["log"].close()
            if suite is not None and suite_code is None:
                suite_code = suite.wait()
    finally:
        if held["lock"]:
            give_lock(lock)
            say(f"lock {lock} given back")
        for s, was in before.items():
            signal.signal(s, was)

    # ---- the verdict ----
    outcomes = read_outcomes(suite_dir / "outcomes.tsv")
    (out / "outcomes.tsv").write_text("".join(f"{v}\t{k}\n" for k, v in sorted(outcomes.items())), encoding="utf-8")
    c = count(outcomes)
    finished = (suite_dir / "finished").read_text(encoding="utf-8").strip() if (suite_dir / "finished").exists() else None
    if stopped:
        why.insert(0, stopped)
    if suite is not None:
        bad = sorted(k for k, v in outcomes.items() if v in ("failed", "error", "xpassed"))
        if bad:
            why.append(f"{len(bad)} test(s) failed or erred: " + ", ".join(bad[:5]) + (" ..." if len(bad) > 5 else ""))
        if finished is None:
            why.append(f"the suite did not finish (exit {suite_code}; no end written: interrupted or crashed)")
        elif suite_code == 2:
            why.append("the suite was interrupted (pytest exit 2)")
        elif suite_code == 5:
            why.append("the suite collected no tests (pytest exit 5)")
        elif suite_code != 0 and not bad:
            why.append(f"the suite ended with exit {suite_code}")
        if (suite_dir / "nodes_down").exists() and "crashed" in (suite_dir / "nodes_down").read_text(encoding="utf-8"):
            why.append("a test worker crashed (suite/nodes_down)")
    shard_ok = 0
    shard_info = {}
    for name in names:
        r = shards.get(name)
        if r is None:
            shard_info[name] = {"ok": False, "why": "not started"}
            why.append(f"shard {name} was not started" + (": the check was stopped" if stopped else ""))
            continue
        try:
            rep = json.loads((shard_dir / f"{name}.json").read_text(encoding="utf-8")).get("report")
            had_report = True
        except (OSError, ValueError, AttributeError):
            rep, had_report = None, False
        ok = bool(rep and rep.get("ok")) and r["code"] == 0 and not r.get("killed")
        if ok:
            shard_ok += 1
            reason = ""
        elif r.get("stopped"):
            reason = "stopped with the check"
        elif r.get("killed"):
            reason = f"did not end within {args.shard_timeout + args.shard_grace:g} s and was stopped"
        elif not had_report:
            reason = f"wrote no report (exit {r['code']})"
        else:
            bad_steps = [s.get("name", "?") for s in (rep or {}).get("steps", []) if not s.get("ok")]
            reason = ("failed: " + ", ".join(bad_steps)) if bad_steps else (
                f"did not pass (exit {r['code']}, report ok {bool(rep and rep.get('ok'))})")
        shard_info[name] = {"ok": ok, "exit": r["code"], "seconds": round(r["seconds"], 1), "why": reason}
        if not ok:
            why.append(f"shard {name} {reason} (shards/{name}.log)")
    secs = time.monotonic() - t0
    passed = not why
    summary = {"passed": passed, "counts": c, "suite_exit": suite_code, "suite_finished": finished is not None,
               "shards": shard_info, "shards_passed": shard_ok, "shards_total": len(names), "seconds": round(secs, 1),
               "jobs": jobs, "commit": commit(), "why": why}
    (out / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    for w in why:
        print("  - " + w, flush=True)
    failed_n = c["failed"] + c["error"] + c["xpassed"]
    line = (f"CHECK {'PASSED' if passed else 'FAILED'}: {c['passed']} passed, {failed_n} failed"
            + (f" (of which {c['error']} errors)" if c["error"] else "") + f", {c['skipped'] + c['xfailed']} skipped"
            + f"; shards {shard_ok} of {len(names)} passed; {secs:.0f} s")
    print(line, flush=True)
    return 0 if passed else 1


def parse(argv):
    ap = argparse.ArgumentParser(prog="scripts/check.py", description=__doc__.split("\n\n")[0],
                                 epilog=__doc__.split("\n\n", 1)[1], formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--jobs", type=int, default=8, help="heavy processes at once: the suite's workers, then shards (default 8)")
    ap.add_argument("--out", help="the folder for every log (default: a new temporary folder)")
    ap.add_argument("--lock", help="a lock folder to take first and give back at the end")
    ap.add_argument("--lock-wait", type=float, default=None, help="seconds to wait for the lock before failing (default: for ever)")
    ap.add_argument("--durations", action="store_true", help="record per-test times (suite.log, timeline.tsv)")
    ap.add_argument("--shards-after", action="store_true", help="start the shards only once the suite has ended")
    ap.add_argument("--dist", default=DIST, help=f"pytest-xdist's distribution (default {DIST})")
    ap.add_argument("--shard-timeout", type=float, default=SHARD_TIMEOUT, help=f"seconds a shard may take (default {SHARD_TIMEOUT:g})")
    # for the check's own tests: stand-in shards, and how often it looks
    ap.add_argument("--shard-cmd", help=argparse.SUPPRESS)
    ap.add_argument("--shard-names", help=argparse.SUPPRESS)
    ap.add_argument("--shard-grace", type=float, default=SHARD_GRACE, help=argparse.SUPPRESS)
    ap.add_argument("--lock-poll", type=float, default=10.0, help=argparse.SUPPRESS)
    ap.add_argument("--poll", type=float, default=0.5, help=argparse.SUPPRESS)
    ap.add_argument("pytest_args", nargs="*", help="after --: what pytest runs instead of `tests` (and any option of its)")
    return ap.parse_args(argv)


if __name__ == "__main__":
    sys.exit(run(parse(sys.argv[1:])))
