"""Remake the clip levels of dac/dsd/profiles.py's DESIGNS: each state's largest swing (`swing`) and its clip level
(`clip`), per profile.

A state's swing is the largest magnitude it reaches over SWING_RUNS runs of RUN_S seconds of the 1 kHz sine at the
profile's clip_from_db (dB SA-CD), with the profile's dither and its seeds dac.dsd.render.channel_seed(1..20, 0), the
clippers moved out of the way (their levels times OUT_OF_THE_WAY, so the swing is the loop's own). Its clip level is
the swing to 4 figures times the state's factor: LAST_CLIP_TIMES for the last integrator, EARLIER_CLIP_TIMES plus one
for each state after it for the others, to 4 figures.

    python scripts/dac_profiles/swings.py [NAME@RATE ...]          print each profile's swing and clip
    python scripts/dac_profiles/swings.py --check [NAME@RATE ...]  compare them with dac/dsd/profiles.py

Each profile runs 200 s of DSD through the probe. This takes about 5 s at DSD64, 10 s at DSD128 and 20 s at DSD256,
and two to three minutes for all twelve in one process; about one minute at DSD512 and two and a half at DSD1024. See the
README in this folder.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import profile_probe as probe  # noqa: E402  (puts the repository on the path)

probe.native_dir()
from dac.dsd import profiles as P                 # noqa: E402
from dac.dsd import render as R                   # noqa: E402

OUT_OF_THE_WAY = 1e4                               # the clippers' levels are multiplied by this while swings are taken


def factors(order: int) -> List[float]:
    """Each state's clip level over its swing: the last integrator clips first, near its swing."""
    f = [P.EARLIER_CLIP_TIMES + (order - 1 - i) for i in range(order)]
    f[-1] = P.LAST_CLIP_TIMES
    return f


def four(v: float) -> float:
    return float("%.4g" % v)


def clip_levels(swing: Sequence[float]) -> Tuple[float, ...]:
    """The clip levels from swings already to 4 figures (as DESIGNS holds them)."""
    return tuple(four(f * four(v)) for f, v in zip(factors(len(swing)), swing))


def swings(name: str, rate: int, runs: int = P.SWING_RUNS, seconds: float = P.RUN_S) -> Dict[str, object]:
    """The swings and clip levels of one profile, with how many runs any clipper touched (none, when they are out of
    the way as they should be)."""
    prof = P.to_measure(name, rate)
    level = P.design(name, rate).clip_from_db
    big = [c * OUT_OF_THE_WAY for c in prof.loop.clip]
    x, n = probe.sine_source(rate, level), int(seconds * rate)
    m = np.zeros(prof.order)
    touched = 0
    for s in range(1, runs + 1):
        r = probe.run_source(x, n, prof.loop, prof.dither.pp, R.channel_seed(s, 0), prof.early, clip=big)
        touched += int(r["first_i"] >= 0)
        m = np.maximum(m, r["smax"])
    sw = tuple(four(v) for v in m)
    return {"clipFromDb": level, "pp": prof.dither.pp, "swing": sw, "clip": clip_levels(sw), "runsClipped": touched}


def differences(key: Tuple[str, int], got: Dict[str, object]) -> List[str]:
    d = P.design(*key)
    out = []
    if tuple(got["swing"]) != tuple(float(v) for v in d.swing):
        out.append(f"swing {got['swing']} against {d.swing}")
    if tuple(got["clip"]) != tuple(d.clip):
        out.append(f"clip {got['clip']} against {d.clip}")
    if got["runsClipped"]:
        out.append(f"{got['runsClipped']} runs clipped with the clippers out of the way")
    return out


def main(argv: Sequence[str] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--check", action="store_true", help="compare with dac/dsd/profiles.py's DESIGNS")
    ap.add_argument("profiles", nargs="*", help="NAME@RATE (every profile when none)")
    a = ap.parse_args(argv)
    bad = 0
    for name, rate in probe.keys(a.profiles):
        got = swings(name, rate)
        if a.check:
            diff = differences((name, rate), got)
            bad += bool(diff)
            print(f"{name}@{rate}: " + ("as in DESIGNS" if not diff else "DIFFERS: " + "; ".join(diff)), flush=True)
        else:
            print(f'    ("{name}", {rate}): clip={got["clip"]!r},\n        swing={got["swing"]!r}, '
                  f'clip_from_db={got["clipFromDb"]!r}   # runs clipped: {got["runsClipped"]}', flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
