"""Remake dac/dsd/profiles.py's MEASURED: each profile's highest level, the watch's base (max_state), its counts at
that level and its signal to noise, with the clippers and the dither as set.

The procedure (profiles.py's docstring, in full): a 1 kHz sine, as render() gives it to the modulator (faded in and
out, its level corrected from the stream: profile_probe.production_source), at levels from START_DB up in steps of
LEVEL_STEP_DB, RUNS seeds of RUN_S seconds at each (seeds dac.dsd.render.channel_seed(1..RUNS, 0)), through the
probe, which is the compiled loop's update bit for bit and stops a run at its first clip on an early state; a level
fails when any run is void. The highest level is the lowest failing level less MARGIN_DB, rounded down to 0.05 dB, at
most the format's +3.10 dB SA-CD (FORMAT_HIGHEST_DB). It is confirmed at that level on CONFIRM_RUNS more seeds and the
search's own; were one void, that level would be the lowest failing level, and the highest level would be taken
again from it by the same rule and confirmed again (first_fail_db is the lowest failing level of the search and the
confirmation together). From the confirming runs: max_state (the largest state, to 6 figures), overloads_per_s and
later_clips_per_s (clips on the states after the early ones). Then, through dac.dsd.render with the profile's level
limit lifted: snr_db, the in-band signal to noise of a 0 dB SA-CD sine's one-second stream (the mean of seeds 1, 2
and 3, to 0.1 dB), and overloads_1s, the overloads of the one-second stream at the highest level (seed 1).

    python scripts/dac_profiles/measure_levels.py [--out DIR] [NAME@RATE ...]   measure, print MEASURED's lines (and
                                                                                 keep each profile's JSON in DIR)
    python scripts/dac_profiles/measure_levels.py --summary DIR                  print MEASURED from DIR's JSON files
    python scripts/dac_profiles/measure_levels.py --check DIR                    compare DIR's figures with MEASURED

Run time: 5.5 to 14 minutes per profile at DSD64, 13.5 to 50 at DSD128 and 80 to 160 at DSD256 (24 November 2026, four
profiles side by side on a machine with other work). The time goes into the search: 20 runs of 10 s at each level.
Above DSD256 it took 0.9 to 2.3 hours per profile at DSD512 and 1.5 to 8 at DSD1024 (31 December 2026, on a Mac with other
work).
Each run needs a second run of the loop, which render() makes to read the level. Run one job per profile, with one
core each. See the README in this folder.
"""
from __future__ import annotations

import argparse
import contextlib
import dataclasses
import json
import math
import sys
import time
from pathlib import Path
from typing import Any, Dict, Iterator, List, Sequence, Tuple

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import profile_probe as probe  # noqa: E402  (puts the repository on the path)

probe.native_dir()
from dac import model as M                        # noqa: E402
from dac.dsd import profiles as P                 # noqa: E402
from dac.dsd import render as R                   # noqa: E402

START_DB = {"quiet": 0.0, "high-level": 2.0}        # where the search starts (dB SA-CD): well under where each fails
SNR_SEEDS = (1, 2, 3)
FIELDS = ("highest_db_sacd", "snr_db", "max_state", "overloads_per_s", "later_clips_per_s", "overloads_1s",
          "first_fail_db")


def runs(prof: P.Profile, db: float, seeds: Sequence[int], seconds: float, bits: bool = False) -> List[Dict[str, Any]]:
    """Each seed's run of the input render() gives the modulator (probe.production_source: faded in, level corrected),
    so the level is measured with the signal as used [design 5.5]. The runs' counts alone, not their bits (tens of
    gigabytes over the confirming seeds at DSD1024), unless `bits` asks for them."""
    out = []
    for s in seeds:
        x = probe.production_source(prof, db, seconds, s)
        out.append(probe.run_source(x, x.n, prof.loop, prof.dither.pp, R.channel_seed(s, 0), prof.early,
                                    keep_bits=bits))
    return out


def summary(rs: List[Dict[str, Any]], prof: P.Profile) -> Dict[str, Any]:
    e = prof.early
    return {"voids": sum(r["void_i"] >= 0 for r in rs),
            "firstStates": sorted({r["first_k"] + 1 for r in rs if r["first_i"] >= 0}),
            "laterClips": sum(sum(r["clips"][e:]) for r in rs), "overloads": sum(r["overloads"] for r in rs),
            "maxState": max(float(r["smax"].max()) for r in rs)}


def highest_from(first_fail_db: Any) -> float:
    """The highest level from the lowest failing level (None: none failed up to SEARCH_TOP_DB)."""
    if first_fail_db is None:
        return round(P.FORMAT_HIGHEST_DB, 2)
    return round(min(P.FORMAT_HIGHEST_DB, math.floor((first_fail_db - P.MARGIN_DB) / 0.05 + 1e-9) * 0.05), 2)


@contextlib.contextmanager
def lifted(name: str, rate: int, max_state: float) -> Iterator[None]:
    """The profile with its level limit lifted and the watch on max_state, while render() measures it. A loop still to be
    measured stands among the profiles, in this process, only as long."""
    key = (name, rate)
    was = P.PROFILES.get(key)
    P.PROFILES[key] = dataclasses.replace(P.to_measure(name, rate), highest_db_sacd=10.0, max_state=max_state)
    try:
        yield
    finally:
        if was is None:
            del P.PROFILES[key]
        else:
            P.PROFILES[key] = was


def snr_db(name: str, rate: int, seeds: Sequence[int] = SNR_SEEDS) -> Tuple[float, List[float]]:
    """The in-band signal to noise of a 0 dB SA-CD 1 kHz sine's one-second streams (call inside lifted())."""
    snrs = []
    for s in seeds:
        st = R.render(M.spec("sine", rate, bits=1, fmt="dsd", level=0.0, seed=s, profile=name), seconds=1.0)
        snrs.append(float(st.figures["toneDbSacd"] - st.figures["noiseDbSacd"]))
    return round(float(np.mean(snrs)), 1), snrs


def one_second(name: str, rate: int, level: float) -> Dict[str, Any]:
    """render()'s one-second stream at `level`, seed 1 (call inside lifted())."""
    st = R.render(M.spec("sine", rate, bits=1, fmt="dsd", level=level, seed=1, profile=name), seconds=1.0)
    return {"overloads": int(st.counts["overloads"]), "void": st.counts["void"], "watch": st.counts["watch"],
            "clips": st.counts["clips"]}


def search(prof: P.Profile, start_db: float) -> Tuple[Any, List[Dict[str, Any]]]:
    """The lowest failing level (None when none failed up to SEARCH_TOP_DB) and the log of the levels tried: from
    start_db up in steps of LEVEL_STEP_DB, RUNS seeds (1..RUNS) at each, stopping at the first level with a void run."""
    log, first_fail = [], None
    db = start_db
    while db <= P.SEARCH_TOP_DB + 1e-9:
        sm = summary(runs(prof, db, range(1, P.RUNS + 1), P.RUN_S), prof)
        sm["db"] = round(db, 2)
        log.append(sm)
        print(f"{prof.name}@{prof.rate}", json.dumps(sm), flush=True)
        if sm["voids"]:
            first_fail = round(db, 2)
            break
        db += P.LEVEL_STEP_DB
    return first_fail, log


def confirm(prof: P.Profile, level: float, first_fail: Any = None) -> Dict[str, Any]:
    """The level confirmed on CONFIRM_RUNS more seeds (RUNS+1..RUNS+CONFIRM_RUNS) and the search's own (1..RUNS).
    A level with a void run is a failing level: the highest level is taken again from the lowest failing level, the
    search's (`first_fail`) or this one (highest_from), and confirmed again, so it stays MARGIN_DB under every level
    that failed (dac.dsd.profiles.MEASURED_HOW). With the confirming runs' summary, the lowest failing level
    (first_fail_db), max_state (the largest state, to 6 figures) and the counts a second over all the confirming
    runs' seconds (each run's whole input, its fades in and out included)."""
    highest, lowered = level, []
    while True:
        conf = (runs(prof, highest, range(P.RUNS + 1, P.RUNS + 1 + P.CONFIRM_RUNS), P.RUN_S)
                + runs(prof, highest, range(1, P.RUNS + 1), P.RUN_S))
        cs = summary(conf, prof)
        if not cs["voids"]:
            break
        lowered.append({"db": highest, **cs})
        first_fail = highest if first_fail is None else min(first_fail, highest)
        highest = highest_from(first_fail)
    # the seconds the counts were taken over: each run's modulated samples, both fades with the RUN_S seconds of
    # steady signal [design 5.5 "Start and stop"]
    seconds = sum(r["done"] for r in conf) / prof.rate
    return {"highest_db_sacd": highest, "first_fail_db": first_fail, "confirm": cs, "lowered": lowered,
            "max_state": float("%.6g" % cs["maxState"]), "overloads_per_s": round(cs["overloads"] / seconds, 3),
            "later_clips_per_s": round(cs["laterClips"] / seconds, 3)}


def measure(name: str, rate: int) -> Dict[str, Any]:
    t0 = time.time()
    prof = P.to_measure(name, rate)
    if not all(math.isfinite(v) for v in prof.loop.clip):
        raise ValueError(f"{name}@{rate} has no clip levels yet: run swings.py and enter them first")
    first_fail, log = search(prof, START_DB[name])
    c = confirm(prof, highest_from(first_fail), first_fail)
    highest, first_fail = c["highest_db_sacd"], c["first_fail_db"]
    with lifted(name, rate, c["confirm"]["maxState"]):
        snr, snrs = snr_db(name, rate)
        canonical = one_second(name, rate, highest)
    return {"highest_db_sacd": highest, "snr_db": snr, "snrs": snrs, "max_state": c["max_state"],
            "overloads_per_s": c["overloads_per_s"], "later_clips_per_s": c["later_clips_per_s"],
            "overloads_1s": canonical["overloads"], "first_fail_db": first_fail, "lowered": c["lowered"],
            "confirm": c["confirm"], "canonical": canonical, "log": log, "seconds": round(time.time() - t0, 1)}


def literal(name: str, rate: int, m: Dict[str, Any]) -> str:
    """MEASURED's entry for one profile, as profiles.py writes it."""
    ff = "None" if m["first_fail_db"] is None else repr(m["first_fail_db"])
    return (f'    ("{name}", {rate}): {{"highest_db_sacd": {m["highest_db_sacd"]!r}, "snr_db": {m["snr_db"]!r}, '
            f'"max_state": {m["max_state"]!r},\n        "overloads_per_s": {m["overloads_per_s"]!r}, '
            f'"later_clips_per_s": {m["later_clips_per_s"]!r}, "overloads_1s": {m["overloads_1s"]!r}, '
            f'"first_fail_db": {ff}}},')


def differences(key: Tuple[str, int], m: Dict[str, Any]) -> List[str]:
    want = P.MEASURED[key]
    return [f"{f} {m[f]!r} against {want[f]!r}" for f in FIELDS if m[f] != want[f]]


def _file(out: Path, name: str, rate: int) -> Path:
    return out / f"measured_{name}@{rate}.json"


def main(argv: Sequence[str] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], epilog=__doc__.split("\n\n")[-1].strip())
    ap.add_argument("--out", type=Path, help="a folder to save each profile's figures in, as JSON")
    ap.add_argument("--summary", type=Path, metavar="DIR", help="print MEASURED from the JSON files in DIR")
    ap.add_argument("--check", type=Path, metavar="DIR", help="compare the JSON files in DIR with MEASURED")
    ap.add_argument("profiles", nargs="*", help="NAME@RATE (every profile when none)")
    a = ap.parse_args(argv)
    keys = probe.keys(a.profiles)
    if a.summary or a.check:
        folder = a.summary or a.check
        bad = 0
        if a.summary:
            print("MEASURED: Dict[Tuple[str, int], Dict[str, Any]] = {")
        for name, rate in keys:
            m = json.loads(_file(folder, name, rate).read_text(encoding="utf-8"))
            if a.summary:
                print(literal(name, rate, m))
            else:
                diff = differences((name, rate), m)
                bad += bool(diff)
                print(f"{name}@{rate}: " + ("as in MEASURED" if not diff else "DIFFERS: " + "; ".join(diff)))
        if a.summary:
            print("}")
        return 1 if bad else 0
    for name, rate in keys:
        m = measure(name, rate)
        if a.out:
            a.out.mkdir(parents=True, exist_ok=True)
            _file(a.out, name, rate).write_text(json.dumps(m, indent=1), encoding="utf-8")
        print(f"{name}@{rate} took {m['seconds']} s", flush=True)
        print(literal(name, rate, m), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
