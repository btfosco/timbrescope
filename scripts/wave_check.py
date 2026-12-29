"""Square and triangle waves on the QA403 through the running app's API: what the analyzer's own loopback does to a
band-limited square (rise time, overshoot, tilt) and a triangle, at 48 and 192 kHz. On a loopback the readings are the
analyzer's own: the floor a device's readings sit on.

Start the app first (python -m app --headless). It plays on both channels, never above 2.83 V peak to peak (the 0 dBV
ceiling, a peak), so it runs only with --by saying who confirmed the hookup at the bench, and how:

    python scripts/wave_check.py --by "Sam, at the bench: balanced stereo loopback" --out ~/timbrescope-checks/2026-11-10_wave_hw"""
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
    ap.add_argument("--rates", default="48000,192000")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    c = Client()
    lines, data = [], []

    def say(t=""):
        print(t, flush=True)
        lines.append(t)

    proj = c.new_project("Wave check " + time.strftime("%d %b %H.%M"), location=a.location, dut="none")
    say(f"Project {Path(proj['path']).name}")
    c.set(path={"mode": "Balanced", "chan": "Both"})
    for rate in [int(x) for x in a.rates.split(",")]:
        c.set(analyzer={"rate": rate})
        c.confirm_hookup(key=c.hookup()["key"], by=a.by)
        top = rate * 0.05
        for shape, f, vpp in (("Square", 1000, 2.0), ("Square", 50, 2.0), ("Square", top, 2.0), ("Triangle", 1000, 2.0)):
            c.set(wave={"shape": shape, "freq": f, "vpp": vpp, "drive": "Generator", "fft": 131072 if f < 100 else 65536,
                        "avg": 4, "range": "Auto"})
            t0 = time.monotonic()
            job = c.run("wave", wait=True, timeout=600)
            if job["state"] != "done":
                say(f"{rate} {shape} {f}: {job['state']} {job.get('error')}")
                continue
            r = c.results("wave", graph=False)["results"]
            data.append({"rate": rate, "shape": shape, "f": f, "results": r})
            say(f"\n{rate // 1000} kHz · {r['summary']} · {time.monotonic() - t0:.1f} s · input +{r['inputRange']}")
            for row in c.readings("wave")["rows"]:
                say(f"    {row[0]:<30} {row[1]:>14} {row[2]:>14}")
    c.set(analyzer={"rate": 48000}, wave={"freq": 1000, "fft": 65536})
    (out / "summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (out / "results.json").write_text(json.dumps(data, indent=1), encoding="utf-8")
    c.close_project()
    return 0


if __name__ == "__main__":
    sys.exit(main())
