"""The window as a display for whatever drives the app through the API: with the window open (hidden here), a script
changes settings, runs measurements, several as one job and a recipe, starts live mode, and changes runs, limits and the
project over HTTP, and after each step the window's own page is read to see that it shows it, without a click.
On the simulated analyzer, paced as the real one is, so that a run can be caught while it runs.

    .venv/bin/python scripts/window_follows_api.py [--shots DIR] [--only words] [--visible]
    .venv/bin/python scripts/window_follows_api.py --hw        on the QA403 itself, listening only: nothing plays
    .venv/bin/python scripts/window_follows_api.py --hw --tones "who confirmed the hookup, and how"
                                                               everything, on the QA403: tones at -6 dBV and under into
                                                               whatever is connected, so only with the hookup confirmed
                                                               by the person at the bench (a loopback, for these checks)

Ends 0 when the window followed everything. (python -m app --smoke tests what the window does when clicked;
tests/test_api_audit.py that every click has a route; this, that the window keeps up with someone else's calls.)"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import webview  # noqa: E402

from app.client import Client  # noqa: E402
from app.controller import Controller  # noqa: E402
from app.server import AppServer  # noqa: E402
from app.store import Store  # noqa: E402

BY = "window_follows_api.py, on the simulated analyzer"       # the hookup's confirmation there; on the QA403 (--hw) nothing plays, so none is given
QUICK = {"analyzer": {"settle": 0.1}, "thd": {"fft": 16384, "level": -6.0, "range": 6}, "fr": {"len": 65536, "level": -6.0, "range": 6},
         "noise": {"fft": 16384, "range": 0}, "tvf": {"pts": "ISO3", "fft": 8192, "level": -10.0, "settle": None},
         "tvl": {"from": -30, "to": -10, "step": 10, "fft": 8192}}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--shots", default="", help="a folder for pictures of the window at the moments that matter")
    ap.add_argument("--only", default="", help="only the checks whose name has one of these words (comma separated)")
    ap.add_argument("--visible", action="store_true", help="show the window (it is kept off screen otherwise)")
    ap.add_argument("--hw", action="store_true", help="on the QA403 itself, and only what listens (Noise & hum, once and live): the outputs stay off")
    ap.add_argument("--tones", default="", metavar="BY", help="with --hw: everything, tones included, on the QA403. BY: who confirmed the hookup (a loopback) and how; it is saved in the project's log")
    a = ap.parse_args()
    if a.tones and not a.hw:
        ap.error("--tones goes with --hw")
    listen_only = a.hw and not a.tones
    by = a.tones or BY
    shots = Path(a.shots) if a.shots else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="timbrescope-follow-"))
    ctl = Controller(Store(tmp / "data", config_dir=tmp / "cfg"), demo=not a.hw, fake_realtime=True)
    srv = AppServer(ctl, port=0, api_file=tmp / "api.json").start()
    c = Client(api_file=tmp / "api.json")
    window = webview.create_window("Timbrescope", srv.url + "/", width=1440, height=980, hidden=not a.visible)
    if not a.visible:
        from app.__main__ import _keep_running_hidden
        _keep_running_hidden(window)
    done, failed = [], []
    only = [w for w in a.only.split(",") if w]

    def js(expr: str):
        return window.evaluate_js("(function () { try { return (" + expr + "); } catch (e) { return 'JS ' + e; } })()")

    def text(sel: str) -> str:
        return js(f"(document.querySelector({json.dumps(sel)}) || {{}}).textContent || ''") or ""

    def shot(name: str) -> None:
        if shots:
            from scripts.app_snapshots import snapshot
            try:
                snapshot(window, shots / (name + ".png"), 980)
            except Exception as e:      # a picture is a help, not a check
                print("   (no picture:", e, ")", flush=True)

    def follows(name: str, expr: str, timeout: float = 12.0, picture: str = "", say: str = "") -> bool:
        """Wait until the window shows it: expr, in the page, comes true."""
        t0 = time.monotonic()
        got = None
        while time.monotonic() - t0 < timeout:
            got = js(expr)
            if got and not (isinstance(got, str) and got.startswith("JS ")):
                done.append(name)
                print(f"ok    {name}  ({time.monotonic() - t0:.1f} s)", flush=True)
                if picture:
                    shot(picture)
                return True
            time.sleep(0.1)
        failed.append(name)
        print(f"UNMET {name}: {expr[:150]} -> {got!r}" + (f"\n      {js(say)!r}" if say else ""), flush=True)
        if shots:
            shot("unmet_" + "".join(ch if ch.isalnum() else "_" for ch in name)[:60])
        return False

    def section(name: str):
        return not only or any(w in name for w in only)

    def need(*ms: str) -> None:
        """A run of each of these on show (a section asked for alone hasn't the runs of those before it)."""
        for m in ms:
            if not c.state()["current"].get(m):
                c.run(m, wait=True)

    def drive():
        try:
            time.sleep(2.5)
            follows("the welcome screen, no project open", "!document.getElementById('welcome').classList.contains('hidden')")
            if listen_only:
                # -- on the analyzer itself: only what listens, the outputs off throughout -------------------------------------
                played = []

                def quiet() -> bool:
                    on = c.status()["outputOn"]
                    played.append(on)
                    return not on
                c.new_project("Followed from outside, on the QA403", dut="none")
                c.connect(demo=False)
                follows("the QA403 connected over the API shows as connected", "QA.S.server.analyzer.connected && !QA.S.server.analyzer.demo && !/Demo/.test(document.getElementById('bar').textContent)")
                c.set(analyzer={"settle": 0.3}, noise={"fft": 32768})
                c.view(page="analyzer")
                job = c.run("noise")
                follows("a noise run started over the API brings its page up on the QA403, the progress line showing", "QA.page() === 'noise' && (!!document.querySelector('#banners .progress') || QA.S.server.job.state === 'done')", 8, "hw_running")
                quiet()
                done = c.wait(job["id"], 120)
                rid = done["runIds"][-1]
                follows("its readings come up when it ends", f"QA.S.results.noise && QA.S.results.noise.runId === '{rid}' && /dBV/.test(document.getElementById('tiles').textContent) && document.getElementById('film').textContent.indexOf('{rid}') >= 0", 15, "hw_noise")
                n = c.results("noise", graph=False)["results"]["channels"]
                print(f"      noise {n['L']['rms']:.1f} / {n['R']['rms']:.1f} dBV", flush=True)
                c.view(page="analyzer")
                c.live_start("noise")
                follows("live listening started over the API: the window is on the page, reading live", "QA.page() === 'noise' && QA.S.live && QA.S.live.measurement === 'noise' && QA.S.liveSeq >= 2", 20)
                quiet()
                a1 = int(js("QA.S.liveSeq") or 0)
                follows("and keeps reading, block after block", f"QA.S.liveSeq >= {a1 + 4}", 20, "hw_live")
                quiet()
                c.live_stop()
                follows("stopped over the API, the window is back to the run on show", f"!QA.S.live && !QA.S.server.live && QA.S.results.noise && QA.S.results.noise.runId === '{rid}'", 15)
                r = c.window("zoom", x0=40.0, x1=400.0)
                follows("the spectrum zoomed from outside to the mains region", "QA.graph.model().x.lo >= 39 && QA.graph.model().x.hi <= 401" if r["done"] else "false", 8, "hw_zoom")
                c.window("zoom-reset")
                quiet()
                follows("the outputs stayed off throughout (%d looks)" % len(played), "true" if not any(played) else "false", 1)
                c.disconnect()
                follows("the analyzer let go over the API shows as not connected", "QA.S.server && !QA.S.server.analyzer.connected", 10)
                return
            # -- a project, the analyzer, the settings, the hookup: all from outside -------------------------------------
            c.new_project("Followed from outside", dut="none")
            follows("a project made over the API opens in the window", "/Followed from outside/.test(document.getElementById('nav').textContent) && document.getElementById('welcome').classList.contains('hidden')")
            c.connect(demo=not a.hw)
            follows("the analyzer connected over the API shows as connected", "QA.S.server.analyzer.connected && " + ("!QA.S.server.analyzer.demo" if a.hw else "/Demo/.test(document.getElementById('bar').textContent)"))
            c.set(**QUICK)
            if a.hw:                                            # the QA403's clock settles for up to 45 s after connecting: wait it out here, not inside a check
                t0 = time.monotonic()
                while (c.status().get("clockSettling") or 0) > 0 and time.monotonic() - t0 < 90:
                    time.sleep(1.0)
                print(f"      the analyzer's clock settled after {time.monotonic() - t0:.0f} s", flush=True)
            c.view(page="thd")
            c.set(thd={"level": -7.5, "freq": 2000})
            follows("a setting changed over the API shows in its field and in the next run's line",
                    "/^[-−]7\\.5$/.test((document.querySelector('input[data-set=\"thd.level\"]') || {}).value || '') && /2\\.000 kHz at .7\\.5 dBV/.test(document.getElementById('titlebar').textContent)", say="[(document.querySelector('input[data-set=\"thd.level\"]') || {}).value, document.getElementById('titlebar').textContent.slice(0, 300)].join(' | ')")
            c.undo()
            follows("an undo over the API shows", "/1\\.000 kHz at .7\\.5 dBV|1\\.000 kHz/.test(document.getElementById('titlebar').textContent) && QA.S.server.settings.thd.freq === 1000")
            c.set(thd={"level": -6.0})
            c.confirm_hookup(key=c.hookup()["key"], by=by)
            follows("a hookup confirmed over the API shows as confirmed", "/Hookup confirmed/.test(document.getElementById('titlebar').textContent)")
            if section("run"):
                # -- one run, started while the window shows another page --------------------------------------------------
                c.view(page="analyzer")
                follows("a page shown over the API", "QA.page() === 'analyzer' && /Analyzer/.test(document.querySelector('#titlebar h1').textContent)")
                job = c.run("tvf")
                follows("a run started over the API brings its page up", "QA.page() === 'tvf' && /requency sweep/.test(document.querySelector('#titlebar h1').textContent)", 5)
                follows("and is seen running: the progress line, step by step", "(function () { var p = document.querySelector('#banners .progress'); return p && /of 31/.test(p.textContent) && QA.S.server.job.progress.k >= 3; })()", 30, "running_sweep")
                follows("with Stop where Run was", "/Stop/.test(document.getElementById('bar').textContent)", 5)
                c.wait(job["id"], 120)
                rid = c.job(job["id"])["runIds"][-1]
                follows("its results come up when it ends: tiles, graph and film strip", f"QA.S.results.tvf && QA.S.results.tvf.runId === '{rid}' && /dB/.test(document.getElementById('tiles').textContent) && QA.graph.model() && document.getElementById('film').textContent.indexOf('{rid}') >= 0 && !document.querySelector('#banners .progress')", 15, "sweep_done")
                c.view(page="analyzer")
                job = c.run("thd", wait=True)
                rid_thd = job["runIds"][-1]
                follows("a second run, another page: the window is on it with its readings", f"QA.page() === 'thd' && QA.S.results.thd && QA.S.results.thd.runId === '{rid_thd}' && /THD\\+N/.test(document.getElementById('tiles').textContent)", 15, "thd_done")
                # the choice not to: by the preference (the window has it on the Analyzer page), and call by call
                c.set_prefs(followRuns=False)
                c.view(page="analyzer")
                follows("the preference changed over the API shows in its panel", "(document.querySelector('[data-act=\"pref-follow\"][data-v=\"false\"]') || document.body).getAttribute('aria-pressed') === 'true'", 8, "pref_stay")
                job = c.run("thd")
                follows("with the preference off the window stays where it is, the progress line still showing", "QA.page() === 'analyzer' && !!document.querySelector('#banners .progress') && QA.S.server.job.id === '" + job["id"] + "'", 8)
                c.wait(job["id"], 60)
                follows("and is still there when the run ends", "QA.page() === 'analyzer' && QA.S.server.job.state === 'done'", 8)
                job = c.run("noise", wait=True, show=True)
                follows("a run that asks to be shown is shown all the same", "QA.page() === 'noise' && QA.S.results.noise && QA.S.results.noise.runId === '" + job["runIds"][-1] + "'", 10)
                c.set_prefs(followRuns=True)
                c.view(page="analyzer")
                job = c.run("thd", wait=True, show=False)
                follows("and one that asks not to be leaves the window alone", "QA.page() === 'analyzer' && QA.S.server.current.thd === '" + job["runIds"][-1] + "'", 8)
            if section("grow"):
                # -- a sweep drawn as it is measured: the points come with the job, the window draws them ------------------
                c.view(page="analyzer")
                c.set(tvf={"show": "THD+N"})
                job = c.run("tvf")
                follows("a sweep started over the API draws itself as it runs: three points or more on the graph, the run not over",
                        "QA.page() === 'tvf' && QA.S.server.job.state === 'running' && QA.graph.model() && QA.graph.model().growing && QA.graph.model().series.length >= 1 && QA.graph.model().series[0].pts.length >= 3 && /so far/.test(document.getElementById('graphHead').textContent)", 30, "growing")
                n1 = int(js("QA.graph.model() && QA.graph.model().growing ? QA.graph.model().series[0].pts.length : 0") or 0)
                follows("and grows: more points a moment later", f"QA.graph.model() && QA.graph.model().growing && QA.graph.model().series[0].pts.length >= {n1 + 4}", 30, "growing_more")
                pts = c.job_points(job["id"])
                follows("the same points are there for a script while it runs (%d of them over HTTP)" % pts["count"], "true" if pts["count"] >= 3 and pts["xUnit"] == "Hz" and pts["measurement"] == "tvf" else "false", 1)
                c.set(tvf={"show": "Gain"})
                follows("another reading of the same points when the view is changed meanwhile", "QA.S.server.job.state !== 'running' || (QA.graph.model() && QA.graph.model().growing && /Gain against frequency, so far/.test(document.getElementById('graphHead').textContent))", 10)
                c.set(tvf={"show": "THD+N"})
                end = c.wait(job["id"], 180)
                follows("when it ends the finished graph takes its place", f"QA.S.results.tvf && QA.S.results.tvf.runId === '{end['runIds'][-1]}' && QA.graph.model() && !QA.graph.model().growing && !QA.S.growing", 15, "grown")
                steps = c.results("tvf", graph=False)["results"]["steps"]
                last = c.job_points(job["id"])
                worst = max(abs(pt[ch]["gain"] - st[ch]["gain"]) for pt, st in zip(last["points"], steps) for ch in "LR" if pt.get(ch) and st.get(ch))
                print(f"      {last['count']} points for {len(steps)} steps; gain as it was drawn against the finished reading: within {worst:.4f} dB", flush=True)
                follows("every step had its point, and the quick gain is the finished one", "true" if last["count"] == len(steps) and worst < 0.05 else "false", 1)
                c.view(page="analyzer")
                c.set(trend={"signal": "Tone", "level": -10.0, "duration": 12, "every": 1})
                job = c.run("trend")
                follows("readings over time are drawn as they are taken", "QA.page() === 'trend' && QA.graph.model() && QA.graph.model().growing && QA.graph.model().series[0].pts.length >= 3 && /against time, so far/.test(document.getElementById('graphHead').textContent)", 30, "growing_trend")
                c.wait(job["id"], 120)
                follows("and the finished run takes their place", "QA.graph.model() && !QA.graph.model().growing && QA.S.results.trend && QA.S.results.trend.runId === QA.S.server.current.trend", 15)
            if section("sequence"):
                # -- several measurements in one job: the page goes with each ----------------------------------------------
                c.view(page="session")
                seen = set()
                job = c.sequence(["noise", "fr", "thd"])
                t0 = time.monotonic()
                while time.monotonic() - t0 < 120 and c.job(job["id"])["state"] in ("running", "waiting"):
                    p = js("QA.page()")
                    if p in ("noise", "fr", "thd"):
                        seen.add(p)
                    time.sleep(0.05)
                c.wait(job["id"], 10)
                follows("several measurements as one job over the API: the window went to each measurement as it ran (" + ", ".join(sorted(seen)) + ")", "true" if seen == {"noise", "fr", "thd"} else "false", 1)
                follows("and shows the last one's results", "QA.page() === 'thd' && QA.S.results.thd && QA.S.results.thd.runId === QA.S.server.current.thd && QA.S.server.job.state === 'done'", 15)
            if section("recipe"):
                c.view(page="analyzer")
                seen = set()
                job = c.run_recipe("quick")
                t0 = time.monotonic()
                while time.monotonic() - t0 < 180 and c.job(job["id"])["state"] in ("running", "waiting"):
                    j = c.job(job["id"])
                    if j["state"] == "waiting":
                        follows("a recipe's question shows in the window, with Continue", "(function () { var b = document.querySelector('#banners .banner.wait'); return b && /waiting for you/.test(b.textContent) && !!b.querySelector('[data-act=\"job-continue\"]'); })()", 8, "recipe_asks")
                        c.continue_job(job["id"], by=by)
                    p = js("QA.page()")
                    if p in ("noise", "fr", "thd"):
                        seen.add(p)
                    time.sleep(0.05)
                c.wait(job["id"], 10)
                follows("a recipe over the API: the window went to each step's page (" + ", ".join(sorted(seen)) + ")", "true" if seen == {"noise", "fr", "thd"} else "false", 1)
                c.view(page="recipes")
                follows("and the Recipes page shows how it ended", "/Quick check/.test(document.getElementById('main').textContent) && QA.S.server.recipeRuns.length === 1", 10, "recipe_done")
                c.confirm_hookup(key=c.hookup()["key"], by=by)
            if section("live"):
                # -- live mode from outside --------------------------------------------------------------------------------
                c.view(page="fr")
                c.live_start("thd")
                follows("live mode started over the API: the window is on the page, reading live", "QA.page() === 'thd' && QA.S.live && QA.S.live.measurement === 'thd' && QA.S.liveSeq >= 2", 15)
                a1 = js("QA.S.liveSeq")
                follows("and keeps reading: block after block", f"QA.S.liveSeq >= {int(a1 or 0) + 3} && /Output on|Live|Stop/.test(document.getElementById('bar').textContent)", 15, "live")
                c.set(thd={"level": -12.0})
                follows("a level changed over the API while live is heard and shown", "QA.S.live && QA.S.live.results && Math.abs(QA.S.live.results.channels.L.level + 12) < 0.3 && /.12\\.\\d+/.test(document.getElementById('tiles').textContent)", 20, "live_level")
                kept = c.live_keep()
                c.live_stop()
                follows("live stopped over the API: the window is back to the run on show, the one kept", f"!QA.S.live && !QA.S.server.live && QA.S.results.thd && QA.S.results.thd.runId === '{kept.get('runId') or kept.get('id')}'", 15)
                c.set(thd={"level": -6.0})
            if section("runs"):
                # -- runs on file -------------------------------------------------------------------------------------------
                need("thd")
                c.run("thd", wait=True) if len([r for r in c.runs() if r["meas"] == "thd"]) < 2 else None
                runs = c.runs()
                thds = [r["id"] for r in runs if r["meas"] == "thd"]
                first, last = thds[0], thds[-1]
                c.view(page="noise")
                c.open_run(first)
                follows("a run put on show over the API: its page, its readings", f"QA.page() === 'thd' && QA.S.results.thd && QA.S.results.thd.runId === '{first}' && document.querySelector('#titlebar .sub').textContent.indexOf('{first}') >= 0", 10)
                c.overlays("thd", [last])
                follows("an overlay set over the API is drawn and listed", f"QA.S.overlayData['{last}'] && QA.S.overlayData['{last}'].res && document.getElementById('graph').textContent.indexOf('{last}') >= 0 && document.getElementById('compare').textContent.length > 20", 10, "overlay")
                c.overlays("thd", [])
                c.set_run_name(first, "named from outside")
                c.set_note(first, "a note from outside")
                follows("a run's name and note set over the API show on its card and in the heading", "/named from outside/.test(document.getElementById('film').textContent) && /named from outside/.test(document.getElementById('titlebar').textContent)", 10)
                c.set_annotations(first, [{"view": "Spectrum", "x": 3000.0, "y": -60.0, "text": "marked from outside"}])
                follows("a note put on the graph over the API appears on it", "/marked from outside/.test(document.getElementById('plotOverlay').textContent + document.getElementById('noteList').textContent)", 10, "annotation")
                c.set(thd={"view": "Waveform"})
                follows("a graph's view chosen over the API", "QA.graph.model() && QA.graph.model().kind !== 'spectrum' && /Waveform/.test(document.querySelector('#graphHead .seg .on, #graphHead .seg [aria-pressed=\"true\"], #graphHead .seg .sel') ? document.querySelector('#graphHead .seg .on, #graphHead .seg [aria-pressed=\"true\"], #graphHead .seg .sel').textContent : '')", 10)
                c.set(thd={"view": "Spectrum"})
                c.delete_run(last)
                follows("a run deleted over the API leaves the film strip", f"!QA.runs().some(function (r) {{ return r.id === '{last}'; }}) && QA.S.server.trash.some(function (r) {{ return r.id === '{last}'; }})", 10)
                c.restore_run(last)
                follows("and comes back when restored", f"QA.runs().some(function (r) {{ return r.id === '{last}'; }})", 10)
            if section("limits"):
                need("fr", "thd")
                c.view(page="thd")
                c.set(limits={"thd": -130.0})
                follows("a limit set over the API fails the run on show, in the window", "QA.S.results.thd && QA.S.results.thd.verdict && QA.S.results.thd.verdict.pass === false && /FAIL/.test(document.getElementById('main').textContent)", 10, "limit_fail")
                c.set(limits={"thd": -60.0})
                follows("and passes it when eased", "QA.S.results.thd && QA.S.results.thd.verdict && QA.S.results.thd.verdict.pass === true && /PASS/.test(document.getElementById('main').textContent)", 10)
                c.view(page="fr")
                c.set_limit_curve("fr", points=[[20, -3, 3], [20000, -3, 3]], name="from outside")
                follows("a limit curve put over the API is on the graph", "QA.S.server.settings.moreLimits && QA.S.server.settings.moreLimits.curves.fr && QA.graph.model() && /from outside/.test(document.getElementById('main').textContent)", 10, "curve")
                c.delete_limit_curve("fr")
                c.set_limit_rules([{"meas": "fr", "reading": "Gain at 1 kHz", "max": -20.0}])
                follows("a limit on a reading put over the API is graded", "/Gain at 1 kHz/.test(document.getElementById('moreLimits').textContent) && QA.S.results.fr.verdict.pass === false", 10)
                c.set_limit_rules([])
            if section("corrections"):
                need("fr", "noise")
                c.view(page="fr")
                follows("the response on show", "QA.S.results.fr && QA.S.results.fr.results", 10)
                g0 = js("QA.S.results.fr.results.channels.L.gain1k")
                c.set_fr_curve(points=[[20, 5.0], [20000, 5.0]], name="five dB")
                c.set(fr={"corr": "On"})
                follows("a correction curve put over the API changes the response on show", f"QA.S.results.fr && Math.abs(QA.S.results.fr.results.channels.L.gain1k - ({g0})) > 4", 10, say="QA.S.results.fr.results.channels.L.gain1k")
                c.set_fr_curve(points=[[20, 9.0], [20000, 9.0]], name="nine dB")
                follows("another put in its place changes it again", f"QA.S.results.fr && Math.abs(QA.S.results.fr.results.channels.L.gain1k - ({g0})) > 8", 10, say="QA.S.results.fr.results.channels.L.gain1k")
                c.set_fr_curve(points=None)
                follows("and taking it away puts it back", f"QA.S.results.fr && Math.abs(QA.S.results.fr.results.channels.L.gain1k - ({g0})) < 0.01", 10)
                c.set(fr={"corr": "Off"})
                c.view(page="noise")
                follows("the noise on show", "QA.S.results.noise && QA.S.results.noise.results", 10)
                n0 = js("QA.S.results.noise.results.channels.L.rms")
                c.set_weighting(points=[[20, -20.0], [20000, -20.0]], name="minus twenty")
                c.set(noise={"weight": "User"})
                follows("a weighting curve put over the API is applied to the noise on show", f"QA.S.results.noise && QA.S.results.noise.results.channels.L.rms < ({n0}) - 15", 10)
                c.set_weighting(points=[[20, -10.0], [20000, -10.0]], name="minus ten")
                follows("and replacing it re-reads it", f"QA.S.results.noise && Math.abs(QA.S.results.noise.results.channels.L.rms - (({n0}) - 10)) < 1", 10)
                c.set(noise={"weight": "None"})
                c.set_weighting(points=None)
            if section("project"):
                c.edit_project(name="Renamed from outside", operator="A script")
                follows("the project renamed over the API", "/Renamed from outside/.test(document.getElementById('nav').textContent)", 10)
                c.save_preset("thd", "kept from outside")
                c.view(page="thd")
                follows("a setup saved over the API is on offer", "QA.S.server.presets.thd.some(function (p) { return p.name === 'kept from outside'; })", 10)
                c.set_parts(loads=[{"name": "from outside", "ohms": 8, "watts": 50}], dividers=[])
                c.view(page="session")
                follows("a part added over the API is in the list on the Project page", "/from outside/.test(document.getElementById('main').textContent) && QA.S.server.parts.loads.length === 1", 10)
                follows("and the project's log is kept up with", "QA.S.log.length > 5 && /Renamed|renamed|name/.test(document.getElementById('main').textContent)", 10)
                c.set_prefs(openLastAtStart=True)
                c.close_project()
                follows("the project closed over the API: the welcome screen", "!document.getElementById('welcome').classList.contains('hidden')", 10)
                follows("with a preference changed over the API showing as set", "(document.querySelector('[data-act=\"pref-open-last\"][data-v=\"true\"]') || document.body).getAttribute('aria-pressed') === 'true'", 8, "welcome")
                c.set_prefs(openLastAtStart=False)
                follows("and set back", "(document.querySelector('[data-act=\"pref-open-last\"][data-v=\"false\"]') || document.body).getAttribute('aria-pressed') === 'true'", 8)
            if section("window"):
                # -- what belongs to the window itself, asked for by a script ------------------------------------------------
                if not c.project():
                    c.open_project(c.projects()["recent"][0]["path"])
                need("thd")
                c.view(page="thd")
                c.set(thd={"view": "Spectrum"})
                follows("the distortion page, its spectrum", "QA.page() === 'thd' && QA.graph.model() && QA.graph.model().kind === 'spectrum'", 10)
                r = c.window("theme-light")
                follows("the window asked for its light appearance takes it (done: %s)" % r["done"], "QA.theme() === 'light'" if r["done"] else "false", 5, "light")
                r = c.window("theme-dark")
                follows("and its dark one", "QA.theme() === 'dark'" if r["done"] else "false", 5)
                r = c.window("topic-thdn")
                follows("a Guide topic opened from outside", "QA.S.ui.guide && QA.S.ui.topic === 'thdn' && !document.getElementById('guide').classList.contains('hidden')" if r["done"] else "false", 5, "topic")
                c.window("guide")
                r = c.window("zoom", x0=900.0, x1=1100.0)
                follows("the spectrum zoomed from outside: 900 Hz to 1.1 kHz", "QA.graph.model().x.lo >= 890 && QA.graph.model().x.hi <= 1110" if r["done"] else "false", 8, "zoomed")
                r = c.window("zoom-reset")
                follows("and back to the whole band", "QA.graph.model().x.lo < 100 && QA.graph.model().x.hi > 15000" if r["done"] else "false", 8)
                r = c.window("zoom-reset")
                follows("an ask with nothing to do says so", "true" if r["done"] is False and r["reason"] else "false", 1)
                r = c.window("layout-B")
                follows("the settings moved to the other side from outside", "QA.S.ui.arr === 'B'" if r["done"] else "false", 5)
                c.window("layout-A")
                # how the window looks, read back; and the rest of what is the window's own
                w = c.window("looks")["window"] or {}
                follows("a script reads how the window looks: its page, layout, appearance and the graph's ranges",
                        "true" if w.get("page") == "thd" and w.get("layout") == "A" and w.get("appearance") == "dark" and (w.get("graph") or {}).get("kind") == "spectrum" and w["graph"]["x"][0] < 100 and "thdn" in w.get("tiles", []) else "false", 1, say=json.dumps(json.dumps(w)[:300]))
                f0 = c.results("thd", graph=False)["results"]["channels"]["L"].get("fundamentalHz") or 1000.0
                w = c.window("cursor", x=f0)["window"] or {}
                cur = w.get("cursor") or {}
                follows("a cursor placed from outside reads the tone: " + " · ".join(cur.get("readings", []))[:90], "!!document.querySelector('#plotOverlay .cursor-tip')" if cur and abs(cur["x"] - f0) < 30 and len(cur["readings"]) >= 2 else "false", 5, "cursor")
                c.window("cursor-clear")
                c.window("snap", on=False)                         # a pin where asked, not at the nearest peak
                w = c.window("pin", x=2 * f0)["window"] or {}
                w = c.window("pin", x=3 * f0)["window"] or {}
                follows("two readings pinned from outside, at the second and third harmonics", "document.querySelectorAll('#plotOverlay .pin').length === 2" if len(w.get("pins", [])) == 2 and abs(w["pins"][0]["x"] - 2 * f0) < 60 else "false", 5, "pins")
                w = c.window("pin-remove", n=0)["window"] or {}
                c.window("snap", on=True)
                follows("one taken off again", "document.querySelectorAll('#plotOverlay .pin').length === 1" if len(w.get("pins", [])) == 1 else "false", 5)
                c.window("pins-clear")
                w = c.window("marker", id="tone")["window"] or {}
                follows("a marker's card opened from outside", "QA.S.ui.mk === 'tone'" if (w.get("graph") or {}).get("marker") == "tone" else "false", 5, "marker")
                c.window("marker-close")
                w = c.window("channel", channel="R", shown=False)["window"] or {}
                follows("the right channel's trace hidden from outside", "QA.S.ui.showR === false" if w.get("channels") == {"L": True, "R": False} else "false", 5)
                c.window("channel", channel="R", shown=True)
                w = c.window("tile", tile="thdn", shown=False)["window"] or {}
                follows("a reading's tile hidden from outside", "!document.querySelector('#tiles .tile[data-tile=\"thdn\"]')" if "thdn" in w.get("tilesOff", []) and "thdn" not in w.get("tiles", ["thdn"]) else "false", 5)
                w = c.window("tiles-all")["window"] or {}
                follows("and every tile brought back", "!!document.querySelector('#tiles .tile[data-tile=\"thdn\"]')" if w.get("tilesOff") == [] else "false", 5)
                w = c.window("fold", panel="thd:Generator", folded=True)["window"] or {}
                follows("a panel folded from outside", "!!document.querySelector('#panels .panel.folded')" if "thd:Generator" in w.get("folded", []) else "false", 5, "folded")
                c.window("fold", panel="thd:Generator", folded=False)
                w = c.window("dates", format="ISO")["window"] or {}
                follows("the dates written the ISO way from outside", "QA.S.ui.dates === 'ISO'" if w.get("dates") == "ISO" else "false", 5)
                c.window("dates", format="Auto")
                w = c.window("plot-height", px=520)["window"] or {}
                follows("the graph made taller from outside", "Math.abs(document.getElementById('plotBox').getBoundingClientRect().height - 520) < 2" if w.get("plotHeight") == 520 else "false", 5, "taller")
                c.window("plot-height", px=380)
                need("tvf")
                c.view(page="tvf")
                follows("the sweep's table of steps", "QA.page() === 'tvf' && !!document.querySelector('#steps [data-table=steps-tvf]') && document.querySelectorAll('#steps .table-row').length > 3", 10)
                first = js("document.querySelector('#steps .table-row').textContent.slice(0, 12)")
                w = c.window("sort", table="steps-tvf", column="x", descending=True)["window"] or {}
                follows("a table sorted from outside: the highest frequency first", f"document.querySelector('#steps .table-row').textContent.slice(0, 12) !== {json.dumps(first)}" if (w.get("sort") or {}).get("steps-tvf") == {"key": "x", "dir": -1} else "false", 5, "sorted", say="JSON.stringify(QA.S.ui.sort)")
                c.window("sort", table="steps-tvf", column="i")
                # the ranges typed in the window itself (Axes, above the graph): the same zoom, by number
                js("document.querySelector('[data-act=axes-toggle]').click()")
                follows("Axes opens four fields for the graph's ranges", "document.querySelectorAll('.axes-row input[data-axes]').length === 4", 5)
                js("(function () { var f = function (k, v) { var e = document.querySelector('[data-axes=' + k + ']'); e.value = v; }; f('x0', '100'); f('x1', '10k'); document.querySelector('[data-act=axes-apply]').click(); return true; })()")
                follows("100 and 10k typed and applied: the graph runs from 100 Hz to 10 kHz", "QA.graph.model().zoomed && Math.abs(QA.graph.model().x.lo - 100) < 1e-6 && Math.abs(QA.graph.model().x.hi - 10000) < 1e-6", 5, "axes")
                w = c.window("looks")["window"] or {}
                follows("and a script reads the same ranges back", "true" if (w.get("graph") or {}).get("x") == [100, 10000] and w["graph"]["zoomed"] == 1 else "false", 1)
                c.window("zoom-reset")
                js("document.querySelector('[data-act=axes-toggle]').click()")
                r = c.window("dates", format="Sideways")
                follows("an ask the window can't meet says so and changes nothing", "QA.S.ui.dates === 'Auto'" if r["done"] is False and (r["window"] or {}).get("dates") == "Auto" else "false", 2)
                c.view(page="thd")
            c.disconnect()
            follows("the analyzer let go over the API shows as not connected", "QA.S.server && !QA.S.server.analyzer.connected", 10)
            errs = js("JSON.stringify(QA.errors || [])")
            if errs and errs != "[]":
                failed.append("window errors")
                print("UNMET the window reported errors:", errs, flush=True)
        except Exception as e:      # noqa: BLE001 - whatever stops the drive is the result
            import traceback
            traceback.print_exc()
            failed.append(f"stopped: {e}")
        finally:
            window.destroy()

    webview.start(drive, private_mode=True)
    ctl.shutdown()
    srv.stop()
    shutil.rmtree(tmp, ignore_errors=True)
    print(f"{len(done)} followed, {len(failed)} unmet" + ("".join("\n  unmet: " + f for f in failed)), flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
