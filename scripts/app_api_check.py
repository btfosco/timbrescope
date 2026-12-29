"""Drive the running app through its HTTP API on a loopback and record what it measures: the check to run
after a change to the app, the engine or the driver.

Start the app first (python -m app, or python -m app --headless). This script plays tones on both channels, never
above 0 dBV at the device, so it runs only with --by saying who confirmed the hookup at the bench, and how:

    python scripts/app_api_check.py --by "Sam, at the bench: balanced stereo loopback" --out ~/timbrescope-checks/2026-11-10_app_api_hw

What it does, in a new project (a loopback check, no device): Level & distortion three times plus at -20 dBV on the
automatic range, the window choice applied to the run on show, Noise & hum with the floors, the frequency response as a
log sweep and stepped, the stepped frequency and level sweeps, live mode (blocks, a level change, keep), a sequence with
its PDF and CSV report, a PNG of every view, and with --rates the response and distortion at 96 and 192 kHz. Writes
summary.txt, results.json and the PNGs to --out."""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.client import Client, ClientError  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--by", required=True, help="who confirmed the hookup at the bench, and how")
    ap.add_argument("--out", required=True, help="folder for summary.txt, results.json and the PNGs")
    ap.add_argument("--wiring", default="Balanced", choices=["Balanced", "Unbalanced"])
    ap.add_argument("--rates", action="store_true", help="also measure at 96 and 192 kHz")
    ap.add_argument("--quick", action="store_true", help="shorter sweeps (for a fast check)")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    c = Client()
    lines, data = [], {}

    def say(text=""):
        print(text, flush=True)
        lines.append(text)

    def run(m, label=None):
        t0 = time.monotonic()
        job = c.run(m, wait=True, timeout=900)
        dt = time.monotonic() - t0
        if job["state"] != "done":
            raise SystemExit(f"{m}: job {job['id']} {job['state']}: {job.get('error')}")
        res = c.results(m, graph=False)
        rd = c.readings(m)
        say(f"\n{label or m} · {job['runIds'][0]} · {dt:.1f} s · {res['results']['summary']}")
        for row in rd["rows"]:
            say(f"    {row[0]:<34} {row[1]:>16} {row[2]:>16}")
        for chk in rd["checks"]:
            say(f"    [{chk['level']}] {chk['text']}")
        if rd["verdict"]:
            v = rd["verdict"]
            say(f"    {'PASS' if v['pass'] else 'FAIL'}: {v['metric']} limit {v['limit']}")
        data.setdefault(m, []).append({"label": label or m, "runId": job["runIds"][0], "seconds": round(dt, 2), "results": res["results"]})
        return res["results"]

    def plot(m, view, name):
        try:
            c.plot(m, view=view, out=str(out / name), width=1400, height=600)
        except ClientError as e:
            say(f"    (no {view} plot: {e.message})")

    st = c.status()
    if not st["connected"]:
        st = c.connect(demo=False)
    say(f"Timbrescope API check · {time.strftime('%Y-%m-%d %H:%M')} · {'demo' if st['demo'] else 'QA403'} · {st['rate'] // 1000} kHz")
    proj = c.new_project(f"API check {time.strftime('%d %b %H.%M')}", dut="none", notes="scripts/app_api_check.py: " + a.by)
    home = Path(proj["path"]).parent

    def shown(p):
        """A path from the folder that holds the project, so the kept summary names no home or temporary folder
        (the program's own rule)."""
        return str(Path(p).relative_to(home)) if Path(p).is_relative_to(home) else Path(p).name

    c.set(path={"mode": a.wiring, "chan": "Both"}, analyzer={"rate": 48000, "idle": "Off"},
          thd={"wave": "Sine", "freq": 1000, "level": 0, "range": 6, "fft": 131072, "avg": 1, "xtalk": "On", "win": "Hann", "band": "20-20k", "weight": "None"},
          noise={"range": 0, "fft": 32768, "avg": 1, "floors": "On", "weight": "None", "band": "20-20k"},
          fr={"method": "Chirp", "start": 10, "stop": 23000, "level": 0, "range": 6, "len": 131072, "smooth": "24", "ref": "Generator", "norm": "1 kHz"},
          tvf={"start": 20, "stop": 20000, "pts": "3" if a.quick else "ISO3", "level": 0, "range": "Auto", "settle": 0.05, "fft": 32768},
          tvl={"freq": 1000, "from": -40, "to": 0, "step": 5 if a.quick else 2, "range": "Auto", "settle": None, "fft": 32768, "stopAt": "Off"})
    h = c.confirm_hookup(key=c.hookup()["key"], by=a.by)
    say(f"Hookup confirmed by: {h['confirmedBy']}")
    for chk in h["checks"]:
        say("  - " + chk)

    # Level & distortion
    for i in range(3):
        r = run("thd", f"Level & distortion, 1 kHz 0 dBV, +6 dBV range, 128k, run {i + 1}")
    plot("thd", "spectrum", "thd_spectrum.png")
    plot("thd", "waveform", "thd_waveform.png")
    say("\n  The run on show, analysed again with each window (no new acquisition):")
    for w in ("Hann", "Blackman-Harris", "Flat top", "Rectangle"):
        c.set(thd={"win": w})
        rr = c.results("thd", graph=False)["results"]
        say(f"    {w:<16} level L {rr['channels']['L']['level']:+.4f} dBV · THD+N {rr['channels']['L']['thdn']:.1f} / {rr['channels']['R']['thdn']:.1f} dB · THD {rr['channels']['L']['thd']:.1f} dB")
    c.set(thd={"win": "Hann", "level": -20, "range": "Auto"})
    r = run("thd", "Level & distortion at -20 dBV, automatic range")
    say(f"    input range picked: {r['inputRange']} dBV")
    c.set(thd={"level": 0, "range": 6})

    # Noise & hum
    run("noise", "Noise & hum, 0 dBV range, floors on +6 and +42")
    plot("noise", "spectrum", "noise_spectrum.png")

    # Frequency response
    chirp = run("fr", "Frequency response, log sweep 10 Hz - 23 kHz at 0 dBV")
    for v in ("gain", "phase", "gd"):
        plot("fr", v, f"fr_{v}.png")
    c.set(fr={"method": "Stepped", "ppo": "ISO3" if not a.quick else "3", "dwell": 0})
    stepped = run("fr", "Frequency response, stepped")
    plot("fr", "gain", "fr_stepped_gain.png")
    c.set(fr={"method": "Chirp"})

    # Stepped sweeps
    tvf = run("tvf", "Stepped frequency sweep at 0 dBV, settling 0.05 dB")
    for v in ("thdn", "phase", "gain"):
        plot("tvf", v, f"tvf_{v}.png")
    tvl = run("tvl", "Stepped level sweep, 1 kHz")
    for v in ("thdn", "output", "gain"):
        plot("tvl", v, f"tvl_{v}.png")

    # Live
    c.set(thd={"fft": 16384, "avg": 4})
    c.live_start("thd")
    seen, t0 = [], time.monotonic()
    while len(seen) < 12 and time.monotonic() - t0 < 30:
        got = c.live_latest(seen[-1]["live"]["seq"] if seen else 0)
        if got:
            seen.append(got)
        time.sleep(0.05)
    c.set(thd={"level": -6})
    t1 = time.monotonic()
    after = None
    while time.monotonic() - t1 < 15:
        got = c.live_latest(seen[-1]["live"]["seq"])
        if got:
            seen.append(got)
            if got["tone"] and abs(got["tone"]["dbv"] + 6) < 1e-6 and got["live"]["averaged"] == got["live"]["of"]:
                after = got
                break
        time.sleep(0.05)
    kept = c.live_keep()
    lv = c.state()["live"]
    c.live_stop()
    ph = [s["channels"]["L"]["phase"] for s in seen[:8] if s["channels"]["L"]["phase"] is not None]
    say(f"\nLive, 1 kHz, 16k blocks averaged 4: {len(seen)} results in {time.monotonic() - t0:.1f} s · blocks {lv['blocks']}, dropped {lv['dropped']}, underruns {lv['underruns']}")
    if ph:
        say(f"    L phase against the generator over the first {len(ph)}: {min(ph):+.4f} to {max(ph):+.4f} deg")
    say(f"    before the change: L {seen[0]['channels']['L']['level']:+.4f} dBV, THD+N {seen[0]['channels']['L']['thdn']:.1f} dB")
    if after:
        say(f"    after -6 dBV: L {after['channels']['L']['level']:+.4f} dBV, R {after['channels']['R']['level']:+.4f} dBV, THD+N {after['channels']['L']['thdn']:.1f} dB")
    say(f"    saved as {kept['id']}; outputs after stop: {c.status()['outputOn']}, armed {c.status()['armed']}")
    c.set(thd={"fft": 131072, "avg": 1, "level": 0})
    data["live"] = {"results": len(seen), "stats": lv, "kept": kept["id"]}

    # Sequence and report
    t0 = time.monotonic()
    seq = c.sequence(["thd", "noise", "fr"], wait=True, timeout=900)
    say(f"\nSequence thd, noise, fr: {seq['state']} in {time.monotonic() - t0:.1f} s: " + "; ".join(
        f"{r['measurement']} {r['summary']} {'PASS' if r['verdict'] and r['verdict']['pass'] else 'FAIL' if r['verdict'] else ''}" for r in seq["results"]))
    rep = c.report("both")
    rep = dict(rep, dir=shown(rep["dir"]), files=[shown(f) for f in rep["files"]])
    say(f"    report: {len(rep['files'])} files in {rep['dir']}")
    data["report"] = rep

    # Stepped against swept
    fL, sL = chirp["channels"]["L"], stepped["channels"]["L"]
    f = lambda v, dp: "—" if v is None else f"{v:+.{dp}f}"          # noqa: E731
    say(f"\nStepped against the log sweep, left: gain at 1 kHz {f(sL['gain1k'], 4)} vs {f(fL['gain1k'], 4)} dB; "
        f"phase at 20 Hz {f(sL['phase20'], 3)} vs {f(fL['phase20'], 3)} deg; at 20 kHz {f(sL['phase20k'], 3)} vs {f(fL['phase20k'], 3)} deg "
        "(the stepped tones sit on FFT bins: the first is 20.5 Hz)")

    # Other rates
    if a.rates:
        for rate in (96000, 192000):
            c.set(analyzer={"rate": rate})
            st = c.status()
            say(f"\n== {rate // 1000} kHz ==")
            c.set(fr={"stop": min(23000, rate * 0.45)})
            r = run("fr", f"Frequency response, log sweep at {rate // 1000} kHz")
            say(f"    delay {r['channels']['L']['delayFrames']} / {r['channels']['R']['delayFrames']} frames")
            plot("fr", "gain", f"fr_gain_{rate // 1000}k.png")
            run("thd", f"Level & distortion at {rate // 1000} kHz")
            plot("thd", "spectrum", f"thd_spectrum_{rate // 1000}k.png")
        c.set(analyzer={"rate": 48000}, fr={"stop": 23000})
    c.revoke_hookup()
    say("\nHookup confirmation withdrawn; outputs off: " + str(c.status()["outputOn"] is None))
    (out / "summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (out / "results.json").write_text(json.dumps(data, indent=1, default=str), encoding="utf-8")
    print(f"\nWrote {out}/summary.txt, results.json and {len(list(out.glob('*.png')))} PNGs")
    return 0


if __name__ == "__main__":
    sys.exit(main())
