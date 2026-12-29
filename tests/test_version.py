"""The program's version is set in one place and said the same everywhere: app.APP_VERSION, dac.__version__, the
newest version heading of docs/changes.md, and pyproject.toml, which takes it from app.APP_VERSION; and the build label
is a short commit or None."""
import ast
import re
from pathlib import Path

import app
import dac
import qa403
from tests.pyproject_reader import pyproject

ROOT = Path(__file__).resolve().parent.parent


def test_version_is_semver_and_the_dac_package_follows_it():
    assert re.fullmatch(r"\d+\.\d+\.\d+", app.APP_VERSION)
    assert dac.__version__ == app.APP_VERSION


def test_the_package_metadata_takes_the_version_from_the_app_s_text():
    """setuptools reads the attribute from the file's text when it is a plain value assigned at the top level, and only
    otherwise imports the module: so no second number to keep, and nothing run to build the package. The driver's
    package gives no number of its own."""
    p = pyproject()
    assert "version" not in p["project"] and "version" in p["project"]["dynamic"]
    assert p["tool"]["setuptools"]["dynamic"]["version"] == {"attr": "app.APP_VERSION"}
    tree = ast.parse((ROOT / "app" / "__init__.py").read_bytes())
    given = [n.value for n in tree.body if isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "APP_VERSION" for t in n.targets)]
    assert [ast.literal_eval(v) for v in given] == [app.APP_VERSION]
    assert not hasattr(qa403, "__version__")


def test_the_change_log_heads_with_this_version():
    heads = re.findall(r"^## Version (\d+\.\d+\.\d+)\b", (ROOT / "docs" / "changes.md").read_text(), re.M)
    assert heads, "docs/changes.md has no version heading"
    assert heads[0] == app.APP_VERSION


def test_build_label_is_a_short_commit_or_none():
    b = app.app_build()
    # (seven digits, or as many more as git needs to tell this commit from another)
    assert b is None or re.match(r"[0-9a-f]{7,40}( modified)?( on \S+)?$", b), b
