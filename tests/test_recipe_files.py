"""The recipe folder (~/.timbrescope/recipes): the built-in recipes written into it read-only at every start, the user's
recipes as files beside them, the old recipes.json moved in once, and nothing of the user's ever deleted or written
over. Every test here works in a folder of its own (tmp_path), never in the real one."""
import hashlib
import json
import os
import stat

from app import canned
from app import recipes as RC
from app.controller import Controller
from app.store import BUILTIN_LIST, MARKER_WORDS, Store

CLEAN = {"migrated": [], "migratedTo": None, "moved": [], "rewritten": [], "removed": [], "errors": []}


def mode(p):
    return stat.S_IMODE(p.stat().st_mode)


def store(tmp_path):
    return Store(tmp_path / "projects", config_dir=tmp_path / "cfg")


def marked(name):
    return json.dumps({"format": canned.FORMAT, "version": 1, "builtin": True, "name": name, "steps": [{"meas": "thd"}]})


def mine(name, **more):
    return json.dumps(dict({"format": canned.FORMAT, "version": 1, "name": name, "steps": [{"meas": "noise"}]}, **more))


def test_the_built_in_recipes_are_written_into_the_folder_read_only_at_every_start(tmp_path):
    s = store(tmp_path)
    d = tmp_path / "cfg" / "recipes"
    assert s.recipe_dir == d and s.recipe_sync == CLEAN
    for rid in canned.ids():                                     # each as shipped, byte for byte, read-only, with the marker
        p = d / f"{rid}.json"
        assert p.read_bytes() == canned.raw_bytes(rid) and mode(p) == 0o444 and json.loads(p.read_text())["builtin"] is True
    assert (d / BUILTIN_LIST).read_text().split() == canned.ids() and mode(d / BUILTIN_LIST) == 0o644
    assert s.user_recipes() == ({}, [])                          # never read as the user's: the built-in ones come from the package
    p = d / "line-solid.json"                                    # one changed by hand is written again, and that is said
    os.chmod(p, 0o644)
    p.write_text(p.read_text().replace("Line stage, solid-state", "Mine now"))
    s2 = store(tmp_path)
    assert s2.recipe_sync == dict(CLEAN, rewritten=["line-solid"]) and p.read_bytes() == canned.raw_bytes("line-solid") and mode(p) == 0o444
    c = Controller(s2, demo=True, fake_realtime=False)
    assert any(e["kind"] == "app" and "line-solid.json was written again" in e["text"] for e in c.log())
    c.shutdown()
    os.chmod(p, 0o644)                                           # made writable, not changed: read-only again, nothing said
    assert store(tmp_path).recipe_sync == CLEAN and mode(p) == 0o444
    assert [n for n in os.listdir(d) if n.endswith(".tmp")] == []


def test_a_file_of_the_user_s_where_a_built_in_recipe_goes_is_moved_aside_whole(tmp_path):
    d = tmp_path / "cfg" / "recipes"
    d.mkdir(parents=True)
    (d / "quick.json").write_text(mine("Mine"))
    (d / "quick-2.json").write_text("taken")
    s = store(tmp_path)
    assert s.recipe_sync["moved"] == [["quick.json", "quick-3.json"]] and (d / "quick-3.json").read_text() == mine("Mine")
    assert (d / "quick.json").read_bytes() == canned.raw_bytes("quick") and (d / "quick-2.json").read_text() == "taken"
    own, bad = s.user_recipes()
    assert list(own) == ["quick-3"] and [b["file"] for b in bad] == ["quick-2.json"]


def test_only_a_built_in_recipe_the_app_put_there_and_no_longer_ships_is_removed(tmp_path):
    d = tmp_path / "cfg" / "recipes"
    d.mkdir(parents=True)
    (d / BUILTIN_LIST).write_text("analyzer\nold-recipe\n")      # what an earlier version put there
    (d / "old-recipe.json").write_text(marked("Old"))
    (d / "my-line.json").write_text(marked("My line"))           # copies made by hand that kept the marker
    (d / "line-solid copy.json").write_text(marked("A Finder copy"))
    keep = {n: (d / n).read_bytes() for n in ("my-line.json", "line-solid copy.json")}
    s = store(tmp_path)
    assert s.recipe_sync == dict(CLEAN, removed=["old-recipe"]) and not (d / "old-recipe.json").exists()
    assert {n: (d / n).read_bytes() for n in keep} == keep       # never removed, never written over
    own, bad = s.user_recipes()
    assert own == {} and bad == [{"file": "line-solid copy.json", "error": MARKER_WORDS}, {"file": "my-line.json", "error": MARKER_WORDS}]
    assert store(tmp_path).recipe_sync == CLEAN and {n: (d / n).read_bytes() for n in keep} == keep


def test_nothing_without_the_marker_is_removed_and_without_the_list_nothing_is(tmp_path):
    d = tmp_path / "cfg" / "recipes"
    d.mkdir(parents=True)
    (d / BUILTIN_LIST).write_text("old-recipe\n")
    (d / "old-recipe.json").write_text(mine("Old, but mine"))    # on the list, but no marker: the user's
    s = store(tmp_path)
    assert s.recipe_sync["removed"] == [] and (d / "old-recipe.json").exists() and "old-recipe" in s.user_recipes()[0]
    (d / BUILTIN_LIST).unlink()                                  # no list (the first start of a version): nothing retired
    (d / "gone.json").write_text(marked("Gone"))
    s = store(tmp_path)
    assert s.recipe_sync["removed"] == [] and (d / "gone.json").exists() and (d / BUILTIN_LIST).read_text().split() == canned.ids()
    assert store(tmp_path).recipe_sync["removed"] == [] and (d / "gone.json").exists()       # not the app's, by its list


def test_recipes_json_is_moved_into_the_folder_once_and_kept_as_migrated(tmp_path):
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    step = {"name": "Noise", "meas": "noise", "settings": {}, "preset": "", "load": None, "ask": "", "note": "", "limit": None, "onFail": "continue"}
    old = {"my-amp": {"name": "My amp", "about": "Mine", "needs": "", "device": "amp", "session": {"dut": "device"}, "steps": [step],
                      "made": "2026-01-01T10:00:00", "changed": "2026-01-02T10:00:00", "from": "Valve power amplifier"},
           "quick": {"name": "Quick, mine", "about": "", "needs": "", "device": None, "session": {}, "steps": [step], "made": "2026-01-03T10:00:00"},
           "bad id!": {"name": "Odd one", "about": "", "needs": "", "device": None, "session": {}, "steps": [step]},
           "junk": "not a recipe"}
    raw = json.dumps(old).encode()
    (cfg / "recipes.json").write_bytes(raw)
    s = store(tmp_path)
    d = cfg / "recipes"
    assert s.recipe_sync["migrated"] == [["bad id!", "odd-one"], ["my-amp", "my-amp"], ["quick", "quick-mine"]]
    assert s.recipe_sync["migratedTo"] == "recipes.json.migrated" and len(s.recipe_sync["errors"]) == 1 and "junk" in s.recipe_sync["errors"][0]
    for old_id, new_id in s.recipe_sync["migrated"]:             # the same content, as files of their own
        assert json.loads((d / f"{new_id}.json").read_text()) == dict({"format": canned.FORMAT, "version": 1}, **old[old_id])
        assert mode(d / f"{new_id}.json") == 0o644
    assert not (cfg / "recipes.json").exists() and (cfg / "recipes.json.migrated").read_bytes() == raw
    c = Controller(s, demo=True, fake_realtime=False)
    assert [r["id"] for r in c.recipes() if r["kind"] == "user"] == ["my-amp", "odd-one", "quick-mine"]
    assert c.recipe("my-amp")["from"] == "Valve power amplifier" and c.recipe("my-amp")["made"] == "2026-01-01T10:00:00"
    assert any("recipes.json" in e["text"] and "recipes.json.migrated" in e["text"] for e in c.log())
    c.shutdown()
    assert store(tmp_path).recipe_sync == CLEAN                  # once
    (cfg / "recipes.json").write_bytes(raw)                       # as if a start had stopped halfway: nothing written twice
    s = store(tmp_path)
    assert s.recipe_sync["migrated"] == [] and s.recipe_sync["migratedTo"] == "recipes.json.migrated.2"
    assert sorted(s.user_recipes()[0]) == ["my-amp", "odd-one", "quick-mine"]


def test_an_empty_recipes_json_is_renamed_and_a_broken_one_left_alone(tmp_path):
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "recipes.json").write_text("{}")
    s = store(tmp_path)
    assert s.recipe_sync == dict(CLEAN, migratedTo="recipes.json.migrated") and (cfg / "recipes.json.migrated").read_text() == "{}"
    assert s.user_recipes() == ({}, [])
    (cfg / "recipes.json").write_text("{not json")
    s = store(tmp_path)
    assert s.recipe_sync["migratedTo"] is None and "recipes.json can't be read" in s.recipe_sync["errors"][0]
    assert (cfg / "recipes.json").read_text() == "{not json"     # never renamed, never deleted


def test_every_other_file_of_the_app_s_folder_is_left_as_it_was(tmp_path):
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    files = {"recent.json": '[{"path": "/x.qa403", "name": "x"}]', "presets.json": '{"thd": []}', "baselines.json": "{}",
             "window.json": '{"w": 1200}', "prefs.json": '{"openLastAtStart": false}', "recipes.json": "{}"}
    for n, t in files.items():
        (cfg / n).write_text(t)
    before = {n: hashlib.sha256((cfg / n).read_bytes()).hexdigest() for n in files if n != "recipes.json"}
    store(tmp_path)
    store(tmp_path)
    assert {n: hashlib.sha256((cfg / n).read_bytes()).hexdigest() for n in before} == before
    assert sorted(os.listdir(cfg)) == sorted([n for n in files if n != "recipes.json"] + ["recipes", "recipes.json.migrated"])


def test_the_user_s_files_are_read_as_they_change_and_one_that_can_t_be_is_named(tmp_path):
    s = store(tmp_path)
    d = s.recipe_dir
    (d / "hand.json").write_text(json.dumps({"name": "By hand", "steps": [{"meas": "noise"}]}))      # no format: still read
    (d / "broken.json").write_text("{nope")
    (d / "newer.json").write_text(json.dumps({"format": canned.FORMAT, "version": 2, "name": "From later", "steps": []}))
    (d / "Bad Name.json").write_text(mine("Spaces"))
    (d / ".hidden.json").write_text("{nope")                     # a dot file isn't looked at
    own, bad = s.user_recipes()
    assert list(own) == ["hand"] and [b["file"] for b in bad] == ["Bad Name.json", "broken.json", "newer.json"]
    assert "newer version" in bad[2]["error"] and "isn't JSON" in bad[1]["error"] and "id" in bad[0]["error"]
    seen = []
    plain = s._read_recipe_file
    s._read_recipe_file = lambda p, ids: seen.append(p.name) or plain(p, ids)
    s.user_recipes()
    assert seen == []                                            # nothing changed: nothing parsed again
    (d / "hand.json").write_text(json.dumps({"name": "By hand, and changed", "steps": [{"meas": "noise"}]}))
    (d / "dropped.json").write_text(mine("Dropped in"))          # a file dropped into the folder appears
    own, _ = s.user_recipes()
    assert sorted(seen) == ["dropped.json", "hand.json"] and own["hand"]["name"] == "By hand, and changed" and "dropped" in own
    c = Controller(s, demo=True, fake_realtime=False)            # one that fails the check is named, in the check's words
    (d / "nope.json").write_text(mine("Nope", steps=[{"meas": "thd", "settings": {"thd": {"nope": 1}}}]))
    st = c.state()
    assert {"file": "nope.json", "error": "step 1: no setting thd.nope"} in st["recipeUnreadable"] and st["recipeFolder"] == str(d)
    assert "nope" not in [r["id"] for r in st["recipes"]] and {"dropped", "hand"} <= {r["id"] for r in st["recipes"]}
    c.shutdown()


def test_saving_and_deleting_write_the_user_s_files_only(tmp_path):
    s = store(tmp_path)
    c = Controller(s, demo=True, fake_realtime=False)
    r = c.save_recipe({"name": "My line stage", "steps": [{"meas": "thd"}]})
    p = s.recipe_dir / "my-line-stage.json"
    assert r["file"] == "my-line-stage.json" and mode(p) == 0o644
    got = json.loads(p.read_text())
    assert list(got)[:2] == ["format", "version"] and "builtin" not in got and "id" not in got and got["made"] and got["changed"]
    assert p.read_text() == canned.dumps(got)                    # written as every recipe file is
    assert c.delete_recipe("my-line-stage") == {"deleted": "my-line-stage"} and not p.exists()
    for rid in canned.ids():
        assert (s.recipe_dir / f"{rid}.json").read_bytes() == canned.raw_bytes(rid)
    c.shutdown()


def test_without_a_folder_the_built_in_recipes_are_listed_and_the_user_s_kept_in_memory(tmp_path):
    s = Store(tmp_path / "projects")
    assert s.recipe_dir is None and s.recipe_sync == CLEAN
    c = Controller(s, demo=True, fake_realtime=False)
    assert [r["id"] for r in c.recipes()] == canned.ids() and c.state()["recipeFolder"] is None
    r = c.save_recipe({"name": "In memory", "steps": [{"meas": "thd"}]})
    assert c.recipe(r["id"])["name"] == "In memory" and r["id"] in s.user_recipes()[0]
    assert sorted(os.listdir(tmp_path)) == ["projects"] and os.listdir(tmp_path / "projects") == []
    c.delete_recipe(r["id"])
    assert s.user_recipes() == ({}, [])
    c.shutdown()


def test_the_package_ships_the_recipe_files():
    import tomllib
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    data = tomllib.loads((root / "pyproject.toml").read_text())["tool"]["setuptools"]["package-data"]["app"]
    assert "recipes/*.json" in data and RC.__file__.endswith("recipes.py")     # the folder of files beside the module, not instead of it
