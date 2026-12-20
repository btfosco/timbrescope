"""Write tests/fixtures/quiet_first_main.json: what each scene of tests/quiet_trace.py plays, run on 0.44.0's tree (with
this file and tests/quiet_trace.py copied into it): python tests/fixtures/make_quiet_first_main.py <out.json>."""
import json
import sys

from quiet_trace import SCENES, play_scene

json.dump({name: play_scene(name) for name in SCENES}, open(sys.argv[1], "w"), indent=1, sort_keys=True)
