"""scripts/check.py, the release check, on stand-ins: a small suite of its own run by the real pytest (on two workers)
and stand-in shards (a script that writes a report, or fails, or writes none, or never ends). Each case is the whole
check as a process, read by its last line, its exit status and what it left in --out."""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHECK = ROOT / "scripts" / "check.py"

SHARD = r'''
import json, sys, time
name, report = sys.argv[1], sys.argv[2]
how = dict(a.split("=") for a in sys.argv[3].split(",") if "=" in a).get(name, "pass")
if how == "hang":
    open(report + ".pid", "w").write(str(__import__("os").getpid()))
    time.sleep(600)
if how == "noreport":
    sys.exit(0)
ok = how == "pass"
steps = [{"name": name + " step", "ok": True}] + ([] if ok else [{"name": name + " broken step", "ok": False}])
with open(report, "w") as f:
    json.dump({"report": {"ok": ok, "steps": steps}}, f)
sys.exit(0 if ok else 1)
'''


def suite(tmp: Path, body: str) -> Path:
    d = tmp / "standin_tests"
    d.mkdir()
    (d / "test_standin.py").write_text(body, encoding="utf-8")
    return d


PASSING = "import pytest\n\n@pytest.mark.parametrize('i', range(6))\ndef test_ok(i):\n    assert i >= 0\n\n" \
          "def test_skip():\n    pytest.skip('stand-in')\n"


def cmd(tmp: Path, tests: Path, shards: str = "", *more: str) -> list:
    (tmp / "shard.py").write_text(SHARD, encoding="utf-8")
    return [sys.executable, str(CHECK), "--jobs", "2", "--out", str(tmp / "out"), "--poll", "0.1",
            "--shard-names", "a,b,c", "--shard-cmd", f"{sys.executable} {tmp / 'shard.py'} {{name}} {{report}} {shards or '-'}",
            *more, "--", str(tests)]


def run(tmp: Path, tests: Path, shards: str = "", *more: str, timeout: float = 120):
    env = dict(os.environ)
    env.pop("TIMBRESCOPE_CHECK_DIR", None)
    p = subprocess.run(cmd(tmp, tests, shards, *more), capture_output=True, text=True, timeout=timeout, cwd=ROOT, env=env)
    last = p.stdout.strip().splitlines()[-1]
    return p, last


def test_all_pass_ends_with_one_passed_line_and_keeps_every_log(tmp_path):
    p, last = run(tmp_path, suite(tmp_path, PASSING))
    assert p.returncode == 0, p.stdout + p.stderr
    assert last.startswith("CHECK PASSED: 6 passed, 0 failed, 1 skipped; shards 3 of 3 passed; ")
    out = tmp_path / "out"
    assert (out / "suite.log").exists() and all((out / "shards" / f"{n}.log").exists() for n in "abc")
    rows = (out / "outcomes.tsv").read_text().splitlines()
    assert len(rows) == 7 and sum(r.startswith("passed\t") for r in rows) == 6
    s = json.loads((out / "summary.json").read_text())
    assert s["passed"] and s["shards_passed"] == 3 and s["suite_finished"]
    # everything started had HOME and the native cache under --out
    assert (out / "home").is_dir() and (out / "native").is_dir()


def test_the_home_and_cache_a_test_sees_are_under_out(tmp_path, monkeypatch):
    body = ("import os\n\ndef test_env():\n    out = os.environ['CHECK_OUT']\n"
            "    assert os.environ['HOME'].startswith(out)\n    assert os.environ['TIMBRESCOPE_NATIVE_DIR'].startswith(out)\n")
    monkeypatch.setenv("CHECK_OUT", str((tmp_path / "out").resolve()))
    p, last = run(tmp_path, suite(tmp_path, body))
    assert p.returncode == 0 and last.startswith("CHECK PASSED: 1 passed, 0 failed, 0 skipped"), p.stdout


def test_a_failing_test_fails_the_check_and_is_named(tmp_path):
    p, last = run(tmp_path, suite(tmp_path, PASSING + "\ndef test_broken():\n    assert False\n"))
    assert p.returncode == 1
    assert last.startswith("CHECK FAILED: 6 passed, 1 failed, 1 skipped; shards 3 of 3 passed; ")
    assert "test_standin.py::test_broken" in p.stdout


def test_an_error_in_set_up_counts_as_a_failure(tmp_path):
    body = PASSING + "\n@pytest.fixture\ndef bad():\n    raise RuntimeError('x')\n\ndef test_uses(bad):\n    pass\n"
    p, last = run(tmp_path, suite(tmp_path, body))
    assert p.returncode == 1 and last.startswith("CHECK FAILED: 6 passed, 1 failed (of which 1 errors), 1 skipped")


def test_a_failing_shard_fails_the_check_and_names_its_step(tmp_path):
    p, last = run(tmp_path, suite(tmp_path, PASSING), "b=fail")
    assert p.returncode == 1 and last.startswith("CHECK FAILED: 6 passed, 0 failed, 1 skipped; shards 2 of 3 passed")
    assert "shard b failed: b broken step" in p.stdout


def test_a_shard_that_writes_no_report_is_a_failure_said_as_such(tmp_path):
    p, last = run(tmp_path, suite(tmp_path, PASSING), "c=noreport")
    assert p.returncode == 1 and "shards 2 of 3 passed" in last
    assert "shard c wrote no report (exit 0)" in p.stdout


def test_a_shard_that_does_not_end_is_stopped_and_is_a_failure(tmp_path):
    p, last = run(tmp_path, suite(tmp_path, PASSING), "a=hang", "--shard-timeout", "1", "--shard-grace", "1")
    assert p.returncode == 1 and "shards 2 of 3 passed" in last
    assert "shard a did not end within 2 s and was stopped" in p.stdout


def test_shards_never_outnumber_the_jobs(tmp_path):
    p, last = run(tmp_path, suite(tmp_path, PASSING), "", "--shards-after")
    assert p.returncode == 0, p.stdout
    starts = [ln for ln in p.stdout.splitlines() if " started" in ln and "shard " in ln]
    ends = [ln for ln in p.stdout.splitlines() if "shard " in ln and " ended in " in ln]
    assert len(starts) == 3 and len(ends) == 3
    # (at most two running: the third starts only after one has ended)
    lines = p.stdout.splitlines()
    assert lines.index(starts[2]) > lines.index(ends[0])


def test_the_lock_held_by_another_is_waited_for_then_taken_and_given_back(tmp_path):
    lock = tmp_path / "heavy.lock"
    lock.mkdir()
    (lock / "owner").write_text("another builder\n")
    proc = subprocess.Popen(cmd(tmp_path, suite(tmp_path, PASSING), "", "--lock", str(lock), "--lock-poll", "0.2"),
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=ROOT)
    try:
        time.sleep(3)
        assert proc.poll() is None                                   # still waiting
        assert (lock / "owner").read_text() == "another builder\n"   # and the other's lock untouched
        assert not (tmp_path / "out" / "suite.log").exists()         # nothing started meanwhile
        (lock / "owner").unlink()
        lock.rmdir()                                                 # the other gives it back
        text, _ = proc.communicate(timeout=120)
    finally:
        if proc.poll() is None:
            proc.kill()
    assert proc.returncode == 0, text
    assert "waiting for the lock" in text and "held by another builder" in text
    assert text.strip().splitlines()[-1].startswith("CHECK PASSED")
    assert not lock.exists()


def test_a_lock_not_given_back_in_time_fails_and_is_left_as_it_was(tmp_path):
    lock = tmp_path / "heavy.lock"
    lock.mkdir()
    (lock / "owner").write_text("another builder\n")
    p, last = run(tmp_path, suite(tmp_path, PASSING), "", "--lock", str(lock), "--lock-poll", "0.2", "--lock-wait", "1")
    assert p.returncode == 1 and last.startswith("CHECK FAILED")
    assert "not given back within 1 s (held by another builder)" in p.stdout
    assert (lock / "owner").read_text() == "another builder\n"
    assert not (tmp_path / "out" / "suite.log").exists()


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


def test_an_interrupt_stops_everything_started_gives_the_lock_back_and_fails(tmp_path):
    marks = tmp_path / "marks"
    marks.mkdir()
    body = ("import os, time\nfrom pathlib import Path\n\n"
            f"def test_slow():\n    Path({str(marks)!r}, str(os.getpid())).write_text('')\n    time.sleep(120)\n")
    lock = tmp_path / "heavy.lock"
    # one test on two workers: the idle worker ends at once and shard a (which never ends) takes its slot
    proc = subprocess.Popen(cmd(tmp_path, suite(tmp_path, body), "a=hang", "--lock", str(lock)),
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=ROOT)
    shard_pid = tmp_path / "out" / "shards" / "a.json.pid"
    try:
        t0 = time.monotonic()
        while not (list(marks.iterdir()) and shard_pid.exists() and shard_pid.read_text()) and time.monotonic() - t0 < 60:
            time.sleep(0.1)
        worker, shard = int(next(marks.iterdir()).name), int(shard_pid.read_text())
        assert lock.exists() and alive(worker) and alive(shard)
        proc.send_signal(signal.SIGINT)
        text, _ = proc.communicate(timeout=90)
    finally:
        if proc.poll() is None:
            proc.kill()
    assert proc.returncode == 1, text
    assert text.strip().splitlines()[-1].startswith("CHECK FAILED: 0 passed, 0 failed, 0 skipped; shards 0 of 3"), text
    assert "interrupted (Ctrl-C)" in text and "the suite was interrupted" in text
    assert "shard a stopped with the check" in text and "shard c was not started: the check was stopped" in text
    assert not lock.exists()
    assert not alive(worker), "the test worker the check started is still running"
    assert not alive(shard), "the shard the check started is still running"


def test_the_shard_names_are_the_program_s():
    sys.path.insert(0, str(ROOT / "scripts"))
    import check
    from app.__main__ import SMOKE_SHARDS
    assert check.shard_names() == list(SMOKE_SHARDS) and len(SMOKE_SHARDS) == 13


def test_shards_take_finished_workers_slots_beside_the_tail_never_more_than_the_jobs(tmp_path):
    body = "import time\n\ndef test_quick():\n    pass\n\ndef test_slow():\n    time.sleep(4)\n"
    p, last = run(tmp_path, suite(tmp_path, body))
    assert p.returncode == 0 and last.startswith("CHECK PASSED: 2 passed"), p.stdout
    lines = [ln.split("] ", 1)[1] for ln in p.stdout.splitlines() if ln.startswith("check [")]
    assert "shard a started (in a finished worker's slot)" in lines
    running, most = 0, 0
    for ln in lines[:lines.index("suite ended (exit 0)")]:          # while the suite runs: one worker busy, one slot
        running += ln.startswith("shard ") and ln.endswith(" started (in a finished worker's slot)")
        running -= ln.startswith("shard ") and " ended in " in ln
        most = max(most, running)
    assert most == 1


def test_durations_keep_each_test_s_time_and_worker(tmp_path):
    p, last = run(tmp_path, suite(tmp_path, PASSING), "", "--durations")
    assert p.returncode == 0, p.stdout
    rows = [r.split("\t") for r in (tmp_path / "out" / "suite" / "timeline.tsv").read_text().splitlines()]
    assert {r[2] for r in rows} == {"setup", "call", "teardown"} and {r[1] for r in rows} <= {"gw0", "gw1"}
    assert len([r for r in rows if r[2] == "call"]) == 7
    assert "slowest durations" in (tmp_path / "out" / "suite.log").read_text()
