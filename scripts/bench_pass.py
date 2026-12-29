"""A bench pass of everything that had only run on the simulated analyzer: the measurements added after the first
bench checks (crosstalk, squares, every kind of intermodulation, maximum output, readings over time, switching
transients, the signal generator), live and repeat modes, several measurements run as one job, the higher sample rates, and
everything a run gives back afterwards (record, CSV, every view, the recording, a report, copies between projects). With
--raised it also takes a project's raised ceiling above 0 dBV, a step at a time, on the loopback.

Start the app first (python -m app --headless). It plays on both channels, so it runs only with --by saying who
confirmed the hookup at the bench, and how; the hookup must be a loopback (cables only):

    python scripts/bench_pass.py --by "Sam, at the bench: balanced stereo loopback" --out ~/timbrescope-checks/2026-11-11_bench_pass

Not here, because a loopback can't do them: output impedance and a recipe's steps into several loads (a device with loads),
common-mode rejection (the inputs rewired between passes), impedance (the jig). Writes summary.txt and results.json;
every expectation that didn't hold is listed at the end."""
from __future__ import annotations

import argparse
import json
import sys
import math
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import plots  # noqa: E402
from app.client import Client, ClientError  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--by", required=True, help="who confirmed the hookup at the bench, and how")
    ap.add_argument("--out", required=True)
    ap.add_argument("--wiring", default="Balanced", choices=("Balanced", "Unbalanced"))
    ap.add_argument("--raised", action="store_true", help="also take the ceiling above 0 dBV, a step at a time (loopback only)")
    ap.add_argument("--only", default="", help="sections to run, comma-separated: new,modes,rates,data,recipes,hum,compare,limits,hand,shape,oob,added,found,grown,raised (default: all but raised)")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    c = Client()
    lines, data, failed = [], {}, []
    want = set(filter(None, a.only.split(","))) or {"new", "modes", "rates", "data", "recipes", "hum", "compare", "limits", "hand", "shape", "oob", "added", "found", "grown"} | ({"raised"} if a.raised else set())

    def say(text=""):
        print(text, flush=True)
        lines.append(text)

    def expect(ok, text):
        say(f"    {'ok  ' if ok else 'NOT '} {text}")
        if not ok:
            failed.append(text)
        return ok

    def finish(job, label):
        """See a job through, answering what it stops to ask (nothing on a loopback changes: Continue)."""
        for _ in range(8):
            job = c.wait(job["id"], 900)
            if job["state"] != "waiting":
                break
            say(f"    asked: {job['prompt']['text'][:150]}")
            c.continue_job(job["id"], by="scripts/bench_pass.py: nothing to change on a loopback")
        if job["state"] != "done":
            failed.append(f"{label}: job {job['state']}: {job.get('error')}")
            say(f"\n{label} · NOT DONE: {job['state']}: {job.get('error')}")
            return None
        return job

    def run(m, label=None, quiet=False):
        label = label or m
        t0 = time.monotonic()
        try:
            job = c.run(m)
        except ClientError as e:
            failed.append(f"{label}: refused: {e.message}")
            say(f"\n{label} · REFUSED: {e.message}")
            return None
        job = finish(job, label)
        if job is None:
            return None
        dt = time.monotonic() - t0
        res = c.results(m, graph=False)
        rd = c.readings(m)
        say(f"\n{label} · {job['runIds'][-1]} · {dt:.1f} s · {res['results']['summary']}")
        if not quiet:
            for row in rd["rows"]:
                say(f"    {row[0]:<38} {row[1]:>18} {row[2]:>18}")
        for chk in rd["checks"]:
            say(f"    [{chk['level']}] {chk['text']}")
            if chk["level"] == "bad":
                failed.append(f"{label}: {chk['text']}")
        flags = next((r.get("flags") for r in c.runs() if r["id"] == job["runIds"][-1]), None)
        if flags:
            say(f"    suspect: {'; '.join(f['text'] for f in flags)}")
        data.setdefault(m, []).append({"label": label, "runId": job["runIds"][-1], "seconds": round(dt, 2), "results": res["results"]})
        return dict(res["results"], _run=job["runIds"][-1])

    def ch(res, key):
        return [(res["channels"].get(k) or {}).get(key) for k in "LR"]

    st = c.status()
    if not st["connected"]:
        st = c.connect(demo=False)
    say(f"Timbrescope bench pass · {time.strftime('%Y-%m-%d %H:%M')} · {'demo' if st['demo'] else 'QA403'} · sections: {', '.join(sorted(want))}")
    proj = c.new_project(f"Bench pass {time.strftime('%d %b %H.%M')}", dut="none", notes="scripts/bench_pass.py: " + a.by)
    c.set(path={"mode": a.wiring, "chan": "Both"}, analyzer={"rate": 48000, "idle": "Off"}, session={"ceiling": 0.0})
    h = c.confirm_hookup(key=c.hookup()["key"], by=a.by)
    say(f"Hookup confirmed by: {h['confirmedBy']}")
    for chk in h["checks"]:
        say("  - " + chk)

    # ------------------------------------------------------------------------------------------------ the newer measurements
    if "new" in want:
        say("\n== The measurements added after the first bench checks ==")
        c.set(xtalk={"pts": "1", "level": 0.0, "fft": 32768})
        r = run("xtalk", "Crosstalk, stepped, one point an octave, 0 dBV")
        c.set(xtalk={"method": "Sweep"})
        run("xtalk", "Crosstalk, swept", quiet=True)
        c.set(xtalk={"method": "Stepped"})

        c.set(wave={"shape": "Square", "freq": 1000.0, "vpp": 1.0, "fft": 65536, "avg": 4})
        run("wave", "Square, 1 kHz, 1 V peak to peak")
        c.set(wave={"shape": "Triangle"})
        run("wave", "Triangle, 1 kHz, 1 V peak to peak", quiet=True)
        c.set(wave={"shape": "Square"})

        c.set(imd={"std": "SMPTE", "mode": "Single", "level": -6.0, "fft": 65536, "sum": "Voltages", "ccifRef": "Both, RMS"})
        r = run("imd", "Intermodulation, SMPTE, -6 dBV")
        if r:
            say(f"    read against {r.get('reference')}; {r.get('summing')}")
            expect(all(v is None or v < -85 for v in ch(r, "imd")), f"SMPTE IMD under -85 dB on a loopback: {ch(r, 'imd')}, floors {ch(r, 'floor')}")
            c.set(imd={"sum": "Powers"})
            p = c.results("imd", graph=False)["results"]
            say(f"    the same recording, every product as a power: {ch(p, 'imd')} ({p.get('summing')})")
            c.set(imd={"sum": "Voltages"})
        for std in ("DIN", "CCIF"):
            c.set(imd={"std": std})
            r = run("imd", f"Intermodulation, {std}, -6 dBV", quiet=True)
            if r and std == "CCIF":
                for ref in ("Both, RMS", "Both tones", "One tone"):
                    c.set(imd={"ccifRef": ref})
                    p = c.results("imd", graph=False)["results"]
                    say(f"    against {p.get('reference')}: d2 {ch(p, 'd2')}, d3 {ch(p, 'd3')}, IMD {ch(p, 'imd')}, floor {ch(p, 'floor')}")
                c.set(imd={"ccifRef": "Both, RMS"})
        c.set(imd={"std": "Custom", "f1": 9000.0, "f2": 10000.0, "ratio": 1.0, "kind": "Difference", "maxOrder": 5})
        run("imd", "Intermodulation, your own pair 9 + 10 kHz, to the 5th order", quiet=True)
        c.set(imd={"std": "Multitone", "maxOrder": "Standard"})
        run("imd", "Multitone, 31 tones, -6 dBV peak")
        c.set(imd={"std": "NPR"})
        run("imd", "Noise power ratio, three notches")
        c.set(imd={"std": "SMPTE", "mode": "Sweep", "from": -30.0, "to": 0.0, "step": 6.0, "floor": "On"})
        run("imd", "SMPTE against level, -30 to 0 dBV", quiet=True)
        c.set(imd={"std": "CCIF", "mode": "Frequency", "fStart": 2000.0, "fStop": 20000.0, "fPts": "1", "level": -6.0})
        run("imd", "CCIF pair moved across frequency", quiet=True)
        c.set(imd={"std": "SMPTE", "mode": "Single"})

        c.set(maxout={"mode": "One frequency", "freq": 1000.0, "startLevel": -12.0, "top": 0.0, "target": 1, "fft": 16384})
        r = run("maxout", "Maximum output, 1 % THD+N: a loopback never gets there, the search ends at the ceiling")
        if r:
            top = max(s["dbv"] for s in r["steps"])
            expect(abs(top) < 1e-6, f"the search's highest level is the ceiling, 0 dBV: {top}")
            expect(not any((r["channels"].get(k) or {}).get("reached") for k in "LR"), "neither channel reached 1 %")
        c.set(maxout={"mode": "Burst"})
        run("maxout", "Maximum output with the burst after it", quiet=True)
        c.set(maxout={"mode": "Across frequency", "start": 100.0, "stop": 10000.0, "pts": "1"})
        run("maxout", "Maximum output across frequency", quiet=True)
        c.set(maxout={"mode": "One frequency"})

        c.set(trend={"signal": "Tone", "freq": 1000.0, "level": -10.0, "duration": 12.0, "fft": 32768})
        run("trend", "Readings over time, 1 kHz at -10 dBV for 12 s")
        c.set(trend={"signal": "Listen", "duration": 5.0})
        run("trend", "Readings over time, listening for 5 s", quiet=True)
        c.set(trend={"signal": "Tone"})

        c.set(pop={"duration": 5.0, "range": 42})
        run("pop", "Switching transients, listening for 5 s on +42 dBV (nothing is switched: the peak is the noise)")

        for sig, extra in (("Sine", {}), ("Square", {}), ("Triangle", {}), ("Sawtooth", {}), ("Two tones", {"f2": 7000.0, "ratio": 1.0}),
                           ("White noise", {}), ("Pink noise", {}), ("Burst", {"on": 10.0, "period": 100.0, "down": 20}),
                           ("AM", {"modHz": 100.0, "depth": 50.0}), ("FM", {"modHz": 100.0, "deviation": 100.0})):
            c.set(gen=dict({"signal": sig, "freq": 1000.0, "level": -10.0, "duration": 3.0, "fft": 32768}, **extra))
            run("gen", f"Signal generator: {sig}, -10 dBV (peak as a sine), 3 s", quiet=sig not in ("Sine", "White noise"))

    # ------------------------------------------------------------------------------------------------ live, repeat, several as one job
    if "modes" in want:
        say("\n== Live, Repeat and several measurements as one job ==")
        c.set(thd={"wave": "Sine", "freq": 1000.0, "level": -6.0, "drive": "Generator", "range": 6, "fft": 32768, "avg": 1, "xtalk": "Off"},
              noise={"range": 0, "fft": 32768, "avg": 1}, fr={"method": "Chirp", "level": -6.0, "range": 6, "len": 131072})
        c.live_start("thd")
        seen, t0 = [], time.monotonic()
        while len(seen) < 8 and time.monotonic() - t0 < 30:
            b = c.live_latest()
            if b and (b.get("channels") or {}).get("L", {}).get("level") is not None:
                seen.append(b["channels"]["L"]["level"])
            time.sleep(0.4)
        kept = c.live_keep()
        c.live_stop()
        say(f"\nLive Level & distortion: {len(seen)} readings in {time.monotonic() - t0:.1f} s, left level {min(seen or [0]):.3f} to {max(seen or [0]):.3f} dBV; saved as {kept['id']}")
        expect(len(seen) >= 8 and max(seen) - min(seen) < 0.02 and abs(seen[-1] + 6.0) < 0.05, "live levels steady, within 0.05 dB of -6 dBV")
        st = c.status()
        expect(not st["armed"], "outputs disarmed after live stops")
        c.live_start("noise")
        time.sleep(2.5)
        b = c.live_latest()
        c.live_stop()
        say(f"Live Noise & hum: {(b or {}).get('summary')}")
        expect(bool(b and b.get("summary")), "live noise readings arrive")
        rep = c.repeat("fr")
        time.sleep(9.0)
        c.cancel(rep["id"])
        j = c.wait(rep["id"], 60)
        say(f"Repeat of Frequency response: {j['state']}, passes {j.get('passes', j.get('pass'))}, saved {j.get('runIds')}")
        expect(j["state"] in ("cancelled", "done"), "Repeat stops when told")
        t0 = time.monotonic()
        seq = c.sequence(["thd", "fr", "noise", "wave", "imd"])
        seq = finish(seq, "Five measurements as one job")
        if seq:
            say(f"\nFive measurements as one job (POST /sequence) · {seq['runIds']} · {time.monotonic() - t0:.1f} s")
            for rj in seq.get("results", []):
                say(f"    {rj.get('measurement')}: {rj.get('summary')} · {'pass' if (rj.get('verdict') or {}).get('pass') else 'no limit' if not rj.get('verdict') else 'FAIL'}")
            expect(len(seq["runIds"]) == 5, "five runs saved")
            expect(c.hookup()["confirmed"], "nothing was asked, so the hookup still stands")

    # ------------------------------------------------------------------------------------------------ 96 and 192 kHz
    if "rates" in want:
        for rate in (96000, 192000):
            say(f"\n== {rate // 1000} kHz ==")
            c.set(analyzer={"rate": rate})
            c.confirm_hookup(key=c.hookup()["key"], by=a.by)
            c.set(imd={"std": "DIM30", "mode": "Single", "level": -6.0})
            r = run("imd", f"DIM 30 at {rate // 1000} kHz")
            if rate == 192000:
                c.set(imd={"std": "DIM100"})
                run("imd", "DIM 100 at 192 kHz", quiet=True)
            c.set(imd={"std": "CCIF"})
            run("imd", f"CCIF at {rate // 1000} kHz", quiet=True)
            c.set(wave={"shape": "Square", "freq": 1000.0, "vpp": 1.0})
            run("wave", f"Square at {rate // 1000} kHz")
            c.set(xtalk={"pts": "1", "stop": 40000.0 if rate == 96000 else 80000.0})
            run("xtalk", f"Crosstalk to {'40' if rate == 96000 else '80'} kHz", quiet=True)
            c.set(gen={"signal": "White noise", "level": -10.0, "duration": 3.0, "band": "20-20k"})
            run("gen", f"Generator, white noise at {rate // 1000} kHz", quiet=True)
            c.set(trend={"signal": "Tone", "duration": 6.0, "level": -10.0})
            run("trend", f"Readings over time at {rate // 1000} kHz", quiet=True)
            c.set(maxout={"mode": "One frequency", "startLevel": -12.0, "top": 0.0})
            run("maxout", f"Maximum output at {rate // 1000} kHz", quiet=True)
        c.set(analyzer={"rate": 48000}, imd={"std": "SMPTE"}, xtalk={"stop": 20000.0})
        c.confirm_hookup(key=c.hookup()["key"], by=a.by)

    # ------------------------------------------------------------------------------------------------ what a run gives back
    if "data" in want:
        say("\n== What every run gives back ==")
        runs = c.runs()
        by_meas = {}
        for r in runs:
            by_meas.setdefault(r["meas"], r)
        if "thd" not in by_meas:
            c.set(thd={"wave": "Sine", "level": -6.0, "drive": "Generator", "range": 6, "fft": 32768})
            run("thd", "Level & distortion, for the data checks", quiet=True)
            runs = c.runs()
            for r in runs:
                by_meas.setdefault(r["meas"], r)
        for m, r in sorted(by_meas.items()):
            rid, got = r["id"], []
            try:
                rec = c.run_record(rid)
                got.append("record")
                csv = c.run_csv(rid)
                got.append(f"CSV {csv.count(chr(10))} lines")
                c.run_results(rid)
                got.append("re-analysis")
                views = 0
                for v in plots.VIEWS[m]:
                    png = c.plot(run=rid, view=v, width=900, height=420)
                    views += png[:4] == b"\x89PNG"
                got.append(f"{views}/{len(plots.VIEWS[m])} views")
                try:
                    wav = c.run_audio(rid)
                    got.append(f"WAV {len(wav) // 1024} kB")
                except ClientError as e:
                    got.append(f"no WAV ({e.code})")
                expect(rec["meas"] == m and views == len(plots.VIEWS[m]), f"{m} {rid}: " + ", ".join(got))
            except ClientError as e:
                expect(False, f"{m} {rid}: {e.code}: {e.message} (after {', '.join(got)})")
        ids = [r["id"] for r in runs]
        c.set_run_name(ids[0], "bench pass, first")
        c.set_note(ids[0], "A note from scripts/bench_pass.py")
        rep = c.report("both", run_ids=ids[:12], views="all", sections={"contents": True, "harmonics": True, "grades": True, "combined": True})
        pdf = c.download(rep["files"][-1])
        (out / "report.pdf").write_bytes(pdf)
        expect(pdf[:4] == b"%PDF" and rep.get("pages", 0) >= len(ids[:12]), f"a report of {len(ids[:12])} runs: {rep.get('pages')} pages, graded {rep.get('grades')}")
        import tempfile
        arch = str(Path(tempfile.mkdtemp(prefix="qa403-bench-")) / "runs.qa403runs")     # megabytes of recordings: not for the --out folder
        ex = c.export_runs(ids[:3], arch)
        arch = ex.get("path", arch)                     # the archive takes its own extension
        inside = c.runs_in(arch)
        imp = c.import_runs(arch, run_ids=[inside["runs"][0]["id"]])
        expect(len(inside["runs"]) == len(ids[:3]) and len(c.runs()) == len(runs) + 1, f"{len(ids[:3])} runs out to a file ({ex.get('bytes', 0) // 1024} kB), one back in as {imp.get('runIds') or imp.get('imported')}")
        c.save_preset("thd", "bench pass setup")
        c.set(thd={"level": -20.0})
        c.apply_preset("thd", "bench pass setup")
        expect(c.settings()["thd"]["level"] == -6.0, "a saved setup brings its settings back")
        c.delete_preset("thd", "bench pass setup")
        sus = c.runs(suspect=True)
        say(f"    suspect runs: {[(r['id'], [f['code'] for f in r['flags']]) for r in sus]}")
        c.delete_run(ids[-1])
        tr = c.trash()
        c.restore_run(ids[-1])
        expect(ids[-1] in json.dumps(tr) and any(r["id"] == ids[-1] for r in c.runs()), "a run to the trash and back")
        log = c.log(everything=True)
        say(f"    project log: {len(log)} entries, last: {log[-1].get('text', '')[:90]}")

    # ------------------------------------------------------------------------------------------------ recipes
    if "hum" in want:
        say("\n== Hum and hiss; what THD+N is made of ==")
        if not c.hookup()["confirmed"]:            # a section before this one may have ended with it withdrawn (readings by hand do)
            c.confirm_hookup(key=c.hookup()["key"], by=a.by)
        c.set(analyzer={"rate": 48000})
        c.set(noise={"range": 0, "fft": 65536, "avg": 8, "band": "20-20k", "weight": "None", "floors": "Off", "mains": 60})
        r = run("noise", "Noise on the loopback, split into hum and hiss", quiet=True)
        if r:
            for k in "LR":
                x = r["channels"][k]
                say(f"    {k}: noise {x['rms']:.2f} dBV · hum {x['hum']} dBV · hiss {x['hiss']:.2f} dBV · hum's share {100 * x['humShare']:.2f} % · "
                    f"p-p {x['humPp']} V · lines {[(l['n'], l['dbv'], l['above']) for l in x['humLines']]} · {(x['humKind'] or {}).get('name')}")
                tot, hum, hiss = 10 ** (x["rms"] / 10), (10 ** (x["hum"] / 10) if x["hum"] is not None else 0.0), 10 ** (x["hiss"] / 10)
                expect(abs(10 * math.log10((hum + hiss) / tot)) < 0.02, f"{k}: hum and hiss add up to the noise")
                expect(x["humShare"] < 0.5, f"{k}: a loopback's noise is mostly hiss ({100 * x['humShare']:.1f} % hum)")
            g = c.results("noise")["results"]["graph"]["mains"]
            say(f"    mains found at {r['mainsHz']} Hz · the hum graph: locked {g['locked']}, {len(g['L'])} points over {g['ms']:.2f} ms, p-p {g['pp']}")
            expect(len(g["L"]) == 480 and 33.0 < g["ms"] < 33.7, "the hum graph spans two cycles of the mains")
            if g["locked"]:
                expect(59.8 < g["hz"] < 60.2, f"the mains found within 0.2 Hz of 60: {g['hz']}")
        for lvl in (-40.0, 0.0):
            c.set(thd={"drive": "Generator", "level": lvl, "freq": 1000.0, "range": "Auto", "fft": 65536, "avg": 1, "band": "20-20k", "weight": "None", "xtalk": "Off"})
            r = run("thd", f"THD+N at {lvl:+g} dBV, and what it is made of", quiet=True)
            if r:
                for k in "LR":
                    x = r["channels"][k]
                    md = x["made"]
                    say(f"    {k}: THD+N {x['thdn']:.1f} dB = distortion {md['thd']} dB ({100 * md['share']['thd']:.1f} %) + hum {md['hum']} dB "
                        f"({100 * md['share']['hum']:.1f} %) + noise {md['noise']} dB ({100 * md['share']['noise']:.1f} %) · mostly {md['most']}")
                    expect(abs(sum(md["share"].values()) - 1) < 0.01, f"{k}: the three shares add up")
                    expect(md["most"] == "noise", f"{k}: a loopback's THD+N at {lvl:+g} dBV is mostly noise")

    if "compare" in want:
        say("\n== Runs side by side; noise in three bands ==")
        if not c.hookup()["confirmed"]:            # a section before this one may have ended with it withdrawn (readings by hand do)
            c.confirm_hookup(key=c.hookup()["key"], by=a.by)
        c.set(analyzer={"rate": 48000})
        ids = []
        for lvl in (-20.0, -10.0):
            c.set(thd={"drive": "Generator", "level": lvl, "freq": 1000.0, "range": "Auto", "fft": 32768, "avg": 1, "band": "20-20k", "weight": "None", "xtalk": "Off"})
            r = run("thd", f"Level & distortion at {lvl:+g} dBV", quiet=True)
            if r:
                ids.append(r["_run"])
        if len(ids) == 2:
            t = c.compare("thd", runs=ids)
            for row in t["rows"]:
                if row["deltaL"] or row["deltaR"]:
                    say(f"    {row['reading']:<34} L {row['L'][0]:>14} {row['L'][1]:>14} {row['deltaL'] or '':>22}   R {row['R'][0]:>14} {row['R'][1]:>14} {row['deltaR'] or '':>22}")
            rows = {row["reading"]: row for row in t["rows"]}
            expect(t["delta"] == "difference" and abs(float(rows["Level"]["deltaL"].split()[0]) - 10.0) < 0.02, f"the level's change reads +10 dB: {rows['Level']['deltaL']}")
            expect(abs(float(rows["THD+N"]["deltaL"].split()[0]) + 10.0) < 1.5, f"THD+N falls about 10 dB with 10 dB more signal over the same noise: {rows['THD+N']['deltaL']}")
            saved = c.save_compare("thd", runs=ids)
            expect(saved["rows"] == len(t["rows"]) and saved["name"].startswith("reports/compare_thd_"), f"saved as {saved['name']}")
            expect(c.compare("thd", runs=ids, csv=True).count("\n") == len(t["rows"]) + 1, "the same table as CSV over HTTP")
        c.set(noise={"range": 0, "fft": 32768, "avg": 8, "band": "20-20k", "weight": "None", "floors": "Off"})
        r = run("noise", "Noise in three bands", quiet=True)
        if r:
            for k in "LR":
                b = r["channels"][k]["bands"]
                say(f"    {k}: 20 Hz – 20 kHz {b['audio']:.2f} · 400 Hz – 20 kHz {b['noHum']:.2f} · 10 Hz – {r['bandsWide'][1] / 1000:g} kHz {b['wide']:.2f} dBV")
                expect(b["noHum"] <= b["audio"] <= b["wide"] and b["audio"] - b["noHum"] < 1.0, f"{k}: the three bands in order, the hum band worth under 1 dB on a loopback")

    if "limits" in want:
        say("\n== Limits on other readings; a limit curve ==")
        if not c.hookup()["confirmed"]:            # a section before this one may have ended with it withdrawn (readings by hand do)
            c.confirm_hookup(key=c.hookup()["key"], by=a.by)
        c.set(analyzer={"rate": 48000})
        c.set(thd={"drive": "Generator", "level": -10.0, "freq": 1000.0, "range": "Auto", "fft": 32768, "avg": 1, "band": "20-20k", "weight": "None", "xtalk": "Off"},
              limits={"thd": -90.0, "fr": 0.1, "on": True})
        c.set_limit_rules([{"meas": "thd", "reading": "Gain", "min": -0.05, "max": 0.05, "margin": 0.02},
                           {"meas": "thd", "reading": "Gain matching, R−L", "channel": "L", "min": -0.05, "max": 0.05},
                           {"meas": "thd", "reading": "Level", "min": 0.0}])
        r = run("thd", "Level & distortion with three limits on readings", quiet=True)
        if r:
            v = c.results("thd", graph=False)["verdict"]
            for x in v["more"]:
                say(f"    {x['reading']:<24} {x['channel']:<3} at least {x['min']} at most {x['max']} margin {x['margin']}: {x['values']} {x['unit']} · {x['state']} (room {x['by']})")
            st = [x["state"] for x in v["more"]]
            expect(v["own"] is True and st[0] in ("pass", "marginal") and st[1] == "pass" and st[2] == "fail" and v["pass"] is False,
                   f"the loopback's gain and match are inside ±0.05 dB, and a level of at least 0 dBV fails a -10 dBV tone: {st}, pass {v['pass']}")
        c.set_limit_rules([])
        c.set(fr={"method": "Chirp", "start": 10.0, "stop": 23000.0, "drive": "Generator", "level": -10.0, "range": "Auto", "len": 131072})
        c.set_limit_curve("fr", points=[[20, -0.05, 0.05], [1000, -0.02, 0.02], [20000, -0.05, 0.05]], name="Loopback ±0.05, ±0.02 at 1 kHz")
        r = run("fr", "Frequency response inside a limit curve", quiet=True)
        if r:
            v = c.results("fr", graph=False)["verdict"]
            say(f"    curve {v['curve']['name']}: {v['curve']['channels']}")
            expect(v["curve"]["pass"] and v["pass"], "the loopback's response stays inside ±0.05 dB narrowing to ±0.02 dB at 1 kHz")
            c.set_limit_curve("fr", points=[[20, -0.05, 0.05], [5000, 0.5, 1.0], [20000, 0.5, 1.0]])
            v = c.results("fr", graph=False)["verdict"]
            say(f"    a curve asking for 0.5 dB of lift above 5 kHz: {v['curve']['channels']}")
            expect(not v["curve"]["pass"] and not v["pass"] and v["own"] is True and -0.6 < v["curve"]["channels"]["L"]["by"] < -0.4, "and is outside that one by about 0.5 dB")
        c.delete_limit_curve("fr")
        expect(c.limits() == {"rules": [], "curves": {}}, "the limits are cleared again")

    if "hand" in want:
        say("\n== Readings by hand ==")
        c.set(analyzer={"rate": 48000})
        c.set(trend={"by": "By hand", "what": "Position", "signal": "Tone", "freq": 1000.0, "level": -10.0, "range": "Auto", "fft": 32768,
                     "band": "20-20k", "weight": "None"})
        c.confirm_hookup(key=c.hookup()["key"], by=a.by)
        t0 = time.monotonic()
        job, typed, asked = c.run("trend"), iter(["1", "2", "3", "4", None]), []
        for _ in range(8):
            job = c.wait(job["id"], 120)
            if job["state"] != "waiting":
                break
            asked.append(job["prompt"]["text"])
            stn = c.status()
            expect(not stn["outputOn"] and stn["armed"] is False, f"the outputs are off and disarmed while it waits for reading {len(asked)}")
            t = next(typed)
            if t is None:                              # Finish, the prompt's own choice (a plain Continue is never an answer)
                c.continue_job(job["id"], by="scripts/bench_pass.py: nothing changes on a loopback", choice="finish")
            else:
                c.continue_job(job["id"], by="scripts/bench_pass.py: nothing changes on a loopback", answer=t)
        expect(job["state"] == "done" and len(asked) == 5, f"four readings typed and read, the fifth stop ended with Finish: {job['state']}, {len(asked)} stops, {time.monotonic() - t0:.1f} s")
        if job["state"] == "done":
            r = c.results("trend", graph=False)["results"]
            say(f"    {r['summary']}")
            for row in r["hand"]["rows"]:
                say(f"    at {row['label']:<4} L {row['L']['level']:.3f} dBV, R {row['R']['level']:.3f} dBV, R−L {row['balance']:+.4f} dB, THD+N {row['L']['thdn']:.1f} / {row['R']['thdn']:.1f} dB")
            lv = [row["L"]["level"] for row in r["hand"]["rows"]]
            expect(r["hand"]["numeric"] and max(lv) - min(lv) < 0.01 and abs(r["balance"]["worst"]) < 0.03,
                   f"nothing was changed, and nothing changes: level within {max(lv) - min(lv):.4f} dB over the four, balance {r['balance']['worst']:+.4f} dB")
            expect(c.hookup()["confirmed"] is False, "the hookup is withdrawn after a run that stopped for the bench")
        c.set(trend={"by": "Time"})

    if "shape" in want:
        say("\n== Polarity, the two peaks, the transfer curve; overload recovery ==")
        if not c.hookup()["confirmed"]:            # a section before this one may have ended with it withdrawn (readings by hand do)
            c.confirm_hookup(key=c.hookup()["key"], by=a.by)
        c.set(analyzer={"rate": 48000})
        c.set(thd={"drive": "Generator", "level": 0.0, "freq": 1000.0, "range": "Auto", "fft": 65536, "avg": 1, "band": "20-20k", "weight": "None", "xtalk": "Off"})
        r = run("thd", "Level & distortion at 0 dBV: polarity, peaks, transfer", quiet=True)
        if r:
            for k in "LR":
                x = r["channels"][k]
                say(f"    {k}: polarity {x['polarity']} (phase {x['phase']}°) · peaks +{x['peakPos']:.5f} / {x['peakNeg']:.5f} V, {x['asym']:+.4f} dB")
                expect(x["polarity"] == "same", f"{k}: the loopback's cables don't invert")
                expect(abs(x["asym"]) < 0.01, f"{k}: the two peaks are alike within 0.01 dB ({x['asym']:+.4f})")
            tg = c.results("thd")["results"]["graph"]["transfer"]
            for k in "LR":
                vals = [abs(v) for h in ("up", "down") for v in tg[k][h] if v is not None]
                say(f"    {k}: the transfer curve departs from straight by at most {1e4 * max(vals):.2f} ppm of the peak over {len(vals)} places")
                expect(max(vals) < 0.005, f"{k}: straight within 50 ppm of the peak")
        c.set(gen={"signal": "Burst", "freq": 1000.0, "level": -10.0, "on": 20, "period": 200, "down": 20, "duration": 2.0, "fft": 65536, "range": "Auto"})
        r = run("gen", "A burst with the tone 20 dB lower after it: recovery", quiet=True)
        if r:
            rv = r["recovery"]
            say(f"    {rv['text']}")
            for k in "LR":
                x = rv["channels"][k]
                say(f"    {k}: burst {x['burst']:.2f} dBV, quiet tone {x['rest']:.2f} dBV, stands {x['stands']:.3f} dB (played {rv['downDb']:g}), back within 1 dB after {x['recoveryMs']:g} ms, "
                    f"within 0.1 dB after {x['settleMs']} ms, mean shift {x['baselineV']} V, over {x['periods']} periods")
                expect(abs(x["compression"]) < 0.05 and x["recoveryMs"] <= 2.0, f"{k}: a loopback isn't overloaded and has nothing to recover from")
        c.set(gen={"signal": "Sine"})

    if "oob" in want:
        say("\n== Out-of-band noise ==")
        if not c.hookup()["confirmed"]:            # a section before this one may have ended with it withdrawn (readings by hand do)
            c.confirm_hookup(key=c.hookup()["key"], by=a.by)
        for rate in (192000, 96000, 48000):
            c.set(analyzer={"rate": rate})
            c.set(noise={"range": 0, "fft": 65536, "avg": 4, "band": "20-20k", "weight": "None", "floors": "Off"},
                  thd={"drive": "Generator", "level": -10.0, "freq": 1000.0, "range": "Auto", "fft": 65536, "avg": 1, "band": "20-20k", "weight": "None", "xtalk": "Off"})
            for m_ in ("noise", "thd"):
                r = run(m_, f"{m_} at {rate // 1000} kHz: above the audio band", quiet=True)
                if not r:
                    continue
                for k in "LR":
                    o = r["channels"][k]["oob"]
                    if rate == 48000:
                        expect(o is None, f"{k}: nothing is claimed above the band at 48 kHz")
                        continue
                    say(f"    {k}: {o['from'] / 1000:g} to {o['to'] / 1000:g} kHz: {o['rms']:.1f} dBV · largest peak {o['peak']} · flagged {o['suspect']}")
                    expect(o is not None and not o["suspect"], f"{k}: the analyzer's own loopback isn't taken for an oscillation at {rate // 1000} kHz")
        c.set(analyzer={"rate": 48000})

    if "grown" in want:
        say("\n== Added on 12 November, evening: a sweep's points while it runs; nothing ticked; a wrong rate refused ==")
        if not c.hookup()["confirmed"]:
            c.confirm_hookup(key=c.hookup()["key"], by=a.by)
        c.set(analyzer={"rate": 48000},
              tvf={"drive": "Generator", "level": -10.0, "start": 20.0, "stop": 20000.0, "pts": "3", "fft": 16384, "settle": 0.05, "range": "Auto", "nest": ""},
              tvl={"drive": "Generator", "freq": 1000.0, "from": -40.0, "to": 0.0, "step": 4.0, "plan": "Steps", "fft": 16384, "range": "Auto", "stopAt": "Off", "nest": ""},
              fr={"method": "Stepped", "drive": "Generator", "level": -10.0, "range": "Auto"},
              xtalk={"method": "Stepped", "drive": "Generator", "level": -10.0, "start": 20.0, "stop": 20000.0, "pts": "1", "fft": 32768, "range": "Auto"},
              imd={"std": "SMPTE", "mode": "Sweep", "drive": "Generator"},
              maxout={"mode": "One frequency", "freq": 1000.0, "metric": "THD+N", "target": 1, "startLevel": -30.0, "fft": 16384, "range": "Auto"},
              trend={"signal": "Tone", "freq": 1000.0, "level": -10.0, "by": "Time", "duration": 15, "every": 1})

        def grown(m, label, first, key=None, tol=0.05, steps_of=None):
            """Run m, reading its points over HTTP while it runs: how they grew, and how the quick readings stand to the finished ones."""
            t0 = time.monotonic()
            try:
                job = c.run(m)
            except ClientError as e:
                failed.append(f"{label}: refused: {e.message}")
                say(f"\n{label} · REFUSED: {e.message}")
                return
            got, series, seen = [], None, []
            while True:
                j = c.job(job["id"])
                r = c.job_points(job["id"], after=len(got), series=series)
                got, series = got[:r["after"]] + r["points"], r["series"]
                if j["state"] == "running":
                    seen.append(len(got))
                if j["state"] != "running":
                    break
                time.sleep(0.2)
            j = finish(j, label)
            r = c.job_points(job["id"], after=len(got), series=series)
            got = got[:r["after"]] + r["points"]
            if j is None:
                return
            res = c.results(m, graph=False)["results"]
            say(f"\n{label} · {j['runIds'][-1]} · {time.monotonic() - t0:.1f} s · {len(got)} points against {r['xUnit']}, seen while it ran at {len(set(seen))} sizes · {res['summary']}")
            chan = next(k for k in "LR" if k in got[0])
            expect(len(set(seen)) >= 3 and seen == sorted(seen), f"{label}: the points grew while the job ran ({min(seen or [0])} to {max(seen or [0])})")
            expect(list(got[0][chan])[0] == first, f"{label}: its own reading comes first ({list(got[0][chan])[0]})")
            rows = steps_of(res) if steps_of else None
            if rows is not None and key:
                expect(len(got) == len(rows), f"{label}: a point for every step ({len(got)} of {len(rows)})")
                diffs = [abs(pt[k][key] - st[k][key]) for pt, st in zip(got, rows) for k in "LR" if pt.get(k) and st.get(k) and pt[k].get(key) is not None and st[k].get(key) is not None]
                worst = max(diffs) if diffs else float("nan")
                say(f"    {key} as it was drawn against the finished reading: within {worst:.4f} dB over {len(diffs)} readings")
                expect(bool(diffs) and worst < tol, f"{label}: the quick {key} agrees with the finished one within {tol} dB")
            data.setdefault("grown", []).append({"label": label, "meas": m, "points": len(got), "seenSizes": len(set(seen)), "first": got[0], "last": got[-1]})

        grown("tvf", "Stepped frequency sweep, its points as it runs", "thdn", "gain", 0.02, lambda r: r["steps"])
        grown("tvl", "Stepped level sweep, its points as it runs", "thdn", "gain", 0.02, lambda r: r["steps"])
        grown("fr", "Frequency response, stepped, its points as it runs", "gain")
        grown("xtalk", "Crosstalk tone by tone, its points as it runs", "xtalk")
        grown("imd", "Intermodulation against level, its points as it runs", "imd")
        grown("maxout", "Maximum output's search, each level tried", "thdn")
        grown("trend", "Readings over time, each as it is taken", "level")
        c.set(fr={"method": "Chirp"}, imd={"mode": "Single"})
        job = finish(c.run("fr"), "A log sweep")
        if job:
            expect(c.job_points(job["id"])["count"] == 0, "a log sweep is one recording: no points until it is over")
        # nothing is ticked any more, and a list of measurements still runs as one job
        for what, patch in (("sequence", {"sequence": {"thd": True}}), ("prompts", {"prompts": {"noise": "x"}}), ("session.loadList", {"session": {"loadList": "8, 4"}})):
            try:
                c.set(**patch)
                expect(False, f"{what} is gone from the settings")
            except ClientError as e:
                expect(e.status == 400 and e.code == "invalid_setting", f"{what} is gone from the settings (400 {e.code})")
        try:
            c.request("POST", "/api/v1/sequence", {})
            expect(False, "POST /sequence wants its list")
        except ClientError as e:
            expect(e.code == "empty_sequence", f"POST /sequence wants its list ({e.code})")
        expect("mode" not in c.view(), "the view is a page, with no mode")
        # a rate that isn't one: refused, the analyzer still held
        try:
            c.connect(demo=False, rate=44100)
            expect(False, "connecting at 44.1 kHz is refused")
        except ClientError as e:
            stn = c.status()
            expect(e.status == 400 and e.code == "invalid_setting" and stn["connected"] and stn["rate"] == 48000, f"connecting at 44.1 kHz is refused ({e.status} {e.code}) with the analyzer still connected at {stn['rate']} Hz")
        expect(not c.status()["armed"] and not c.status()["outputOn"], "outputs off and disarmed after the section")

    if "added" in want:
        say("\n== Added on 12 November: the linear axis, undo and defaults, the mark on pictures, runs side by side, input impedance's refusal ==")
        if not c.hookup()["confirmed"]:
            c.confirm_hookup(key=c.hookup()["key"], by=a.by)
        c.set(analyzer={"rate": 48000})
        c.set(thd={"drive": "Generator", "level": -10.0, "freq": 1000.0, "range": "Auto", "fft": 32768, "avg": 1, "band": "20-20k", "weight": "None", "xtalk": "Off",
                   "fscale": "Log"})
        r1 = run("thd", "Level & distortion at 1 kHz, for the linear axis", quiet=True)
        if r1:
            g0 = c.results("thd")["results"]
            c.set(thd={"fscale": "Linear"})
            g1 = c.results("thd")["results"]
            sp0, sp1 = g0["graph"]["spectrum"], g1["graph"]["spectrum"]
            peak = max(range(sp1["cols"]), key=lambda i: sp1["Lmx"][i])
            at = sp1["fmin"] + (sp1["fmax"] - sp1["fmin"]) * (peak + 0.5) / sp1["cols"]
            say(f"    log: {sp0['fmin']:g} to {sp0['fmax']:g} Hz in {sp0['cols']} columns · linear: {sp1['fmin']:g} to {sp1['fmax']:g} Hz, the tallest column at {at:.0f} Hz")
            expect(not sp0["lin"] and sp1["lin"] and abs(at - 1000.0) <= 1.5 * (sp1["fmax"] - sp1["fmin"]) / sp1["cols"],
                   "on the linear axis the tone stands in the column that holds 1 kHz")
            expect(all(g0["channels"][k][key] == g1["channels"][k][key] for k in "LR" for key in ("thdn", "thd", "level")), "and the readings are the same on either axis")
            png = c.export_png(measurement="thd", view="spectrum", stamp=True)
            pic = Path(png["path"])
            (out / "spectrum_linear.png").write_bytes(pic.read_bytes())
            from PIL import Image
            im = Image.open(pic).convert("RGB")
            w_, h_ = im.size
            mark = tuple(int(plots.BRAND_BLUE[i:i + 2], 16) for i in (1, 3, 5))
            blue = sum(1 for x in range(0, w_ // 3) for y in range(int(h_ * 0.88), h_) if im.getpixel((x, y)) == mark)
            say(f"    picture {pic.name}: {w_} x {h_}, {blue} pixels of the mark's blue in the bottom margin at the left")
            expect(blue > 100, "the picture of it carries the app's mark, in the margin and off the plot")
            c.set(thd={"fscale": "Log"})
        # undo, redo and defaults, over HTTP
        f0 = c.settings()["thd"]["freq"]
        c.set(thd={"freq": 333.0})
        h1 = c.state()["history"]
        u = c.undo()
        after_undo = c.settings()["thd"]["freq"]
        c.redo()
        after_redo = c.settings()["thd"]["freq"]
        say(f"    Undo offered for: {h1['undo'] and h1['undo']['labels']} · undone: {after_undo:g} Hz · done again: {after_redo:g} Hz")
        expect(h1["undo"] and "Frequency" in " ".join(h1["undo"]["labels"]) and after_undo == f0 and after_redo == 333.0 and u["did"]["n"] == 1,
               "a change to the settings is taken back and made again")
        c.set(thd={"fft": 8192, "win": "Flat top"})
        c.set_defaults(["thd.fft", "thd.win", "thd.freq"])
        d = c.settings()["thd"]
        c.undo()
        d2 = c.settings()["thd"]
        expect(d["win"] == "Hann" and d["freq"] == 1000.0 and d2["win"] == "Flat top" and d2["fft"] == 8192 and d2["freq"] == 333.0,
               f"three settings go back to their defaults as one step, and one Undo returns all three ({d['fft']}, {d['win']}, {d['freq']:g} Hz)")
        c.set(thd={"fft": 32768, "win": "Hann", "freq": 1000.0})
        # two more runs of the same page, and a report with them side by side
        c.set(thd={"level": -20.0})
        r2 = run("thd", "the same at -20 dBV", quiet=True)
        c.set(thd={"level": -10.0})
        if r1 and r2:
            rep = c.report("pdf", run_ids=[r1["_run"], r2["_run"]], views="shown", sections={"combined": True})
            pdf = c.download(rep["files"][-1])
            (out / "report_side_by_side.pdf").write_bytes(pdf)
            say(f"    report of two runs with Runs together: {rep.get('pages')} pages, {len(pdf)} bytes")
            expect(pdf[:4] == b"%PDF" and rep.get("pages", 0) >= 4, "a report of two runs of one page has their pages, the two graphs together, and the two side by side")
        # a device's input impedance: refused here (a loopback is not a device), before anything plays
        c.set(zout={"side": "Input", "rs": 10000.0})
        try:
            job = c.run("zout")
            c.cancel(job["id"])
            expect(False, "input impedance ran on a loopback")
        except ClientError as e:
            say(f"    input impedance on a loopback: {e.message}")
            expect("Input impedance measures a device" in e.message and not c.status().get("outputOn"), "input impedance is refused without a device, with nothing played")
        c.set(zout={"side": "Output"})
        st2 = c.status()
        say(f"    a lost analyzer would be looked for: setting {c.settings()['analyzer'].get('reconnect')}, looking now {st2.get('reconnecting')}")
        expect(c.settings()["analyzer"].get("reconnect") in (True, "On") and not st2.get("reconnecting"), "the analyzer is connected, and nothing is being looked for")

    if "recipes" in want:
        say("\n== Recipes ==")
        c.set(analyzer={"rate": 48000})
        c.confirm_hookup(key=c.hookup()["key"], by=a.by)
        t0 = time.monotonic()
        j = finish(c.run_recipe("analyzer"), "Analyzer baseline")
        if j:
            say(f"\nAnalyzer baseline (the built-in recipe for cables only) · {j['recipe']['run']} · {time.monotonic() - t0:.1f} s")
            for r in j["results"]:
                v = r.get("verdict")
                say(f"    {r['step'] + 1}. {r['name']:<34} {r['summary'][:70]:<72} {'pass' if v and v['pass'] else 'FAIL' if v else 'not graded'}"
                    + (f" (limit {v['limit']:g}: {', '.join(f'{k} {x:.2f}' for k, x in v['values'].items())})" if v else ""))
            expect(len(j["results"]) == 4 and all(r.get("verdict") and r["verdict"]["pass"] for r in j["results"]), "this QA403 passes its own recipe, 4 steps of 4")
            kept = c.recipe_runs()[-1]
            expect(kept["passed"] == 4 and kept["failed"] == 0 and kept["state"] == "done", f"the run is saved in the project: {kept['id']}, {kept['passed']} passed")
            # it passed: its readings are this analyzer's baseline, and later readings are set against them
            bl = c.baseline()
            base = bl["baseline"]
            expect(base is not None and base["recipeRun"] == j["recipe"]["run"] and len(base["floors"]) == 8, f"the baseline is saved ({bl['rate']} Hz, {bl['wiring']})")
            if base:
                say("    baseline, noise 20 Hz to 20 kHz on each input range (dBV, left / right, unweighted · A-weighted):")
                for r in sorted(base["floors"], key=int):
                    f = base["floors"][r]
                    say(f"        {int(r):+3d} dBV   {f['L']['flat']:8.2f} / {f['R']['flat']:8.2f}   ·   {f['L']['a']:8.2f} / {f['R']['a']:8.2f}")
                say(f"    baseline, at 0 dBV: THD {base['thd']['L']['thd']:.1f} / {base['thd']['R']['thd']:.1f} dB, THD+N {base['thd']['L']['thdn']:.1f} / {base['thd']['R']['thdn']:.1f} dB")
                fl = [base["floors"][str(r)]["L"]["flat"] for r in (0, 6, 12, 18, 24, 30, 36, 42)]
                expect(fl[-1] > fl[0] + 20, f"the +42 dBV range is the noisiest by far: {fl[-1]:.1f} against {fl[0]:.1f} dBV")
                c.set(noise={"floors": "Off", "range": 18, "avg": 4, "fft": 32768})
                if run("noise", "Noise on the +18 dBV range, against the baseline", quiet=True):
                    own = c.results("noise", graph=False)["own"]
                    say(f"    {own['text'] if own else 'nothing said'}")
                    expect(own is not None and own["same"] and abs(own["channels"]["L"]["above"]) < 1.0 and abs(own["channels"]["R"]["above"]) < 1.0,
                           f"the loopback's noise on +18 dBV can't be told from the baseline's: {own and [own['channels'][k]['above'] for k in 'LR']} dB above")
                c.set(thd={"drive": "Generator", "level": -20.0, "range": "Auto", "fft": 32768, "avg": 1, "band": "20-20k", "weight": "None"})
                if run("thd", "THD+N at -20 dBV, against the baseline", quiet=True):
                    own = c.results("thd", graph=False)["own"]
                    say(f"    {own['text'] if own else 'nothing said'}")
                    expect(own is not None and abs(own["channels"]["L"]["above"]) < 3.0 and abs(own["channels"]["R"]["above"]) < 3.0,
                           f"THD+N at -20 dBV is within 3 dB of what the baseline says the analyzer reads there: {own and [(own['channels'][k]['own'], own['channels'][k]['above']) for k in 'LR']}")
                c.set(noise={"range": 0})
        mine = c.save_recipe({"name": "Bench pass, asking", "steps": [
            {"meas": "thd", "name": "At -10 dBV", "settings": {"thd": {"drive": "Generator", "level": -10.0, "fft": 32768, "range": "Auto", "xtalk": "Off"}},
             "limit": -95, "ask": "Nothing to change on a loopback.", "note": "Room temperature"},
            {"meas": "thd", "name": "At 100 Hz", "settings": {"thd": {"freq": 100.0}}, "limit": -95},
            {"meas": "tvl", "name": "Level sweep, not graded", "settings": {"tvl": {"drive": "Generator", "from": -30.0, "to": 0.0, "step": 6.0, "fft": 16384, "stopAt": "Off"}}, "limit": False},
            {"meas": "noise", "name": "Asked the impossible", "limit": -160, "onFail": "stop"},
            {"meas": "fr", "name": "Never reached"}]})
        job = c.run_recipe(mine["id"])
        job = c.wait(job["id"], 120)
        ok = job["state"] == "waiting" and job["prompt"].get("note") == "Room temperature"
        expect(ok, f"a recipe of one's own stops to ask and to have something typed: {job.get('prompt')}")
        if ok:
            c.continue_job(job["id"], by="scripts/bench_pass.py", answer="21 C")
            j = finish(job, "A recipe of one's own")
            if j:
                say(f"    {[(r['name'], (r.get('verdict') or {}).get('pass')) for r in j['results']]} · {j['recipe']['note']}")
                expect(len(j["results"]) == 4 and j["results"][0]["answers"] == {"Room temperature": "21 C"} and j["results"][2]["verdict"] is None
                       and j["results"][3]["verdict"]["pass"] is False and "Stopped after step 4" in (j["recipe"]["note"] or ""),
                       "it noted the answer, ran the same measurement twice, left the sweep ungraded and stopped at the fail")
                f1, f2 = (c.run_record(r["runId"])["settings"]["thd"]["freq"] for r in j["results"][:2])
                expect(f1 != f2 and f2 == 100.0, f"the two Level & distortion steps ran at {f1:g} and {f2:g} Hz")
        c.delete_recipe(mine["id"])
        c.set(thd={"freq": 1000.0, "level": -6.0, "range": 6}, limits={"thd": -100.0, "noise": -110.0})
        c.confirm_hookup(key=c.hookup()["key"], by=a.by)

    # ------------------------------------------------------------------------------------------------ what the bench found
    if "found" in want:
        say("\n== What bench passes found and what was fixed, checked again ==")
        c.set(analyzer={"rate": 48000}, imd={"std": "Multitone", "mode": "Single", "level": -6.0, "fft": 65536})
        c.confirm_hookup(key=c.hookup()["key"], by=a.by)
        r = run("imd", "Multitone (read -72 dB on 11 Nov 2026: the inputs' coupling still settling)", quiet=True)
        if r:
            expect(all(v is not None and v < -88 for v in ch(r, "imd")), f"multitone TD+N under -88 dB through cables: {ch(r, 'imd')}")
        c.set(imd={"std": "NPR"})
        r = run("imd", "Noise power ratio (read 72 dB for the same reason)", quiet=True)
        if r:
            expect(all(v is not None and v > 85 for v in ch(r, "npr")), f"NPR over 85 dB: {ch(r, 'npr')}")
        c.set(imd={"std": "SMPTE"}, xtalk={"method": "Stepped", "pts": "1", "level": 0.0})
        run("xtalk", "Crosstalk, stepped (so that both inputs have just been driven)", quiet=True)
        c.set(xtalk={"method": "Sweep"})
        r = run("xtalk", "Crosstalk, swept (read -83 dB at 31 Hz: the listening input had just been driven)", quiet=True)
        if r:
            worst = {k: r["directions"][k]["worst"] for k in ("LR", "RL")}
            expect(all(not w or (w["hz"] > 1000 and w["db"] < -100) for w in worst.values()), f"the worst swept crosstalk is the coupling at the top of the band: {worst}")
        c.set(xtalk={"method": "Stepped"}, trend={"signal": "Tone", "duration": 14.0, "level": -10.0, "fft": 32768})
        r = run("trend", "Readings over time, 14 s (16 readings or more came out as a 196-byte WAV)", quiet=True)
        if r:
            try:
                wav = c.run_audio(r["_run"])
                expect(False, f"a trend run gave a recording of {len(wav)} bytes")
            except ClientError as e:
                expect(e.status == 409, f"a trend run has no recording to give: {e.message}")
        c.set(tvl={"freq": 1000.0, "drive": "Generator", "from": -100.0, "to": -40.0, "step": 10.0, "range": "Auto", "fft": 16384, "stopAt": 1, "settle": None})
        r = run("tvl", "Level sweep from -100 dBV with the stop at 1 %: it starts in the noise (the stop used to end it at step 1)", quiet=True)
        if r:
            expect(len(r["steps"]) == 7 and not r.get("stopped"), f"all 7 levels measured, THD+N from {r['steps'][0]['L']['thdn']} to {r['steps'][-1]['L']['thdn']} dB: {r.get('stopped')}")
        c.set(tvl={"from": -40.0, "to": 0.0, "step": 2.0, "stopAt": "Off"})
        for rate, freq in ((96000, 10000.0), (192000, 10000.0)):
            c.set(analyzer={"rate": rate})
            c.confirm_hookup(key=c.hookup()["key"], by=a.by)
            c.set(thd={"wave": "Sine", "freq": freq, "level": -6.0, "drive": "Generator", "range": 6, "fft": 32768, "avg": 1, "xtalk": "Off", "harm": "H10", "band": "20-20k"})
            r = run("thd", f"Level & distortion, 10 kHz at {rate // 1000} kHz, harmonics to H10 (the SNR read 300 dB with a harmonic above the band)", quiet=True)
            if r:
                say(f"    THD {ch(r, 'thd')}, THD+N {ch(r, 'thdn')}, SNR {ch(r, 'snr')}")
                expect(all(v is not None and 85 < v < 125 for v in ch(r, "snr")), f"the SNR is a real figure: {ch(r, 'snr')}")
            c.set(fr={"method": "Chirp", "start": 10.0, "stop": 23000.0, "level": -6.0, "range": 6, "len": 65536})
            r = run("fr", f"Response sweep, 65536 frames at {rate // 1000} kHz (read THD -55 dB at 23 Hz from its own ringing)", quiet=True)
            if r:
                worst = [(r["channels"][k].get("sweepThdMax") or {}) for k in "LR"]
                expect(all(not w or w["db"] < -95 for w in worst), f"the sweep's worst THD is the analyzer's: {worst}")
        c.set(analyzer={"rate": 48000}, thd={"freq": 1000.0}, fr={"len": 131072})
        c.confirm_hookup(key=c.hookup()["key"], by=a.by)
        # live with the range on Auto (it used to sit on 0 dBV whatever came in)
        c.set(thd={"wave": "Sine", "freq": 1000.0, "level": -6.0, "drive": "Generator", "range": "Auto", "fft": 16384, "avg": 1, "xtalk": "Off"})

        def live_on(want_range, seconds=20.0):
            t0 = time.monotonic()
            b = None
            while time.monotonic() - t0 < seconds:
                b = c.live_latest()
                if b and b.get("inputRange") == want_range and not b.get("overloaded"):
                    return b
                time.sleep(0.2)
            return b
        c.live_start("thd")
        b = live_on(0, 80.0)                            # the rate has just changed: live waits for the clock to re-lock
        ok = bool(b) and b.get("inputRange") == 0
        say(f"\nLive, range on Auto, -6 dBV: on the {b and b.get('inputRange')} dBV range, level {b and b['channels']['L']['level']}")
        expect(ok and abs(b["channels"]["L"]["level"] + 6.0) < 0.05, "live at -6 dBV settles on the 0 dBV range (3 dB to spare) and reads -6 dBV")
        c.set(thd={"level": 0.0})
        b = live_on(6)
        say(f"Live, the level raised to 0 dBV: on the {b and b.get('inputRange')} dBV range, level {b and b['channels']['L']['level']}")
        expect(bool(b) and b.get("inputRange") == 6 and abs(b["channels"]["L"]["level"]) < 0.05, "raised to 0 dBV it goes up to +6 dBV at once and reads 0 dBV")
        c.set(thd={"level": -20.0})
        b = live_on(0)
        expect(bool(b) and b.get("inputRange") == 0 and abs(b["channels"]["L"]["level"] + 20.0) < 0.05, "lowered to -20 dBV it comes back down to 0 dBV after a moment")
        c.live_stop()
        c.set(thd={"level": -6.0, "range": 6})
        # the tone kept between runs, and Outputs off (it had no way to be stopped short of withdrawing the hookup)
        c.set(analyzer={"idle": "Keep playing"})
        run("thd", "Level & distortion with the tone kept playing afterwards", quiet=True)
        on = c.status().get("outputOn")
        off = c.outputs_off()
        expect(bool(on) and off.get("idle") and not c.status().get("outputOn") and not c.status()["armed"], f"the tone between runs plays ({on}) until Outputs off stops it: {off}")
        c.set(analyzer={"idle": "Off"})

    # ------------------------------------------------------------------------------------------------ the raised ceiling
    if "raised" in want:
        say("\n== A raised ceiling, a step at a time (the analyzer's own inputs are what the outputs drive) ==")
        c.set(analyzer={"rate": 48000}, thd={"wave": "Sine", "freq": 1000.0, "drive": "Output volts", "outV": 1.0, "range": "Auto", "fft": 32768, "avg": 1, "xtalk": "Off"})
        ok = True
        for ceiling, volts in ((6.0, 1.9), (12.0, 3.9), (17.5, 7.4)):
            if not ok:
                say(f"    stopped before +{ceiling:g} dBV: the step before didn't read as expected")
                break
            c.set(session={"ceiling": ceiling}, thd={"outV": volts})
            h = c.hookup()
            say(f"\n  ceiling +{ceiling:g} dBV: {h['checks'][-1]}")
            c.confirm_hookup(key=c.hookup()["key"], by=a.by + " (the outputs drive only the analyzer's own inputs, 200 kΩ, nothing over ±40 V (peak, DC included))")
            r = run("thd", f"Level & distortion, {volts:g} V out (the generator at about {20 * __import__('math').log10(volts):+.1f} dBV)")
            if not r:
                ok = False
                break
            lv = ch(r, "level")
            want_dbv = 20 * __import__("math").log10(volts)
            ok = expect(all(v is not None and abs(v - want_dbv) < 0.1 for v in lv), f"level within 0.1 dB of {want_dbv:+.2f} dBV: {lv}") and ok
            ok = expect(all(v is not None and v < -90 for v in ch(r, "thdn")), f"THD+N under -90 dB: {ch(r, 'thdn')}") and ok
            say(f"    input range {r.get('inputRange')} dBV, generator {(r.get('drive') or {}).get('generatorDbv')} dBV, analyzer output range {c.status().get('outputRange')}")
        if ok:
            c.set(tvl={"freq": 1000.0, "drive": "Output volts", "fromV": 0.5, "toV": 7.0, "step": 3.0, "range": "Auto", "fft": 16384, "stopAt": "Off", "settle": None})
            run("tvl", "Level sweep set at the output, 0.5 to 7 V")
            c.set(maxout={"mode": "One frequency", "startLevel": -12.0, "top": 17.5, "target": 1, "fft": 16384})
            r = run("maxout", "Maximum output with the search allowed to +17.5 dBV")
            if r:
                expect(abs(max(s["dbv"] for s in r["steps"]) - 17.5) < 1e-6, "the search climbed to +17.5 dBV and no further")
            c.set(wave={"shape": "Square", "drive": "Output volts", "outVpp": 10.0, "freq": 1000.0})
            run("wave", "Square set at the output, 10 V peak to peak")
            c.set(wave={"drive": "Generator", "vpp": 1.0})
        try:
            c.set(thd={"drive": "Generator", "level": 3.0})
            expect(False, "a level of +3 dBV typed at the generator was taken")
        except ClientError as e:
            expect("ceiling" in e.message, f"a level typed at the generator still stops at 0 dBV: {e.message}")
        c.set(session={"ceiling": 0.0}, thd={"drive": "Generator", "level": -6.0, "range": 6}, tvl={"drive": "Generator"}, maxout={"top": 0.0})

    c.revoke_hookup()
    st = c.status()
    say(f"\nHookup confirmation withdrawn; outputs off: {not st['armed']} · input range {st['inputRange']} dBV, output range {st['outputRange']} dBV")
    say(f"\n{len(failed)} expectation{'s' if len(failed) != 1 else ''} not met" + (":" if failed else "."))
    for f in failed:
        say("  - " + f)
    (out / "summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (out / "results.json").write_text(json.dumps({"by": a.by, "project": dict(proj, path=Path(proj["path"]).name), "failed": failed, "data": data}, indent=1, default=str), encoding="utf-8")
    print(f"\nWrote {out}/summary.txt and results.json")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
