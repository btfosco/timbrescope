"""Setting the level at the device's output, on the QA403 through the running app's API: the probe, the generator it
sets, the trim, a target above the ceiling refused after the probe, a level sweep and both response sweeps in volts
out, and live mode probing then streaming. On a loopback the gain is 0 dB, so 0.5 V out must take -6.02 dBV in.

Start the app first (python -m app --headless). Tones play on both channels, never above 0 dBV at the device, so it
runs only with --by saying who confirmed the hookup at the bench, and how:

    python scripts/drive_check.py --by "Sam, at the bench: balanced stereo loopback" --out ~/timbrescope-checks/2026-11-10_drive_hw

Watts need a device with its load named, so they are tested on the simulator (tests/test_drive.py), not here."""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.client import Client  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--by", required=True, help="who confirmed the hookup at the bench, and how")
    ap.add_argument("--out", required=True)
    ap.add_argument("--location", default=None, help="where the check's project goes (default: the app's folder)")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    c = Client()
    lines, data, fails = [], {}, []

    def say(text=""):
        print(text, flush=True)
        lines.append(text)

    def check(ok, text):
        say(("  ok    " if ok else "  FAIL  ") + text)
        if not ok:
            fails.append(text)

    def run(m):
        t0 = time.monotonic()
        job = c.run(m, wait=True, timeout=900)
        return job, time.monotonic() - t0

    proj = c.new_project("Drive check " + time.strftime("%d %b %H.%M"), location=a.location, dut="none")
    say(f"Project {Path(proj['path']).name}")
    c.set(analyzer={"rate": 48000}, path={"mode": "Balanced", "chan": "Both"})
    st = c.status()
    say(f"Analyzer: {'demo' if st['demo'] else 'QA403'} at {st['rate']} Hz, firmware {st.get('firmware')}")
    c.confirm_hookup(key=c.hookup()["key"], by=a.by)
    db = lambda v: 20 * math.log10(v)          # noqa: E731

    say("\nLevel & distortion, 0.5 V out")
    c.set(thd={"wave": "Sine", "freq": 1000, "fft": 32768, "avg": 1, "range": "Auto", "xtalk": "Off",
               "drive": "Output volts", "outV": 0.5})
    job, dt = run("thd")
    r = c.results("thd", graph=False)["results"]
    d = r["drive"]
    data["thd"] = r
    say(f"  {dt:.1f} s · probe {d['probeDbv']:+.2f} dBV on +{d['probeRange']} · gain L {d['gainDb']['L']:+.4f} R "
        f"{d['gainDb']['R']:+.4f} dB · generator {d['generatorDbv']:+.4f} dBV · trim {d['trimDb']:+.3f} dB · "
        f"input +{r['inputRange']} · out L {r['channels']['L']['volts']:.5f} R {r['channels']['R']['volts']:.5f} V · "
        f"THD+N {r['channels']['L']['thdn']:.1f} / {r['channels']['R']['thdn']:.1f} dB")
    check(abs(d["generatorDbv"] - db(0.5)) < 0.05, "the generator is set within 0.05 dB of -6.02 dBV (a loopback's gain is 0)")
    check(max(abs(r["channels"][c_]["fundamental"] - db(0.5)) for c_ in "LR") < 0.02, "both outputs read 0.5 V within 0.02 dB")
    check(d["probeDbv"] <= db(0.5) - 40 + 0.01, "the probe stayed at least 40 dB under the target")

    say("\nLevel & distortion, 2 V out: above the ceiling, refused after the probe")
    c.set(thd={"outV": 2.0})
    job, dt = run("thd")
    say(f"  job {job['state']}: {job.get('error')}")
    check(job["state"] == "failed" and "ceiling" in (job.get("error") or ""), "refused, nothing louder than the probe played")

    say("\nStepped level sweep, 10 mV to 0.9 V out, 4 dB steps")
    c.set(tvl={"freq": 1000, "fft": 16384, "range": "Auto", "settle": None, "stopAt": "Off", "drive": "Output volts",
               "fromV": 0.01, "toV": 0.9, "step": 4})
    job, dt = run("tvl")
    r = c.results("tvl", graph=False)["results"]
    data["tvl"] = r
    errs = [abs(st_["L"]["fundamental"] - st_["target"]) for st_ in r["steps"]]
    say(f"  {dt:.1f} s · {r['summary']} · gain at the probe {r['drive']['gainDb']} · largest miss {max(errs):.4f} dB")
    for st_ in r["steps"]:
        say(f"    target {10 ** (st_['target'] / 20):8.4f} V · generator {st_['dbv']:+8.3f} dBV · out L {st_['L']['volts']:.5f} "
            f"R {st_['R']['volts']:.5f} V · THD+N {st_['L']['thdn']:6.1f} {st_['R']['thdn']:6.1f} dB · in +{st_['inputRange']}")
    check(max(errs) < 0.05, "every step lands within 0.05 dB of its target")
    check(r["channels"]["L"]["outAt"]["1"] is None, "a loopback never reaches 1 % THD+N")

    say("\nFrequency response, log sweep, 0.5 V out")
    c.set(fr={"method": "Chirp", "len": 131072, "range": "Auto", "drive": "Output volts", "outV": 0.5})
    job, dt = run("fr")
    r = c.results("fr", graph=False)["results"]
    data["fr"] = r
    say(f"  {dt:.1f} s · {r['summary']} · generator {r['drive']['generatorDbv']:+.4f} dBV · input +{r['inputRange']}")
    check(abs(r["drive"]["generatorDbv"] - db(0.5)) < 0.05 and abs(r["level"] - r["drive"]["generatorDbv"]) < 1e-6,
          "the sweep plays the generator level the probe set")

    say("\nStepped frequency sweep, 0.5 V out, 1 per octave")
    c.set(tvf={"pts": "1", "fft": 16384, "settle": None, "range": "Auto", "drive": "Output volts", "outV": 0.5})
    job, dt = run("tvf")
    r = c.results("tvf", graph=False)["results"]
    data["tvf"] = r
    lv = [st_["L"]["fundamental"] for st_ in r["steps"]]
    say(f"  {dt:.1f} s · {r['summary']} · output {min(lv):+.3f} to {max(lv):+.3f} dBV")
    check(max(abs(x - db(0.5)) for x in lv) < 0.05, "every tone is 0.5 V out within 0.05 dB")

    say("\nLive, 0.5 V out, then 0.25 V")
    c.set(thd={"outV": 0.5, "fft": 16384})
    c.live_start("thd")
    t0, got, probing = time.monotonic(), None, set()
    while time.monotonic() - t0 < 30 and got is None:
        lv_ = c.state(timeout=0.5).get("live") or {}
        if lv_.get("probing"):
            probing.add(lv_["probing"])
        got = c.live_latest(0)
    say(f"  probing: {sorted(probing)}")
    say(f"  first result after {time.monotonic() - t0:.1f} s: generator {got['drive']['generatorDbv']:+.4f} dBV, "
        f"out {got['channels']['L']['volts']:.5f} / {got['channels']['R']['volts']:.5f} V")
    check(abs(got["channels"]["L"]["fundamental"] - db(0.5)) < 0.03, "live streams at 0.5 V out")
    c.set(thd={"outV": 0.25})
    t0 = time.monotonic()
    while time.monotonic() - t0 < 30:
        x = c.live_latest(got["live"]["seq"])
        if x:
            got = x
            if got.get("drive") and got["drive"]["target"] == 0.25:
                break
        time.sleep(0.1)
    say(f"  after the change, {time.monotonic() - t0:.1f} s: generator {got['drive']['generatorDbv']:+.4f} dBV, "
        f"out {got['channels']['L']['volts']:.5f} V")
    check(abs(got["channels"]["L"]["fundamental"] - db(0.25)) < 0.03, "a new target probes again and streams at 0.25 V")
    c.live_stop()
    st = c.status()
    check(not st["armed"] and not st.get("outputOn"), "outputs silent and disarmed afterwards")

    c.set(thd={"drive": "Generator", "fft": 131072}, tvl={"drive": "Generator"}, fr={"drive": "Generator"},
          tvf={"drive": "Generator"})
    say(f"\n{'All checks passed' if not fails else str(len(fails)) + ' check(s) failed'}")
    (out / "summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (out / "results.json").write_text(json.dumps(data, indent=1), encoding="utf-8")
    c.close_project()
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
