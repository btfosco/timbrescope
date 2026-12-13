"""scripts/check.py, the release check, on stand-ins: a small suite of its own run by the real pytest (on two workers,
as a partial run: a release check takes no selection) and stand-in shards (a script that writes a report, a broken
one, none, or never ends). Each case is the whole check as a process, read by its last line, its exit status and what
it left in --out; the verdict's own rules are also asked directly of check.verdict where a stand-in suite cannot reach
them (a test collected that never reported)."""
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
sys.path.insert(0, str(ROOT / "scripts"))

SHARD = r'''
import json, os, sys, time
name, report = sys.argv[1], sys.argv[2]
how = dict(a.split("=") for a in sys.argv[3].split(",") if "=" in a).get(name, "pass")
if how == "hang":
    open(report + ".pid", "w").write(str(os.getpid()))
    time.sleep(600)
if how == "noreport":
    sys.exit(0)
if how == "malformed":
    open(report, "w").write("{not json")
    sys.exit(0)
ok = {"pass": True, "fail": False, "okfalse": False, "okyes": "yes"}[how]
steps = [{"name": name + " step", "ok": True}] + ([{"name": name + " broken step", "ok": False}] if how == "fail" else [])
rep = {"ok": ok, "steps": steps}
if how == "okfalse":
    rep["errors"] = ["TypeError: x is undefined"]
with open(report, "w") as f:
    json.dump({"report": rep}, f)
sys.exit(1 if how == "fail" else 0)
'''

PASSING = "import pytest\n\n@pytest.mark.parametrize('i', range(6))\ndef test_ok(i):\n    assert i >= 0\n\n" \
          "def test_skip():\n    pytest.skip('stand-in')\n"


def suite(tmp: Path, body: str, name: str = "test_standin.py") -> Path:
    d = tmp / "standin_tests"
    d.mkdir(exist_ok=True)
    (d / name).write_text(body, encoding="utf-8")
    return d


def expected(tmp: Path, *ids: str, name: str = "expected_skips.txt") -> Path:
    f = tmp / name
    f.write_text("# the stand-in suite's\n" + "".join(i + "\n" for i in ids), encoding="utf-8")
    return f


def cmd(tmp: Path, tests, shards: str = "", *more: str, partial: bool = True, out: str = "out") -> list:
    (tmp / "shard.py").write_text(SHARD, encoding="utf-8")
    skip = "test_standin.py::test_skip"                  # (ids as pytest gives them, the stand-in folder its root)
    return ([sys.executable, str(CHECK), "--jobs", "2", "--out", str(tmp / out), "--poll", "0.1",
             "--shard-names", "a,b,c", "--shard-cmd", f"{sys.executable} {tmp / 'shard.py'} {{name}} {{report}} {shards or '-'}"]
            + (["--partial", "--expected-skips", str(expected(tmp, skip, name="expected_default.txt"))] if partial else []) + list(more)
            + (["--", str(tests), "--rootdir", str(tests)] if tests else []))


def env_clean(**more):
    env = dict(os.environ)
    env.pop("TIMBRESCOPE_CHECK_DIR", None)
    env.pop("PYTEST_ADDOPTS", None)
    env.update(more)
    return env


def run(tmp: Path, tests, shards: str = "", *more: str, timeout: float = 120, partial: bool = True, env=None):
    p = subprocess.run(cmd(tmp, tests, shards, *more, partial=partial), capture_output=True, text=True, timeout=timeout,
                       cwd=ROOT, env=env or env_clean())
    last = p.stdout.strip().splitlines()[-1]
    return p, last


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


# ---- the whole check on stand-ins ------------------------------------------------------------------------------------

def test_all_pass_ends_with_one_passed_line_and_keeps_every_log(tmp_path):
    p, last = run(tmp_path, suite(tmp_path, PASSING))
    assert p.returncode == 0, p.stdout + p.stderr
    assert last.startswith("PARTIAL CHECK PASSED: 6 passed, 0 failed, 1 skipped; shards 3 of 3 passed; ")
    out = tmp_path / "out"
    assert (out / "suite.log").exists() and all((out / "shards" / f"{n}.log").exists() for n in "abc")
    rows = (out / "outcomes.tsv").read_text().splitlines()
    assert len(rows) == 7 and sum(r.startswith("passed\t") for r in rows) == 6
    assert len((out / "suite" / "collected.tsv").read_text().splitlines()) == 7
    s = json.loads((out / "summary.json").read_text())
    assert s["passed"] and s["partial"] and s["shards_passed"] == 3 and s["suite_finished"] and s["collected"] == 7
    assert (out / "home").is_dir() and (out / "native").is_dir()


def test_the_home_and_cache_a_test_sees_are_under_out(tmp_path, monkeypatch):
    body = ("import os\n\ndef test_env():\n    out = os.environ['CHECK_OUT']\n"
            "    assert os.environ['HOME'].startswith(out)\n    assert os.environ['TIMBRESCOPE_NATIVE_DIR'].startswith(out)\n")
    p, last = run(tmp_path, suite(tmp_path, body), env=env_clean(CHECK_OUT=str((tmp_path / "out").resolve())))
    assert p.returncode == 0 and last.startswith("PARTIAL CHECK PASSED: 1 passed, 0 failed, 0 skipped"), p.stdout


def test_a_release_check_refuses_a_selection_and_pytest_addopts(tmp_path):
    p, last = run(tmp_path, suite(tmp_path, PASSING), partial=False)
    assert p.returncode == 2 and last.startswith("CHECK FAILED: refused"), p.stdout
    assert not (tmp_path / "out").exists()                                  # nothing run, nothing written
    p, last = run(tmp_path, None, partial=False, env=env_clean(PYTEST_ADDOPTS="-k ok"))
    assert p.returncode == 2 and last.startswith("CHECK FAILED: refused") and "PYTEST_ADDOPTS" in p.stdout


def test_a_failing_test_fails_the_check_and_is_named(tmp_path):
    p, last = run(tmp_path, suite(tmp_path, PASSING + "\ndef test_broken():\n    assert False\n"))
    assert p.returncode == 1
    assert last.startswith("PARTIAL CHECK FAILED: 6 passed, 1 failed, 1 skipped; shards 3 of 3 passed; ")
    assert "test_standin.py::test_broken (failed)" in p.stdout


def test_an_error_in_set_up_or_tear_down_counts_as_a_failure(tmp_path):
    body = (PASSING + "\n@pytest.fixture\ndef bad():\n    raise RuntimeError('x')\n\ndef test_uses(bad):\n    pass\n"
            "\n@pytest.fixture\ndef late():\n    yield\n    raise RuntimeError('y')\n\ndef test_late(late):\n    pass\n")
    p, last = run(tmp_path, suite(tmp_path, body))
    assert p.returncode == 1 and last.startswith("PARTIAL CHECK FAILED: 6 passed, 2 failed (of which 2 errors), 1 skipped"), p.stdout
    assert "test_late (error)" in p.stdout


def test_a_collection_error_fails_the_check(tmp_path):
    d = suite(tmp_path, PASSING)
    (d / "test_broken_file.py").write_text("def test_x(:\n    pass\n")
    p, last = run(tmp_path, d)
    assert p.returncode == 1 and last.startswith("PARTIAL CHECK FAILED"), p.stdout
    assert "test_broken_file.py" in p.stdout


def test_no_test_collected_fails_the_check(tmp_path):
    d = tmp_path / "standin_tests"
    d.mkdir()
    (d / "test_nothing.py").write_text("x = 1\n")
    p, last = run(tmp_path, d)
    assert p.returncode == 1 and last.startswith("PARTIAL CHECK FAILED: 0 passed"), p.stdout
    assert "collected no tests (pytest exit 5)" in p.stdout and "no test passed" in p.stdout


def test_an_unexpected_skip_fails_and_an_expected_one_passes(tmp_path):
    body = PASSING + "\ndef test_skip_too():\n    pytest.skip('a browser missing')\n"
    p, last = run(tmp_path, suite(tmp_path, body))
    assert p.returncode == 1 and last.startswith("PARTIAL CHECK FAILED: 6 passed, 0 failed, 2 skipped"), p.stdout
    assert "does not expect: test_standin.py::test_skip_too" in p.stdout and "::test_skip," not in p.stdout


def test_xfailed_counts_as_an_expected_skip_and_xpassed_fails(tmp_path):
    body = (PASSING + "\n@pytest.mark.xfail(reason='known')\ndef test_known():\n    assert False\n"
            "\n@pytest.mark.xfail(reason='known')\ndef test_mended():\n    assert True\n")
    d = suite(tmp_path, body)
    p, last = run(tmp_path, d, "", "--expected-skips", str(expected(tmp_path, "test_standin.py::test_skip",
                                                                  "test_standin.py::test_known")))
    assert p.returncode == 1 and last.startswith("PARTIAL CHECK FAILED: 6 passed, 1 failed, 2 skipped"), p.stdout
    assert "test_mended (xpassed)" in p.stdout and "does not expect" not in p.stdout


def test_a_failing_shard_fails_the_check_and_names_its_step(tmp_path):
    p, last = run(tmp_path, suite(tmp_path, PASSING), "b=fail")
    assert p.returncode == 1 and last.startswith("PARTIAL CHECK FAILED: 6 passed, 0 failed, 1 skipped; shards 2 of 3 passed")
    assert "shard b failed: b broken step" in p.stdout


def test_a_shard_report_must_be_whole_and_say_ok_exactly(tmp_path):
    p, last = run(tmp_path, suite(tmp_path, PASSING), "a=noreport,b=malformed,c=okfalse")
    assert p.returncode == 1 and "shards 0 of 3 passed" in last, p.stdout
    assert "shard a wrote no report (exit 0)" in p.stdout
    assert "shard b wrote a report that is not one (exit 0)" in p.stdout
    assert "shard c did not pass (exit 0, report ok False" in p.stdout and "the window said: TypeError: x is undefined" in p.stdout
    p, last = run(tmp_path, suite(tmp_path, ""), "a=okyes")                 # (ok must be exactly true, not truthy)
    assert "shard a did not pass (exit 0, report ok 'yes'" in p.stdout


def test_a_shard_that_does_not_end_is_stopped_and_is_a_failure(tmp_path):
    p, last = run(tmp_path, suite(tmp_path, PASSING), "a=hang", "--shard-timeout", "1", "--shard-grace", "1")
    assert p.returncode == 1 and "shards 2 of 3 passed" in last
    assert "shard a did not end within 2 s and was stopped" in p.stdout


def test_shards_never_outnumber_the_jobs(tmp_path):
    p, last = run(tmp_path, suite(tmp_path, PASSING), "", "--shards-after")
    assert p.returncode == 0, p.stdout
    lines = p.stdout.splitlines()
    starts = [ln for ln in lines if " started" in ln and "shard " in ln]
    ends = [ln for ln in lines if "shard " in ln and " ended in " in ln]
    assert len(starts) == 3 and len(ends) == 3
    assert lines.index(starts[2]) > lines.index(ends[0])


def test_shards_take_finished_workers_slots_beside_the_tail_never_more_than_the_jobs(tmp_path):
    body = "import time\n\ndef test_quick():\n    pass\n\ndef test_slow():\n    time.sleep(4)\n"
    p, last = run(tmp_path, suite(tmp_path, body))
    assert p.returncode == 0 and last.startswith("PARTIAL CHECK PASSED: 2 passed"), p.stdout
    lines = [ln.split("] ", 1)[1] for ln in p.stdout.splitlines() if ln.startswith("check [")]
    assert "shard a started (in a finished worker's slot)" in lines
    running, most = 0, 0
    for ln in lines[:lines.index("suite ended (exit 0)")]:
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


def test_the_lock_held_by_another_is_waited_for_then_taken_and_given_back(tmp_path):
    lock = tmp_path / "heavy.lock"
    lock.mkdir()
    (lock / "owner").write_text("another builder\n")
    proc = subprocess.Popen(cmd(tmp_path, suite(tmp_path, PASSING), "", "--lock", str(lock), "--lock-poll", "0.2"),
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=ROOT, env=env_clean())
    try:
        time.sleep(3)
        assert proc.poll() is None
        assert (lock / "owner").read_text() == "another builder\n"
        assert not (tmp_path / "out" / "suite.log").exists()
        (lock / "owner").unlink()
        lock.rmdir()
        text, _ = proc.communicate(timeout=120)
    finally:
        if proc.poll() is None:
            proc.kill()
    assert proc.returncode == 0, text
    assert "waiting for the lock" in text and "held by another builder" in text
    assert text.strip().splitlines()[-1].startswith("PARTIAL CHECK PASSED")
    assert not lock.exists()


def test_a_lock_not_given_back_in_time_fails_and_is_left_as_it_was(tmp_path):
    lock = tmp_path / "heavy.lock"
    lock.mkdir()
    (lock / "owner").write_text("another builder\n")
    p, last = run(tmp_path, suite(tmp_path, PASSING), "", "--lock", str(lock), "--lock-poll", "0.2", "--lock-wait", "1")
    assert p.returncode == 1 and last.startswith("PARTIAL CHECK FAILED")
    assert "not given back within 1 s (held by another builder)" in p.stdout
    assert (lock / "owner").read_text() == "another builder\n"
    assert not (tmp_path / "out" / "suite.log").exists()


def test_a_second_check_on_the_same_folder_waits_and_never_empties_a_running_one(tmp_path):
    marks = tmp_path / "marks"
    marks.mkdir()
    body = ("import os, time\nfrom pathlib import Path\n\n"
            f"def test_slow():\n    Path({str(marks)!r}, 'started').write_text('')\n    time.sleep(6)\n")
    lock = tmp_path / "heavy.lock"
    first = subprocess.Popen(cmd(tmp_path, suite(tmp_path, body), "", "--lock", str(lock), "--lock-poll", "0.2"),
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=ROOT, env=env_clean())
    try:
        t0 = time.monotonic()
        while not (marks / "started").exists() and time.monotonic() - t0 < 60:
            time.sleep(0.1)
        collected = (tmp_path / "out" / "suite" / "collected.tsv").read_text()
        p, last = run(tmp_path, suite(tmp_path, body), "", "--lock", str(lock), "--lock-poll", "0.2", "--lock-wait", "1")
        assert p.returncode == 1 and "was not given back within 1 s" in p.stdout
        assert (tmp_path / "out" / "suite" / "collected.tsv").read_text() == collected     # the running check's, untouched
        text, _ = first.communicate(timeout=120)
    finally:
        if first.poll() is None:
            first.kill()
    assert first.returncode == 0 and text.strip().splitlines()[-1].startswith("PARTIAL CHECK PASSED"), text
    assert not lock.exists()


def test_a_lock_whose_owner_is_another_s_is_never_given_back():
    import check
    lock = Path(os.environ.get("TMPDIR", "/tmp")) / f"check-lock-test-{os.getpid()}"
    lock.mkdir()
    try:
        (lock / "owner").write_text("another\n")
        assert check.give_lock(lock, {"owner": "mine\n"}) is False and (lock / "owner").read_text() == "another\n"
        assert check.give_lock(lock, {"owner": "another\n"}) is True and not lock.exists()
    finally:
        if lock.exists():
            (lock / "owner").unlink(missing_ok=True)
            lock.rmdir()


def test_an_interrupt_stops_everything_started_gives_the_lock_back_and_fails(tmp_path):
    marks = tmp_path / "marks"
    marks.mkdir()
    body = ("import os, time\nfrom pathlib import Path\n\n"
            f"def test_slow():\n    Path({str(marks)!r}, str(os.getpid())).write_text('')\n    time.sleep(120)\n")
    lock = tmp_path / "heavy.lock"
    proc = subprocess.Popen(cmd(tmp_path, suite(tmp_path, body), "a=hang", "--lock", str(lock)),
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=ROOT, env=env_clean())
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
    assert text.strip().splitlines()[-1].startswith("PARTIAL CHECK FAILED: 0 passed, 0 failed, 0 skipped; shards 0 of 3"), text
    assert "interrupted (Ctrl-C)" in text and "the suite was interrupted" in text
    assert "1 of the 1 tests collected have no outcome" in text                 # (the test cut short is not passed)
    assert "shard a stopped with the check" in text and "shard c was not started: the check was stopped" in text
    assert not lock.exists() and not alive(worker) and not alive(shard)


def test_anything_else_that_breaks_the_check_stops_what_it_started(tmp_path):
    marks = tmp_path / "marks"
    marks.mkdir()
    body = ("import os, time\nfrom pathlib import Path\n\ndef test_quick():\n    pass\n\n"
            f"def test_slow():\n    Path({str(marks)!r}, str(os.getpid())).write_text('')\n    time.sleep(120)\n")
    lock = tmp_path / "heavy.lock"
    c = cmd(tmp_path, suite(tmp_path, body), "", "--lock", str(lock))
    c[c.index("--shard-cmd") + 1] = str(tmp_path / "no-such-program") + " {name} {report}"   # a shard that cannot start
    t0 = time.monotonic()
    p = subprocess.run(c, capture_output=True, text=True, timeout=120, cwd=ROOT, env=env_clean())
    assert p.returncode == 1 and time.monotonic() - t0 < 60, p.stdout
    assert "the check itself broke: FileNotFoundError" in p.stdout and p.stdout.strip().splitlines()[-1].startswith("PARTIAL CHECK FAILED")
    assert not lock.exists() and not any(alive(int(m.name)) for m in marks.iterdir())


def test_a_suite_past_its_time_is_stopped_and_fails_saying_so(tmp_path):
    marks = tmp_path / "marks"
    marks.mkdir()
    body = ("import os, time\nfrom pathlib import Path\n\n"
            f"def test_slow():\n    Path({str(marks)!r}, str(os.getpid())).write_text('')\n    time.sleep(120)\n")
    p, last = run(tmp_path, suite(tmp_path, body), "", "--suite-timeout", "3")
    assert p.returncode == 1 and last.startswith("PARTIAL CHECK FAILED"), p.stdout
    assert "the suite did not end within 3 s and was stopped" in p.stdout
    assert not any(alive(int(m.name)) for m in marks.iterdir())


def test_a_suite_killed_is_a_failure(tmp_path):
    body = "import os, signal\n\ndef test_kill():\n    os.kill(os.getppid(), signal.SIGKILL)\n"
    p, last = run(tmp_path, suite(tmp_path, body))
    assert p.returncode == 1 and last.startswith("PARTIAL CHECK FAILED"), p.stdout
    assert "the suite did not finish" in p.stdout


# ---- the verdict's rules asked directly ------------------------------------------------------------------------------

def _verdict(tmp_path, collected, outcomes, nodes_down=""):
    import argparse
    import check
    out = tmp_path / "v"
    (out / "suite").mkdir(parents=True)
    (out / "shards").mkdir()
    (out / "suite" / "collected.tsv").write_text("".join(i + "\n" for i in collected))
    (out / "suite" / "outcomes.tsv").write_text("".join(f"{v}\t{k}\n" for k, v in outcomes.items()))
    (out / "suite" / "finished").write_text("0\n")
    (out / "suite" / "nodes_down").write_text(nodes_down)
    args = argparse.Namespace(partial=False, shard_timeout=1.0, shard_grace=1.0)
    code, line = check.verdict(args, out, "CHECK", [], {}, object(), 0, None, [], None, 2, time.monotonic())
    print(line)
    return code


def test_a_test_collected_with_no_outcome_or_never_finished_fails(tmp_path, capsys):
    assert _verdict(tmp_path, ["t::a", "t::b", "t::c"], {"t::a": "passed", "t::b": "passed"}) == 1
    assert "1 of the 3 tests collected have no outcome: t::c" in capsys.readouterr().out
    assert _verdict(tmp_path / "2", ["t::a", "t::b"], {"t::a": "passed", "t::b": "incomplete"}) == 1
    assert "t::b (incomplete)" in capsys.readouterr().out
    assert _verdict(tmp_path / "3", ["t::a"], {"t::a": "passed"}) == 0


def test_a_crashed_worker_is_no_free_slot_and_a_failure(tmp_path, capsys):
    import check
    f = tmp_path / "nodes_down"
    f.write_text("1.0\tgw0\tended\n2.0\tgw1\tcrashed\n")
    assert check.ended_workers(f) == 1
    assert _verdict(tmp_path, ["t::a"], {"t::a": "passed"}, "1.0\tgw1\tcrashed\n") == 1
    assert "a test worker crashed" in capsys.readouterr().out


def test_the_shard_names_are_the_program_s():
    import check
    from app.__main__ import SMOKE_SHARDS
    assert check.shard_names() == list(SMOKE_SHARDS) and len(SMOKE_SHARDS) == 13
