"""A file written whole and moved into place (a restore record, a device file, a project's files, the table of unit
labels) goes through a temporary file of its own making: whatever already stands at a name the writer might once have
foreseen, a file or a link, is left exactly as it was, and the file written is never a link. The program's own
arrangement."""
import json
import os
import types
from pathlib import Path

from app import export as X
from app import store as SR
from dac.sink import restore


def _check_kept(target: Path, tmp: Path, victim: Path, obj):
    assert tmp.read_text() == "someone's own notes"              # the file at the old name is untouched
    assert victim.read_text() == "do not touch"                   # nothing written through a link
    assert not target.is_symlink() and json.loads(target.read_text()) == obj


def _victim(tmp_path):
    """A file of someone else's outside the folder written to, that a link at an old temporary name points at."""
    victim = tmp_path / "elsewhere" / "victim.txt"
    victim.parent.mkdir()
    victim.write_text("do not touch")
    return victim


def test_restore_atomic_write_leaves_whatever_stands_at_the_old_name(tmp_path):
    victim = _victim(tmp_path)
    folder = tmp_path / "dac"
    folder.mkdir()
    target = folder / "devices.json"
    old = folder / f".{target.name}.{os.getpid()}.tmp"
    old.write_text("someone's own notes")
    restore.atomic_write_json(target, {"a": 1})
    _check_kept(target, old, victim, {"a": 1})
    old.unlink()
    old.symlink_to(victim)
    restore.atomic_write_json(target, {"a": 2})
    assert old.is_symlink() and victim.read_text() == "do not touch"
    assert not target.is_symlink() and json.loads(target.read_text()) == {"a": 2}
    assert not [n for n in os.listdir(folder) if n.endswith(".tmp") and n != old.name]


def test_store_dump_leaves_whatever_stands_at_the_old_name(tmp_path):
    victim = _victim(tmp_path)
    target = tmp_path / "project.json"
    old = target.with_suffix(target.suffix + ".tmp")
    old.write_text("someone's own notes")
    SR._dump(target, {"b": 1})
    _check_kept(target, old, victim, {"b": 1})
    old.unlink()
    old.symlink_to(victim)
    SR._dump(target, {"b": 2})
    assert old.is_symlink() and victim.read_text() == "do not touch"
    assert not target.is_symlink() and json.loads(target.read_text()) == {"b": 2}
    assert not [n for n in os.listdir(tmp_path) if n.endswith(".tmp") and n != old.name]


def test_store_write_file_leaves_a_file_at_the_old_name(tmp_path):
    target = tmp_path / "recipe.json"
    old = target.with_name(target.name + ".tmp")
    old.write_text("someone's own notes")
    SR.Store._write_file(target, b'{"c": 1}', 0o644)
    assert old.read_text() == "someone's own notes"
    assert json.loads(target.read_text()) == {"c": 1} and (target.stat().st_mode & 0o777) == 0o644


def test_the_unit_label_table_is_never_redirected_through_a_link(tmp_path):
    victim = _victim(tmp_path)
    config = tmp_path / "config"
    config.mkdir()
    old = config / (X.UNITS_FILE + ".tmp")
    old.symlink_to(victim)
    X._write_labels(types.SimpleNamespace(config_dir=config), {"S1": "unit-a"})
    table = config / X.UNITS_FILE
    assert victim.read_text() == "do not touch"
    assert not table.is_symlink() and json.loads(table.read_text()) == {"labels": {"S1": "unit-a"}}


def test_a_new_file_takes_the_usual_permissions(tmp_path):
    # made as open() made it: readable by others where the umask allows, not private to its owner
    mask = os.umask(0o022)
    try:
        SR._dump(tmp_path / "p.json", {})
        restore.atomic_write_json(tmp_path / "r.json", {})
    finally:
        os.umask(mask)
    assert (tmp_path / "p.json").stat().st_mode & 0o777 == 0o644
    assert (tmp_path / "r.json").stat().st_mode & 0o777 == 0o644
