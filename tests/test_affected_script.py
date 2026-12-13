"""scripts/affected.py, the tests a change needs: each rule of its choice on a small repository of its own (a program,
its window, its tests, a helper), and the choice and the run's closing line on this repository."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import affected as A  # noqa: E402

TREE = {
    "app/__init__.py": 'APP_VERSION = "1.0.0"\n',
    "app/engine.py": "def measure_level(x):\n    return x\n\n\ndef other_thing(x):\n    return -x\n",
    "app/present.py": "from . import shown\n\n\ndef build(x):\n    return x\n",
    "app/shown.py": "def shown_figure(x):\n    return x\n",
    "app/store.py": "def keep_run(x):\n    return x\n",
    "app/server.py": "def serve_page(x):\n    return x\n",
    "app/controller.py": "def control(x):\n    return x\n",
    "app/ui/app.css": "body { margin: 0 }\n",
    "app/ui/js/pages.js": "function drawPage(x) {\n  return x;\n}\n",
    "dac/names.py": "NAME = 'x'\n",
    "docs/notes.md": "notes\n",
    "tests/browser.py": "def open_page():\n    pass\n",
    "tests/window_helper.py": "from browser import open_page\n",
    "tests/test_engine.py": "from app import engine\n\n\ndef test_e():\n    engine.measure_level(1)\n",
    "tests/test_other.py": "from app.engine import other_thing\n\n\ndef test_o():\n    other_thing(1)\n",
    "tests/test_named.py": "def test_n():\n    assert 'keep_run'\n",
    "tests/test_drawn.py": "from window_helper import open_page\n\n\ndef test_d():\n    open_page()\n",
    "tests/test_plain.py": "def test_p():\n    pass\n",
    "tests/test_window_words.py": "", "tests/test_present_other_pages.py": "", "tests/test_stored_as_main.py": "",
    "tests/test_layout_1280_browser.py": "", "tests/test_version.py": "", "tests/test_window_js.py": "",
}


def git(root, *a):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=root, capture_output=True,
                          text=True, check=True).stdout


@pytest.fixture
def repo(tmp_path):
    for t in A.sanity.TESTS:
        TREE.setdefault(f"tests/{t}.py", "")
    for f, text in TREE.items():
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / f).write_text(text)
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-q", "-m", "start")
    return tmp_path


def change(root, edits: dict) -> dict:
    for f, text in edits.items():
        (root / f).parent.mkdir(parents=True, exist_ok=True)
        (root / f).write_text(text)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "change")
    files = A.changed_files("HEAD~1..HEAD", False, root=root)
    return A.choose(files, A.diff_text("HEAD~1..HEAD", False, root=root), root=root)


QUICK = {f"tests/{t}.py" for t in A.sanity.TESTS}


def test_a_touched_test_file_is_chosen_and_the_version_always(repo):
    got = change(repo, {"tests/test_plain.py": "def test_p():\n    assert True\n"})
    assert set(got["files"]) == {"tests/test_plain.py", A.VERSION} and got["doubt"] == []


def test_files_that_import_the_touched_module_are_chosen(repo):
    got = change(repo, {"app/engine.py": TREE["app/engine.py"] + "\n\nLIMIT = 3\n"})
    assert {"tests/test_engine.py", "tests/test_other.py"} <= set(got["files"])
    assert "tests/test_plain.py" not in got["files"] and "tests/test_named.py" not in got["files"]


def test_a_file_that_names_a_touched_function_is_chosen(repo):
    got = change(repo, {"app/store.py": "def keep_run(x):\n    return 2 * x\n"})
    assert "tests/test_named.py" in got["files"] and "names keep_run (app/store.py)" in got["why"]["tests/test_named.py"]


def test_a_package_s_own_file_is_placed_by_the_names_it_changes_not_by_every_import(repo):
    got = change(repo, {"app/__init__.py": 'APP_VERSION = "1.0.1"\n'})
    assert "tests/test_engine.py" not in got["files"] and "tests/test_other.py" not in got["files"]


def test_a_helper_of_the_tests_is_followed_to_the_files_that_use_it(repo):
    got = change(repo, {"tests/browser.py": "def open_page():\n    return 1\n"})
    assert "tests/test_drawn.py" in got["files"]                       # through window_helper.py


def test_the_guards_by_kind_of_change(repo):
    got = change(repo, {"app/ui/app.css": "body { margin: 1px }\n"})
    assert {A.WORDS, A.LAYOUT, "tests/test_drawn.py", "tests/test_window_js.py"} <= set(got["files"])
    assert A.STORED not in got["files"] and A.PRESENT not in got["files"]
    got = change(repo, {"app/shown.py": "def shown_figure(x):\n    return x + 0\n"})      # imported by the presentation
    assert {A.PRESENT, A.WORDS, A.STORED} <= set(got["files"])
    got = change(repo, {"app/engine.py": TREE["app/engine.py"] + "\nNOTE = 'two words'\n"})
    assert {A.WORDS, A.STORED} <= set(got["files"]) and A.PRESENT not in got["files"]
    got = change(repo, {"app/server.py": "def serve_page(x):\n    return x * 1\n"})        # window-only: no stored guard
    assert A.STORED not in got["files"] and A.WORDS not in got["files"]


def test_in_doubt_the_quick_suite_and_the_whole_check_advised(repo):
    got = change(repo, {"app/controller.py": "def control(x):\n    return x + 1\n"})
    assert QUICK <= set(got["files"]) and got["doubt"] == ["app/controller.py is shared by much of the program"]
    got = change(repo, {"docs/notes.md": "other notes\n"})                # nothing names it
    assert QUICK <= set(got["files"]) and got["unplaced"] == ["docs/notes.md"]
    got = change(repo, {"app/present.py": "from . import shown\n\n\ndef build(x):\n    return x + 0\n"})
    assert QUICK <= set(got["files"]) and A.PRESENT in got["files"]


def test_the_help_states_each_rule():
    text = subprocess.run([sys.executable, str(ROOT / "scripts" / "affected.py"), "--help"], capture_output=True,
                          text=True, check=True).stdout
    for words in ("touched", "named", "guards", "when in doubt, more", A.WORDS, A.PRESENT, A.STORED, A.LAYOUT,
                  A.VERSION, "app/controller.py", "tests/conftest.py", "quick suite"):
        assert words in text, words


def test_on_this_repository_the_choice_is_said(tmp_path):
    p = subprocess.run([sys.executable, str(ROOT / "scripts" / "affected.py"), "HEAD~1..HEAD", "--list"],
                       capture_output=True, text=True, cwd=ROOT, timeout=120)
    assert p.returncode == 0 and "tests/test_version.py  <- " in p.stdout and "test files chosen" in p.stdout


def test_a_run_ends_with_one_line_and_its_exit_status(tmp_path):
    p = subprocess.run([sys.executable, str(ROOT / "scripts" / "affected.py"), "HEAD..HEAD", "--out", str(tmp_path / "o")],
                       capture_output=True, text=True, cwd=ROOT, timeout=300)
    last = p.stdout.strip().splitlines()[-1]
    assert p.returncode == 0 and last.startswith("AFFECTED PASSED: ") and "; 1 test files; " in last, p.stdout
    assert (tmp_path / "o" / "suite.log").exists()


def test_the_expected_time_is_reckoned_from_a_check_s_per_test_times(tmp_path):
    (tmp_path / "suite").mkdir()
    rows = ["1.0\tgw0\tcall\t120.0\ttests/test_a.py::test_x", "2.0\tgw1\tcall\t60.0\ttests/test_a.py::test_y",
            "3.0\tgw0\tsetup\t60.0\ttests/test_b.py::test_z", "4.0\tgw2\tcall\t4560.0\ttests/test_c.py::test_w"]
    (tmp_path / "suite" / "timeline.tsv").write_text("\n".join(rows) + "\n")
    got = A.expected(["tests/test_a.py", "tests/test_b.py"], str(tmp_path), 2)
    assert got == "about 2 min on 2 workers (5 % of the suite's test time); the whole suite about 10 min on 8"
    assert A.expected(["tests/test_a.py"], None, 2) == "" and A.expected(["tests/test_a.py"], str(tmp_path / "none"), 2) == ""
