"""The scripts that remake the DSD profiles' tables (scripts/dac_profiles/): each imports, and one cheap entry of each
table is remade by it within its tolerance. The full remakes take an hour or more each (the folder's README says how
long), so here: every DESIGNS loop (well under a second), one profile's swings and clip levels in full (about 5 s),
MEASURED's signal to noise and one-second count for one profile with its highest level from its first failing level
for all twelve, the search and the confirmation on made-up runs (their seeds, levels, rounding and rates, at no cost),
and two of the checks on one profile with their words and finding. MEASURED's max_state and rates are not remade for
real here: they are the largest and the counts over all 60 runs of 10 s at the highest level, which is the full cost.

The compiled loop and the probe are built in a temporary folder of this module's own; the file is skipped, saying why,
without a C compiler."""
import importlib
import sys
from pathlib import Path

import numpy as np
import pytest

from conftest import need_native

from dac.dsd import checks as C
from dac.dsd import profiles as P
from dac.dsd import render as R
from dac.dsd.modulate import modulate
from dac.dsd.reference import Dither
from conftest import run_native_dir  # noqa: E402

FOLDER = Path(__file__).resolve().parents[1] / "scripts" / "dac_profiles"
SCRIPTS = ("profile_probe", "design_loops", "swings", "measure_levels", "profile_checks")
CHEAP = ("high-level", 2822400)          # the cheapest profile: the shortest loop at the lowest rate


@pytest.fixture(scope="module")
def mods(tmp_path_factory):
    folder = Path(run_native_dir())
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("TIMBRESCOPE_NATIVE_DIR", str(folder))
        mp.syspath_prepend(str(FOLDER))
        from dac import native as N
        N.reset()
        # skipped before any script is imported, so a skip leaves the process's modules as they were
        need_native("the compiled modulator loop")
        prior = {name: sys.modules.get(name) for name in SCRIPTS}
        out = {name: importlib.import_module(name) for name in SCRIPTS}
        # (the probe built in a folder of this module's own: it compiles and loads in place, with no lock; only the
        # compiled library's folder is the run's)
        mp.setattr(out["profile_probe"], "_SCRATCH", tmp_path_factory.mktemp("probe"))
        mp.setattr(out["profile_probe"], "_LIB", None)
        yield out
        N.reset()
        for name in SCRIPTS:                                        # a module bound before is bound again
            if prior[name] is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = prior[name]


def test_every_script_imports_and_says_what_it_remakes(mods):
    for name in SCRIPTS:
        doc = mods[name].__doc__
        assert doc and "python scripts/dac_profiles/" + name in doc or name == "profile_probe", name
    for name, table in (("design_loops", "DESIGNS"), ("swings", "DESIGNS"), ("measure_levels", "MEASURED"),
                        ("profile_checks", "PROFILE_CHECKS")):
        assert table in mods[name].__doc__ and callable(mods[name].main), name
    readme = (FOLDER / "README.md").read_text(encoding="utf-8")
    for name in SCRIPTS[1:]:
        assert f"{name}.py" in readme, name
    for words in ("DESIGNS", "MEASURED", "PROFILE_CHECKS", "PROFILE_FINDINGS", "minutes"):
        assert words in readme, words
    # nothing in the folder names a machine's own paths
    for f in (f for f in FOLDER.iterdir() if f.suffix in (".py", ".c", ".md")):
        text = f.read_text(encoding="utf-8")
        assert "/Users/" not in text and "/private/" not in text and "/tmp/" not in text, f.name


@pytest.mark.parametrize("name", ["measure_levels", "profile_checks"])
def test_the_help_of_a_long_script_ends_with_how_long_and_one_job_per_profile(mods, name, capsys):
    with pytest.raises(SystemExit) as e:
        mods[name].main(["--help"])                                  # (prints and ends before anything is computed)
    said = " ".join(capsys.readouterr().out.split())
    assert e.value.code == 0
    assert said.endswith("Run one job per profile, with one core each. See the README in this folder."), said
    assert "Run time: " in said and "minutes per profile at DSD64" in said, said


def test_the_probe_is_the_compiled_loop_bit_for_bit_and_stops_at_an_early_clip(mods):
    pr = mods["profile_probe"]
    prof = P.profile(*CHEAP)
    x = pr.sine(prof.rate, 2.0, 0.2)
    a = modulate(x, prof.loop, Dither(prof.dither.pp, 5), native=True)
    b = pr.run(x, prof.loop, prof.dither.pp, 5, prof.early)
    assert np.array_equal(a.bits, b["bits"]) and a.clips == b["clips"] and a.overloads == b["overloads"]
    assert b["smax"].max() == a.max_state and b["void_i"] == -1 and b["done"] == x.size
    # past the loop's limit (+4 dB SA-CD) with no state counted early, so nothing stops it: the clippers and the
    # quantiser's overloads at work, and still the compiled loop's bits and counts
    x = pr.sine(prof.rate, 4.0, 0.1)
    a = modulate(x, prof.loop, Dither(prof.dither.pp, 5), native=True)
    b = pr.run(x, prof.loop, prof.dither.pp, 5, 0)
    assert a.overloads > 0 and sum(a.clips) > 0 and b["done"] == x.size
    assert np.array_equal(a.bits, b["bits"]) and a.clips == b["clips"] and a.overloads == b["overloads"]
    assert b["smax"].max() == a.max_state
    # an early state held under its swing clips at once: the run stops there, void, its first clip on that state
    tight = list(prof.loop.clip)
    tight[0] = 0.5
    v = pr.run(x, prof.loop, prof.dither.pp, 5, prof.early, clip=tight)
    assert v["void_i"] >= 0 and v["done"] == v["void_i"] + 1 < x.size and v["first_k"] == 0


def test_design_loops_remakes_every_loop_in_designs(mods):
    dl = mods["design_loops"]
    for key in P.DESIGNS:
        got = dl.design(*key)
        assert dl.differences(key, got) == [], key
        assert np.allclose(got["c"], P.DESIGNS[key].c, rtol=1e-9, atol=0.0)
    assert dl.main(["--check", "quiet@2822400"]) == 0
    # a changed corner is told apart
    was = dl.SHAPE["quiet"]
    try:
        dl.SHAPE["quiet"] = (7, 56000.0)
        assert dl.differences(("quiet", 2822400), dl.design("quiet", 2822400))
    finally:
        dl.SHAPE["quiet"] = was


def test_swings_remakes_one_profiles_swings_and_every_clip_level(mods):
    sw = mods["swings"]
    for key, d in P.DESIGNS.items():                       # the clip levels from the swings, as written, everywhere
        assert sw.clip_levels(d.swing) == tuple(d.clip), key
    got = sw.swings(*CHEAP)                                 # 20 runs of 10 s at DSD64 through the probe
    assert got["runsClipped"] == 0
    assert sw.differences(CHEAP, got) == []
    assert got["swing"] == tuple(float(v) for v in P.DESIGNS[CHEAP].swing)


def test_measure_levels_remakes_one_profiles_signal_to_noise_and_every_highest_level(mods):
    ml = mods["measure_levels"]
    for key, m in P.MEASURED.items():                      # the rule from the lowest failing level to the highest
        assert ml.highest_from(m["first_fail_db"]) == m["highest_db_sacd"], key
    m = P.MEASURED[CHEAP]
    with ml.lifted(*CHEAP, m["max_state"]):
        snr, snrs = ml.snr_db(*CHEAP)
        one = ml.one_second(*CHEAP, m["highest_db_sacd"])
    assert P.profile(*CHEAP).highest_db_sacd == m["highest_db_sacd"]       # put back afterwards
    assert snr == m["snr_db"] and len(snrs) == 3                           # to its 0.1 dB
    assert one["overloads"] == m["overloads_1s"] and not one["void"] and one["watch"]["ok"]
    # seed 1 of the confirming runs at the highest level: not void, and within the largest state recorded
    prof = P.profile(*CHEAP)
    r = ml.runs(prof, m["highest_db_sacd"], [1], P.RUN_S)[0]
    assert r["void_i"] == -1 and 0.5 * m["max_state"] < float(r["smax"].max()) <= m["max_state"] * (1 + 1e-5)
    assert ml.literal(*CHEAP, {**m, "first_fail_db": 3.5}).startswith('    ("high-level", 2822400): {"highest_db_sacd": 3.1,')


def _run_seconds(prof):
    """The seconds a run of RUN_S modulates: render()'s input, faded in and out [design 5.5 "Start and stop"]."""
    _, fade, n_sig = R._sections(prof.rate, P.RUN_S)
    return (fade + n_sig + fade) / prof.rate


class _CannedRuns:
    """Stands in for measure_levels.runs: records each call's level, seeds and seconds and gives each seed a made-up
    run, void when `void(db, seed)` says so. Every run counts one overload and two clips on the later states and is
    as long as render()'s input for `seconds`, both fades included; the largest state is LARGEST on seed LARGEST_SEED
    and smaller elsewhere."""
    LARGEST, LARGEST_SEED = 12345.678912, P.RUNS + P.CONFIRM_RUNS      # the last confirming seed

    def __init__(self, void):
        self.void, self.calls = void, []

    def __call__(self, prof, db, seeds, seconds):
        seeds = list(seeds)
        self.calls.append((round(db, 2), seeds, seconds))
        out = []
        _, fade, n_sig = R._sections(prof.rate, seconds)
        for s in seeds:
            clips = [0] * prof.early + [1, 1]
            smax = np.array([self.LARGEST if s == self.LARGEST_SEED else 1000.0 + s, 1.0])
            v = self.void(round(db, 2), s)
            out.append({"void_i": 5 if v else -1, "first_i": 5 if v else -1, "first_k": 0, "clips": clips,
                        "overloads": 1, "smax": smax, "done": fade + n_sig + fade})
        return out


def test_measure_levels_search_asks_for_every_level_with_the_search_seeds_and_stops_at_the_first_void(mods, monkeypatch):
    ml = mods["measure_levels"]
    prof = P.profile(*CHEAP)
    canned = _CannedRuns(lambda db, s: db >= 3.5 and s == 7)
    monkeypatch.setattr(ml, "runs", canned)
    first_fail, log = ml.search(prof, 2.0)
    assert first_fail == 3.5
    want = [round(2.0 + 0.1 * k, 2) for k in range(16)]                 # 2.0, 2.1, ... 3.5 and no further
    assert [c[0] for c in canned.calls] == [sm["db"] for sm in log] == want
    assert all(c[1] == list(range(1, P.RUNS + 1)) and c[2] == P.RUN_S for c in canned.calls)
    assert [sm["voids"] for sm in log] == [0] * 15 + [1]
    # none void: the search goes to SEARCH_TOP_DB and gives None, so the highest level is the format's
    canned = _CannedRuns(lambda db, s: False)
    monkeypatch.setattr(ml, "runs", canned)
    first_fail, log = ml.search(prof, 3.0)
    assert first_fail is None and canned.calls[-1][0] == round(P.SEARCH_TOP_DB, 2) == 3.6
    assert ml.highest_from(None) == P.FORMAT_HIGHEST_DB == 3.1


def test_measure_levels_confirm_uses_the_confirming_seeds_lowers_on_a_void_and_rounds(mods, monkeypatch):
    ml = mods["measure_levels"]
    prof = P.profile(*CHEAP)
    canned = _CannedRuns(lambda db, s: db >= 3.1 and s == P.RUNS + 5)    # one confirming seed void at 3.1 only
    monkeypatch.setattr(ml, "runs", canned)
    c = ml.confirm(prof, 3.1)
    confirming, own = list(range(P.RUNS + 1, P.RUNS + 1 + P.CONFIRM_RUNS)), list(range(1, P.RUNS + 1))
    # the void level is a failing level: the highest level is taken again MARGIN_DB under it, not a step under it
    assert [(c0[0], c0[1]) for c0 in canned.calls] == [(3.1, confirming), (3.1, own), (2.7, confirming), (2.7, own)]
    assert c["highest_db_sacd"] == 2.7 and c["first_fail_db"] == 3.1
    assert [(lw["db"], lw["voids"]) for lw in c["lowered"]] == [(3.1, 1)]
    assert c["confirm"]["voids"] == 0 and c["confirm"]["maxState"] == _CannedRuns.LARGEST
    assert c["max_state"] == 12345.7                                       # to 6 figures
    n = P.CONFIRM_RUNS + P.RUNS                                            # the rates over every confirming run's seconds
    run_s = _run_seconds(prof)                                             # RUN_S and both fades
    assert c["overloads_per_s"] == round(n / (n * run_s), 3) == 0.099
    assert c["later_clips_per_s"] == round(2 * n / (n * run_s), 3) == 0.198


def test_measure_levels_measure_puts_search_confirmation_and_the_rendered_figures_together(mods, monkeypatch):
    ml = mods["measure_levels"]
    canned = _CannedRuns(lambda db, s: db >= 3.4 and s == 3)
    monkeypatch.setattr(ml, "runs", canned)
    seen = {}

    def snr_db(name, rate):
        seen["watch"] = P.profile(name, rate).max_state                     # the watch's base while it renders
        seen["limit"] = P.profile(name, rate).highest_db_sacd
        return 97.4, [97.3, 97.4, 97.5]

    def one_second(name, rate, level):
        seen["level"] = level
        return {"overloads": 2, "void": None, "watch": {"ok": True}, "clips": []}

    monkeypatch.setattr(ml, "snr_db", snr_db)
    monkeypatch.setattr(ml, "one_second", one_second)
    m = ml.measure(*CHEAP)
    assert m["first_fail_db"] == 3.4 and m["highest_db_sacd"] == ml.highest_from(3.4) == 3.0 and m["lowered"] == []
    assert seen == {"watch": _CannedRuns.LARGEST, "limit": 10.0, "level": 3.0}
    assert (m["max_state"], m["overloads_per_s"], m["later_clips_per_s"], m["snr_db"], m["overloads_1s"]) == \
        (12345.7, 0.099, 0.198, 97.4, 2)
    assert P.profile(*CHEAP).max_state == P.MEASURED[CHEAP]["max_state"]  # put back afterwards


def test_measure_levels_summary_and_check_read_the_kept_figures(mods, tmp_path, capsys):
    ml = mods["measure_levels"]
    import json
    m = dict(P.MEASURED[CHEAP])
    ml._file(tmp_path, *CHEAP).write_text(json.dumps(m), encoding="utf-8")
    assert ml.main(["--check", str(tmp_path), "high-level@2822400"]) == 0
    assert "high-level@2822400: as in MEASURED" in capsys.readouterr().out
    assert ml.main(["--summary", str(tmp_path), "high-level@2822400"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("MEASURED: ") and ml.literal(*CHEAP, m) in out and out.rstrip().endswith("}")
    # the literal is what profiles.py holds, word for word
    src = (Path(P.__file__)).read_text(encoding="utf-8")
    assert ml.literal(*CHEAP, m) in src
    ml._file(tmp_path, *CHEAP).write_text(json.dumps({**m, "max_state": m["max_state"] + 0.1}), encoding="utf-8")
    assert ml.main(["--check", str(tmp_path), "high-level@2822400"]) == 1
    assert f"DIFFERS: max_state {m['max_state'] + 0.1!r} against {m['max_state']!r}" in capsys.readouterr().out


def test_profile_checks_remakes_two_checks_and_their_finding(mods):
    pc = mods["profile_checks"]
    d = pc.run(*CHEAP, only=["3", "8", "cross"])            # check 3 in full, about 2 s; the cross-checks, under 1 s
    want = C.PROFILE_CHECKS[CHEAP]
    assert d["words"] == {"3": want["3"], "8": want["8"], "cross": want["cross"]} == \
        {"3": "failed", "8": "confirmed", "cross": "failed"}
    words, found = pc.tables({CHEAP: d})
    assert found == {(CHEAP, k): C.PROFILE_FINDINGS[(CHEAP, k)] for k in ("3", "cross")}
    assert words[CHEAP] == d["words"]
