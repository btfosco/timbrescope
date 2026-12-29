"""Live (continuous) streaming on the real QA403, for Bench mode.

    python3 scripts/live_check.py [out_dir] [--silent] [--seconds S] [--rates 48000,96000,192000]

Silent part (outputs off, no confirmation): a live session at each rate with the outputs silent, input 0 dBV, 32k
blocks: blocks received against those expected, the effective sample rate against the wall clock (a lost chunk shows
as a shortfall), output-queue underruns, blocks dropped, and the noise floor and DC block by block. Ends at 48 kHz.
Tone part (only after a typed YES; balanced stereo loopback, each output leg to the input leg of the same name):
1 kHz at 0 dBV at the device on both channels, input +6 dBV, 48 kHz: every block's level, THD+N and phase against the
generator (a lost or repeated chunk would move the phase by half a cycle); then live changes: 2 kHz, then -10 dBV,
then the input to 0 dBV. The analyzer is left at rest either way.
Saves results.json in out_dir (default: ~/timbrescope-checks/<date>_live_check)."""
import json
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from qa403 import QA403, QA403Error                                  # noqa: E402
from qa403.measure import analyse_noise, analyse_tone               # noqa: E402
from qa403.sweep import LOOPBACK_DELAY_FRAMES, phase_against_generator   # noqa: E402

BLOCK = 32768


def confirm(checks):
    print("\nBefore the output is armed, confirm at the bench:")
    for k, c in enumerate(checks, 1):
        print(f"  {k}. {c}")
    try:
        return input("Type YES to confirm all of the above, anything else to stop: ").strip() == "YES"
    except EOFError:
        return False


def silent_run(rate, seconds):
    with QA403(sample_rate=rate) as qa:
        qa.set_input_range(0)
        rows, t_first, frames = [], None, 0
        with qa.live(block=BLOCK) as live:
            t0 = time.monotonic()
            while time.monotonic() - t0 < seconds:
                b = live.next_block(timeout=5)
                if b is None:
                    break
                if t_first is None:
                    t_first = b.at
                else:
                    frames += BLOCK
                nz = analyse_noise(b.left, rate), analyse_noise(b.right, rate)
                rows.append(dict(index=b.index, at=b.at, frame_start=b.frame_start, settled=b.settled,
                                 L_rms=nz[0].rms_dbv, R_rms=nz[1].rms_dbv, L_dc_mv=1000 * nz[0].dc_v, R_dc_mv=1000 * nz[1].dc_v,
                                 peak=b.adc_peak_fraction))
            t_last = rows[-1]["at"] if rows else None
        st = live.stats
        eff = frames / (t_last - t_first) if rows and t_last > t_first else float("nan")
        consecutive = all(r2["frame_start"] - r1["frame_start"] == BLOCK for r1, r2 in zip(rows, rows[1:])) and \
            all(r2["index"] - r1["index"] == 1 for r1, r2 in zip(rows, rows[1:]))
        out = dict(rate=rate, blocks=len(rows), expected=round(seconds * rate / BLOCK, 1), effective_rate=eff,
                   consecutive=consecutive, underruns=st.underruns, dropped=st.dropped, chunks=st.chunks, segments=st.segments,
                   L_rms=[round(r["L_rms"], 2) for r in rows], R_rms=[round(r["R_rms"], 2) for r in rows],
                   L_dc_mv=[round(r["L_dc_mv"], 3) for r in rows], R_dc_mv=[round(r["R_dc_mv"], 3) for r in rows])
        print(f"  {rate // 1000} kHz: {len(rows)} blocks in {seconds:.0f} s (expected about {out['expected']}), "
              f"effective rate {eff:.1f} Hz, consecutive {consecutive}, underruns {st.underruns}, dropped {st.dropped}")
        if rows:
            print(f"     noise 20 Hz-20 kHz: L {np.median(out['L_rms']):.1f} dBV (spread {np.ptp(out['L_rms']):.2f} dB), "
                  f"R {np.median(out['R_rms']):.1f} dBV (spread {np.ptp(out['R_rms']):.2f} dB); "
                  f"DC L {out['L_dc_mv'][0]:+.2f} -> {out['L_dc_mv'][-1]:+.2f} mV, R {out['R_dc_mv'][0]:+.2f} -> {out['R_dc_mv'][-1]:+.2f} mV")
        return out


def tone_run(seconds):
    rows = []
    marks = []
    delay = LOOPBACK_DELAY_FRAMES[48000]
    with QA403(sample_rate=48000) as qa:
        qa.set_input_range(6)
        qa.arm(0.0, output="balanced")
        with qa.live(block=BLOCK, tone_hz=1000, tone_dbv=0.0, channels="LR") as live:
            t0 = time.monotonic()
            plan = [(seconds * 0.4, "2 kHz", lambda: live.set_tone(2000, 0.0)),
                    (seconds * 0.6, "-10 dBV", lambda: live.set_tone(2000, -10.0)),
                    (seconds * 0.8, "input 0 dBV", lambda: live.set_input_range(0))]
            while time.monotonic() - t0 < seconds:
                if plan and time.monotonic() - t0 >= plan[0][0]:
                    name = plan[0][1]
                    plan.pop(0)[2]()
                    marks.append(name)
                    print(f"     change: {name}")
                b = live.next_block(timeout=5)
                if b is None:
                    break
                row = dict(index=b.index, segment=b.segment, settled=b.settled, f=b.tone_hz, dbv=b.tone_dbv,
                           input_range=b.input_range, output_range=b.output_range, overloaded=b.overloaded)
                if b.tone_hz is not None:
                    for c, x in (("L", b.left), ("R", b.right)):
                        r = analyse_tone(x, b.fs, b.tone_hz)
                        row[c] = dict(level=r.fundamental_dbv, thdn=r.thdn_db,
                                      phase=phase_against_generator(x, b.tone_hz, b.fs, b.frame_start, delay, b.tone_phase))
                rows.append(row)
                if "L" in row:
                    print(f"     block {b.index:3d} seg {b.segment} {'settled  ' if b.settled else 'unsettled'} "
                          f"{b.tone_hz:7.1f} Hz {b.tone_dbv:+5.1f} dBV in {b.input_range:+d}: "
                          + "; ".join(f"{c} {row[c]['level']:+.3f} dBV, THD+N {row[c]['thdn']:.1f}, phase {row[c]['phase']:+.3f} deg" for c in "LR"))
        st = live.stats
    settled = [r for r in rows if r["settled"] and "L" in r]
    by_tone = {}
    for r in settled:
        by_tone.setdefault((r["f"], r["dbv"], r["input_range"]), []).append(r)
    summary = []
    for (f, dbv, rng), rs in by_tone.items():
        for c in "LR":
            ph = [r[c]["phase"] for r in rs]
            lv = [r[c]["level"] for r in rs]
            summary.append(dict(f=f, dbv=dbv, input_range=rng, channel=c, blocks=len(rs), level_mean=float(np.mean(lv)),
                                level_spread=float(np.ptp(lv)), phase_mean=float(np.mean(ph)), phase_spread=float(np.ptp(ph)),
                                thdn_median=float(np.median([r[c]["thdn"] for r in rs]))))
    print("\n  per tone, settled blocks:")
    for s in summary:
        print(f"     {s['f']:7.1f} Hz {s['dbv']:+5.1f} dBV in {s['input_range']:+d}, {s['channel']}: {s['blocks']} blocks, level "
              f"{s['level_mean']:+.4f} dBV (spread {s['level_spread']:.4f}), phase {s['phase_mean']:+.3f} deg (spread "
              f"{s['phase_spread']:.3f}), THD+N {s['thdn_median']:.1f} dB")
    print(f"  underruns {st.underruns}, dropped {st.dropped}, segments {st.segments}, chunks {st.chunks}")
    return dict(rows=rows, summary=summary, marks=marks, underruns=st.underruns, dropped=st.dropped, segments=st.segments)


def main() -> None:
    args = sys.argv[1:]
    SILENT = "--silent" in args
    seconds = 10.0
    RATES = [48000]
    rest = []
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--silent":
            pass
        elif a == "--seconds":
            seconds = float(args[i + 1]); i += 1
        elif a == "--rates":
            RATES = [int(r) for r in args[i + 1].split(",")]; i += 1
        else:
            rest.append(a)
        i += 1
    OUT = rest[0] if rest else os.path.expanduser(time.strftime("~/timbrescope-checks/%Y-%m-%d_live_check"))
    os.makedirs(OUT, exist_ok=True)
    results = {"started": time.strftime("%Y-%m-%d %H:%M:%S"), "block": BLOCK, "seconds": seconds, "silent": {}, "tone": None}

    try:
        print(f"== live, silent: outputs off, input 0 dBV, {BLOCK // 1024}k blocks, {seconds:.0f} s per rate")
        for rate in RATES:
            results["silent"][str(rate)] = silent_run(rate, seconds)
        if RATES != [48000]:
            with QA403(sample_rate=48000):
                print("  back at 48 kHz")
        if not SILENT:
            if confirm(["Balanced stereo loopback: OUT L+ -> IN L+, OUT L- -> IN L-, OUT R+ -> IN R+, OUT R- -> IN R-",
                        "No terminators, nothing else connected to the analyzer",
                        "Nothing over ±40 V (peak, DC included) reaches the analyzer except through a divider rated for it"]):
                print(f"\n== live tone: 1 kHz at 0 dBV at the device, both channels, balanced, input +6 dBV, {seconds:.0f} s")
                results["tone"] = tone_run(seconds)
            else:
                print("  not confirmed: the output stays off")
    except QA403Error as e:
        print(f"\nstopped: {e}")
        results["error"] = str(e)
    finally:
        with open(os.path.join(OUT, "results.json"), "w") as f:
            json.dump(results, f, indent=1, default=float)
        print(f"\nanalyzer at rest; saved to {OUT}/")


if __name__ == "__main__":
    main()
