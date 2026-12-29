"""Does the LINK ping (the scratch register written and read back every 0.25 s) disturb a measurement when it runs
while samples stream? Register traffic during streaming has been reported to hang a QA403; QuantAsylum's application does it
(qa40x-rs's captures). On a loopback: a 22 s single acquisition with a tone, live mode with a tone and silent, each
with the pings counted and the recording checked for glitches (a lost or repeated sample shows as a phase step of the
tone), then a check that the analyzer still answers. What it found on 10 Nov 2026 is in docs/protocol.md, "Register
traffic during an acquisition".

    python scripts/link_checks.py --by "<who confirmed the loopback hookup, and how>" --out ~/timbrescope-checks/<folder>
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from qa403 import measure as M          # noqa: E402
from qa403.analyzer import QA403        # noqa: E402


def phase_steps(x: np.ndarray, fs: int, f: float, win_s: float = 0.005) -> float:
    """The largest jump of the tone's phase between consecutive windows, in degrees."""
    w = int(fs * win_s)
    t = np.arange(len(x)) / fs
    ph = [np.angle(np.sum(x[i:i + w] * np.exp(-2j * np.pi * f * t[i:i + w]))) for i in range(0, len(x) - w + 1, w)]
    return float(np.max(np.abs(np.diff(np.degrees(np.unwrap(ph)))))) if len(ph) > 2 else 0.0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--by", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--rate", type=int, default=48000, choices=(48000, 96000, 192000))
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    lines, res = [], {"by": args.by}

    def log(s):
        print(s, flush=True)
        lines.append(s)

    log(f"LINK ping during streaming, {time.strftime('%Y-%m-%d %H:%M:%S')}. Hookup: {args.by}")
    fs = args.rate
    log(f"Sample rate {fs // 1000} kHz (no wait for the clock: its re-lock steps are ~0.007 deg, a lost sample ~{360 * 1000 / fs:.2f} deg).")
    qa = QA403(sample_rate=fs, settle_s=0.3, relock_s=0.0, keepalive_s=0.25, input_wiring="balanced")
    pings = {"n": 0}
    real_ping = qa.transport.ping

    def counted():
        pings["n"] += 1
        return real_ping()
    qa.transport.ping = counted
    try:
        qa.connect()
        qa.arm(0.0, output="balanced")
        qa.set_input_range(6)
        # 1. a long single acquisition: pings from inside the transfer loop
        p0, t0 = pings["n"], time.monotonic()
        rec = qa.record(1048576 * fs // 48000, tone_hz=1000.0, tone_dbv=0.0, channels="LR")
        dt, n = time.monotonic() - t0, pings["n"] - p0
        r = {c: M.analyse_tone(x, fs, rec.tone_hz, max_harmonic=10) for c, x in (("L", rec.left), ("R", rec.right))}
        steps = {c: phase_steps(x, fs, rec.tone_hz) for c, x in (("L", rec.left), ("R", rec.right))}
        res["single"] = {"seconds": round(dt, 2), "pings": n, "thdn": {c: round(r[c].thdn_db, 2) for c in "LR"},
                         "level": {c: round(r[c].level_dbv, 4) for c in "LR"}, "max_phase_step_deg": steps,
                         "ping_in_streams_after": qa.transport.ping_in_streams}
        log(f"1. single {len(rec.left)}-frame acquisition, 0 dBV 1 kHz: {dt:.1f} s, {n} pings ({n / dt:.1f}/s); "
            f"THD+N {r['L'].thdn_db:.1f} / {r['R'].thdn_db:.1f} dB, level {r['L'].level_dbv:+.4f} / {r['R'].level_dbv:+.4f} dBV, "
            f"largest phase step {steps['L']:.4f} / {steps['R']:.4f} deg; pinging still on: {qa.transport.ping_in_streams}")
        # 2. live with a tone, then 3. live silent: pings from the keepalive thread while the stream runs
        for label, kw, secs in (("live, -6 dBV 1 kHz", {"tone_hz": 1000.0, "tone_dbv": -6.0, "channels": "LR"}, 30.0),
                                ("live, silent", {}, 20.0)):
            p0, t0, blocks, worst, thdn = pings["n"], time.monotonic(), 0, 0.0, []
            with qa.live(block=16384, **kw) as live:
                while time.monotonic() - t0 < secs:
                    b = live.next_block(timeout=5.0)
                    if b is None:
                        break
                    blocks += 1
                    if b.settled and b.tone_hz:
                        worst = max(worst, phase_steps(b.left, fs, b.tone_hz))
                        thdn.append(M.analyse_tone(b.left, fs, b.tone_hz, max_harmonic=10).thdn_db)
                stats = live.stats
            dt, n = time.monotonic() - t0, pings["n"] - p0
            entry = {"seconds": round(dt, 1), "pings": n, "blocks": blocks, "dropped": stats.dropped,
                     "underruns": stats.underruns, "max_phase_step_deg": round(worst, 4),
                     "thdn_range": [round(min(thdn), 2), round(max(thdn), 2)] if thdn else None,
                     "ping_in_streams_after": qa.transport.ping_in_streams}
            res[label] = entry
            log(f"{'2' if 'tone' in label or 'dBV' in label else '3'}. {label}: {dt:.0f} s, {n} pings ({n / dt:.1f}/s), {blocks} blocks, "
                f"dropped {stats.dropped}, underruns {stats.underruns}"
                + (f", THD+N {min(thdn):.1f} to {max(thdn):.1f} dB, largest phase step {worst:.4f} deg" if thdn else "")
                + f"; pinging still on: {qa.transport.ping_in_streams}")
        ok = qa.transport.ping()
        res["answers_after"] = ok
        log(f"4. the analyzer answers afterwards: {ok}; link error: {qa.link_error}")
    finally:
        qa.close()
        (out / "summary.txt").write_text("\n".join(lines) + "\n")
        (out / "results.json").write_text(json.dumps(res, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
