"""scripts/sanity.py reads its options before it runs anything: nothing here compiles the program or starts a test."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import sanity  # noqa: E402


@pytest.fixture
def ran(monkeypatch):
    """What the script would run: the packages it compiles and the commands it starts, none of them run."""
    did = []
    monkeypatch.setattr(sanity.compileall, "compile_dir", lambda d, **k: did.append(Path(d).name) or True)
    monkeypatch.setattr(sanity.subprocess, "run", lambda cmd, **k: did.append(cmd) or type("Done", (), {"returncode": 0})())
    return did


@pytest.mark.parametrize("argv, code", ((["--help"], 0), (["--quick"], 2), (["test_docs"], 2), (["--jobs", "0"], 2), (["--jobs", "many"], 2)))
def test_help_and_what_it_does_not_know_print_the_usage_and_run_nothing(ran, capsys, monkeypatch, argv, code):
    monkeypatch.setattr(sys, "argv", ["sanity.py", *argv])
    with pytest.raises(SystemExit) as e:
        sanity.main()
    said = capsys.readouterr()
    assert e.value.code == code and "usage: sanity.py" in said.out + said.err and "--jobs N" in said.out + said.err
    assert ran == []


@pytest.mark.parametrize("argv, jobs", (([], "4"), (["--jobs", "2"], "2")))
def test_the_tests_run_on_four_workers_or_on_as_many_as_asked(ran, monkeypatch, argv, jobs):
    monkeypatch.setattr(sys, "argv", ["sanity.py", *argv])
    assert sanity.main() == 0
    cmd = ran[-1]
    assert ran[:-1] == ["app", "dac", "qa403", "scripts"] and cmd[cmd.index("-n") + 1] == jobs
    assert [Path(x).stem for x in cmd if x.endswith(".py")] == sanity.TESTS
