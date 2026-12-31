"""Remake dac/dsd/checks.py's PROFILE_CHECKS and PROFILE_FINDINGS: the full forms of the eight checks and the
cross-checks (run_all(profile, quick=False)) on every DSD modulator profile, and what each word other than
"confirmed" rests on.

    python scripts/dac_profiles/profile_checks.py --out DIR [NAME@RATE ...]   run the full forms, one JSON per profile
    python scripts/dac_profiles/profile_checks.py --out DIR --measured DIR2 NAME@RATE ...
                                                                              the same on loops still to be measured,
                                                                              with measure_levels.py's files in DIR2
    python scripts/dac_profiles/profile_checks.py --summary DIR               print PROFILE_CHECKS and PROFILE_FINDINGS
    python scripts/dac_profiles/profile_checks.py --check DIR                 compare DIR's words and findings with them

A finding is the outcome's own detail, except for check 3, whose finding first names the harmonics of a low tone
(-20 dB SA-CD and under) that stood over the floor, the largest of them and the tones they were seen on, then gives
the detail. Where more was measured about a finding than the check itself reads (PROFILE_FINDINGS_MORE in checks.py), its
sentences follow the detail.

Run time: about 0.8 minutes per profile at DSD64 and DSD128, one at DSD256 and a little over two at DSD1024 (on the Linux
machine, 31 December 2026). Run one job per profile, with one core each. See the README in this folder.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import profile_probe as probe  # noqa: E402  (puts the repository on the path)

probe.native_dir()
from dac import text as X                         # noqa: E402
from dac.dsd import checks as C                   # noqa: E402
from dac.dsd import profiles as P                 # noqa: E402

LOW_TONE_DB = -20.0                                # check 3's finding names the harmonics seen at this level and under


def run(name: str, rate: int, only: Sequence[str] = None, measured: Dict[str, Any] = None) -> Dict[str, Any]:
    """run_all's full form on one profile, as JSON, with the seconds it took. `measured`: MEASURED's fields for a loop
    that is still to be measured."""
    t0 = time.time()
    d = C.to_json(C.run_all(P.to_measure(name, int(rate), measured), quick=False, only=only))
    d["seconds"] = round(time.time() - t0, 1)
    return d


def finding(outcome: Dict[str, Any], key: Tuple[str, int] = None) -> str:
    """What PROFILE_FINDINGS says for one outcome (as JSON) of the profile `key` whose word is not "confirmed"."""
    text = outcome["detail"]
    if outcome["key"] == "3":
        hs = [h for h in outcome["figures"]["harmonicsSeen"] if h["levelDbSacd"] <= LOW_TONE_DB]
        if hs:
            lo = min(h["levelDbSacd"] for h in hs)
            hi = max(h["levelDbSacd"] for h in hs)
            big = max(h["dbSacd"] for h in hs)
            orders = sorted({h["h"] for h in hs})
            text = (f"Harmonics {', '.join(str(h) for h in orders)} of a low tone stand over the floor "
                    f"(up to {big:.0f} dB SA-CD, tones from {lo:.0f} to {hi:.0f} dB SA-CD) and are larger "
                    f"there than at higher levels: {outcome['detail']}")
    more = C.PROFILE_FINDINGS_MORE.get((key, outcome["key"]))
    return X.minus(text if more is None else f"{text} {more}")


def tables(results: Dict[Tuple[str, int], Dict[str, Any]]) -> Tuple[Dict, Dict]:
    """PROFILE_CHECKS and PROFILE_FINDINGS from each profile's JSON."""
    words = {key: d["words"] for key, d in results.items()}
    found = {}
    for key, d in results.items():
        for o in d["outcomes"]:
            if o["word"] != "confirmed":
                found[(key, o["key"])] = finding(o, key)
    return words, found


def _file(out: Path, name: str, rate: int) -> Path:
    return out / f"checks_{name}@{rate}.json"


def main(argv: Sequence[str] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], epilog=__doc__.split("\n\n")[-1].strip())
    ap.add_argument("--out", type=Path, help="the folder each profile's result is written to, as JSON")
    ap.add_argument("--measured", type=Path, metavar="DIR", help="measure_levels.py's JSON files, for loops whose "
                    "figures are not in the program yet")
    ap.add_argument("--summary", type=Path, metavar="DIR", help="print the two tables from the JSON files in DIR")
    ap.add_argument("--check", type=Path, metavar="DIR", help="compare the JSON files in DIR with the two tables")
    ap.add_argument("profiles", nargs="*", help="NAME@RATE (every profile when none)")
    a = ap.parse_args(argv)
    keys = probe.keys(a.profiles)
    if a.summary or a.check:
        folder = a.summary or a.check
        results = {k: json.loads(_file(folder, *k).read_text(encoding="utf-8")) for k in keys}
        words, found = tables(results)
        if a.summary:
            print("PROFILE_CHECKS: Dict[Tuple[str, int], Dict[str, str]] = {")
            for k, w in words.items():
                print(f"    {k!r}: {{" + ", ".join(f"{kk!r}: {w[kk]!r}" for kk in C.KEYS) + "},")
            print("}")
            print("PROFILE_FINDINGS: Dict[Tuple[Tuple[str, int], str], str] = {")
            for (k, ck), text in found.items():
                print(f"    ({k!r}, {ck!r}): {text!r},")
            print("}")
            return 0
        bad: List[str] = []
        for k in keys:
            if words[k] != C.PROFILE_CHECKS[k]:
                bad.append(f"{k}: words {words[k]} against {C.PROFILE_CHECKS[k]}")
        want = {fk: t for fk, t in C.PROFILE_FINDINGS.items() if fk[0] in keys}
        for fk in sorted(set(found) | set(want)):
            if found.get(fk) != want.get(fk):
                bad.append(f"{fk}: finding {found.get(fk)!r} against {want.get(fk)!r}")
        print("\n".join(bad) if bad else "as in PROFILE_CHECKS and PROFILE_FINDINGS")
        return 1 if bad else 0
    if not a.out:
        ap.error("--out DIR is needed to run the checks")
    a.out.mkdir(parents=True, exist_ok=True)
    for name, rate in keys:
        m = None
        if (name, rate) in P.DESIGNS_TO_MEASURE:
            if not a.measured:
                ap.error(f"{name}@{rate} is not measured yet: --measured DIR is needed")
            m = json.loads((a.measured / f"measured_{name}@{rate}.json").read_text(encoding="utf-8"))
        d = run(name, rate, measured=m)
        _file(a.out, name, rate).write_text(json.dumps(d, indent=1), encoding="utf-8")
        print(name, rate, d["word"], d["words"], f"{d['seconds']:.0f} s", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
