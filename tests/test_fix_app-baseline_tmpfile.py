"""Saving the baselines file by its path (not through the app's Store) must not write through a file that already
stands at a foreseeable temporary name beside it, nor leave its own temporary file behind."""
import json
import os

from app import baseline as B


def test_raw_path_save_leaves_a_file_at_the_old_temporary_name_alone(tmp_path):
    target = tmp_path / B.BASELINES_FILE
    other = tmp_path / (B.BASELINES_FILE + ".tmp")
    other.write_text("not ours", encoding="utf-8")
    B.keep_characterisation(target, 48000, "unbal", {"x": 1}, unit="U")
    assert other.read_text(encoding="utf-8") == "not ours"
    assert B.kept_characterisation(target, 48000, "unbal", unit="U") == {"x": 1}
    assert json.loads(target.read_text(encoding="utf-8"))[B.CHARACTERISATIONS]["U"]


def test_raw_path_save_does_not_follow_a_link_at_the_old_temporary_name(tmp_path):
    victim = tmp_path / "elsewhere.txt"
    victim.write_text("keep me", encoding="utf-8")
    os.symlink(victim, tmp_path / (B.BASELINES_FILE + ".tmp"))
    B.keep_characterisation(tmp_path, 48000, "unbal", {"x": 2})       # the folder form
    assert victim.read_text(encoding="utf-8") == "keep me"
    assert B.kept_characterisation(tmp_path, 48000, "unbal") == {"x": 2}
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(
        [B.BASELINES_FILE, B.BASELINES_FILE + ".tmp", "elsewhere.txt"])
