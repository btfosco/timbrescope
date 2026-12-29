"""Crosstalk against frequency on the QA403 through the running app's API, on a loopback: the analyzer's own channel
separation, at 0 dBV and ISO 2/3-octave steps, with a 32k and a 128k FFT (a larger one reads further down).

Start the app first (python -m app --headless). It plays one channel at a time, never above 0 dBV at the device:

    python scripts/xtalk_check.py --by "Sam, at the bench: balanced stereo loopback" --out ~/timbrescope-checks/2026-11-10_xtalk_hw"""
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
    c.new_project("Crosstalk check " + time.strftime("%d %b %H.%M"), location=a.location, dut="none")
    c.set(analyzer={"rate": 48000}, path={"mode": "Balanced", "chan": "Both"})
    c.confirm_hookup(key=c.hookup()["key"], by=a.by)
    for fft in (32768, 131072):
        c.set(xtalk={"level": 0.0, "drive": "Generator", "pts": "ISO", "fft": fft, "range": "Auto"})
        job = c.run("xtalk", wait=True, timeout=900)
        r = c.results("xtalk", graph=False)["results"]
        data.append({"fft": fft, "results": r})
        say(f"\nFFT {fft} · {r['summary']} · {job['state']}")
        D = r["directions"]
        for i, f in enumerate(D["LR"]["f"]):
            cell = lambda d: (f"{D[d]['db'][i]:7.1f}" if D[d]["db"][i] is not None else f"<{D[d]['floor'][i]:6.0f}")  # noqa: E731
            say(f"    {f:9.1f} Hz   L→R {cell('LR')} dB   R→L {cell('RL')} dB")
    c.set(xtalk={"fft": 32768})
    (out / "summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (out / "results.json").write_text(json.dumps(data, indent=1), encoding="utf-8")
    c.close_project()
    return 0


if __name__ == "__main__":
    sys.exit(main())
