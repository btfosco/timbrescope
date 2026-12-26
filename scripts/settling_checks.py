"""Two settling checks on a loopback, prompted by tonebench's QA403 measurements (reviewed 10 Nov 2026).

  attenuator  When the input range leaves +24 ... +42 dBV, does the attenuator release late and leave readings
              24 dB low for about a second? (tonebench measured 1.05 s on a 30 -> 0 dBV change.) The range is
              written, a tone starts at once, and its level is read in 50 ms windows against the time since the write.
  relock      After a sample-rate change, how long until THD+N settles? (tonebench: the QA403 re-locks its clock in
              20.3 ns steps for 15-30 s.) THD+N of a 1 kHz tone every 4 s for 50 s after each change.

A loopback is needed, and the hookup confirmed by a person (--by). Levels stay at or below 0 dBV at the device.

    python scripts/settling_checks.py --by "<who confirmed the hookup, and how>" --out captures/<folder> [attenuator|relock|both]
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
from qa403 import signals               # noqa: E402
from qa403.acquisitions import acquiring  # noqa: E402
from qa403.analyzer import QA403        # noqa: E402
from qa403.fake import FakeAnalyzer     # noqa: E402

TONE_DBV = -10.0
WIN_S = 0.05


def transport(args):
    """The real analyzer, or with --demo a simulated one wired as a balanced loopback (to try the script)."""
    return FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}) if args.demo else None


def window_levels(x: np.ndarray, fs: int, win_s: float = WIN_S) -> np.ndarray:
    """RMS level of each win_s window, dBV, with each window's own mean (the settling DC) taken out."""
    w = int(fs * win_s)
    n = len(x) // w
    blocks = x[: n * w].reshape(n, w)
    rms = np.sqrt(((blocks - blocks.mean(1, keepdims=True)) ** 2).mean(1))
    return 20 * np.log10(np.maximum(rms, 1e-12))


def attenuator(args, log) -> dict:
    cases = [("42 -> 6", 42, 6), ("42 -> 0 (via +6)", 42, 0), ("30 -> 18", 30, 18), ("12 -> 6 (no attenuator)", 12, 6)]
    fs, n = 48000, 131072
    out = {}
    with QA403(transport(args), sample_rate=fs, settle_s=0.0, input_wiring=args.wiring_in) as qa:
        qa.arm(0.0, output=args.wiring_out)
        for name, a, b in cases:
            qa.set_input_range(a)
            time.sleep(3.0)
            t_write = time.monotonic()
            qa.set_input_range(b)                         # into 0 dBV the driver goes via +6 dBV (100 ms there)
            with acquiring(again=False):                  # (timed from the change: over by a second one)
                rec = qa.record(n, tone_hz=1000.0, tone_dbv=TONE_DBV, channels="LR")
            t_start = time.monotonic() - rec.seconds      # when streaming began
            off = (t_start - t_write) + signals.lead_frames(fs) / fs   # write -> first analysed sample, seconds
            res = {}
            for ch, x in (("L", rec.left), ("R", rec.right)):
                lv = window_levels(x, fs)
                final = float(np.median(lv[-10:]))
                t = off + (np.arange(len(lv)) + 0.5) * WIN_S
                off_by = np.flatnonzero(np.abs(lv - final) > 0.1)
                settled = float(t[off_by[-1]] + WIN_S / 2) if len(off_by) else float(t[0] - WIN_S / 2)
                res[ch] = {"final_dbv": round(final, 3), "min_db": round(float(lv.min() - final), 2),
                           "min_at_s": round(float(t[int(np.argmin(lv))]), 3), "within_0p1db_from_s": round(settled, 3),
                           "windows_db": [round(float(v - final), 2) for v in lv]}
            out[name] = {"from_dbv": a, "to_dbv": b, "block_starts_s": round(off, 3), **res}
            if rec.losses:
                log(f"  {name}: part of the recording may be missing, so its times may be wrong")
            log(f"  {name:<24} block starts {off:.3f} s after the write. "
                + "; ".join(f"{ch}: final {res[ch]['final_dbv']:.2f} dBV, lowest {res[ch]['min_db']:+.2f} dB at "
                            f"{res[ch]['min_at_s']:.2f} s, within 0.1 dB from {res[ch]['within_0p1db_from_s']:.2f} s"
                            for ch in "LR"))
            log("      L, first 1.2 s (dB re final): " + " ".join(f"{v:+.1f}" for v in res["L"]["windows_db"][:24]))
    return out


def relock(args, log) -> dict:
    out = {}
    for fs in (96000, 192000, 48000):
        rows = []
        with QA403(transport(args), sample_rate=fs, input_wiring=args.wiring_in) as qa:
            t0 = time.monotonic()                         # connect has just written the rate (if it changed)
            changed = bool(getattr(qa, "rate_written", False))
            qa.arm(0.0, output=args.wiring_out)
            qa.set_input_range(6)
            log(f"  {fs // 1000} kHz (rate {'changed' if changed else 'already set'} at t = 0):")
            while time.monotonic() - t0 < args.seconds:
                t = time.monotonic() - t0
                with acquiring(again=False):
                    rec = qa.record(131072, tone_hz=1000.0, tone_dbv=0.0, channels="LR")
                r = {ch: M.analyse_tone(x, fs, rec.tone_hz, lo=20.0, hi=20000.0, window_name="hann")
                     for ch, x in (("L", rec.left), ("R", rec.right))}
                rows.append({"t_s": round(t, 1), **{ch: {"thdn_db": round(r[ch].thdn_db, 2), "thd_db": round(r[ch].thd_db, 2)}
                                                    for ch in "LR"}, **({"lost_frames": True} if rec.losses else {})})
                log(f"    t = {t:5.1f} s   THD+N {r['L'].thdn_db:7.2f} / {r['R'].thdn_db:7.2f} dB   "
                    f"THD {r['L'].thd_db:7.2f} / {r['R'].thd_db:7.2f} dB" + ("   (part of the recording may be missing)" if rec.losses else ""))
                time.sleep(max(0.0, 4.0 - (time.monotonic() - t0 - t)))
        out[str(fs)] = {"rate_changed": changed, "rows": rows}
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", nargs="?", default="both", choices=("attenuator", "relock", "both"))
    ap.add_argument("--by", required=True, help="who confirmed the loopback hookup, and how")
    ap.add_argument("--out", required=True, help="folder for summary.txt and results.json")
    ap.add_argument("--wiring-out", default="balanced", choices=("balanced", "unbalanced"))
    ap.add_argument("--wiring-in", default="balanced", choices=("balanced", "unbalanced"))
    ap.add_argument("--seconds", type=float, default=50.0, help="how long to follow each rate change (relock)")
    ap.add_argument("--demo", action="store_true", help="use a simulated analyzer, to try the script")
    args = ap.parse_args()
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    lines: list = []

    def log(s: str) -> None:
        print(s, flush=True)
        lines.append(s)

    log(f"Settling checks, {time.strftime('%Y-%m-%d %H:%M:%S')}. Hookup: {args.by}")
    log(f"Wiring: outputs {args.wiring_out}, inputs {args.wiring_in}.")
    results: dict = {"by": args.by, "wiring": {"out": args.wiring_out, "in": args.wiring_in}}
    try:
        if args.what in ("attenuator", "both"):
            log("Attenuator release: 1 kHz at -10 dBV on both channels, level in 50 ms windows after the range write.")
            results["attenuator"] = attenuator(args, log)
        if args.what in ("relock", "both"):
            log("Clock re-lock: THD+N of a 0 dBV 1 kHz tone (131072 points, Hann, 20 Hz-20 kHz) after each rate change.")
            results["relock"] = relock(args, log)
    finally:
        (out_dir / "summary.txt").write_text("\n".join(lines) + "\n")
        (out_dir / "results.json").write_text(json.dumps(results, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
