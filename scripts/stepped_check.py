"""Stepped sweeps on the real QA403 (qa403.sweep), against the log sweep of 9 Nov 2026.

    python3 scripts/stepped_check.py [out_dir]

Needs a typed YES for the hookup: balanced stereo loopback, each output leg to the input leg of the same name.
Frequency sweep: the 31 ISO third-octave frequencies, 20 Hz - 20 kHz, 0 dBV at the device, both channels, input range
automatic, settling 0.05 dB, 32k per step: level, gain, phase against the generator (the analyzer's 46.30-frame delay
removed), THD, THD+N, harmonics; gain and phase compared with the log sweep at the same frequencies.
Level sweep: 1 kHz, -40 to 0 dBV in 2 dB steps, both channels, input range automatic. The analyzer is left at rest.
Saves results.json in out_dir (default: ~/timbrescope-checks/<date>_stepped_sweeps)."""
import json
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from qa403 import QA403, QA403Error                   # noqa: E402
from qa403 import sweep as S                          # noqa: E402

ISO = [20, 25, 31.5, 40, 50, 63, 80, 100, 125, 160, 200, 250, 315, 400, 500, 630, 800, 1000, 1250, 1600, 2000, 2500,
       3150, 4000, 5000, 6300, 8000, 10000, 12500, 16000, 20000]
REF = os.path.join("captures", "2026-11-09_balanced_stereo", "sweeps.npz")


def confirm(checks):
    print("Before the output is armed, confirm at the bench:")
    for k, c in enumerate(checks, 1):
        print(f"  {k}. {c}")
    try:
        return input("Type YES to confirm all of the above, anything else to stop: ").strip() == "YES"
    except EOFError:
        return False


def rows_of(res):
    out = []
    for st in res.steps:
        row = dict(set=st.set_value, f=st.freq_hz, level_set=st.level_dbv, input_range=st.input_range,
                   output_range=st.output_range, tries=st.tries, settled=st.settled, overloaded=st.overloaded)
        for c, r in st.readings.items():
            row[c] = dict(level=r.level_dbv, fundamental=r.fundamental_dbv, gain=r.gain_db, phase=r.phase_deg,
                          thd=r.thd_db if np.isfinite(r.thd_db) else None, thdn=r.thdn_db, snr=r.snr_db,
                          h2_h5=[round(v, 2) for _, v in r.harmonics_dbc[:4]])
        out.append(row)
    return out


def main() -> None:
    OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.expanduser(time.strftime("~/timbrescope-checks/%Y-%m-%d_stepped_sweeps"))
    os.makedirs(OUT, exist_ok=True)
    results = {"started": time.strftime("%Y-%m-%d %H:%M:%S"), "wiring": "balanced stereo loopback"}

    try:
        if not confirm(["Balanced stereo loopback: OUT L+ -> IN L+, OUT L- -> IN L-, OUT R+ -> IN R+, OUT R- -> IN R-",
                        "No terminators, nothing else connected to the analyzer",
                        "Nothing over ±40 V (peak, DC included) reaches the analyzer except through a divider rated for it"]):
            print("not confirmed: the output stays off")
            sys.exit(0)
        with QA403(sample_rate=48000, input_wiring="balanced") as qa:
            qa.arm(0.0, output="balanced")
            print("\n== stepped frequency sweep: 31 ISO third-octave points, 0 dBV, both channels, settling 0.05 dB")
            t0 = time.monotonic()
            fr = S.frequency_sweep(qa, ISO, 0.0, channels="LR", settle_db=0.05)
            t_fr = time.monotonic() - t0
            rows = rows_of(fr)
            for r in rows:
                th = lambda c: "     -" if r[c]["thd"] is None else f"{r[c]['thd']:6.1f}"
                print(f"  {r['f']:8.1f} Hz in {r['input_range']:+d} x{r['tries']}{'' if r['settled'] else ' UNSETTLED'}: " + "; ".join(
                    f"{c} gain {r[c]['gain']:+.4f} dB, phase {r[c]['phase']:+.3f} deg, THD {th(c)}, THD+N {r[c]['thdn']:.1f}" for c in "LR"))
            # against the 9 Nov log sweep at the same frequencies, both normalised at 1 kHz
            ref = np.load(REF)
            cmp_ = {}
            k1 = [i for i, r in enumerate(rows) if abs(r["set"] - 1000) < 1][0]
            for c in "LR":
                f_ref, g_ref, p_ref = ref[f"fr_f_{c}"], ref[f"fr_gain_{c}"], ref[f"fr_phase_{c}"]
                g1_ref = float(np.interp(1000, f_ref, g_ref))
                dg = [(r[c]["gain"] - rows[k1][c]["gain"]) - (float(np.interp(r["f"], f_ref, g_ref)) - g1_ref) for r in rows]
                dp = [r[c]["phase"] - float(np.interp(r["f"], f_ref, p_ref)) for r in rows]
                cmp_[c] = dict(gain_diff_max=float(np.max(np.abs(dg))), phase_diff_max=float(np.max(np.abs(dp))),
                               gain_diff=dg, phase_diff=dp)
                print(f"  IN {c} against the 9 Nov log sweep: gain within {cmp_[c]['gain_diff_max']:.4f} dB, phase within "
                      f"{cmp_[c]['phase_diff_max']:.3f} deg; phase {rows[0][c]['phase']:+.3f} deg at 20 Hz, "
                      f"{rows[k1][c]['phase']:+.3f} at 1 kHz, {rows[-1][c]['phase']:+.3f} at 20 kHz")
            print(f"  {len(rows)} steps in {t_fr:.1f} s, {sum(r['tries'] for r in rows)} acquisitions; unsettled: {fr.unsettled}")
            results["frequency_sweep"] = dict(rows=rows, seconds=t_fr, against_log_sweep=cmp_, stopped=fr.stopped)

            print("\n== stepped level sweep: 1 kHz, -40 to 0 dBV in 2 dB steps, both channels")
            t0 = time.monotonic()
            lv = S.level_sweep(qa, S.points(-40, 0, step=2, spacing="linear"), 1000.0, channels="LR")
            t_lv = time.monotonic() - t0
            rows = rows_of(lv)
            for r in rows:
                print(f"  {r['set']:+5.1f} dBV in {r['input_range']:+d}, out {r['output_range']:+d}: " + "; ".join(
                    f"{c} level {r[c]['level']:+.4f}, gain {r[c]['gain']:+.4f}, THD+N {r[c]['thdn']:.1f}" for c in "LR"))
            print(f"  {len(rows)} steps in {t_lv:.1f} s")
            results["level_sweep"] = dict(rows=rows, seconds=t_lv, stopped=lv.stopped)
            qa.disarm()
    except QA403Error as e:
        print(f"\nstopped: {e}")
        results["error"] = str(e)
    finally:
        with open(os.path.join(OUT, "results.json"), "w") as f:
            json.dump(results, f, indent=1, default=float)
        print(f"\nanalyzer at rest; saved to {OUT}/")


if __name__ == "__main__":
    main()
