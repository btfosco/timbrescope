"""The analyses added on 10 Nov 2026, on the QA403 through the running app's API, on a loopback: harmonics from one log
sweep, a stepped frequency sweep's harmonic traces and normalised THD, noise density and the ITU-R 468 weighting.
On a loopback every reading is the analyzer's own: the floor a device's sits on.

Start the app first (python -m app --headless). It plays tones and sweeps at -6 dBV at the device, so it runs only with
--by saying who confirmed the hookup at the bench, and how:

    python scripts/analysis_check.py --by "Sam, at the bench: balanced stereo loopback" --out ~/timbrescope-checks/2026-11-10_analysis_hw"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.client import Client  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--by", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--location", default=None)
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    c = Client()
    lines, data = [], {}

    def say(t=""):
        print(t, flush=True)
        lines.append(t)

    def show(m, keys):
        for row in c.readings(m)["rows"]:
            if any(k in row[0] for k in keys):
                say(f"    {row[0]:<38} {row[1]:>16} {row[2]:>16}")

    c.new_project("Analysis check " + time.strftime("%d %b %H.%M"), location=a.location, dut="none")
    c.set(analyzer={"rate": 48000}, path={"mode": "Balanced", "chan": "Both"})
    c.confirm_hookup(key=c.hookup()["key"], by=a.by)

    c.set(fr={"method": "Chirp", "len": 262144, "level": -6.0, "drive": "Generator", "range": "Auto", "start": 10.0, "stop": 23000.0})
    job = c.run("fr", wait=True, timeout=600)
    r = c.results("fr", graph=True)["results"]
    data["fr"] = {"channels": r["channels"], "harm": r["graph"]["harm"]}
    say(f"\nLog sweep at -6 dBV · {r['summary']} · {job['state']}")
    show("fr", ("from the sweep", "  H2", "  H3"))

    c.set(tvf={"pts": "ISO", "fft": 32768, "settle": None, "level": -6.0, "drive": "Generator", "range": "Auto"})
    job = c.run("tvf", wait=True, timeout=900)
    r = c.results("tvf", graph=False)["results"]
    data["tvf"] = r["channels"]
    say(f"\nStepped frequency sweep at -6 dBV · {r['summary']} · {job['state']}")
    show("tvf", ("Worst THD", "normalised"))
    st = [s for s in r["steps"] if s["L"]][len(r["steps"]) // 2]
    say(f"    at {st['f']:.0f} Hz: H2..H5 {st['L']['h']} · H6+ {st['L']['h6p']} · noise {st['L']['noise']} dB")

    c.set(noise={"fft": 65536, "avg": 8, "range": 0, "weight": "None", "extGain": 0.0})
    job = c.run("noise", wait=True, timeout=300)
    r = c.results("noise", graph=False)["results"]
    data["noise"] = r["channels"]
    say(f"\nNoise, 0 dBV range, 8 averages · {r['summary']} · {job['state']}")
    for ch in "LR":
        d = r["channels"][ch]
        say(f"    {ch}: density {d['density']['at']} nV/rtHz · unweighted {d['unweighted']} · A {d['a']} · 468 {d['itu468']} dBV")
    c.set(fr={"len": 131072}, noise={"avg": 1, "fft": 32768})
    (out / "summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (out / "results.json").write_text(json.dumps(data, indent=1), encoding="utf-8")
    c.close_project()
    return 0


if __name__ == "__main__":
    sys.exit(main())
