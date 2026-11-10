#!/usr/bin/env python3
"""Loopback characterisation through the qa403 driver: a 1 kHz reference with the meter filters, frequency response
(log sweep, gain and phase), THD+N against frequency, THD+N against level.
    python3 scripts/loopback_sweeps.py [out_dir]
Hookup: OUT L+ -> IN L+, 50 ohm terminators on IN L-, IN R+ and IN R-. Levels up to 0 dBV only. Asks for a typed YES
before the output is armed. Saves printout.txt, results.json and sweeps.npz."""
from __future__ import annotations

import datetime
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from qa403 import QA403, QA403Error, signals  # noqa: E402
from qa403.measure import analyse_tone, frequency_response, spectrum  # noqa: E402

OUT = sys.argv[1] if len(sys.argv) > 1 else f"captures/{datetime.date.today():%Y-%m-%d}_loopback_sweeps"
os.makedirs(OUT, exist_ok=True)
FREQS = [20, 31.5, 50, 80, 125, 200, 315, 500, 800, 1250, 2000, 3150, 5000, 8000, 10000]
LEVELS = list(range(-40, 1, 2))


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


sys.stdout = Tee(sys.__stdout__, open(os.path.join(OUT, "printout.txt"), "a"))
results: dict = {"started": f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S}"}
arrays: dict = {}


def finite(v):
    return None if v is None or not np.isfinite(v) else round(float(v), 3)


print(f"\n{results['started']}  loopback sweeps through the qa403 driver")
print("\nBefore the output is armed, confirm at the bench:")
for i, c in enumerate(["QA403 OUT L+ -> IN L+ with a BNC cable (single-ended)",
                       "50 ohm terminators on IN L-, IN R+ and IN R-; OUT L-, OUT R+ and OUT R- open",
                       "nothing else connected to the analyzer", "Parallels is shut down"], 1):
    print(f"  {i}. {c}")
try:
    ok = input("Type YES to confirm all of the above, anything else to stop: ").strip() == "YES"
except EOFError:
    ok = False
if not ok:
    print("not confirmed: the output stays off")
    sys.exit(0)
try:
    with QA403() as qa:
        fs = qa.sample_rate
        qa.set_input_range(6)
        qa.arm(0.0)

        print("\n== 1 kHz at 0 dBV, 128k, with the meter filters")
        rec = qa.record(131072, tone_hz=1000, tone_dbv=0.0)
        ref = {}
        for name, kw in (("20 Hz-20 kHz", {}), ("22 Hz-22 kHz", dict(lo=22, hi=22000)), ("A-weighted", dict(weighting="A"))):
            r = analyse_tone(rec.left, fs, rec.tone_hz, **kw)
            ref[name] = dict(level_dbv=r.level_dbv, thd_db=r.thd_db, thdn_db=r.thdn_db, snr_db=r.snr_db)
            print(f"  {name:13s} level {r.level_dbv:+.4f} dBV, THD {r.thd_db:.1f} dB, THD+N {r.thdn_db:.1f} dB, SNR {r.snr_db:.1f} dB")
        sl, sr = spectrum(rec.left, fs), spectrum(rec.right, fs)
        k0 = int(round(rec.tone_hz / sl.bin_hz))
        xtalk = 20 * np.log10(sr.amp[k0 - 2:k0 + 3].max() / sl.amp[k0])
        print(f"  IN R at the tone frequency: {xtalk:.1f} dB relative to IN L (IN R terminated; the noise sets this)")
        results["reference"] = dict(filters=ref, tone_hz=rec.tone_hz, crosstalk_db=xtalk, seconds=rec.seconds)
        arrays["ref_left"], arrays["ref_right"] = rec.left.astype("f4"), rec.right.astype("f4")

        print("\n== frequency response, log sweep 10 Hz-23 kHz at 0 dBV, 128k")
        n = 131072
        full, block = signals.log_sweep(10, 23000, 0.0, fs, n)
        rec = qa.record_waveform(n, left=full)
        fr = frequency_response(block, rec.left, fs, 10, 22000)
        g1k = float(np.interp(1000, fr.f, fr.gain_db))
        for f in (10, 20, 100, 1000, 10000, 15000, 20000, 22000):
            if fr.f[0] <= f <= fr.f[-1]:
                print(f"  {f:>6} Hz: {np.interp(f, fr.f, fr.gain_db):+.3f} dB, {np.interp(f, fr.f, fr.phase_deg):+.2f} deg")
        band = (fr.f >= 20) & (fr.f <= 20000)
        print(f"  delay {fr.delay_frames} frames; 20 Hz-20 kHz within {fr.gain_db[band].min() - g1k:+.3f} / "
              f"{fr.gain_db[band].max() - g1k:+.3f} dB of 1 kHz")
        results["frequency_response"] = dict(delay_frames=fr.delay_frames, gain_1k_db=g1k,
                                             flat_min_db=float(fr.gain_db[band].min() - g1k),
                                             flat_max_db=float(fr.gain_db[band].max() - g1k))
        arrays.update(fr_f=fr.f, fr_gain=fr.gain_db, fr_phase=fr.phase_deg)

        print("\n== THD+N against frequency, 0 dBV, input +6 dBV, 32k")
        rows = []
        for f in FREQS:
            rec = qa.record(32768, tone_hz=f, tone_dbv=0.0)
            r = analyse_tone(rec.left, fs, rec.tone_hz)
            rows.append(dict(f=rec.tone_hz, level_dbv=r.level_dbv, thd_db=finite(r.thd_db), thdn_db=r.thdn_db))
            print(f"  {rec.tone_hz:8.1f} Hz: level {r.level_dbv:+.3f} dBV, THD {r.thd_db:7.1f} dB, THD+N {r.thdn_db:.1f} dB")
        results["thdn_vs_frequency"] = rows

        print("\n== THD+N against level, 1 kHz, input 0 dBV up to -6 dBV then +6 dBV, 32k")
        rows = []
        for lvl in LEVELS:
            qa.set_input_range(0 if lvl <= -6 else 6)
            rec = qa.record(32768, tone_hz=1000, tone_dbv=float(lvl))
            r = analyse_tone(rec.left, fs, rec.tone_hz)
            ra = analyse_tone(rec.left, fs, rec.tone_hz, weighting="A")
            rows.append(dict(set_dbv=lvl, level_dbv=r.level_dbv, thd_db=finite(r.thd_db), thdn_db=r.thdn_db,
                             thdn_a_db=ra.thdn_db, input_range=rec.input_range, output_range=rec.output_range))
            print(f"  {lvl:+4d} dBV (in {rec.input_range:+d}, out {rec.output_range:+d}): level {r.level_dbv:+.3f}, "
                  f"THD {r.thd_db:.1f}, THD+N {r.thdn_db:.1f} dB ({ra.thdn_db:.1f} A)")
        results["thdn_vs_level"] = rows
        qa.disarm()
except QA403Error as e:
    print(f"\nstopped: {e}")
    results["error"] = str(e)
finally:
    with open(os.path.join(OUT, "results.json"), "w") as f:
        json.dump(results, f, indent=1, default=float)
    np.savez_compressed(os.path.join(OUT, "sweeps.npz"), **arrays)
    print(f"\nanalyzer at rest; saved to {OUT}/")
