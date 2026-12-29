"""Intermodulation on the QA403 through the running app's API: SMPTE, DIN and CCIF at one level and against level, on a
loopback: the analyzer's own IMD, the floor a device's readings sit on.

Start the app first (python -m app --headless). It plays on both channels, never above 0 dBV at the device (a peak), so
it runs only with --by saying who confirmed the hookup at the bench, and how:

    python scripts/imd_check.py --by "Sam, at the bench: balanced stereo loopback" --out ~/timbrescope-checks/2026-11-10_imd_hw"""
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
    lines, data = [], []

    def say(t=""):
        print(t, flush=True)
        lines.append(t)

    proj = c.new_project("IMD check " + time.strftime("%d %b %H.%M"), location=a.location, dut="none")
    say(f"Project {Path(proj['path']).name}")
    c.set(analyzer={"rate": 48000}, path={"mode": "Balanced", "chan": "Both"})
    c.confirm_hookup(key=c.hookup()["key"], by=a.by)
    for std in ("SMPTE", "DIN", "CCIF"):
        for level in (-12.0, -1.0):
            c.set(imd={"std": std, "mode": "Single", "drive": "Generator", "level": level, "fft": 65536, "range": "Auto"})
            job = c.run("imd", wait=True, timeout=300)
            r = c.results("imd", graph=False)["results"]
            data.append({"std": std, "level": level, "results": r})
            say(f"\n{std} at {level:+.1f} dBV · {r['summary']} · {job['state']}")
            for row in c.readings("imd")["rows"]:
                say(f"    {row[0]:<34} {row[1]:>14} {row[2]:>14}")
    c.set(imd={"std": "SMPTE", "mode": "Sweep", "from": -40.0, "to": 0.0, "step": 4.0, "stopAt": "Off", "fft": 32768})
    job = c.run("imd", wait=True, timeout=600)
    r = c.results("imd", graph=False)["results"]
    data.append({"std": "SMPTE sweep", "results": r})
    say(f"\nSMPTE against level, -40 to 0 dBV · {r['summary']} · {job['state']}")
    for st in r["steps"]:
        say(f"    {st['dbv']:+6.1f} dBV · IMD " + " / ".join("below the noise" if st[ch]["imd"] is None else f"{st[ch]['imd']:.1f}"
                                                         for ch in "LR") + " dB · input +" + str(st["inputRange"]))
    c.set(imd={"mode": "Single", "level": -6.0, "fft": 65536})
    (out / "summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (out / "results.json").write_text(json.dumps(data, indent=1), encoding="utf-8")
    c.close_project()
    return 0


if __name__ == "__main__":
    sys.exit(main())
