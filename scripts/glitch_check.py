"""The glitch catcher and the recorder on the QA403 through the running app's API, on a loopback: a clean loopback
must raise no glitch in a minute of live mode with a tone (1 kHz, -6 dBV) and a minute without, and a 5 s recording
must hold 5 s of the tone, continuous.

Start the app first (python -m app --headless). It plays a tone, so it runs only with --by saying who confirmed the
hookup at the bench, and how:

    python scripts/glitch_check.py --by "Sam, at the bench: balanced stereo loopback" --out ~/timbrescope-checks/2026-11-10_glitch_hw"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.client import Client  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--by", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--location", default=None)
    ap.add_argument("--seconds", type=float, default=60.0)
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    c = Client()
    lines, data = [], {}

    def say(t=""):
        print(t, flush=True)
        lines.append(t)

    proj = c.new_project("Glitch check " + time.strftime("%d %b %H.%M"), location=a.location, dut="none")
    c.set(analyzer={"rate": 48000}, path={"mode": "Balanced", "chan": "Both"})
    c.confirm_hookup(key=c.hookup()["key"], by=a.by)
    c.request("POST", "/api/v1/alerts/clear", {})
    c.set(thd={"wave": "Sine", "freq": 1000.0, "level": -6.0, "drive": "Generator", "fft": 65536, "avg": 1, "range": 0,
               "xtalk": "Off", "liveHop": "Faster"},
          noise={"fft": 65536, "avg": 1, "range": 0, "liveHop": "Faster"})
    for m in ("thd", "noise"):
        c.live_start(m)
        t0 = time.monotonic()
        rec = None
        while time.monotonic() - t0 < a.seconds:
            if m == "thd" and rec is None and time.monotonic() - t0 > 3:
                rec = c.live_record(5.0)
            time.sleep(0.5)
        st = c.state()
        lv = st.get("live") or {}
        c.live_stop()
        g = (st.get("alerts") or {}).get("glitch")
        data[m] = {"blocks": lv.get("blocks"), "dropped": lv.get("dropped"), "glitches": lv.get("glitches"), "alert": g,
                   "recording": lv.get("recording")}
        say(f"Live {m}, {a.seconds:.0f} s: {lv.get('blocks')} blocks, {lv.get('dropped')} dropped · glitches: "
            + (f"{g['count']}, last {g['where']}" if g else "none"))
    r = data["thd"]["recording"]
    if r and r.get("path"):
        raw = Path(r["path"]).read_bytes()
        x = np.frombuffer(raw[44:], dtype="<f4").reshape(-1, 2)
        step = np.abs(np.diff(x[:, 0])).max()
        expect = 2 * np.pi * 1000 / 48000 * np.abs(x[:, 0]).max()
        rms = 20 * np.log10(np.sqrt(np.mean(x[:, 0] ** 2)))
        rp, home = Path(r["path"]), Path(proj["path"]).parent    # kept from the project's folder: no home folder named
        data["thd"]["recording"] = dict(r, path=str(rp.relative_to(home)) if rp.is_relative_to(home) else rp.name)
        say(f"Recording: {len(x) / 48000:.2f} s, L {rms:.3f} dBV RMS, largest step {step * 1e3:.3f} mV "
            f"(a 1 kHz sine's steepest: {expect * 1e3:.3f} mV)")
    (out / "summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (out / "results.json").write_text(json.dumps(data, indent=1, default=str), encoding="utf-8")
    c.close_project()
    return 0


if __name__ == "__main__":
    sys.exit(main())
