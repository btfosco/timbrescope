"""A client for the app's HTTP API, for scripts and for Claude Code (see docs/api.md).

    from app.client import Client
    c = Client()                         # finds the running app through ~/.timbrescope/api.json
    c.connect(demo=False)
    c.set(thd={"freq": 1000, "level": -6})
    c.confirm_hookup(by="Brian, in chat: balanced stereo loopback")
    job = c.run("thd", wait=True)
    print(c.results("thd")["results"]["channels"]["L"]["thdn"])

And from the shell: python -m app.client --help"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

from .settings import MEASUREMENTS

API_FILE = Path.home() / ".timbrescope" / "api.json"       # app.CONFIG_DIR (spelt out: the client stands alone)


class ClientError(Exception):
    def __init__(self, status: int, code: str, message: str, body: Optional[dict] = None):
        super().__init__(f"{status} {code}: {message}")
        self.status, self.code, self.message, self.body = status, code, message, body or {}


class Client:
    def __init__(self, url: Optional[str] = None, token: Optional[str] = None, api_file: Path = API_FILE, timeout: float = 30.0):
        if url is None or token is None:
            try:
                info = json.loads(Path(api_file).read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                raise ClientError(0, "no_app", f"The app isn't running, or {api_file} is missing: start it with python -m app")
            url, token = url or info["url"], token or info["token"]
        self.url, self.token, self.timeout = url.rstrip("/"), token, timeout

    # -- transport ------------------------------------------------------------------------------------------------------
    def request(self, method: str, path: str, body: Optional[dict] = None, query: Optional[dict] = None,
                timeout: Optional[float] = None, raw: bool = False):
        url = self.url + path + ("?" + urllib.parse.urlencode(query) if query else "")
        data = None if body is None else json.dumps(body).encode("utf-8")
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Authorization", "Bearer " + self.token)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as r:
                payload = r.read()
                return payload if raw else json.loads(payload.decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                err = json.loads(e.read().decode("utf-8")).get("error", {})
            except Exception:
                err = {}
            raise ClientError(e.code, err.get("code", "http_error"), err.get("message", str(e)), err) from None
        except urllib.error.URLError as e:
            raise ClientError(0, "unreachable", f"Can't reach the app at {self.url}: {e.reason}") from None

    def get(self, path, **query):
        return self.request("GET", path, query=query or None)

    # -- the API, one method per endpoint ----------------------------------------------------------------------------------
    def index(self):
        return self.get("/api/v1")

    def state(self, after: int = -1, timeout: float = 25.0):
        q = {"after": after, "timeout": timeout} if after >= 0 else None
        return self.request("GET", "/api/v1/state", query=q, timeout=timeout + 10)

    def status(self):
        return self.get("/api/v1/status")

    def connect(self, demo: Optional[bool] = None, rate: Optional[int] = None):
        body = {k: v for k, v in {"demo": demo, "rate": rate}.items() if v is not None}
        return self.request("POST", "/api/v1/connect", body, timeout=60)

    def disconnect(self):
        return self.request("POST", "/api/v1/disconnect", {})

    def calibration(self):
        return self.get("/api/v1/calibration")

    def schema(self):
        return self.get("/api/v1/schema")

    def settings(self):
        return self.get("/api/v1/settings")

    def set(self, **groups):
        """Change settings: set(thd={"freq": 1000}, path={"chan": "Both"})."""
        return self.request("PATCH", "/api/v1/settings", groups, timeout=60)

    def undo(self):
        """Take back the last change to the settings: {settings, changes, did: {labels, where, n}, undo, redo}."""
        return self.request("POST", "/api/v1/settings/undo", {})

    def redo(self):
        return self.request("POST", "/api/v1/settings/redo", {})

    def set_defaults(self, keys):
        """Put settings back to a new project's: keys like ["thd.fft", "thd.win"]."""
        return self.request("POST", "/api/v1/settings/defaults", {"keys": list(keys)})

    def revert(self, measurement: str, kind: str):
        return self.request("POST", "/api/v1/settings/revert", {"measurement": measurement, "kind": kind}, timeout=60)

    def hookup(self):
        return self.get("/api/v1/hookup")

    def confirm_hookup(self, by: str, checks: Optional[List[bool]] = None):
        """Confirm every check of the current hookup. Only after the person at the bench has confirmed the hookup."""
        if checks is None:
            checks = [True] * len(self.hookup()["checks"])
        return self.request("POST", "/api/v1/hookup/confirm", {"checks": checks, "by": by})

    def revoke_hookup(self):
        return self.request("POST", "/api/v1/hookup/revoke", {})

    def clear_alerts(self, kind=None):
        return self.request("POST", "/api/v1/alerts/clear", {"kind": kind} if kind else {})

    @staticmethod
    def _shown(body: dict, show: Optional[bool]) -> dict:
        """show: whether the window goes to the measurement's page (None: as the preference followRuns has it)."""
        return body if show is None else dict(body, show=bool(show))

    def run(self, measurement: str, wait: bool = False, timeout: float = 600, show: Optional[bool] = None):
        job = self.request("POST", "/api/v1/run", self._shown({"measurement": measurement}, show))
        return self.wait(job["id"], timeout) if wait else job

    def repeat(self, measurement: str, show: Optional[bool] = None):
        """Run a measurement again and again; cancel(job["id"]) stops it and keeps the last pass as a run."""
        return self.request("POST", "/api/v1/repeat", self._shown({"measurement": measurement}, show))

    def sequence(self, measurements: List[str], wait: bool = False, timeout: float = 1800, show: Optional[bool] = None):
        """Several measurements one after the other as one job, each as its page is set."""
        job = self.request("POST", "/api/v1/sequence", self._shown({"measurements": list(measurements)}, show))
        return self.wait(job["id"], timeout) if wait else job

    def job(self, jid: str):
        return self.get(f"/api/v1/jobs/{jid}")

    def job_points(self, jid: str, after: int = 0, series: Optional[int] = None):
        """The points of the sweep a job is running, as far as it has got: {measurement, series, xUnit, count, after,
        points}. Pass the count and the series you hold to get only what is new."""
        return self.get(f"/api/v1/jobs/{jid}/points", **{k: v for k, v in {"after": after, "series": series}.items() if v is not None})

    def wait(self, jid: str, timeout: float = 600):
        """Wait for a job, polling in slices so long jobs don't hit HTTP timeouts. Returns when it finishes, or when it
        waits for the person at the bench (state "waiting": its prompt says what to do; then continue_job)."""
        import time
        end = time.monotonic() + timeout
        while True:
            left = end - time.monotonic()
            j = self.request("GET", f"/api/v1/jobs/{jid}/wait", query={"timeout": max(0.1, min(60.0, left))}, timeout=75)
            if j["state"] != "running" or left <= 0:
                return j

    def cancel(self, jid: str):
        return self.request("POST", f"/api/v1/jobs/{jid}/cancel", {})

    def recipes(self):
        """Every recipe: built in, your own, and planned."""
        return self.get("/api/v1/recipes")["recipes"]

    def recipe(self, recipe_id: str):
        return self.get(f"/api/v1/recipes/{recipe_id}")

    def save_recipe(self, recipe: dict, recipe_id: Optional[str] = None):
        """Keep a recipe of your own (recipe_id: replace that one)."""
        if recipe_id:
            return self.request("PUT", f"/api/v1/recipes/{recipe_id}", recipe)
        return self.request("POST", "/api/v1/recipes", recipe)

    def copy_recipe(self, recipe_id: str, name: Optional[str] = None):
        return self.request("POST", f"/api/v1/recipes/{recipe_id}/copy", {"name": name} if name else {})

    def delete_recipe(self, recipe_id: str):
        return self.request("DELETE", f"/api/v1/recipes/{recipe_id}")

    def run_recipe(self, recipe_id: str, wait: bool = False, timeout: float = 3600, show: Optional[bool] = None):
        """Run a recipe. It waits wherever a step asks something (state waiting): continue_job, once the person at the
        bench has done it. wait: until it ends or waits."""
        job = self.request("POST", f"/api/v1/recipes/{recipe_id}/run", self._shown({}, show))
        return self.wait(job["id"], timeout) if wait else job

    def recipe_runs(self):
        return self.get("/api/v1/recipe-runs")["recipeRuns"]

    def speaker(self):
        """The project's own loudspeaker impedance: {speaker: {name, points: [[Hz, ohms, degrees]]} or None}."""
        return self.get("/api/v1/speaker")

    def set_speaker(self, points=None, name: Optional[str] = None, path: Optional[str] = None, run: Optional[str] = None):
        """Set it from points, a ZMA-style text file, or an Impedance run of the project; zout.spk "Imported" then uses it."""
        return self.request("PUT", "/api/v1/speaker", {k: v for k, v in {"points": points, "name": name, "path": path, "run": run}.items() if v is not None})

    def delete_speaker(self):
        return self.request("DELETE", "/api/v1/speaker")

    def parts(self):
        """The bench's own parts, kept with the app: {loads: [{name, ohms, watts}], dividers: [{name, db, maxV}]}."""
        return self.get("/api/v1/parts")

    def set_parts(self, loads=None, dividers=None):
        """Replace the parts list (what is left out is kept as it is)."""
        now = self.parts()
        return self.request("PUT", "/api/v1/parts", {"loads": now["loads"] if loads is None else list(loads),
                                                    "dividers": now["dividers"] if dividers is None else list(dividers)})

    def limits(self):
        """The limits beyond each measurement's own: {rules: [...], curves: {fr|tvf: {name, points}}}."""
        return self.get("/api/v1/limits")

    def set_limit_rules(self, rules):
        """Replace the limits on readings: [{meas, reading, channel? (LR, L, R), min?, max?, margin?}]; a reading is named
        as the readings table names it."""
        return self.request("PUT", "/api/v1/limits/rules", {"rules": list(rules)})

    def set_limit_curve(self, measurement: str, points=None, name: Optional[str] = None, path: Optional[str] = None):
        """A limit curve for fr or tvf: points [[Hz, lowest, highest], ...], or path to a text file of such lines."""
        body = {k: v for k, v in {"points": points, "name": name, "path": path}.items() if v is not None}
        return self.request("PUT", f"/api/v1/limits/curve/{measurement}", body)

    def delete_limit_curve(self, measurement: str):
        return self.request("DELETE", f"/api/v1/limits/curve/{measurement}")

    def baseline(self):
        """The analyzer's own readings as "Check the analyzer" last kept them: {baseline (None: none kept), serial, rate,
        wiring, kept: [...]}."""
        return self.get("/api/v1/baseline")

    def forget_baseline(self):
        return self.request("DELETE", "/api/v1/baseline")

    def continue_job(self, jid: str, by: str, answer: Optional[str] = None):
        """A waiting job: carry on, only once the person at the bench has done what its prompt asks. answer: what they
        typed, where the prompt asks for something to note down."""
        body = {"by": by}
        if answer is not None:
            body["answer"] = answer
        return self.request("POST", f"/api/v1/jobs/{jid}/continue", body)

    def live_start(self, measurement: str, show: Optional[bool] = None):
        return self.request("POST", "/api/v1/live/start", self._shown({"measurement": measurement}, show), timeout=60)

    def live_stop(self):
        return self.request("POST", "/api/v1/live/stop", {}, timeout=60)

    def outputs_off(self):
        """Silence the analyzer now, whatever is playing: a running job is cancelled, live and the tone between runs stop."""
        return self.request("POST", "/api/v1/outputs/off", {}, timeout=60)

    def import_ltspice(self, path=None, text=None, name=None, traces=None, f0=None, cycles=None):
        """A simulation from LTspice: an AC analysis or a transient, as a text export or the .raw file. traces: names to
        take from a .raw; f0, cycles: a transient's fundamental and how many of its last cycles to analyse."""
        return self.request("POST", "/api/v1/references", {k: v for k, v in (("path", path), ("text", text), ("name", name), ("traces", traces),
                                                                             ("f0", f0), ("cycles", cycles)) if v}, timeout=120)

    def reference(self, ref_id: str):
        return self.request("GET", f"/api/v1/references/{ref_id}")

    def show_reference(self, ref_id: str, shown: bool = True):
        return self.request("PUT", f"/api/v1/references/{ref_id}", {"shown": shown})

    def delete_reference(self, ref_id: str):
        return self.request("DELETE", f"/api/v1/references/{ref_id}")

    def fr_correction(self):
        return self.request("GET", "/api/v1/fr/correction")

    def store_fr_calibration(self, run_id: Optional[str] = None):
        return self.request("POST", "/api/v1/fr/calibration", {"runId": run_id} if run_id else {})

    def clear_fr_calibration(self):
        return self.request("DELETE", "/api/v1/fr/calibration")

    def set_fr_curve(self, points=None, path: Optional[str] = None, name: Optional[str] = None):
        """points [[Hz, dB] or [Hz, dB, degrees], ...], or path to a text file; neither clears the curve."""
        body = {"path": path} if path else {"points": points}
        if name:
            body["name"] = name
        return self.request("PUT", "/api/v1/fr/curve", body)

    def set_weighting(self, points=None, path: Optional[str] = None, name: Optional[str] = None):
        """The user weighting curve: points [[Hz, dB], ...], or path to a two-column text file; neither clears it."""
        body = {"path": path} if path else {"points": points}
        if name:
            body["name"] = name
        return self.request("PUT", "/api/v1/weighting", body)

    def set_generator_reference(self, dbv: Optional[float] = None, run_id: Optional[str] = None, measurement: Optional[str] = None):
        """0 dBrG: a level in dBV, or the generator level a run used (default: the Level & distortion run on show)."""
        return self.request("POST", "/api/v1/generator-reference", {k: v for k, v in (("dbv", dbv), ("runId", run_id), ("measurement", measurement)) if v is not None})

    def setup(self):
        return self.request("GET", "/api/v1/setup")

    def apply_setup(self, setup=None, path=None):
        return self.request("POST", "/api/v1/setup", {"path": path} if path else {"setup": setup})

    def export_setup(self, path: str):
        return self.request("POST", "/api/v1/setup/export", {"path": path})

    def templates(self):
        return self.request("GET", "/api/v1/templates")

    def save_template(self, name: str):
        return self.request("POST", "/api/v1/templates", {"name": name})

    def delete_template(self, name: str):
        return self.request("DELETE", "/api/v1/templates/" + urllib.parse.quote(name, safe=""))

    def export_project(self, path: str):
        return self.request("POST", "/api/v1/project/export", {"path": path}, timeout=300)

    def import_project(self, path: str, folder=None):
        return self.request("POST", "/api/v1/projects/import", {"path": path, "folder": folder} if folder else {"path": path}, timeout=300)

    def set_note(self, run_id: str, note: str):
        return self.request("PUT", f"/api/v1/runs/{run_id}/note", {"note": note})

    def export_runs(self, run_ids: List[str], path: str):
        """Runs of the open project, recordings and all, as one archive (.qa403runs.zip) another project can import."""
        return self.request("POST", "/api/v1/runs/export", {"runIds": run_ids, "path": path}, timeout=300)

    def runs_in(self, path: str):
        """The runs in a runs archive, a project's export (.zip) or a project folder."""
        return self.request("POST", "/api/v1/runs/import", {"path": path, "list": True}, timeout=120)

    def import_runs(self, path: str, run_ids: Optional[List[str]] = None):
        """Copy runs from such a source into the open project: all, or the ones named by the source's numbers."""
        body = {"path": path}
        if run_ids is not None:
            body["runIds"] = run_ids
        return self.request("POST", "/api/v1/runs/import", body, timeout=300)

    def set_run_name(self, run_id: str, name: str):
        return self.request("PUT", f"/api/v1/runs/{run_id}/name", {"name": name})

    def presets(self, measurement: Optional[str] = None):
        """Saved setups: every measurement's ({measurement: [...]}), or one measurement's list."""
        if measurement:
            return self.request("GET", f"/api/v1/presets/{measurement}")["presets"]
        return self.request("GET", "/api/v1/presets")["presets"]

    def save_preset(self, measurement: str, name: str, settings: Optional[dict] = None, limit: Optional[float] = None):
        body = {"name": name}
        if settings is not None:
            body["settings"] = settings
        if limit is not None:
            body["limit"] = limit
        return self.request("PUT", f"/api/v1/presets/{measurement}", body)

    def apply_preset(self, measurement: str, name: str):
        return self.request("POST", f"/api/v1/presets/{measurement}/apply", {"name": name})

    def delete_preset(self, measurement: str, name: str):
        return self.request("DELETE", f"/api/v1/presets/{measurement}/" + urllib.parse.quote(name, safe=""))

    def trash(self):
        return self.request("GET", "/api/v1/trash")

    def restore_run(self, run_id: str):
        return self.request("POST", f"/api/v1/trash/{run_id}/restore", {})

    def empty_trash(self):
        return self.request("DELETE", "/api/v1/trash")

    def set_annotations(self, run_id: str, annotations: list):
        return self.request("PUT", f"/api/v1/runs/{run_id}/annotations", {"annotations": annotations})

    def export_png(self, run_id=None, measurement=None, view=None, theme="light", width=None, height=None, overlays=None,
                   zoom=None, title=None, stamp=None):
        """overlays: run ids, or True for the ones on the window's graph; zoom {x0, x1, y0, y1}; stamp: True or text."""
        return self.request("POST", "/api/v1/export/png", {k: v for k, v in (
            ("runId", run_id), ("measurement", measurement), ("view", view), ("theme", theme), ("width", width), ("height", height),
            ("overlays", overlays), ("zoom", zoom), ("title", title), ("stamp", stamp)) if v is not None})

    def step_preview(self, run_id: str, i: int):
        return self.request("GET", f"/api/v1/runs/{run_id}/steps/{int(i)}")

    def live_record(self, seconds: float = 10.0):
        return self.request("POST", "/api/v1/live/record", {"seconds": seconds})

    def live_record_stop(self):
        return self.request("POST", "/api/v1/live/record/stop", {})

    def diagnostics_bundle(self):
        return self.request("POST", "/api/v1/diagnostics/bundle", {}, timeout=120)

    def live_peak_reset(self):
        return self.request("POST", "/api/v1/live/peak/reset", {})

    def live_latest(self, after: int = 0):
        return self.get("/api/v1/live/latest", after=after)["latest"]

    def live_keep(self):
        return self.request("POST", "/api/v1/live/keep", {})

    def results(self, measurement: str, graph: bool = True):
        return self.get("/api/v1/results/" + measurement, **({} if graph else {"graph": 0}))

    def spectrum(self, measurement: str, fmin: float, fmax: float, run: Optional[str] = None):
        """The spectrum of the run on show between fmin and fmax Hz at full resolution (thd, noise, gen, imd)."""
        q = {"fmin": fmin, "fmax": fmax}
        if run:
            q["run"] = run
        return self.request("GET", f"/api/v1/results/{measurement}/spectrum", query=q)

    def compare(self, measurement: str, runs=None, csv: bool = False):
        """Runs of one measurement side by side: {runs, rows: [{reading, L: [...], R: [...], deltaL, deltaR}], delta}.
        runs: ids in column order (left out: the runs laid over the graph, then the run on show). csv: the table as CSV text."""
        q = {k: v for k, v in {"runs": ",".join(runs) if runs else None, "format": "csv" if csv else None}.items() if v}
        if csv:
            return self.request("GET", f"/api/v1/compare/{measurement}", query=q, raw=True).decode("utf-8")
        return self.get(f"/api/v1/compare/{measurement}", **q)

    def save_compare(self, measurement: str, runs=None):
        """That table written as a CSV into the project's reports folder: {path, name, rows, runs}."""
        return self.request("POST", f"/api/v1/compare/{measurement}/save", {"runs": list(runs)} if runs else {})

    def readings(self, measurement: str):
        """The run on show's readings as rows of [reading, L, R], with its summary, verdict and checks."""
        return self.get(f"/api/v1/results/{measurement}/readings")

    def plot(self, measurement: Optional[str] = None, run: Optional[str] = None, view: Optional[str] = None,
             width: int = 1200, height: int = 520, theme: str = "light", out: Optional[str] = None) -> bytes:
        path = f"/api/v1/runs/{run}/plot.png" if run else f"/api/v1/results/{measurement}/plot.png"
        q = {k: v for k, v in {"view": view, "width": width, "height": height, "theme": theme}.items() if v is not None}
        png = self.request("GET", path, query=q, raw=True, timeout=60)
        if out:
            Path(out).write_bytes(png)
        return png

    def runs(self, suspect: bool = False):
        """The project's runs; suspect: only those marked suspect (each run's `flags` says why)."""
        return self.get("/api/v1/runs", **({"suspect": 1} if suspect else {}))["runs"]

    def run_audio(self, run_id: str, out: Optional[str] = None, part: Optional[str] = None, normalise: bool = False) -> bytes:
        """A run's recording as WAV bytes (2 channels, 32-bit float, 1.0 = 1 V at the input); out: also written there."""
        q = {k: v for k, v in (("part", part), ("normalise", 1 if normalise else None)) if v}
        wav = self.request("GET", f"/api/v1/runs/{run_id}/audio.wav", query=q, raw=True, timeout=120)
        if out:
            Path(out).write_bytes(wav)
        return wav

    def export_run_audio(self, run_id: str, path: Optional[str] = None, part: Optional[str] = None, normalise: bool = False):
        """Have the app write a run's recording to a WAV file (the project's recordings folder without a path)."""
        return self.request("POST", f"/api/v1/runs/{run_id}/audio", {k: v for k, v in (("path", path), ("part", part), ("normalise", normalise)) if v})

    def run_csv(self, run_id: str, out: Optional[str] = None) -> str:
        """A run's data as CSV text (details, readings, every graph point); out: also written there."""
        text = self.request("GET", f"/api/v1/runs/{run_id}/data.csv", raw=True, timeout=120).decode("utf-8")
        if out:
            Path(out).write_text(text, encoding="utf-8")
        return text

    def download(self, path: str, out: Optional[str] = None) -> bytes:
        """A file the app made (a report, a picture, a recording, an archive), by its path inside the data directory."""
        data = self.request("GET", "/api/v1/files", query={"path": path}, raw=True, timeout=300)
        if out:
            Path(out).write_bytes(data)
        return data

    def set_prefs(self, **prefs):
        """App preferences, e.g. set_prefs(openLastAtStart=True), set_prefs(followRuns=False)."""
        return self.request("PATCH", "/api/v1/prefs", prefs)

    def forget_recent(self, path: str):
        """Take a project off the recent list (nothing on disk is touched)."""
        return self.request("DELETE", "/api/v1/projects/recent", {"path": path})

    def dialog(self, kind: str = "open", types: Optional[List[str]] = None, name: Optional[str] = None, start: Optional[str] = None):
        """A native dialog in the app's window (kind: folder, open or save); the person at the Mac answers it."""
        return self.request("POST", "/api/v1/dialog", {k: v for k, v in (("kind", kind), ("types", types), ("name", name), ("start", start)) if v}, timeout=600)

    def run_record(self, rid: str):
        return self.get(f"/api/v1/runs/{rid}")

    def run_results(self, rid: str, graph: bool = True):
        """A run analysed again with the current analysis settings."""
        return self.get(f"/api/v1/runs/{rid}/results", **({} if graph else {"graph": 0}))

    def reveal(self, path: str):
        return self.request("POST", "/api/v1/reveal", {"path": path})

    def selftest(self):
        return self.get("/api/v1/selftest")

    def quit(self):
        return self.request("POST", "/api/v1/quit", {})

    def open_run(self, rid: str):
        return self.request("POST", f"/api/v1/runs/{rid}/open", {})

    def delete_run(self, rid: str):
        return self.request("DELETE", f"/api/v1/runs/{rid}")

    def overlays(self, measurement: str, run_ids: List[str]):
        return self.request("PUT", f"/api/v1/overlays/{measurement}", {"runIds": run_ids})

    def window(self, command: str, timeout: float = 3.0, **args):
        """Ask the window to do something of its own, and hear how it then looks: window("looks"), window("theme-dark"),
        window("topic-thd"), window("zoom", x0=900, x1=1100), window("zoom-reset"), window("cursor", x=1000),
        window("pin", x=2000), window("channel", channel="R", shown=False), window("tile", tile="thdn", shown=False),
        window("fold", panel="thd:Generator"), window("dates", format="ISO"), window("layout-B"). Returns {done, reason,
        window}: window is how it looks afterwards (None when no window is open), with the cursor's and pins' readings."""
        return self.request("POST", "/api/v1/window", {"command": command, "args": args, "timeout": timeout}, timeout=timeout + 10)

    def view(self, page: Optional[str] = None):
        """The page the window shows; with a page, show it."""
        if page is None:
            return self.get("/api/v1/view")
        return self.request("PUT", "/api/v1/view", {"page": page})

    def project(self):
        """The open project, or None on the welcome screen."""
        return self.get("/api/v1/project")["project"]

    def projects(self):
        """{folder, projects, recent, prefs}."""
        return self.get("/api/v1/projects")

    def new_project(self, name: str, location: Optional[str] = None, **fields):
        body = {"name": name, "fields": fields}
        if location:
            body["location"] = location
        return self.request("POST", "/api/v1/projects", body)["project"]

    def open_project(self, path: str):
        return self.request("POST", "/api/v1/projects/open", {"path": str(path)})["project"]

    def save_project_as(self, name: str = "", location: Optional[str] = None, include_runs: bool = True):
        body = {"name": name, "includeRuns": include_runs}
        if location:
            body["location"] = location
        return self.request("POST", "/api/v1/project/save-as", body)["project"]

    def delete_project(self, confirm: str):
        """Delete the open project's folder and everything in it. confirm: the project's name, as a guard."""
        return self.request("DELETE", "/api/v1/project", {"confirm": confirm})

    def close_project(self):
        return self.request("POST", "/api/v1/project/close", {})

    def edit_project(self, **fields):
        return self.request("PATCH", "/api/v1/project", fields)["project"]

    def log(self, after: int = 0, everything: bool = False):
        """The project's log after entry `after`; everything: with the older entries archived beside the project."""
        return self.get("/api/v1/log", after=after, **({"all": 1} if everything else {}))["log"]

    def report(self, fmt: str = "both", run_ids: Optional[List[str]] = None, scope: Optional[str] = None,
               sections: Optional[dict] = None, theme: str = "light", title: Optional[str] = None, views=None,
               margin_db: Optional[float] = None):
        """views: "shown" (each run's own view), "all", a list of views, or {measurement: [views]}; sections also take
        grades, contents, harmonics and combined; margin_db: how close to its limit a pass counts as marginal."""
        body = {"format": fmt, "theme": theme}
        for k, v in (("runIds", run_ids), ("scope", scope), ("sections", sections), ("title", title), ("views", views)):
            if v:
                body[k] = v
        if margin_db is not None:
            body["marginDb"] = margin_db
        return self.request("POST", "/api/v1/report", body, timeout=300)

    def help(self):
        return self.get("/api/v1/help")


# -- the command line ----------------------------------------------------------------------------------------------------------
def _parse_value(v: str):
    try:
        return json.loads(v)
    except json.JSONDecodeError:
        return v


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m app.client", description="Drive the running Timbrescope app (docs/api.md).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("state", help="the whole app state")
    sub.add_parser("status", help="the analyzer")
    p = sub.add_parser("connect", help="connect to the analyzer")
    p.add_argument("--demo", action="store_true")
    p.add_argument("--rate", type=int)
    sub.add_parser("disconnect")
    sub.add_parser("schema")
    sub.add_parser("settings")
    p = sub.add_parser("set", help="change settings: set thd.freq=1000 thd.level=-6 path.chan=Both")
    p.add_argument("pairs", nargs="+")
    p = sub.add_parser("revert", help="undo: revert thd run|applied")
    p.add_argument("measurement")
    p.add_argument("kind", choices=["run", "applied"])
    sub.add_parser("hookup", help="the hookup checks")
    p = sub.add_parser("confirm", help="confirm the hookup (only after the person at the bench has)")
    p.add_argument("--by", required=True, help="who confirmed it, and how")
    sub.add_parser("revoke")
    p = sub.add_parser("run", help="run a measurement")
    p.add_argument("measurement", choices=list(MEASUREMENTS))
    p.add_argument("--wait", action="store_true")
    p.add_argument("--no-show", action="store_true", help="leave the window on the page it shows")
    p = sub.add_parser("sequence", help="run a sequence")
    p.add_argument("measurements", nargs="*")
    p.add_argument("--wait", action="store_true")
    p.add_argument("--no-show", action="store_true", help="leave the window on the page it shows")
    p = sub.add_parser("job")
    p.add_argument("id")
    p = sub.add_parser("wait")
    p.add_argument("id")
    p = sub.add_parser("cancel")
    p.add_argument("id")
    p = sub.add_parser("continue", help="a waiting job (a load swap): carry on, only once the person at the bench has done it")
    p.add_argument("id")
    p.add_argument("--by", required=True, help="who did it, and how they said so")
    p = sub.add_parser("live", help="live start thd|noise, live stop, live latest, live keep")
    p.add_argument("action", choices=["start", "stop", "latest", "keep"])
    p.add_argument("measurement", nargs="?")
    p = sub.add_parser("results", help="the run on show, readings only unless --graph")
    p.add_argument("measurement")
    p.add_argument("--graph", action="store_true", help="include the graph arrays")
    p = sub.add_parser("readings", help="the run on show as a table: reading, L, R")
    p.add_argument("measurement")
    p = sub.add_parser("run-results", help="a run analysed with the current settings")
    p.add_argument("run")
    sub.add_parser("selftest", help="the window's last self-test")
    sub.add_parser("quit", help="quit the app (the analyzer is left at rest)")
    p = sub.add_parser("plot", help="save a PNG of the run on show (or --run)")
    p.add_argument("measurement", nargs="?")
    p.add_argument("--run")
    p.add_argument("--view")
    p.add_argument("--out", required=True)
    p.add_argument("--theme", default="light")
    sub.add_parser("runs")
    p = sub.add_parser("open")
    p.add_argument("run")
    p = sub.add_parser("view")
    p.add_argument("--page")
    p.add_argument("--mode")
    p = sub.add_parser("report")
    p.add_argument("format", nargs="?", default="both", choices=["pdf", "csv", "both"])
    p = sub.add_parser("log")
    p.add_argument("--after", type=int, default=0)
    sub.add_parser("projects", help="the projects folder, the recent list, the preferences")
    sub.add_parser("project", help="the open project")
    p = sub.add_parser("new-project", help="make a project and open it")
    p.add_argument("name")
    p.add_argument("--location")
    p = sub.add_parser("open-project", help="open a project folder")
    p.add_argument("path")
    sub.add_parser("close-project")
    a = ap.parse_args(argv)
    try:
        c = Client()
        if a.cmd == "set":
            groups: Dict[str, Dict[str, Any]] = {}
            for pair in a.pairs:
                k, _, v = pair.partition("=")
                g, _, key = k.partition(".")
                groups.setdefault(g, {})[key] = _parse_value(v)
            out = c.set(**groups)
        elif a.cmd == "connect":
            out = c.connect(demo=True if a.demo else None, rate=a.rate)
        elif a.cmd == "confirm":
            out = c.confirm_hookup(a.by)
        elif a.cmd == "run":
            out = c.run(a.measurement, wait=a.wait, show=False if a.no_show else None)
        elif a.cmd == "sequence":
            out = c.sequence(a.measurements or None, wait=a.wait, show=False if a.no_show else None)
        elif a.cmd == "continue":
            out = c.continue_job(a.id, a.by)
        elif a.cmd in ("job", "wait", "cancel"):
            out = {"job": c.job, "wait": c.wait, "cancel": c.cancel}[a.cmd](a.id)
        elif a.cmd == "live":
            out = {"start": lambda: c.live_start(a.measurement), "stop": c.live_stop, "latest": c.live_latest,
                   "keep": c.live_keep}[a.action]()
        elif a.cmd == "results":
            out = c.results(a.measurement, graph=a.graph)
        elif a.cmd == "readings":
            r = c.readings(a.measurement)
            width = max([len(x[0]) for x in r["rows"]] + [8])
            print(f"{r['measurement']} {r['runId']}: {r['summary']}")
            for row in r["rows"]:
                print(f"  {row[0]:<{width}}  {row[1]:>16}  {row[2]:>16}")
            if r["verdict"]:
                v = r["verdict"]
                print(f"  {'PASS' if v['pass'] else 'FAIL'}: {v['metric']} limit {v['limit']}")
            for chk in r["checks"]:
                print(f"  [{chk['level']}] {chk['text']}")
            return 0
        elif a.cmd == "run-results":
            out = c.run_results(a.run, graph=False)
        elif a.cmd == "plot":
            c.plot(a.measurement, run=a.run, view=a.view, out=a.out, theme=a.theme)
            out = {"saved": a.out}
        elif a.cmd == "open":
            out = c.open_run(a.run)
        elif a.cmd == "view":
            out = c.view(a.page, a.mode)
        elif a.cmd == "revert":
            out = c.revert(a.measurement, a.kind)
        elif a.cmd == "report":
            out = c.report(a.format)
        elif a.cmd == "log":
            out = c.log(a.after)
        elif a.cmd == "new-project":
            out = c.new_project(a.name, a.location)
        elif a.cmd == "open-project":
            out = c.open_project(a.path)
        else:
            out = getattr(c, {"state": "state", "status": "status", "disconnect": "disconnect", "schema": "schema",
                              "settings": "settings", "hookup": "hookup", "revoke": "revoke_hookup", "runs": "runs",
                              "projects": "projects", "project": "project", "close-project": "close_project",
                              "selftest": "selftest", "quit": "quit"}[a.cmd])()
    except ClientError as e:
        print(json.dumps({"error": {"status": e.status, "code": e.code, "message": e.message}}, indent=1))
        return 1
    print(json.dumps(out, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
