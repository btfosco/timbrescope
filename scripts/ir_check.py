"""The log sweep's impulse and step responses and waterfall on the QA403 through the running app's API, on a loopback,
at 48 and 192 kHz: the analyzer's own step (against what a perfectly flat device reads through the same roll-off) and
how cleanly its response dies away.

Start the app first (python -m app --headless). It plays log sweeps at -6 dBV at the device:

    python scripts/ir_check.py --by "Sam, at the bench: balanced stereo loopback" --out captures/2026-11-10_ir_hw"""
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
    c.new_project("Impulse check " + time.strftime("%d %b %H.%M"), location=a.location, dut="none")
    c.set(path={"mode": "Balanced", "chan": "Both"})
    for rate in (48000, 192000):
        c.set(analyzer={"rate": rate})
        c.confirm_hookup(key=c.hookup()["key"], by=a.by)
        c.set(fr={"method": "Chirp", "len": 262144, "level": -6.0, "drive": "Generator", "range": "Auto",
                  "start": 10.0, "stop": 0.45 * rate})
        job = c.run("fr", wait=True, timeout=600)
        r = c.results("fr", graph=True)["results"]
        say(f"\n{rate // 1000} kHz · {r['summary']} · {job['state']}")
        for row in c.readings("fr")["rows"]:
            if any(k in row[0] for k in ("Step", "flat device", "Ringing", "−3 dB, high")):
                say(f"    {row[0]:<34} {row[1]:>14} {row[2]:>14}")
        csd = r["graph"]["csd"]["L"]
        tail = [max(v for v in s if v is not None) for s in csd["db"]]
        say("    waterfall, the loudest point of each slice (dB): " + ", ".join(f"{v:.0f}" for v in tail[::4]))
        data.append({"rate": rate, "channels": r["channels"], "stepRiseFloorUs": r["stepRiseFloorUs"], "csdPeaks": tail})
    c.set(analyzer={"rate": 48000}, fr={"stop": 23000.0, "len": 131072})
    (out / "summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (out / "results.json").write_text(json.dumps(data, indent=1), encoding="utf-8")
    c.close_project()
    return 0


if __name__ == "__main__":
    sys.exit(main())
