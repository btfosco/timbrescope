#!/usr/bin/env python3
"""Hardware check of the qa403 driver against the tube-bench USB trial and QuantAsylum's application (9 Nov 2026).
    python3 scripts/hw_check.py [out_dir] [--silent]
Silent part (outputs off, no confirmation): register read-back, noise floors on 0, +6 and +42 dBV (IN R terminated).
Tone part (only after a typed YES): OUT L+ -> IN L+, 1 kHz at 0 dBV, input +6 dBV, 128k Hann: level, THD, THD+N, SNR.
--silent stops after the silent part. The analyzer is left at rest either way.
Saves printout.txt and results.json in out_dir (default: ~/timbrescope-checks/<date>_hw_check)."""
from __future__ import annotations

import datetime
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from qa403 import QA403, QA403Error  # noqa: E402
from qa403 import protocol as P  # noqa: E402
from qa403.measure import analyse_noise, analyse_tone  # noqa: E402

APP_FLOOR_R = {0: -116.8, 6: -113.2, 42: -77.3}
APP_TONE = dict(level_dbv=-0.019, thdn_db=-107.4, snr_db=108.3, thd_db=-119.5)
TRIAL_TONE = dict(level_dbv=-0.008, thdn_db=-107.5, snr_db=107.7, thd_db=-122.7)


class Tee:
    def __init__(self, *s):
        self.s = s

    def write(self, x):
        for s in self.s:
            s.write(x)
            s.flush()

    def flush(self):
        for s in self.s:
            s.flush()


def confirm(checks):
    print("\nBefore the output is armed, confirm at the bench:")
    for i, c in enumerate(checks, 1):
        print(f"  {i}. {c}")
    try:
        return input("Type YES to confirm all of the above, anything else to stop: ").strip() == "YES"
    except EOFError:
        return False


def main() -> None:
    args = sys.argv[1:]
    SILENT = "--silent" in args
    if SILENT:
        args.remove("--silent")
    OUT = args[0] if args else os.path.expanduser(f"~/timbrescope-checks/{datetime.date.today():%Y-%m-%d}_hw_check")
    os.makedirs(OUT, exist_ok=True)
    sys.stdout = Tee(sys.__stdout__, open(os.path.join(OUT, "printout.txt"), "a"))
    results: dict = {"started": f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S}"}

    def verdict(item, measured, expected, ok):
        results.setdefault("verdicts", []).append([item, expected, measured, "pass" if ok else "FAIL"])
        print(f"  [{'pass' if ok else 'FAIL'}] {item}: {measured} (expected {expected})")

    print(f"\n{results['started']}  qa403 hardware check{' (silent part only)' if SILENT else ''}")
    try:
        with QA403() as qa:
            info = qa.info
            print(f"  {info.manufacturer} {info.product}; configuration before open: "       # (the serial stays off the record)
                  f"{info.configuration_before}")
            results["device"] = {k: v for k, v in info.__dict__.items() if k != "serial"}
            print("\n== register read-back (published registers, documented read)")
            readback = {}
            for name, reg in (("input range", P.REG_INPUT_RANGE), ("output range", P.REG_OUTPUT_RANGE),
                              ("streaming", P.REG_STREAM), ("sample rate", P.REG_SAMPLE_RATE)):
                readback[name] = qa.transport.read_register(reg)
            print(f"  after connect (wrote input 7, output 0, streaming 0, rate 0): {readback}")
            qa.set_input_range(6)
            after = qa.transport.read_register(P.REG_INPUT_RANGE)
            print(f"  after setting the input to +6 dBV (index 1): input range reads {after}")
            results["readback"] = dict(after_connect=readback, input_after_set_6=after)
            print("\n== noise floors, outputs silent (IN R terminated)")
            results["floors"] = {}
            for rng in (0, 6, 42):
                qa.set_input_range(rng)
                rec = qa.record(32768)
                nl, nr = analyse_noise(rec.left, rec.fs), analyse_noise(rec.right, rec.fs)
                results["floors"][rng] = dict(left=nl.rms_dbv, right=nr.rms_dbv, right_a=nr.a_weighted_dbv,
                                              dc_left=nl.dc_v, dc_right=nr.dc_v, seconds=rec.seconds)
                print(f"  input {qa.input_range:+d} dBV: R {nr.rms_dbv:.1f} dBV ({nr.a_weighted_dbv:.1f} A), "
                      f"L {nl.rms_dbv:.1f} dBV; DC R {nr.dc_v * 1e3:+.2f} mV; {rec.seconds:.2f} s")
                verdict(f"floor R, +{rng} dBV range vs application {APP_FLOOR_R[rng]}", f"{nr.rms_dbv:.1f}",
                        f"{APP_FLOOR_R[rng]} +/-1.5", abs(nr.rms_dbv - APP_FLOOR_R[rng]) <= 1.5)
            if not SILENT:
                print("\n== 1 kHz 0 dBV loopback")
                if not confirm(["QA403 OUT L+ -> IN L+ with a BNC cable (single-ended)",
                                "50 ohm terminators on IN L-, IN R+ and IN R-; OUT L-, OUT R+ and OUT R- open",
                                "nothing else connected to the analyzer",
                                "Parallels is shut down, so the Mac has the analyzer"]):
                    print("  not confirmed: the output stays off")
                else:
                    qa.set_input_range(6)
                    qa.arm(0.0)
                    results["tone"] = []
                    for run in (1, 2):
                        rec = qa.record(131072, tone_hz=1000, tone_dbv=0.0)
                        r = analyse_tone(rec.left, rec.fs, rec.tone_hz)
                        row = dict(level_dbv=r.level_dbv, thd_db=r.thd_db, thdn_db=r.thdn_db, snr_db=r.snr_db,
                                   harmonics_dbc=r.harmonics_dbc[:4], seconds=rec.seconds, output_range=rec.output_range,
                                   overloaded=rec.overloaded, freq_hz=r.freq_hz)
                        results["tone"].append(row)
                        print(f"  run {run}: level {r.level_dbv:+.4f} dBV at {r.freq_hz:.3f} Hz; THD {r.thd_db:.1f} dB; "
                              f"THD+N {r.thdn_db:.1f} dB; SNR {r.snr_db:.1f} dB; output range {rec.output_range:+d} dBV; "
                              f"{rec.seconds:.2f} s; H2-H5 {[round(d, 1) for _, d in r.harmonics_dbc[:4]]} dBc")
                        verdict(f"run {run}: level vs the trial {TRIAL_TONE['level_dbv']}", f"{r.level_dbv:+.4f}",
                                "+/-0.01 dB", abs(r.level_dbv - TRIAL_TONE["level_dbv"]) <= 0.01)
                        # +/-2 dB: on 9 Nov the same loopback read -105.7 to -107.5 dB from run to run (broadband noise
                        # above 5 kHz up to 1 dB higher at times, and small spurs coming and going near 6.5-7 kHz)
                        verdict(f"run {run}: THD+N vs the application {APP_TONE['thdn_db']}", f"{r.thdn_db:.1f}",
                                "+/-2 dB", abs(r.thdn_db - APP_TONE["thdn_db"]) <= 2.0)
                        verdict(f"run {run}: THD vs the trial {TRIAL_TONE['thd_db']}", f"{r.thd_db:.1f}", "+/-1.5 dB",
                                abs(r.thd_db - TRIAL_TONE["thd_db"]) <= 1.5)
                    qa.disarm()
    except QA403Error as e:
        print(f"\nstopped: {e}")
        results["error"] = str(e)
    finally:
        with open(os.path.join(OUT, "results.json"), "w") as f:
            json.dump(results, f, indent=1, default=str)
        print(f"\nanalyzer at rest (input +42 dBV, output -12 dBV, streaming off); saved to {OUT}/")


if __name__ == "__main__":
    main()
