#!/usr/bin/env python3
"""Loopback characterisation through the qa403 driver, for any wiring and both channels.
    python3 scripts/loopback_sweeps.py [out_dir] [--output unbalanced|balanced] [--input unbalanced|balanced]
                                       [--channels L|R|LR]
Stages: noise floors with the outputs silent (0, +6, +42 dBV); for a balanced output, a check that the inputs read
6.02 dB above one leg; a 1 kHz reference at 0 dBV with the meter filters, the channels compared; crosstalk each way
(two channels); frequency response (log sweep, gain and phase); THD+N against frequency; THD+N against level.
Levels are at the device (here the cables), never above 0 dBV. Asks for a typed YES before the output is armed.
Saves printout.txt, results.json and sweeps.npz in out_dir (default: ~/timbrescope-checks/<date>_loopback_sweeps).
Hookups: unbalanced, left: OUT L+ -> IN L+, terminators on IN L-, IN R+, IN R-.
         balanced, both:   OUT L+ -> IN L+, OUT L- -> IN L-, OUT R+ -> IN R+, OUT R- -> IN R-, no terminators."""
from __future__ import annotations

import datetime
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from qa403 import QA403, QA403Error, signals  # noqa: E402
from qa403.measure import analyse_noise, analyse_tone, frequency_response, spectrum  # noqa: E402

FREQS = [20, 31.5, 50, 80, 125, 200, 315, 500, 800, 1250, 2000, 3150, 5000, 8000, 10000]
LEVELS = list(range(-40, 1, 2))
FILTERS = (("20 Hz-20 kHz", {}), ("22 Hz-22 kHz", dict(lo=22, hi=22000)), ("A-weighted", dict(weighting="A")))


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


def finite(v):
    return None if v is None or not np.isfinite(v) else round(float(v), 3)


def chan(rec, c):
    return rec.left if c == "L" else rec.right


def main() -> None:
    args = sys.argv[1:]

    def opt(name, default, choices):
        if name in args:
            v = args.pop(args.index(name) + 1)
            args.remove(name)
            if v not in choices:
                raise SystemExit(f"{name} {v!r}: choose one of {choices}")
            return v
        return default

    OUTPUT = opt("--output", "unbalanced", ("unbalanced", "balanced"))
    INPUT = opt("--input", "unbalanced", ("unbalanced", "balanced"))
    CHANNELS = opt("--channels", "L", ("L", "R", "LR"))
    OUT = args[0] if args else os.path.expanduser(f"~/timbrescope-checks/{datetime.date.today():%Y-%m-%d}_loopback_sweeps")
    os.makedirs(OUT, exist_ok=True)
    CH = [c for c in "LR" if c in CHANNELS]
    sys.stdout = Tee(sys.__stdout__, open(os.path.join(OUT, "printout.txt"), "a"))
    results: dict = {"started": f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S}",
                     "wiring": dict(output=OUTPUT, input=INPUT, channels=CHANNELS)}
    arrays: dict = {}

    if OUTPUT == "balanced":
        checks = [f"OUT {c}+ -> IN {c}+ and OUT {c}- -> IN {c}- with BNC cables" for c in CH]
        checks += ["no terminators on those inputs", "nothing else connected to the analyzer", "Parallels is shut down"]
    else:
        checks = [f"OUT {c}+ -> IN {c}+ with a BNC cable, a 50 ohm terminator on IN {c}-" for c in CH]
        checks += ["terminators on the other inputs; nothing else connected", "Parallels is shut down"]
    print(f"\n{results['started']}  loopback sweeps: output {OUTPUT}, input {INPUT}, channels {CHANNELS}")
    print("\nBefore the output is armed, confirm at the bench:")
    for i, c in enumerate(checks, 1):
        print(f"  {i}. {c}")
    try:
        ok = input("Type YES to confirm all of the above, anything else to stop: ").strip() == "YES"
    except EOFError:
        ok = False
    if not ok:
        print("not confirmed: the output stays off")
        sys.exit(0)

    try:
        with QA403(input_wiring=INPUT) as qa:
            fs = qa.sample_rate

            print("\n== noise floors, outputs silent (inputs on the idle outputs)" if OUTPUT == "balanced"
                  else "\n== noise floors, outputs silent")
            results["floors"] = {}
            for rng in (0, 6, 42):
                qa.set_input_range(rng)
                rec = qa.record(32768)
                row = {}
                for c in "LR":
                    nz = analyse_noise(chan(rec, c), fs)
                    row[c] = dict(rms_dbv=nz.rms_dbv, a_dbv=nz.a_weighted_dbv, dc_v=nz.dc_v,
                                  lines=[(ln.freq_hz, round(ln.level_dbv, 1), round(ln.above_noise_db, 1)) for ln in nz.lines])
                results["floors"][rng] = row
                if rng == 0:
                    arrays["noise_left"], arrays["noise_right"] = rec.left.astype("f4"), rec.right.astype("f4")
                print(f"  input {'+' if rng else ''}{rng} dBV: L {row['L']['rms_dbv']:.1f} dBV ({row['L']['a_dbv']:.1f} A), "
                      f"R {row['R']['rms_dbv']:.1f} dBV ({row['R']['a_dbv']:.1f} A); DC L {row['L']['dc_v'] * 1e3:+.2f} "
                      f"R {row['R']['dc_v'] * 1e3:+.2f} mV; hum L {row['L']['lines']} R {row['R']['lines']}")

            qa.set_input_range(6)
            if OUTPUT == "balanced":
                print("\n== balanced is 6.02 dB above one leg: armed as if unbalanced, -6.02 dBV per leg")
                qa.arm(0.0, output="unbalanced")
                rec = qa.record(65536, tone_hz=1000, tone_dbv=-6.02, channels=CHANNELS)
                rel = {c: analyse_tone(chan(rec, c), fs, rec.tone_hz).level_dbv for c in CH}
                results["balanced_relation"] = dict(per_leg_dbv=-6.02, read_dbv=rel)
                print("  " + ", ".join(f"IN {c} reads {v:+.3f} dBV ({v + 6.02:+.3f} dB above the leg)" for c, v in rel.items()))
                qa.disarm()
            qa.arm(0.0, output=OUTPUT)

            print("\n== 1 kHz at 0 dBV at the device, 128k, with the meter filters")
            rec = qa.record(131072, tone_hz=1000, tone_dbv=0.0, channels=CHANNELS)
            ref = {}
            for c in CH:
                ref[c] = {}
                for name, kw in FILTERS:
                    r = analyse_tone(chan(rec, c), fs, rec.tone_hz, **kw)
                    ref[c][name] = dict(level_dbv=r.level_dbv, thd_db=r.thd_db, thdn_db=r.thdn_db, snr_db=r.snr_db,
                                        h2_h5_dbc=[round(d, 1) for _, d in r.harmonics_dbc[:4]])
                    print(f"  IN {c} {name:13s} level {r.level_dbv:+.4f} dBV, THD {r.thd_db:.1f} dB, THD+N {r.thdn_db:.1f} dB,"
                          f" SNR {r.snr_db:.1f} dB, H2-H5 {[round(d, 1) for _, d in r.harmonics_dbc[:4]]} dBc")
            results["reference"] = dict(filters=ref, tone_hz=rec.tone_hz, output_range=rec.output_range, seconds=rec.seconds)
            if len(CH) == 2:
                sl, sr = np.fft.rfft(rec.left * np.hanning(len(rec.left))), np.fft.rfft(rec.right * np.hanning(len(rec.right)))
                k0 = int(round(rec.tone_hz / (fs / len(rec.left))))
                ratio = sr[k0] / sl[k0]
                results["reference"]["r_vs_l"] = dict(db=float(20 * np.log10(abs(ratio))), deg=float(np.degrees(np.angle(ratio))))
                print(f"  IN R against IN L at 1 kHz: {20 * np.log10(abs(ratio)):+.4f} dB, {np.degrees(np.angle(ratio)):+.3f} deg")
            arrays["ref_left"], arrays["ref_right"] = rec.left.astype("f4"), rec.right.astype("f4")
            print(f"  output range {rec.output_range:+d} dBV per leg; {rec.seconds:.2f} s")

            if len(CH) == 2:
                print("\n== crosstalk, 1 kHz at 0 dBV on one channel, 128k")
                xt = {}
                for play, listen in (("L", "R"), ("R", "L")):
                    rec = qa.record(131072, tone_hz=1000, tone_dbv=0.0, channels=play)
                    sp, sq = spectrum(chan(rec, play), fs), spectrum(chan(rec, listen), fs)
                    k0 = int(round(rec.tone_hz / sp.bin_hz))
                    v = 20 * np.log10(sq.amp[k0 - 2:k0 + 3].max() / sp.amp[k0])
                    floor = float(np.median(20 * np.log10(sq.amp[k0 - 60:k0 - 10] / sp.amp[k0])))
                    xt[f"{play}->{listen}"] = dict(db=float(v), floor_db=floor)
                    print(f"  {play} into {listen}: {v:.1f} dB at 1 kHz (the bins around it: {floor:.1f} dB)")
                results["crosstalk"] = xt

            print("\n== frequency response, log sweep 10 Hz-23 kHz at 0 dBV, 128k")
            n = 131072
            full, block = signals.log_sweep(10, 23000, 0.0, fs, n)
            rec = qa.record_waveform(n, left=full if "L" in CHANNELS else None, right=full if "R" in CHANNELS else None)
            results["frequency_response"] = {}
            for c in CH:
                fr = frequency_response(block, chan(rec, c), fs, 10, 22000)
                g1k = float(np.interp(1000, fr.f, fr.gain_db))
                band = (fr.f >= 20) & (fr.f <= 20000)
                results["frequency_response"][c] = dict(delay_frames=fr.delay_frames, gain_1k_db=g1k,
                                                        flat_min_db=float(fr.gain_db[band].min() - g1k),
                                                        flat_max_db=float(fr.gain_db[band].max() - g1k),
                                                        phase_20_deg=float(np.interp(20, fr.f, fr.phase_deg)),
                                                        phase_20k_deg=float(np.interp(20000, fr.f, fr.phase_deg)))
                arrays[f"fr_f_{c}"], arrays[f"fr_gain_{c}"], arrays[f"fr_phase_{c}"] = fr.f, fr.gain_db, fr.phase_deg
                print(f"  IN {c}: gain at 1 kHz {g1k:+.4f} dB; 20 Hz-20 kHz within {fr.gain_db[band].min() - g1k:+.4f} / "
                      f"{fr.gain_db[band].max() - g1k:+.4f} dB; phase {np.interp(20, fr.f, fr.phase_deg):+.2f} deg at 20 Hz, "
                      f"{np.interp(20000, fr.f, fr.phase_deg):+.2f} deg at 20 kHz; delay {fr.delay_frames:.2f} frames")

            print("\n== THD+N against frequency, 0 dBV at the device, input +6 dBV, 32k")
            rows = []
            for f in FREQS:
                rec = qa.record(32768, tone_hz=f, tone_dbv=0.0, channels=CHANNELS)
                row = dict(f=rec.tone_hz)
                for c in CH:
                    r = analyse_tone(chan(rec, c), fs, rec.tone_hz)
                    row[c] = dict(level_dbv=r.level_dbv, thd_db=finite(r.thd_db), thdn_db=r.thdn_db)
                rows.append(row)
                print(f"  {rec.tone_hz:8.1f} Hz: " + "; ".join(
                    f"IN {c} THD {row[c]['thd_db'] if row[c]['thd_db'] is not None else float('nan'):7.1f}, "
                    f"THD+N {row[c]['thdn_db']:.1f} dB" for c in CH))
            results["thdn_vs_frequency"] = rows

            print("\n== THD+N against level, 1 kHz, input 0 dBV up to -6 dBV then +6 dBV, 32k")
            rows = []
            for lvl in LEVELS:
                qa.set_input_range(0 if lvl <= -6 else 6)
                rec = qa.record(32768, tone_hz=1000, tone_dbv=float(lvl), channels=CHANNELS)
                row = dict(set_dbv=lvl, input_range=rec.input_range, output_range=rec.output_range)
                for c in CH:
                    r = analyse_tone(chan(rec, c), fs, rec.tone_hz)
                    ra = analyse_tone(chan(rec, c), fs, rec.tone_hz, weighting="A")
                    row[c] = dict(level_dbv=r.level_dbv, thd_db=finite(r.thd_db), thdn_db=r.thdn_db, thdn_a_db=ra.thdn_db)
                rows.append(row)
                print(f"  {lvl:+4d} dBV (in {rec.input_range:+d}, out {rec.output_range:+d} per leg): " + "; ".join(
                    f"IN {c} level {row[c]['level_dbv']:+.3f}, THD+N {row[c]['thdn_db']:.1f} ({row[c]['thdn_a_db']:.1f} A)"
                    for c in CH))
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


if __name__ == "__main__":
    main()
