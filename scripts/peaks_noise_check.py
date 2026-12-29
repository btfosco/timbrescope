"""Spurs (on Level & distortion and Noise & hum) and the frequency response from noise, on the QA403 through the
running app's API, on a loopback: which peaks the analyzer itself shows besides the tone, and whether noise and the log
sweep agree, with the coherence that says how far to trust the noise.

Start the app first (python -m app --headless). It plays a tone, sweeps and noise at -6 dBV at the device (the noise's
peaks no higher than the tone's), so it runs only with --by saying who confirmed the hookup at the bench, and how:

    python scripts/peaks_noise_check.py --by "Sam, at the bench: balanced stereo loopback" --out ~/timbrescope-checks/2026-11-10_peaks_noise_hw"""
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
    lines, data = [], {}

    def say(t=""):
        print(t, flush=True)
        lines.append(t)

    def peaks(label, r):
        for ch in "LR":
            sp = r["channels"][ch].get("spurs") or []
            say(f"    {ch}: " + (", ".join(f"{p['hz']:.1f} Hz {p['dbv']:.1f} dBV +{p['above']:.0f} ({p['what']})" for p in sp[:6]) or "none"))
        data[label] = {ch: r["channels"][ch].get("spurs") for ch in "LR"}

    c.new_project("Peaks and noise check " + time.strftime("%d %b %H.%M"), location=a.location, dut="none")
    c.set(analyzer={"rate": 48000}, path={"mode": "Balanced", "chan": "Both"})
    c.confirm_hookup(key=c.hookup()["key"], by=a.by)

    c.set(thd={"wave": "Sine", "freq": 1000.0, "level": -6.0, "fft": 65536, "avg": 1, "range": "Auto", "drive": "Generator"})
    job = c.run("thd", wait=True, timeout=300)
    r = c.results("thd", graph=False)["results"]
    say(f"Level & distortion, 1 kHz at -6 dBV, 64k · {r['summary']} · {job['state']}")
    peaks("thd", r)

    c.set(noise={"fft": 65536, "avg": 8, "range": 0, "weight": "None"})
    job = c.run("noise", wait=True, timeout=300)
    r = c.results("noise", graph=False)["results"]
    say(f"\nNoise & hum, 0 dBV range, 64k x 8 · {r['summary']} · {job['state']}")
    peaks("noise", r)

    fr = {}
    for label, kv in (("sweep", {"method": "Chirp", "len": 262144}), ("pink", {"method": "Noise", "noise": "Pink", "nfft": 32768, "navg": 32}),
                      ("white", {"method": "Noise", "noise": "White", "nfft": 32768, "navg": 32})):
        c.set(fr=dict({"level": -6.0, "drive": "Generator", "range": "Auto", "start": 10.0, "stop": 23000.0, "smooth": "24",
                       "ref": "Generator", "loop": "Off"}, **kv))
        job = c.run("fr", wait=True, timeout=600)
        r = c.results("fr", graph=True)["results"]
        fr[label] = r
        say(f"\nFrequency response, {label} at -6 dBV · {r['summary']} · {job['state']}")
        for ch in "LR":
            d = r["channels"][ch]
            co = f" · coherence mean {d['cohMean']:.4f}, lowest {d['cohMin']:.4f} at {d['cohMinAt']:.0f} Hz" if d.get("cohMean") is not None else ""
            say(f"    {ch}: gain 1 kHz {d['gain1k']:+.4f} dB · flat {d['flatMin']:+.4f} / {d['flatMax']:+.4f} dB · phase 20k {d['phase20k']:+.2f}°{co}")
    # noise against the sweep, band by band from 20 Hz to 20 kHz
    for label in ("pink", "white"):
        for ch in "LR":
            a_, b_ = fr["sweep"]["graph"][ch], fr[label]["graph"][ch]
            pairs = [(f, g1, p1) for f, g1, p1 in zip(a_["f"], a_["gain"], a_["phase"]) if 20 <= f <= 20000]
            import numpy as np
            fb = np.array(b_["f"])
            dg = [abs(g1 - float(np.interp(np.log(f), np.log(fb), b_["gain"]))) for f, g1, _ in pairs]
            dp = [abs(p1 - float(np.interp(np.log(f), np.log(fb), b_["phase"]))) for f, _, p1 in pairs]
            say(f"    {label} against the sweep, {ch}: gain within {max(dg):.4f} dB, phase within {max(dp):.3f}° (20 Hz – 20 kHz)")
    data["fr"] = {k: {"channels": v["channels"], "graph": {ch: v["graph"][ch] for ch in "LR"}} for k, v in fr.items()}
    c.set(fr={"method": "Chirp", "len": 131072}, noise={"avg": 1, "fft": 32768})
    (out / "summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (out / "results.json").write_text(json.dumps(data, indent=1), encoding="utf-8")
    c.close_project()
    return 0


if __name__ == "__main__":
    sys.exit(main())
