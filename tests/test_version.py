"""The program's version is set in one place and said the same everywhere: app.APP_VERSION, dac.__version__, the
newest version heading of docs/changes.md; and the build label is a short commit or None."""
import re
from pathlib import Path

import app
import dac

ROOT = Path(__file__).resolve().parent.parent


def test_version_is_semver_and_the_dac_package_follows_it():
    assert re.fullmatch(r"\d+\.\d+\.\d+", app.APP_VERSION)
    assert dac.__version__ == app.APP_VERSION


def test_the_change_log_heads_with_this_version():
    heads = re.findall(r"^## Version (\d+\.\d+\.\d+)\b", (ROOT / "docs" / "changes.md").read_text(), re.M)
    assert heads, "docs/changes.md has no version heading"
    assert heads[0] == app.APP_VERSION


def test_build_label_is_a_short_commit_or_none():
    b = app.app_build()
    # (seven digits, or as many more as git needs to tell this commit from another)
    assert b is None or re.match(r"[0-9a-f]{7,40}( modified)?( on \S+)?$", b), b
