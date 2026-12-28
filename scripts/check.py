"""The release check in one command: the whole test suite, then the window's self-test in its shards, one line at the end.

    .venv/bin/python scripts/check.py --jobs 8 --out /some/folder [--lock DIR] [--durations]
    .venv/bin/python scripts/check.py --partial --jobs 2 --out /some/folder -- tests/test_x.py -k word   (not a release)

What it runs:
  1. the whole suite: python -m pytest -q -n JOBS --dist load -p no:cacheprovider tests, with a plugin
     (scripts/check_hooks/) that writes the ids collected, each test's outcome once its tear-down has reported, and each
     worker as it ends. It changes nothing a test sees. A release check takes no pytest arguments and refuses to run
     with PYTEST_ADDOPTS set: a selection is a partial run, asked for with --partial (the arguments after `--` then
     replace `tests`), and its last line says PARTIAL CHECK, never the release check's words.
  2. the 14 shards of the window's self-test (python -m app --smoke-shard NAME, the names read from app/__main__.py),
     each a process of its own: never more than JOBS heavy processes at once. A shard starts in the slot of a test
     worker that has finished (the suite's tail), or after the suite with --shards-after; once the suite has ended, JOBS
     shards at a time. The shards that watch the clock keep real time, as the program has them.

Where things go: everything in --out (a new temporary folder when not given, said at the start): suite.log (the
suite's whole output), outcomes.tsv (each test's outcome and id, sorted), shards/NAME.log and shards/NAME.json (each
shard's output and report), summary.json, and with --durations the suite's per-test times (in suite.log, and
timeline.tsv: each phase of each test, its worker and when it ended). Everything the check starts has HOME, the
compiled library's cache (TIMBRESCOPE_NATIVE_DIR), the folder that stands for the Trash (TIMBRESCOPE_TRASH) and Matplotlib's folder under --out, and PYTHONPATH this checkout.

The lock (--lock DIR): taken by making DIR (mkdir, which only one can do), with a file `owner` inside saying who and
since when; while another holds it, the check waits (saying so, and who holds it), for ever or --lock-wait seconds
(then it fails, leaving the lock as it was). --out is emptied only once the lock is held, and the verdict is read and
said while it is held. It is given back at the end however the check ends, and only while its owner file is still the
check's own.

The end: one line, last: CHECK PASSED or CHECK FAILED, the suite's counts (passed, failed, skipped), the shards passed
of 14, and the seconds; then why, if it failed. Exit status 0 if passed, 1 otherwise (2: refused). Failures, each
named: a test that failed, erred (a tear-down included), passed where a failure was expected, or never finished; a
test collected with no outcome; no test passed; a skip or xfail that check_expected_skips.txt (beside this script) does
not list; a suite that did not finish, crashed a worker or ran past --suite-timeout (two hours by default); a shard that
failed, wrote no report or one not complete (its report's ok exactly true, finished), or did not end in its time; an
interruption (Ctrl-C, SIGTERM, SIGHUP) or anything else that ends the check early: everything it started is told to
stop, all before any is waited on, then stopped."""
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
SUITE_TIMEOUT = 7200.0         # seconds the suite may take before it is stopped and the check fails
EXPECTED_SKIPS = Path(__file__).resolve().parent / "check_expected_skips.txt"   # the skips and xfails the suite has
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
    for k, sub in (("HOME", "home"), ("TIMBRESCOPE_NATIVE_DIR", "native"), ("TIMBRESCOPE_TRASH", "trash"), ("MPLCONFIGDIR", "mpl")):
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
    between making it and writing its owner still gives it back), held["owner"] to what the owner file says."""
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
    held["owner"] = (f"scripts/check.py, pid {os.getpid()} on {socket.gethostname()}, at commit {commit()}, "
                     f"since {datetime.now().isoformat(timespec='seconds')}\n")
    (lock / "owner").write_text(held["owner"], encoding="utf-8")
    return True


def give_lock(lock: Path, held: dict) -> bool:
    """Gives the lock back only while its owner file is still the one this check wrote (or none yet, if the check was
    stopped between making the folder and writing it). False, touching nothing, if another's owner is in it."""
    try:
        now = (lock / "owner").read_text(encoding="utf-8")
    except OSError:
        now = None
    if now is not None and now != held.get("owner"):
        return False
    try:
        if now is not None:
            (lock / "owner").unlink()
        lock.rmdir()
    except OSError:
        return False
    return True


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


def read_lines(path: Path) -> list:
    try:
        return [ln for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.startswith("#")]
    except OSError:
        return []


def count(outcomes: dict) -> dict:
    c = {"passed": 0, "failed": 0, "error": 0, "skipped": 0, "xfailed": 0, "xpassed": 0, "incomplete": 0}
    for v in outcomes.values():
        c[v] = c.get(v, 0) + 1
    return c


def ended_workers(path: Path) -> int:
    """Workers that ended normally (a crashed one is replaced by xdist: its slot is not free)."""
    return sum(1 for ln in read_lines(path) if ln.endswith("\tended"))


# ---- the check ---------------------------------------------------------------------------------------------------------

def stop_groups(procs: list, first=signal.SIGINT) -> None:
    """Tells every process started in a group of its own (and what it started) to stop, all of them before waiting on
    any, then stops those that have not within STOP_GRACE."""
    live = [p for p in procs if p is not None and p.poll() is None]
    for p in live:
        try:
            os.killpg(p.pid, first)
        except OSError:
            pass
    end = time.monotonic() + STOP_GRACE
    for p in live:
        try:
            p.wait(max(0.0, end - time.monotonic()))
        except subprocess.TimeoutExpired:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except OSError:
                pass
            p.wait()


# what a release check never takes: a selection or a change of what pytest collects or reports
PARTIAL_WORDS = "pytest arguments (a path, -k, -m, --lf, --deselect, --collect-only ...) or PYTEST_ADDOPTS"


def run(args) -> int:
    t0 = time.monotonic()
    out = Path(args.out).resolve() if args.out else Path(tempfile.mkdtemp(prefix="timbrescope-check-"))
    jobs = max(1, args.jobs)
    word = "PARTIAL CHECK" if args.partial else "CHECK"

    def say(msg):
        try:
            print(f"check [{time.monotonic() - t0:6.0f} s] {msg}", flush=True)
        except OSError:
            pass

    if (args.pytest_args or os.environ.get("PYTEST_ADDOPTS", "").strip()) and not args.partial:
        print(f"  - a release check runs the whole suite as it is: it takes no {PARTIAL_WORDS}; --partial runs one",
              flush=True)
        print(f"CHECK FAILED: refused, a partial run asked for without --partial; 0 s", flush=True)
        return 2

    def stopper(signum, frame):
        raise Stop({signal.SIGINT: "interrupted (Ctrl-C)", signal.SIGTERM: "stopped (SIGTERM)",
                    signal.SIGHUP: "stopped (SIGHUP)"}.get(signum, f"stopped (signal {signum})"))

    before = {s: signal.signal(s, stopper) for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}
    names = args.shard_names.split(",") if args.shard_names else shard_names()
    expected_file = Path(args.expected_skips) if args.expected_skips else (None if args.partial else EXPECTED_SKIPS)
    suite_dir = out / "suite"
    shard_dir = out / "shards"
    lock = Path(args.lock).resolve() if args.lock else None
    held = {"lock": False}
    suite = None
    suite_log = None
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
            # (the folder made ready only once the lock is held: a check that waits never touches a running one's files)
            out.mkdir(parents=True, exist_ok=True)
            for d in (suite_dir, shard_dir):
                d.mkdir(parents=True, exist_ok=True)
                for f in d.iterdir():             # (a folder used before: nothing of an earlier run read as this one's)
                    if f.is_file():
                        f.unlink()
            for f in ("outcomes.tsv", "summary.json"):
                (out / f).unlink(missing_ok=True)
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
            suite_start = time.monotonic()
            say(f"suite started on {jobs} workers (pid {suite.pid})")
            shard_env = child_env(out)
            while suite_code is None or pending or any("code" not in r for r in shards.values()):
                if suite_code is None and suite.poll() is not None:
                    suite_code = suite.returncode
                    suite_log.close()
                    say(f"suite ended (exit {suite_code})")
                if suite_code is None and time.monotonic() - suite_start > args.suite_timeout:
                    why.append(f"the suite did not end within {args.suite_timeout:g} s and was stopped")
                    raise Stop("the suite's time ran out")
                if suite_code is None:
                    free = 0 if args.shards_after else min(jobs, ended_workers(suite_dir / "nodes_down"))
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
                    shards[name] = {"log": log, "start": time.monotonic()}
                    shards[name]["proc"] = subprocess.Popen(scmd, cwd=ROOT, env=shard_env, stdout=log,
                                                            stderr=subprocess.STDOUT, start_new_session=True)
                    running.append(name)
                    say(f"shard {name} started" + ("" if suite_code is not None else " (in a finished worker's slot)"))
                for name in running:
                    r = shards[name]
                    code = r["proc"].poll()
                    if code is None and time.monotonic() - r["start"] > args.shard_timeout + args.shard_grace:
                        stop_groups([r["proc"]], signal.SIGTERM)
                        code, r["killed"] = r["proc"].wait(), True
                    if code is not None:
                        r["code"], r["seconds"] = code, time.monotonic() - r["start"]
                        r["log"].close()
                        say(f"shard {name} ended in {r['seconds']:.0f} s (exit {code})")
                time.sleep(args.poll)
        except Stop as e:
            stopped = str(e)
        except BaseException as e:                     # noqa: BLE001  (anything else: everything stopped, then said)
            stopped = f"the check itself broke: {type(e).__name__}: {e}"
        finally:
            # (whatever ended the loop: every group still running told to stop, all before any is waited on)
            for s in before:
                signal.signal(s, signal.SIG_IGN)
            live = [r["proc"] for r in shards.values() if "proc" in r and "code" not in r]
            if (suite is not None and suite.poll() is None) or live:
                say(f"{stopped or 'ending'}: stopping what still runs")
            stop_groups(([suite] if suite is not None else []) + live, signal.SIGINT)
            for name, r in shards.items():
                if "code" not in r:
                    r.update(code=r["proc"].wait() if "proc" in r else None, seconds=time.monotonic() - r["start"], stopped=True)
                    r["log"].close()
            if suite is not None and suite_code is None:
                suite_code = suite.wait()
            if suite_log is not None and not suite_log.closed:
                suite_log.close()
        # ---- the verdict, read and written with the lock still held; its last line said once the lock is given back ----
        code, line = verdict(args, out, word, names, shards, suite, suite_code, stopped, why, expected_file, jobs, t0)
    finally:
        if held["lock"]:
            say(f"lock {lock} given back" if give_lock(lock, held) else f"lock {lock} not given back: its owner is another's")
        for s, was in before.items():
            signal.signal(s, was)
    print(line, flush=True)
    return code


def shard_verdict(name: str, r: dict, shard_dir: Path, args) -> tuple:
    """(ok, why) of one shard: its report complete (JSON, a report whose ok is exactly true and that finished), its
    process ended 0 in its time; else why not, its window's errors said."""
    try:
        got = json.loads((shard_dir / f"{name}.json").read_text(encoding="utf-8"))
    except OSError:
        got = None
    except ValueError:
        got = "malformed"
    rep = got.get("report") if isinstance(got, dict) else None
    errors = [str(e)[:160] for e in (rep.get("errors") or [])] if isinstance(rep, dict) else []
    ok = (isinstance(rep, dict) and rep.get("ok") is True and rep.get("done", True) is True and r["code"] == 0
          and not r.get("killed") and not r.get("stopped"))
    if ok:
        return True, ""
    if r.get("stopped"):
        reason = "stopped with the check"
    elif r.get("killed"):
        reason = f"did not end within {args.shard_timeout + args.shard_grace:g} s and was stopped"
    elif got is None:
        reason = f"wrote no report (exit {r['code']})"
    elif not isinstance(rep, dict):
        reason = f"wrote a report that is not one (exit {r['code']})"
    else:
        bad_steps = [s.get("name", "?") for s in rep.get("steps", []) if isinstance(s, dict) and not s.get("ok")]
        reason = (("failed: " + ", ".join(bad_steps)) if bad_steps else
                  f"did not pass (exit {r['code']}, report ok {rep.get('ok')!r}, done {rep.get('done', True)!r})")
    return False, reason + (("; the window said: " + " | ".join(errors[:3])) if errors else "")


def verdict(args, out, word, names, shards, suite, suite_code, stopped, why, expected_file, jobs, t0) -> tuple:
    """(exit status, the last line): every rule of the verdict, its reasons printed and summary.json written."""
    suite_dir, shard_dir = out / "suite", out / "shards"
    outcomes = read_outcomes(suite_dir / "outcomes.tsv")
    collected = read_lines(suite_dir / "collected.tsv")
    if out.exists():
        (out / "outcomes.tsv").write_text("".join(f"{v}\t{k}\n" for k, v in sorted(outcomes.items())), encoding="utf-8")
    c = count(outcomes)
    finished = (suite_dir / "finished").read_text(encoding="utf-8").strip() if (suite_dir / "finished").exists() else None
    if stopped:
        why.insert(0, stopped)
    if suite is not None:
        bad = sorted(k for k, v in outcomes.items() if v in ("failed", "error", "xpassed", "incomplete"))
        if bad:
            why.append(f"{len(bad)} test(s) failed, erred, passed where a failure was expected or never finished: "
                       + ", ".join(f"{k} ({outcomes[k]})" for k in bad[:5]) + (" ..." if len(bad) > 5 else ""))
        if finished is None:
            why.append(f"the suite did not finish (exit {suite_code}; no end written: interrupted, stopped or crashed)")
        elif suite_code == 2:
            why.append("the suite was interrupted (pytest exit 2)")
        elif suite_code == 5:
            why.append("the suite collected no tests (pytest exit 5)")
        elif suite_code != 0 and not bad:
            why.append(f"the suite ended with exit {suite_code}")
        if not collected:
            why.append("no list of the tests collected was written")
        else:
            missing = [i for i in collected if i not in outcomes]
            if missing:
                why.append(f"{len(missing)} of the {len(collected)} tests collected have no outcome: " + ", ".join(missing[:5])
                           + (" ..." if len(missing) > 5 else ""))
        if c["passed"] == 0:
            why.append("no test passed")
        if any(ln.endswith("\tcrashed") for ln in read_lines(suite_dir / "nodes_down")):
            why.append("a test worker crashed (suite/nodes_down)")
        if expected_file is not None:
            expected = set(read_lines(expected_file))
            odd = sorted(k for k, v in outcomes.items() if v in ("skipped", "xfailed") and k not in expected)
            if odd:
                why.append(f"{len(odd)} test(s) skipped or xfailed that {expected_file.name} does not expect: "
                           + ", ".join(odd[:5]) + (" ..." if len(odd) > 5 else ""))
    shard_ok = 0
    shard_info = {}
    for name in names:
        r = shards.get(name)
        if r is None:
            shard_info[name] = {"ok": False, "why": "not started"}
            why.append(f"shard {name} was not started" + (": the check was stopped" if stopped else ""))
            continue
        ok, reason = shard_verdict(name, r, shard_dir, args)
        shard_ok += ok
        shard_info[name] = {"ok": ok, "exit": r["code"], "seconds": round(r["seconds"], 1), "why": reason}
        if not ok:
            why.append(f"shard {name} {reason} (shards/{name}.log)")
    secs = time.monotonic() - t0
    passed = not why
    summary = {"passed": passed, "partial": bool(args.partial), "counts": c, "suite_exit": suite_code,
               "suite_finished": finished is not None, "collected": len(collected), "shards": shard_info,
               "shards_passed": shard_ok, "shards_total": len(names), "seconds": round(secs, 1), "jobs": jobs,
               "commit": commit(), "why": why}
    if out.exists():
        (out / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    for w in why:
        print("  - " + w, flush=True)
    failed_n = c["failed"] + c["error"] + c["xpassed"] + c["incomplete"]
    line = (f"{word} {'PASSED' if passed else 'FAILED'}: {c['passed']} passed, {failed_n} failed"
            + (f" (of which {c['error']} errors)" if c["error"] else "") + f", {c['skipped'] + c['xfailed']} skipped"
            + f"; shards {shard_ok} of {len(names)} passed; {secs:.0f} s")
    return (0 if passed else 1), line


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
    ap.add_argument("--suite-timeout", type=float, default=SUITE_TIMEOUT, help=f"seconds the suite may take (default {SUITE_TIMEOUT:g})")
    ap.add_argument("--partial", action="store_true", help="a partial run (pytest arguments after --, or PYTEST_ADDOPTS): "
                    "its last line says PARTIAL CHECK, never the release check's words")
    ap.add_argument("--expected-skips", help=f"the tests expected to be skipped or xfailed (default {EXPECTED_SKIPS.name} "
                    "beside this script; a partial run checks none unless given)")
    # for the check's own tests: stand-in shards, and how often it looks
    ap.add_argument("--shard-cmd", help=argparse.SUPPRESS)
    ap.add_argument("--shard-names", help=argparse.SUPPRESS)
    ap.add_argument("--shard-grace", type=float, default=SHARD_GRACE, help=argparse.SUPPRESS)
    ap.add_argument("--lock-poll", type=float, default=10.0, help=argparse.SUPPRESS)
    ap.add_argument("--poll", type=float, default=0.5, help=argparse.SUPPRESS)
    ap.add_argument("pytest_args", nargs="*", help="after --, with --partial only: what pytest runs instead of `tests`")
    return ap.parse_args(argv)


if __name__ == "__main__":
    sys.exit(run(parse(sys.argv[1:])))
