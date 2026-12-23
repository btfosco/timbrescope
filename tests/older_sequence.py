"""A sequence file as a version before 0.57.0 wrote it, put in the sequence folder by hand: a step may name a preset, which
saving no longer writes (its values are saved in the step), and which a run of such a file still looks up by name."""
import json
from pathlib import Path

from app import canned
from app import recipes as RC


def put(ctl, recipe: dict) -> str:
    """The sequence written as it stands into the folder of `ctl` (a Controller), over one of its name; its id."""
    rid = RC.slug(recipe["name"], set())
    folder = Path(ctl.recipe_folder())
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{rid}.json").write_text(canned.dumps(dict({"format": canned.FORMAT, "version": canned.VERSION}, **recipe)), encoding="utf-8")
    assert rid in ctl._own_recipes()[0], ctl._own_recipes()[1]
    return rid
