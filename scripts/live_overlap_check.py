"""Live updates, overlapped or not, on the QA403 through the running app's API, on a loopback: how often a reading
comes with a large FFT, and that the readings agree. A 1 kHz tone at -6 dBV plays on both channels while it runs.

Start the app first (python -m app --headless). It plays a tone, so it runs only with --by saying who confirmed the
hookup at the bench, and how:

    python scripts/live_overlap_check.py --by "Sam, at the bench: balanced stereo loopback" --out ~/timbrescope-checks/2026-11-10_live_hw"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.client import Client  # noqa: E402


def watch(c: Client, seconds: float) -> list:
    """(time, THD+N L, level L) for each new live reading, for `seconds`."""
    rows, seq, t0 = [], 0, time.monotonic()
    while time.monotonic() - t0 < seconds:
        got = c.live_latest(seq)
        if got:
            seq = got["live"]["seq"]
            ch = got["channels"]["L"]
            rows.append((time.monotonic() - t0, ch["thdn"], ch["level"]))
        time.sleep(0.05)
    return rows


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

    c.new_project("Live overlap check " + time.strftime("%d %b %H.%M"), location=a.location, dut="none")
    c.set(analyzer={"rate": 48000}, path={"mode": "Balanced", "chan": "Both"})
    c.confirm_hookup(key=c.hookup()["key"], by=a.by)
    for hop in ("Every block", "Faster"):
        c.set(thd={"wave": "Sine", "freq": 1000.0, "level": -6.0, "drive": "Generator", "fft": 262144, "avg": 1,
                   "range": 0, "xtalk": "Off", "liveHop": hop})
        c.live_start("thd")
        rows = watch(c, 25.0)
        c.live_stop()
        gaps = [b[0] - a_[0] for a_, b in zip(rows, rows[1:])]
        thdn = [r[1] for r in rows[1:]]
        lvl = [r[2] for r in rows[1:]]
        data[hop] = rows
        say(f"{hop}: {len(rows)} readings in 25 s · every {statistics.median(gaps):.2f} s (median)" if gaps else f"{hop}: {len(rows)} readings")
        if thdn:
            say(f"    THD+N L {statistics.median(thdn):.2f} dB (spread {max(thdn) - min(thdn):.2f}) · level {statistics.median(lvl):.4f} dBV")
    (out / "summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (out / "results.json").write_text(json.dumps(data, indent=1), encoding="utf-8")
    c.close_project()
    return 0


if __name__ == "__main__":
    sys.exit(main())
