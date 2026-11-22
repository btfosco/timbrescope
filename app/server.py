"""The app's HTTP API (and the server for its window). See docs/api.md for the reference.

Local only: it listens on 127.0.0.1, answers only requests whose Host is this machine, refuses API calls carrying
another site's Origin, and every /api call needs the token (Authorization: Bearer <token>, or X-QA403-Token). The
token, port and URL are written to ~/.timbrescope/api.json (readable by this user only) each time the app starts."""
from __future__ import annotations

import json
import mimetypes
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from . import APP_VERSION, CONFIG_DIR
from . import jsonin
from . import recipes as RC
from . import settings as ST
from .controller import ApiError, Controller
from .store import DEFAULT_PREFS

UI_DIR = Path(__file__).resolve().parent / "ui"
API_FILE = CONFIG_DIR / "api.json"
DEFAULT_PORT = 8403

ROUTES: List[Tuple[str, str, str, str]] = []      # (method, pattern, handler name, one-line description)


M_LIST = "|".join(ST.MEASUREMENTS)        # every measurement's key, for the routes that take one
M_RE = "(" + M_LIST + ")"


def route(method: str, pattern: str, doc: str):
    def deco(fn):
        ROUTES.append((method, pattern, fn.__name__, doc))
        return fn
    return deco


class Handler(BaseHTTPRequestHandler):
    server_version = f"timbrescope/{APP_VERSION}"
    protocol_version = "HTTP/1.1"

    # -- plumbing ------------------------------------------------------------------------------------------------------
    @property
    def app(self) -> "AppServer":
        return self.server.app                              # type: ignore[attr-defined]

    @property
    def ctl(self) -> Controller:
        return self.app.ctl

    def log_message(self, fmt, *args):                    # quiet: the session log records what matters
        if os.environ.get("QA403_HTTP_LOG"):
            super().log_message(fmt, *args)

    def _send(self, status: int, body: bytes, ctype: str, extra: Optional[Dict[str, str]] = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, obj) -> None:
        self._send(status, json.dumps(obj, default=str, allow_nan=False).encode("utf-8"), "application/json; charset=utf-8")

    def _error(self, status: int, code: str, message: str, **extra) -> None:
        self._json(status, {"error": dict({"code": code, "message": message}, **extra)})

    def _read_body(self) -> None:
        """Read the whole body before anything else, so a handler that ignores it can't leave it on a kept-alive
        connection (where it would be taken for the start of the next request)."""
        te = (self.headers.get("Transfer-Encoding") or "").strip().lower()
        if te:                                         # a chunked body is read, never left on the connection unread
            if te != "chunked":
                self.close_connection = True
                raise ApiError(400, "bad_request", f"Transfer-Encoding {te} isn't read: send the body with a Content-Length, or chunked.")
            self._raw_body = self._read_chunked()
            return
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if n > 2_000_000:
            self.close_connection = True
            raise ApiError(413, "too_large", "Request body too large.")
        self._raw_body = self.rfile.read(n) if n > 0 else b""

    def _read_chunked(self) -> bytes:
        """A body sent with Transfer-Encoding: chunked, its chunks joined (2 MB at most, as any body)."""
        parts, total = [], 0
        while True:
            line = self.rfile.readline(1026)
            try:
                size = int(line.split(b";")[0].strip(), 16)
            except ValueError:
                self.close_connection = True
                raise ApiError(400, "bad_request", "The chunked body can't be read: a chunk's size isn't a number.") from None
            if size == 0:
                while self.rfile.readline(1026) not in (b"\r\n", b"\n", b""):     # the trailer, to its blank line
                    pass
                return b"".join(parts)
            total += size
            if total > 2_000_000:
                self.close_connection = True
                raise ApiError(413, "too_large", "Request body too large.")
            chunk = self.rfile.read(size)
            if len(chunk) < size:
                self.close_connection = True
                raise ApiError(400, "bad_request", "The chunked body ended before its last chunk.")
            parts.append(chunk)
            self.rfile.readline(1026)                  # the chunk's closing CRLF

    def _body(self) -> dict:
        raw = getattr(self, "_raw_body", b"")
        if not raw:
            return {}
        if getattr(self, "_parsed", None) is not None:
            return self._parsed
        try:
            data = jsonin.loads(raw.decode("utf-8"))
        except jsonin.TwiceError as e:                 # never read last-wins: which of the two was meant can't be told
            raise ApiError(400, "bad_json", f"The request body isn't taken: {e}.") from None
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ApiError(400, "bad_json", "The request body isn't valid JSON.")
        except RecursionError:
            raise ApiError(400, "bad_json", "The request body is nested too deeply to be read.") from None
        if not isinstance(data, dict):
            raise ApiError(400, "bad_json", "The request body must be a JSON object.")
        self._parsed = data
        return data

    def _check_fields(self, method: str, path: str, name: str) -> None:
        """A body field the route doesn't take is refused, never ignored: 400 bad_request naming it, with the fields the
        route takes (BODY, the same table the reference is written from). GET and HEAD carry no body."""
        if method in ("GET", "HEAD") or not self._raw_body:
            return
        allowed = BODY.get(name, ())
        unknown = [k for k in self._body() if k not in allowed]
        if unknown:
            raise ApiError(400, "bad_request", unknown_fields_words(f"{method} {path}", unknown, allowed),
                           fields=unknown, allowed=list(allowed))

    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").split(":")[0]
        return host in ("127.0.0.1", "localhost")

    def _authorised(self) -> bool:
        tok = self.headers.get("X-QA403-Token") or ""
        auth = self.headers.get("Authorization") or ""
        if auth.startswith("Bearer "):
            tok = auth[7:].strip()
        return secrets.compare_digest(tok.encode("utf-8"), self.app.token.encode("utf-8"))    # bytes: any character is compared, none crashes

    def _origin_ok(self) -> bool:
        origin = self.headers.get("Origin")
        return origin is None or origin == "null" or origin in (f"http://127.0.0.1:{self.app.port}", f"http://localhost:{self.app.port}")

    def _dispatch(self, method: str) -> None:
        trace = self.app.request_trace
        if trace is None:
            return self._dispatch1(method)
        key = (threading.get_ident(), time.monotonic())
        trace["inflight"][key] = (time.strftime("%H:%M:%S"), method, self.path.split("?")[0])
        try:
            return self._dispatch1(method)
        finally:
            started = trace["inflight"].pop(key, None)
            if started:
                trace["done"].append(started + (round(time.monotonic() - key[1], 2),))
                del trace["done"][:-40]

    def _dispatch1(self, method: str) -> None:
        try:
            self._raw_body = b""
            self._parsed = None
            self._read_body()
            if not self._host_ok():
                return self._error(403, "bad_host", "This server answers only http://127.0.0.1 and http://localhost.")
            url = urllib.parse.urlsplit(self.path)
            path = url.path
            self.query = {k: v[-1] for k, v in urllib.parse.parse_qs(url.query).items()}
            if not path.startswith("/api/"):
                if method in ("GET", "HEAD"):
                    return self._static(path)
                return self._error(405, "method_not_allowed", f"{method} {path}")
            if not self._origin_ok():
                return self._error(403, "bad_origin", "Cross-origin API calls are refused.")
            if not self._authorised():
                return self._error(401, "unauthorised", "Send the token from ~/.timbrescope/api.json as 'Authorization: Bearer <token>'.")
            for m, pattern, name, _ in ROUTES:
                mt = re.fullmatch(pattern, path)
                if mt and m == method:
                    self._check_fields(method, path, name)
                    return getattr(self, name)(*mt.groups())
            if any(re.fullmatch(p, path) for _, p, _, _ in ROUTES):
                return self._error(405, "method_not_allowed", f"{method} isn't allowed on {path}.")
            return self._error(404, "not_found", f"No API endpoint {path}. GET /api/v1 lists them.")
        except ApiError as e:
            return self._json(e.status, {"error": e.public()})
        except (BrokenPipeError, ConnectionResetError):
            return None
        except Exception as e:                               # a bug: say so rather than drop the connection
            return self._error(500, "internal", f"{type(e).__name__}: {e}")

    def do_GET(self):
        self._dispatch("GET")

    def do_HEAD(self):
        self._dispatch("HEAD")

    def do_POST(self):
        self._dispatch("POST")

    def do_PATCH(self):
        self._dispatch("PATCH")

    def do_PUT(self):
        self._dispatch("PUT")

    def do_DELETE(self):
        self._dispatch("DELETE")

    def _static(self, path: str) -> None:
        if path in ("/", "/index.html"):
            html = (UI_DIR / "index.html").read_text(encoding="utf-8")
            meta = f'<meta name="qa403-token" content="{self.app.token}">'
            html = html.replace("<!--QA403-TOKEN-->", meta)
            return self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
        rel = path.lstrip("/")
        if rel.startswith("ui/"):
            rel = rel[3:]
        p = (UI_DIR / rel).resolve()
        if UI_DIR not in p.parents or not p.is_file():
            return self._error(404, "not_found", f"No file {path}.")
        ctype = mimetypes.guess_type(str(p))[0] or "application/octet-stream"
        if p.suffix == ".js":
            ctype = "text/javascript"
        if ctype.startswith("text/") or ctype in ("application/json", "text/javascript"):
            ctype += "; charset=utf-8"
        return self._send(200, p.read_bytes(), ctype)

    def _strip(self, obj):
        """?graph=0 leaves out the graph arrays (spectrum columns, waveforms, response curves): the readings only."""
        if self.query.get("graph", "1") not in ("0", "false", "no"):
            return obj
        def strip(r):
            return {k: v for k, v in r.items() if k != "graph"} if isinstance(r, dict) else r
        if isinstance(obj, dict) and "results" in obj:
            return dict(obj, results=strip(obj["results"]))
        return obj

    def _int(self, name: str, default: int) -> int:
        try:
            return int(self.query.get(name, default))
        except ValueError:
            raise ApiError(400, "bad_query", f"{name} must be a whole number.")

    def _float(self, name: str, default: float) -> float:
        try:
            return float(self.query.get(name, default))
        except ValueError:
            raise ApiError(400, "bad_query", f"{name} must be a number.")

    # -- the API -------------------------------------------------------------------------------------------------------
    @route("GET", r"/api/v1/?", "This list: the API's version and every endpoint.")
    def api_index(self):
        self._json(200, {"version": APP_VERSION, "api": "v1", "docs": "docs/api.md",
                         "endpoints": [{"method": m, "path": p, "doc": d} for m, p, _, d in ROUTES]})

    @route("GET", r"/api/v1/state", "The whole app state; ?after=REV&timeout=S waits until it changes.")
    def get_state(self):
        after = self._int("after", -1)
        if after >= 0:
            self.ctl.wait(after, self._float("timeout", 25.0))
        self._json(200, self.ctl.state())

    @route("GET", r"/api/v1/status", "The analyzer: connected, demo, serial, rate, ranges, armed, output on.")
    def get_status(self):
        with self.ctl.lock:
            self._json(200, self.ctl.status())

    @route("POST", r"/api/v1/connect", "Connect: {demo?: bool, rate?: 48000|96000|192000}.")
    def post_connect(self):
        b = self._body()
        self._json(200, self.ctl.connect(b.get("demo"), b.get("rate")))

    @route("POST", r"/api/v1/disconnect", "Leave the analyzer at rest and let go of it.")
    def post_disconnect(self):
        self._json(200, self.ctl.disconnect())

    @route("GET", r"/api/v1/calibration", "The calibration read from the analyzer, dB per range and channel.")
    def get_calibration(self):
        self._json(200, self.ctl.calibration())

    @route("GET", r"/api/v1/schema", "Every setting: type, values, default, unit, label, help topic, kind.")
    def get_schema(self):
        from .engine import ISO_POINTS
        self._json(200, {"kinds": {"run": "needs a new acquisition (Next run, amber)",
                                   "analysis": "worked out again from the run on show (Applied, blue)",
                                   "view": "what is shown; not marked", "label": "describes the project; not marked"},
                         "ceilingDbv": ST.CEILING_DBV, "measurements": {m: ST.TITLES[m] for m in ST.MEASUREMENTS},
                         "levelSides": {f"{g}.{k}": v for (g, k), v in ST.LEVEL_SIDE.items()},
                         # what a recipe's step that sets its own level plays beside it in place of the page's (RC.alone)
                         "alone": RC.ALONE,
                         "isoPoints": {k: list(v) for k, v in ISO_POINTS.items()},
                         "groups": ST.schema_public()})

    @route("GET", r"/api/v1/settings", "All settings, by group.")
    def get_settings(self):
        self._json(200, self.ctl.get_settings())

    @route("PATCH", r"/api/v1/settings", "Change settings: {group: {key: value}}. Returns settings and changes.")
    def patch_settings(self):
        self._json(200, self.ctl.patch_settings(self._body()))

    @route("POST", r"/api/v1/settings/revert", "Put one measurement's settings back to those of the run on show: {measurement, kind: 'run' (what waits for the next run) | 'applied' (the analysis settings)}.")
    def post_revert(self):
        b = self._body()
        self._json(200, self.ctl.revert(b.get("measurement", ""), b.get("kind", "")))

    @route("POST", r"/api/v1/settings/undo", "Take back the last change to the settings (graph views aren't steps).")
    def post_settings_undo(self):
        self._json(200, self.ctl.undo())

    @route("POST", r"/api/v1/settings/redo", "Make again the change last undone.")
    def post_settings_redo(self):
        self._json(200, self.ctl.redo())

    @route("POST", r"/api/v1/settings/defaults", "Put settings back to a new project's: {keys: ['thd.fft', ...]}.")
    def post_settings_defaults(self):
        self._json(200, self.ctl.set_defaults(self._body().get("keys")))

    @route("GET", r"/api/v1/hookup", "The hookup checks for the current wiring, and whether they're confirmed.")
    def get_hookup(self):
        self._json(200, self.ctl.hookup_info())

    @route("POST", r"/api/v1/hookup/confirm", "Confirm the hookup: {checks: [true, ...] (one for each check of GET /hookup, in order), key: GET /hookup's key, read with those checks (409 hookup_changed if the hookup has changed since), by: 'who confirmed it, and how'}. Only after the person at the bench has confirmed it.")
    def post_hookup_confirm(self):
        b = self._body()
        self._json(200, self.ctl.confirm_hookup(b.get("checks"), b.get("by"), key=b.get("key")))

    @route("POST", r"/api/v1/alerts/clear", "Clear the sticky warnings: {kind?: clipped|dropped|glitch|ranged} (none: all of them).")
    def post_alerts_clear(self):
        self._json(200, self.ctl.clear_alerts(self._body().get("kind")))

    @route("POST", r"/api/v1/hookup/revoke", "Withdraw the hookup confirmation (stops live and the idle tone).")
    def post_hookup_revoke(self):
        self._json(200, self.ctl.revoke_hookup())

    @route("POST", r"/api/v1/run", "Run one measurement: {measurement: " + M_LIST + ", show?: bool}. Returns the job. The window goes to the measurement's page unless show is false (left out: as the preference followRuns has it).")
    def post_run(self):
        body = self._body()
        self._json(202, self.ctl.run(body.get("measurement", ""), body.get("show")))

    @route("POST", r"/api/v1/repeat", "Run one measurement again and again: {measurement}. Each pass replaces the results on show; cancel the job to stop, and the last pass is kept as a run. Returns the job (kind repeat, with cycle). show?: as for a run.")
    def post_repeat(self):
        body = self._body()
        self._json(202, self.ctl.repeat(body.get("measurement", ""), body.get("show")))

    @route("POST", r"/api/v1/sequence", "Run several measurements one after the other as one job, each as its page is set: {measurements: [...], show?: bool}. Returns the job. The window goes to each measurement as its turn comes unless show is false. (Steps with settings, loads and questions of their own: a recipe.)")
    def post_sequence(self):
        body = self._body()
        self._json(202, self.ctl.run_sequence(body.get("measurements"), body.get("show")))

    @route("GET", r"/api/v1/jobs/([A-Za-z0-9]+)", "A job: state, progress, run ids, results, error.")
    def get_job(self, jid):
        self._json(200, self.ctl.job_info(jid))

    @route("GET", r"/api/v1/jobs/([A-Za-z0-9]+)/points", "The points of the sweep a job is running, as they are measured: ?after=N (the points you hold), ?series=S (the curve you hold them of). {measurement, series, xUnit, count, after, points: [{trace, x, L: {reading: value}, R: {...}}]}. The job's progress carries points and series, so a change in the state says when to ask.")
    def get_job_points(self, jid):
        self._json(200, self.ctl.job_points(jid, self._int("after", 0), self._int("series", -1) if "series" in self.query else None))

    @route("GET", r"/api/v1/jobs/([A-Za-z0-9]+)/wait", "Wait for a job to finish: ?timeout=S (default 120, at most 600). It answers sooner when the job stops to wait for the bench (state waiting), and with the job still running when the timeout passes.")
    def get_job_wait(self, jid):
        self._json(200, self.ctl.wait_job(jid, self._float("timeout", 120.0)))

    @route("POST", r"/api/v1/jobs/([A-Za-z0-9]+)/cancel", "Cancel a job (it stops at the next step, outputs silent).")
    def post_job_cancel(self, jid):
        self._json(200, self.ctl.cancel_job(jid))

    @route("GET", r"/api/v1/recipes", "Every recipe: the built-in ones, your own, and what is planned (kind planned: not to be run), each at its default levels; folder: the recipe folder; unreadable: [{file, error}], the files in it that can't be read as recipes.")
    def get_recipes(self):
        recipes, unreadable = self.ctl._recipe_listing()
        self._json(200, {"recipes": recipes, "folder": self.ctl.recipe_folder(), "unreadable": unreadable})

    @route("POST", r"/api/v1/recipes", "Keep a recipe of your own, as a file in the recipe folder: {name, about?, needs?, device?, session?, levels?, every?, steps: [{meas, name?, settings?, preset?, load?, ask?, askAfterPrevious?, note?, limit?, onFail?, base?, series?}], from?, ifExists?: rename (the default: the first free id) | refuse (409 recipe_exists when the name is taken) | replace}. A recipe as GET gives it may be sent back as it is: the fields that are the app's own (id, kind, file, order, made, changed, format, version, builtin, picks, levelText, aboutTpl, needsTpl) are taken and ignored.")
    def post_recipes(self):
        b = self._body()
        self._json(200, self.ctl.save_recipe(b, if_exists=b.get("ifExists")))

    @route("POST", r"/api/v1/recipes/check", "Check a recipe without keeping it: {recipe, original?: an id or a recipe, editing?: the id being edited, levels?: {level: choice}} -> {ok, problem, problems, id, file, clash, changes, steps, picks, levelText, worked, text}. Needs no project.")
    def post_recipe_check(self):
        b = self._body()
        out = self.ctl.check_recipe(b.get("recipe"), b.get("original"), b.get("editing"), b.get("levels"))
        unknown = [k for k in b["recipe"] if k not in RECIPE_BODY] if isinstance(b.get("recipe"), dict) else []
        if unknown:                                  # what saving it would refuse first (POST and PUT /recipes take these fields only)
            out = dict(out, ok=False, problem={"step": None, "field": unknown[0],
                                               "message": unknown_fields_words("A recipe", unknown, RECIPE_BODY, "")})
        self._json(200, out)

    @route("POST", r"/api/v1/recipes/import", "Read a recipe file in as one of your own: {path, ifExists?: refuse (the default) | replace | rename, save?: true}. With save false, only read: {recipe, id, file, clash}. name is not taken (the recipe keeps the name its file gives) and is ignored.")
    def post_recipe_import(self):
        b = self._body()
        self._json(200, self.ctl.import_recipe(b.get("path"), b.get("ifExists"), b.get("save", True) is not False))

    @route("GET", r"/api/v1/recipe-runs", "The open project's runs of recipes, oldest first: which recipe, when, how it ended, each step's outcome.")
    def get_recipe_runs(self):
        self._json(200, {"recipeRuns": self.ctl.recipe_runs()})

    @route("GET", r"/api/v1/speaker", "The project's own loudspeaker impedance, for the response Output impedance predicts into it.")
    def get_speaker(self):
        self._json(200, self.ctl.speaker())

    @route("PUT", r"/api/v1/speaker", "Set the project's loudspeaker impedance (what Into a loudspeaker predicts the response into): {points: [[Hz, ohms, degrees]]}, {path} to a ZMA-style text file, or {run} naming an Impedance run; {name?}.")
    def put_speaker(self):
        b = self._body()
        if not (isinstance(b.get("points"), list) or b.get("path") or b.get("run")):
            raise ApiError(400, "bad_curve", "Give points, a path or a run.")
        self._json(200, self.ctl.set_speaker(b.get("points"), b.get("name"), b.get("path"), b.get("run")))

    @route("DELETE", r"/api/v1/speaker", "Remove the project's loudspeaker impedance.")
    def delete_speaker(self):
        self._json(200, self.ctl.set_speaker())

    @route("GET", r"/api/v1/parts", "The bench's own parts: loads with their power ratings, dividers with what they take.")
    def get_parts(self):
        self._json(200, self.ctl.parts())

    @route("PUT", r"/api/v1/parts", "Replace the parts list: {loads: [{name?, ohms, watts}], dividers: [{name?, db, maxV}]}.")
    def put_parts(self):
        self._json(200, self.ctl.set_parts(self._body()))

    @route("GET", r"/api/v1/limits", "The project's limits beyond each measurement's own: rules on any reading, and limit curves.")
    def get_limits(self):
        self._json(200, self.ctl.more_limits())

    @route("PUT", r"/api/v1/limits/rules", "Replace the limits on readings: {rules: [{meas, reading, channel?, min?, max?, margin?}]}.")
    def put_limit_rules(self):
        self._json(200, self.ctl.set_limit_rules(self._body().get("rules")))

    @route("PUT", r"/api/v1/limits/curve/" + M_RE, "Set the limit curve of the frequency response (fr) or the frequency sweep (tvf): {name?, points: [[Hz, lowest, highest]]} or {path} to a text file of such lines.")
    def put_limit_curve(self, m):
        b = self._body()
        if not (isinstance(b.get("points"), list) or b.get("path")):        # never a removal: that is DELETE
            raise ApiError(400, "bad_limit", "Give points [[Hz, lowest, highest], ...] or a path; DELETE removes the curve.")
        self._json(200, self.ctl.set_limit_curve(m, b if isinstance(b.get("points"), list) else ({"name": b.get("name")} if b.get("name") else None), b.get("path")))

    @route("DELETE", r"/api/v1/limits/curve/" + M_RE, "Remove a measurement's limit curve (fr or tvf).")
    def delete_limit_curve(self, m):
        self._json(200, self.ctl.set_limit_curve(m, None))

    @route("GET", r"/api/v1/baseline", "The connected analyzer's own readings as \"Check the analyzer\" last kept them, for the sample rate and wiring in use.")
    def get_baseline(self):
        self._json(200, self.ctl.baseline())

    @route("POST", r"/api/v1/path/measure", "Measure the attenuator after the outputs or the divider before the inputs, alone in the loop: {what: 'pad' | 'divider', by?}. The figure goes into the path settings and the project keeps the reading.")
    def post_path_measure(self):
        b = self._body()
        self._json(200, self.ctl.measure_path(str(b.get("what") or "pad"), b.get("by")))

    @route("POST", r"/api/v1/analyzer/relock", "Time this unit's clock relock at the rate in use (the rate changed away and back, THD+N read until steady; a minute or two, the analyzer busy throughout, Outputs off stops it: 409 relock_stopped): {by?}. Kept with the baseline; the wait after a rate change follows it on Measured.")
    def post_relock(self):
        self._json(200, self.ctl.measure_relock(self._body().get("by")))

    @route("DELETE", r"/api/v1/baseline", "Forget the connected analyzer's baseline for the rate and wiring in use.")
    def delete_baseline(self):
        self._json(200, self.ctl.forget_baseline())

    @route("GET", r"/api/v1/recipes/([A-Za-z0-9_-]+)", "One recipe, with its steps, at its default levels or ?pick.<level>=<choice id or a number> (pick.level=2v); ?raw=1: as its file has it (levels, tokens and placeholders as written).")
    def get_recipe(self, rid):
        raw = self.query.get("raw", "") not in ("", "0", "false", "no")
        picks = {k[len("pick."):]: v for k, v in self.query.items() if k.startswith("pick.") and len(k) > len("pick.")}
        self._json(200, self.ctl.recipe(rid, raw=raw, levels=None if raw or not picks else picks))

    @route("PUT", r"/api/v1/recipes/([A-Za-z0-9_-]+)", "Replace one of your own recipes: the recipe, as POST /recipes takes it but without ifExists ({name, about?, needs?, device?, session?, levels?, every?, steps, from?}, and the app's own fields id, kind, file, order, made, changed, format, version, builtin, picks, levelText, aboutTpl, needsTpl taken and ignored); its id and file stay what they are (a built-in one can't be changed: copy it).")
    def put_recipe(self, rid):
        self._json(200, self.ctl.save_recipe(self._body(), rid))

    @route("DELETE", r"/api/v1/recipes/([A-Za-z0-9_-]+)", "Delete one of your own recipes.")
    def delete_recipe(self, rid):
        self._json(200, self.ctl.delete_recipe(rid))

    @route("POST", r"/api/v1/recipes/([A-Za-z0-9_-]+)/copy", "A copy of any recipe as one of your own, to change: {name?}.")
    def post_recipe_copy(self, rid):
        self._json(200, self.ctl.copy_recipe(rid, self._body().get("name")))

    @route("GET", r"/api/v1/recipes/([A-Za-z0-9_-]+)/levels", "The levels a recipe runs at in the open project: {id, levels: those the project keeps for it (chosen on its card, only those away from the default), picks: every level's, levelText: their words, every: the level it runs through in turn as its card's tick was left, or null, worked: what each entry from the project comes to, in words, series: what a run at every level would make of it as the project stands, {level, rounds, entries, skipped: [{entry, same, id, sameId}], unmet: [{entry, id}] (entries the project can't give yet: the run is refused until it does)}, or null}. Without a project, its defaults.")
    def get_recipe_levels(self, rid):
        self._json(200, self.ctl.recipe_levels(rid))

    @route("PUT", r"/api/v1/recipes/([A-Za-z0-9_-]+)/levels", "Keep in the open project the levels a recipe is to run at, as chosen on its card: {levels: {level: choice id or a number in its own unit}, every?: a level's name, true or false}; a level not given is back at its default ({} forgets them); every is the card's tick Run at every level in turn, kept until changed (with every sent, levels may be left out). Kept in the project file per recipe id; a run that names no level, or no every, runs at these. Answers as GET.")
    def put_recipe_levels(self, rid):
        b = self._body()
        self._json(200, self.ctl.set_recipe_levels(rid, b.get("levels"), **({"every": b["every"]} if "every" in b else {})))

    @route("POST", r"/api/v1/recipes/([A-Za-z0-9_-]+)/run", "Run a recipe as one job (202). It waits wherever a step asks something: POST /jobs/{id}/continue. {show?: bool, levels?: {level: choice id or a number}, every?: a level's name or true}: with every, the recipe runs at each entry of that level in turn, a round each, kept as a recipe run of its own (a step that doesn't follow the level runs once; an entry that comes to the same level as one before is left out); left out, every is as the project keeps it for the recipe: the window goes to each step's page unless show is false; a level not given runs at the one the project keeps for the recipe (PUT /recipes/{id}/levels), else at its default.")
    def post_recipe_run(self, rid):
        b = self._body()
        self._json(202, self.ctl.run_recipe(rid, b.get("show"), b.get("levels"), b.get("every")))

    @route("POST", r"/api/v1/recipes/([A-Za-z0-9_-]+)/export", "Write a recipe out as a file of its own, to post or keep: {path} -> {path, bytes}.")
    def post_recipe_export(self, rid):
        self._json(200, self.ctl.export_recipe(rid, self._body().get("path")))

    @route("POST", r"/api/v1/jobs/([A-Za-z0-9]+)/continue", "A waiting job (state waiting, its prompt says what to do at the bench): carry on, {prompt, by?, answer?}. Only once the person at the bench has done it. prompt: the number of the prompt answered (the job's prompt.n, as shown to them): one no longer up is 409 prompt_changed and nothing carries on. by: who said so, and how; without a usable one it is recorded as the project's operator, else this computer's user.")
    def post_job_continue(self, jid):
        body = self._body()
        if body.get("prompt") is None:                 # which prompt it answers: a Continue for a stop already answered never answers the next
            raise ApiError(400, "bad_request", "prompt: the number of the prompt answered (prompt.n of the job) is needed: "
                                               "a Continue says which prompt it answers.")
        self._json(200, self.ctl.continue_job(jid, body.get("by"), body.get("answer"), body.get("prompt")))

    @route("POST", r"/api/v1/live/start", "Start live mode, readings that keep updating until stopped: {measurement: thd|noise, show?: bool} (the window goes to its page unless show is false).")
    def post_live_start(self):
        body = self._body()
        self._json(200, self.ctl.live_start(body.get("measurement", ""), body.get("show")))

    @route("POST", r"/api/v1/live/peak/reset", "Start live mode's peak hold again from the next block.")
    def post_live_peak_reset(self):
        self._json(200, self.ctl.live_peak_reset())

    @route("POST", r"/api/v1/live/record", "Record what the inputs hear while live, to a WAV in the project's recordings folder: {seconds}.")
    def post_live_record(self):
        self._json(200, self.ctl.live_record(self._body().get("seconds", 10)))

    @route("POST", r"/api/v1/live/record/stop", "Stop the recording now (it keeps what it has).")
    def post_live_record_stop(self):
        self._json(200, self.ctl.live_record_stop())

    @route("POST", r"/api/v1/diagnostics/bundle", "One zip of logs, settings, recent runs, the analyzer's status and calibration and versions, for someone helping.")
    def post_diagnostics_bundle(self):
        self._json(200, self.ctl.diagnostics_bundle(self.app.request_trace))

    @route("POST", r"/api/v1/outputs/off", "Silence the analyzer now: cancels a running job, stops live and the tone kept between runs.")
    def post_outputs_off(self):
        self._json(200, self.ctl.outputs_off())

    @route("POST", r"/api/v1/live/stop", "Stop live mode (the outputs go silent); its last view is held until a run, live or Keep takes its place.")
    def post_live_stop(self):
        self._json(200, self.ctl.live_stop())

    @route("GET", r"/api/v1/live/latest", "The newest live result: ?after=SEQ (null when nothing newer); after a stop, the view held from it, live.stopped true.")
    def get_live_latest(self):
        self._json(200, {"latest": self.ctl.live_latest(self._int("after", 0))})

    @route("POST", r"/api/v1/live/keep", "Keep the live view (its average) as a run; after a stop, the view held from it.")
    def post_live_keep(self):
        self._json(200, self.ctl.live_keep())

    @route("GET", r"/api/v1/results/" + M_RE, "The run on show for a measurement, analysed with the current settings (?graph=0: readings only).")
    def get_results(self, m):
        self._json(200, self._strip(self.ctl.results(m)))

    @route("GET", r"/api/v1/results/" + M_RE + r"/spectrum", "The spectrum of the run on show between ?fmin= and ?fmax= Hz, at the graph's full number of columns: every bin of a narrow stretch (thd, noise, gen, imd at one level). ?run= for another run.")
    def get_spectrum_zoom(self, m):
        q = self.query
        try:
            fmin, fmax = float(q.get("fmin", "")), float(q.get("fmax", ""))
        except ValueError:
            raise ApiError(400, "bad_range", "fmin and fmax in Hz.")
        self._json(200, self.ctl.spectrum_zoom(m, fmin, fmax, q.get("run") or None))

    @route("GET", r"/api/v1/results/" + M_RE + r"/readings", "The run on show's readings as rows of [reading, L, R] text, as the report prints them.")
    def get_results_readings(self, m):
        from .readings import readings_rows
        res = self.ctl.results(m)
        rows = readings_rows(m, res["results"], self.ctl.settings.get(m)) if res["results"] else []
        self._json(200, {"measurement": m, "runId": res["runId"], "summary": (res["results"] or {}).get("summary"),
                         "verdict": res["verdict"], "checks": (res["results"] or {}).get("checks", []), "rows": rows})

    @route("GET", r"/api/v1/compare/" + M_RE, "Runs of one measurement side by side: every reading, a column per run, and their difference (?runs=r0001,r0002; left out: the runs laid over the graph and the run on show; ?analysis=now|measured: each run analysed as the page is set now, the default, or as it was made; ?format=csv).")
    def get_compare(self, m):
        from . import compare as CP
        ids = [x for x in (self.query.get("runs") or "").split(",") if x]
        t = self.ctl.compare(m, ids or None, self.query.get("analysis") or "now")
        if self.query.get("format") == "csv":
            self._send(200, CP.to_csv(t).encode("utf-8"), "text/csv; charset=utf-8")
        else:
            self._json(200, t)

    @route("POST", r"/api/v1/compare/" + M_RE + r"/save", "Write the side-by-side table of runs as a CSV into the project's reports folder: {runs?, analysis?: now|measured}.")
    def post_compare_save(self, m):
        b = self._body()
        self._json(200, self.ctl.save_compare(m, [str(x) for x in b["runs"]] if isinstance(b.get("runs"), list) and b["runs"] else None,
                                              str(b["analysis"]) if b.get("analysis") is not None else "now"))

    @route("GET", r"/api/v1/results/" + M_RE + r"/plot\.png", "A PNG of the run on show: ?view=&width=&height=&theme=.")
    def get_results_plot(self, m):
        res = self.ctl.results(m)
        if res["results"] is None:
            raise ApiError(404, "nothing_on_show", f"No {ST.TITLES[m]} run on show yet.")
        self._png(m, res["results"], res.get("annotations"))

    @route("GET", r"/api/v1/runs", "The open project's runs, oldest first: {runs: [...]}; ?suspect=1: only those marked suspect (flags).")
    def get_runs(self):
        self._json(200, {"runs": self.ctl.runs(self.query.get("suspect", "") not in ("", "0", "false"))})

    @route("GET", r"/api/v1/runs/(r[0-9]+)/audio\.wav", "A run's recording as a WAV file (2 channels, 32-bit float, 1.0 = 1 V at the device, any gain before the inputs taken out): ?part= (main, or another pair the run kept), ?normalise=1.")
    def get_run_audio(self, rid):
        wav, info = self.ctl.run_audio(rid, self.query.get("part") or None, self.query.get("normalise", "") not in ("", "0", "false"))
        self._send(200, wav, "audio/wav", {"Content-Disposition": f'attachment; filename="{rid}_{info["measurement"]}.wav"'})

    @route("POST", r"/api/v1/runs/(r[0-9]+)/audio", "Write a run's recording to a WAV file: {path?, part?, normalise?} (the project's recordings folder without a path). Returns {path, bytes, rate, frames, seconds, part, parts, peakV, fullScaleV, extDb}.")
    def post_run_audio(self, rid):
        b = self._body()
        self._json(200, self.ctl.export_run_audio(rid, b.get("path"), b.get("part"), bool(b.get("normalise"))))

    @route("GET", r"/api/v1/runs/(r[0-9]+)/residual\.wav", "What's left of a run, to be heard: a Level & distortion or Signal generator run's residual (the record less its fundamental, in the band), or an SMPTE / DIN Intermodulation run's demodulated products; a WAV, 2 channels, 16 bits, raised to a comfortable level (the X-Gain-Db header says how far). 409 nothing_to_hear for other runs.")
    def get_run_residual(self, rid):
        wav, info = self.ctl.run_listen(rid)
        self._send(200, wav, "audio/wav", {"Content-Disposition": f'attachment; filename="{rid}_{info["measurement"]}_residual.wav"',
                                           "X-Gain-Db": str(info["gainDb"])})

    @route("POST", r"/api/v1/runs/(r[0-9]+)/residual", "Write what's left of a run, to be heard, to a WAV file: {path?} (the project's recordings folder without one). Returns {path, bytes, what, rate, seconds, gainDb, rmsV}.")
    def post_run_residual(self, rid):
        b = self._body()
        self._json(200, self.ctl.export_run_listen(rid, b.get("path")))

    @route("GET", r"/api/v1/runs/(r[0-9]+)/stretch", "A stretch of a Level & distortion, Signal generator or Noise & hum run's first block: ?from=&to= (ms). Returns {from, to, frames, window, binHz, levels, peaks, spectrum, waveform, blockMs}: the stretch's own spectrum, waveform and level.")
    def get_run_stretch(self, rid):
        try:
            frm, to = float(self.query.get("from", "")), float(self.query.get("to", ""))
        except ValueError:
            raise ApiError(400, "bad_stretch", "from and to are milliseconds into the block: ?from=10&to=30")
        self._json(200, self.ctl.run_stretch(rid, frm, to))

    @route("POST", r"/api/v1/tvf/testfile", "Write a WAV file of the stepped frequency sweep's tones, to play from an outside source (a computer through a DAC, a CD): {path?} (the project's recordings folder without one); its format and timing are the tvf.file* settings. Returns {path, bytes, rate, bits, tones, frequencies, seconds, toneS, gapS, dbfs, needS, short}.")
    def post_tvf_testfile(self):
        b = self._body()
        self._json(200, self.ctl.tvf_testfile(b.get("path")))

    @route("GET", r"/api/v1/runs/(r[0-9]+)", "One run: the settings it was taken with, its results, its verdict.")
    def get_run(self, rid):
        self._json(200, self._strip(self.ctl.run_record(rid)))

    @route("GET", r"/api/v1/runs/(r[0-9]+)/data\.csv", "A run's data as CSV: its details, every reading, every point of its graphs (what a report's CSV holds): ?analysis=now (as the window shows it, the default) or measured.")
    def get_run_csv(self, rid):
        rec = self.ctl.run_record(rid)
        self._send(200, self.ctl.run_csv(rid, self.query.get("analysis") or "now").encode("utf-8"), "text/csv; charset=utf-8",
                   {"Content-Disposition": f'attachment; filename="{rid}_{rec["meas"]}.csv"'})

    @route("GET", r"/api/v1/runs/(r[0-9]+)/plot\.png", "A PNG of one run as it was taken: ?view=&width=&height=&theme=.")
    def get_run_plot(self, rid):
        rec = self.ctl.run_record(rid)
        self._png(rec["meas"], rec["results"], rec.get("annotations"))

    @route("PUT", r"/api/v1/runs/(r[0-9]+)/annotations", "Replace a run's notes on its graph: {annotations: [{view, x, y, text}]}.")
    def put_run_annotations(self, rid):
        self._json(200, {"annotations": self.ctl.set_annotations(rid, self._body().get("annotations"))})

    @route("POST", r"/api/v1/export/png", "Save a graph as a PNG in the project's reports/graphs folder: {runId? | measurement?, view?, theme: light|dark|bw, width?, height?, overlays?: [runId] or true (the window's), zoom?: {x0, x1, y0, y1}, title?, stamp?: true or text}.")
    def post_export_png(self):
        b = self._body()
        width, height = b.get("width", 1800), b.get("height", 780)
        for k, v in (("width", width), ("height", height)):
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not float(v).is_integer():
                raise ApiError(400, "bad_request", f"{k} is a whole number of pixels.")
        self._json(200, self.ctl.export_png(b.get("runId"), b.get("measurement"), b.get("view"), str(b.get("theme", "light")),
                                            int(width), int(height), b.get("overlays"), b.get("zoom"),
                                            b.get("title"), b.get("stamp")))

    @route("GET", r"/api/v1/runs/(r[0-9]+)/steps/([0-9]+)", "A stepped sweep's step (from 0): its spectrum and triggered waveform.")
    def get_run_step(self, rid, i):
        self._json(200, self.ctl.step_preview(rid, int(i)))

    @route("GET", r"/api/v1/runs/(r[0-9]+)/results", "One run analysed with the current analysis settings (as an overlay shows it).")
    def get_run_results(self, rid):
        self._json(200, self._strip(self.ctl.run_results(rid)))

    @route("POST", r"/api/v1/runs/(r[0-9]+)/open", "Put a run on show (its page opens in the window): {settings?} (page, the default: analysed with the page's analysis settings; run: the page's put to the run's own first).")
    def post_run_open(self, rid):
        self._json(200, self.ctl.open_run(rid, str(self._body().get("settings", "page"))))

    @route("DELETE", r"/api/v1/runs/(r[0-9]+)", "Move a run and its recordings to the project's trash (it can be restored).")
    def delete_run(self, rid):
        self._json(200, self.ctl.delete_run(rid))

    @route("PUT", r"/api/v1/runs/(r[0-9]+)/note", "A run's note: {note} (free text; empty removes it).")
    def put_run_note(self, rid):
        self._json(200, self.ctl.set_note(rid, self._body().get("note")))

    @route("POST", r"/api/v1/runs/export", "Write runs of the open project, recordings and all, to an archive another project can import: {runIds, path}.")
    def post_runs_export(self):
        b = self._body()
        self._json(200, self.ctl.export_runs(b.get("runIds"), str(b.get("path", ""))))

    @route("POST", r"/api/v1/runs/import", "Copy runs into the open project from a runs archive, a project's export or a project folder: {path, runIds?} (all without runIds); {path, list: true} only lists what is there.")
    def post_runs_import(self):
        b = self._body()
        if b.get("list"):
            self._json(200, self.ctl.runs_in(str(b.get("path", ""))))
        else:
            self._json(200, self.ctl.import_runs(str(b.get("path", "")), b.get("runIds")))

    @route("PUT", r"/api/v1/runs/(r[0-9]+)/name", "A run's own name beside its number: {name} (60 characters; empty removes it).")
    def put_run_name(self, rid):
        self._json(200, self.ctl.set_run_name(rid, self._body().get("name")))

    @route("GET", r"/api/v1/presets", "Every measurement's saved setups: {presets: {measurement: [{name, made, settings, limit}]}}.")
    def get_presets(self):
        self._json(200, {"presets": self.ctl.presets()})

    @route("GET", r"/api/v1/presets/" + M_RE, "One measurement's saved setups.")
    def get_presets_of(self, m):
        self._json(200, {"measurement": m, "presets": self.ctl.presets(m)})

    @route("PUT", r"/api/v1/presets/" + M_RE, "Save a setup: {name, settings?, limit?} (without settings: the measurement's settings in force and its limit).")
    def put_preset(self, m):
        b = self._body()
        self._json(200, self.ctl.save_preset(m, b.get("name"), b.get("settings"), b.get("limit")))

    @route("POST", r"/api/v1/presets/" + M_RE + r"/apply", "Apply a saved setup: {name}. Returns {changed, ignored}.")
    def post_preset_apply(self, m):
        self._json(200, self.ctl.apply_preset(m, str(self._body().get("name", ""))))

    @route("DELETE", r"/api/v1/presets/" + M_RE + r"/(.+)", "Delete a saved setup by name.")
    def delete_preset(self, m, name):
        self._json(200, self.ctl.delete_preset(m, urllib.parse.unquote(name)))

    @route("GET", r"/api/v1/trash", "The project's trash: runs deleted, newest last.")
    def get_trash(self):
        with self.ctl.lock:
            self._json(200, {"runs": list(self.ctl.session.trash) if self.ctl.session else []})

    @route("POST", r"/api/v1/trash/(r[0-9]+)/restore", "Bring a run back from the trash.")
    def post_trash_restore(self, rid):
        self._json(200, self.ctl.restore_run(rid))

    @route("DELETE", r"/api/v1/trash", "Empty the trash: its runs are deleted for good.")
    def delete_trash(self):
        self._json(200, self.ctl.empty_trash())

    @route("PUT", r"/api/v1/overlays/" + M_RE, "Overlay earlier runs on a graph: {runIds: [...]} (at most 4).")
    def put_overlays(self, m):
        self._json(200, self.ctl.set_overlays(m, self._body().get("runIds") or []))

    @route("GET", r"/api/v1/view", "What the window shows: {page}.")
    def get_view(self):
        with self.ctl.lock:
            self._json(200, self.ctl._view())

    @route("PUT", r"/api/v1/view", "Show a page in the window: {page: " + M_LIST + "|project|recipes|analyzer|signal}.")
    def put_view(self):
        self._json(200, self.ctl.set_view(self._body()))

    @route("POST", r"/api/v1/window", "Ask the window to do something of its own, and hear how it then looks: {command, args?, timeout?}. command: looks (nothing but the answer); a menu command (run, once, stop, check, guide, explain, find, undo, redo, mono-toggle, layout-A|B|C, layout-next, theme-dark|light|auto|toggle, run-older, run-newer); topic-KEY (open a Guide topic), topic-close, page-PAGE; on the graph on show, in its own units: zoom {x0, x1, y0?, y1?}, zoom-back, zoom-reset, cursor {x}, cursor-clear, pin {x}, pin-remove {n}, pins-clear, marker {id}, marker-close, channel {channel: L|R, shown?}, snap {on?}, plot-height {px}; and dates {format: Auto|ISO|Day first|Month first}, fold {panel: 'page:Title', folded?}, tile {tile, shown?}, tiles-all, sort {table, column, descending?}. The window answers an ask with {done: n, ok, looks}. Returns {n, command, done, reason, window}: done false when no window is open (window null) or the command had nothing to do; window: {page, layout, theme, appearance, dates, mono, channels, snap, guide, topic, folded, tiles, tilesOff, sort, plotHeight, graph: {kind, title, view, x, y, zoomed, markers, marker}, cursor: {x, readings}, pins: [{x, readings}]}.")
    def post_window(self):
        body = self._body()
        if "done" in body:
            self._json(200, self.ctl.window_done(body.get("done"), body.get("ok"), body.get("looks")))
            return
        try:
            timeout = float(body.get("timeout", 3.0))
        except (TypeError, ValueError):
            raise ApiError(400, "bad_request", "timeout is a number of seconds.")
        self._json(200, self.ctl.ask_window(body.get("command", ""), body.get("args"), timeout))

    @route("POST", r"/api/v1/window/front", "Bring the window to the front: back from the Dock if it was minimised, the app shown if it was hidden, the window in front of the others and the app made active (what opening Timbrescope.app while it runs asks for). Returns {window, front}: window false when there is none to show (headless, or the self-test's hidden one), and true for an app with a window from the moment its API answers, while it is still starting; front true once the window has done it, false when it couldn't within 3 s (it then does it as soon as it can, an app still starting once its window is open).")
    def post_window_front(self):
        if self.app.front is None:
            self._json(200, {"window": False, "front": False})
            return
        self._json(200, {"window": True, "front": bool(self.app.front())})

    @route("GET", r"/api/v1/project", "The open project ({id, name, path, created, fields, runs}), or null on the welcome screen.")
    def get_project(self):
        with self.ctl.lock:
            self._json(200, {"project": self.ctl.project_info()})

    @route("PATCH", r"/api/v1/project", "Edit the open project's fields: {name?, dut?, device?, model?, serial?, tubes?, operator?, notes?, or any other of the session settings}.")
    def patch_project(self):
        self.ctl._need_project("edit it")
        self.ctl.patch_settings({"session": self._body()})
        with self.ctl.lock:
            self._json(200, {"project": self.ctl.project_info()})

    @route("GET", r"/api/v1/projects", "The projects folder's projects, the recent list and the preferences.")
    def get_projects(self):
        self._json(200, self.ctl.projects())

    @route("POST", r"/api/v1/projects", "Make a new project and open it: {name, fields?: {dut, device, ...}, location?: its folder, or folder?: the folder to put it in, template?: a template's name}.")
    def post_projects(self):
        b = self._body()
        self._json(200, {"project": self.ctl.new_project(b.get("name", ""), b.get("fields"), b.get("location"),
                                                         b.get("folder"), b.get("template"))})

    @route("POST", r"/api/v1/projects/open", "Open a project: {path}.")
    def post_project_open(self):
        self._json(200, {"project": self.ctl.open_project(str(self._body().get("path", "")))})

    @route("POST", r"/api/v1/project/save-as", "Copy the open project and continue in the copy: {name?, location? or folder?, includeRuns?: true}.")
    def post_project_save_as(self):
        b = self._body()
        self._json(200, {"project": self.ctl.save_project_as(b.get("name", ""), b.get("location"),
                                                               bool(b.get("includeRuns", True)), b.get("folder"))})

    @route("POST", r"/api/v1/project/close", "Close the open project (back to the welcome screen).")
    def post_project_close(self):
        self._json(200, self.ctl.close_project())

    @route("DELETE", r"/api/v1/project", "Delete the open project's folder and everything in it: {confirm: its name}.")
    def delete_project(self):
        self._json(200, self.ctl.delete_project(str(self._body().get("confirm", ""))))

    @route("DELETE", r"/api/v1/projects/recent", "Take a project off the recent list (nothing on disk is touched): {path}, as the list gives it or one that comes to the same place (404 no_such_project: none on the list is there).")
    def delete_recent(self):
        self._json(200, self.ctl.forget_recent(str(self._body().get("path", ""))))

    @route("PATCH", r"/api/v1/prefs", "App preferences: {openLastAtStart?: bool, followRuns?: bool (the window goes to whatever starts running; on unless turned off)}.")
    def patch_prefs(self):
        self._json(200, self.ctl.set_prefs(self._body()))

    @route("POST", r"/api/v1/dialog", "Ask the person at the window to choose: {start?, kind?: folder|open|save, types?: ['Setups (*.json)'], name?} -> {path} (null if cancelled). Window only.")
    def post_dialog(self):
        if self.app.dialog is None:
            raise ApiError(409, "no_window", "There is no window to show a dialog in (the app is headless): give the path.")
        b = self._body()
        kind = str(b.get("kind") or "folder")
        if kind not in ("folder", "open", "save"):
            raise ApiError(400, "bad_request", "kind is folder, open or save")
        start = str(b.get("start") or "")
        path = self.app.dialog(start) if kind == "folder" else self.app.dialog(start, kind, b.get("types"), b.get("name"))
        self._json(200, {"path": path})

    @route("POST", r"/api/v1/references", "Import a simulation from LTspice: {path} (a text export or a .raw file) or {text}, name?, traces? (names, for a .raw), and for a transient f0?, cycles?. An AC analysis is drawn on Frequency response; a transient is read for its harmonics and THD, shown on Level & distortion.")
    def post_references(self):
        b = self._body()
        self._json(200, self.ctl.import_ltspice(b.get("path"), b.get("text"), b.get("name"), b.get("traces"), b.get("f0"), b.get("cycles")))

    @route("GET", r"/api/v1/references/(x[0-9]+)", "An imported simulation: {id, name, kind: ac|tran, traces: [{name, step, f, gain, phase}]}, or for a transient [{name, step, f0, cycles, vrms, dbv, dc, thd, thdPct, harmonics: [{n, hz, dbc, dbv, phase}], wave: {dt, v}}].")
    def get_reference(self, rid):
        self._json(200, self.ctl.reference(rid))

    @route("PUT", r"/api/v1/references/(x[0-9]+)", "Show or hide an imported simulation, or rename it: {shown?, name?}.")
    def put_reference(self, rid):
        b = self._body()
        self._json(200, self.ctl.update_reference(rid, b.get("shown"), b.get("name")))

    @route("DELETE", r"/api/v1/references/(x[0-9]+)", "Delete an imported simulation.")
    def delete_reference(self, rid):
        self._json(200, self.ctl.delete_reference(rid))

    @route("PUT", r"/api/v1/weighting", "The project's own weighting curve (Weighting: User): {name?, points: [[Hz, dB], ...]}, {path: a two-column text file} or {points: null} to clear it.")
    def put_weighting(self):
        b = self._body()
        if "points" in b and b["points"] is None and not b.get("path"):
            self._json(200, self.ctl.set_user_weighting(points=None))
        elif not (isinstance(b.get("points"), list) or b.get("path")):    # cleared only when asked to, never by a slip
            raise ApiError(400, "bad_curve", "Give points [[Hz, dB], ...], a path, or {points: null} to clear it.")
        else:
            self._json(200, self.ctl.set_user_weighting(str(b.get("name") or ""), b.get("points"), b.get("path")))

    @route("GET", r"/api/v1/fr/correction", "What the frequency response takes out: the stored loopback calibration and the correction curve, {cal, curve}.")
    def get_fr_correction(self):
        self._json(200, self.ctl.fr_correction())

    @route("POST", r"/api/v1/fr/calibration", "Store a Frequency response run as the loopback calibration: {runId?} (the run on show unless named).")
    def post_fr_calibration(self):
        self._json(200, self.ctl.set_fr_calibration(self._body().get("runId")))

    @route("DELETE", r"/api/v1/fr/calibration", "Forget the stored loopback calibration.")
    def delete_fr_calibration(self):
        self._json(200, self.ctl.clear_fr_calibration())

    @route("PUT", r"/api/v1/fr/curve", "The project's correction curve: {name?, points: [[Hz, dB] or [Hz, dB, degrees], ...]}, {path: a text file of two or three columns} or {points: null} to clear it.")
    def put_fr_curve(self):
        b = self._body()
        if "points" in b and b["points"] is None and not b.get("path"):
            self._json(200, self.ctl.set_fr_curve(points=None))
        elif not (isinstance(b.get("points"), list) or b.get("path")):    # cleared only when asked to, never by a slip
            raise ApiError(400, "bad_curve", "Give points [[Hz, dB], ...], a path, or {points: null} to clear it.")
        else:
            self._json(200, self.ctl.set_fr_curve(str(b.get("name") or ""), b.get("points"), b.get("path")))

    @route("POST", r"/api/v1/generator-reference", "Set the generator reference, 0 dBrG (path.genRef): {dbv}, or {runId?, measurement?} to take the generator level a run used (default: the Level & distortion run on show).")
    def post_generator_reference(self):
        b = self._body()
        self._json(200, self.ctl.set_generator_reference(b.get("dbv"), b.get("runId"), str(b.get("measurement") or "thd")))

    @route("GET", r"/api/v1/setup", "The open project's setup: every setting but the device's name, serial, operator and notes.")
    def get_setup(self):
        self._json(200, self.ctl.setup())

    @route("POST", r"/api/v1/setup", "Apply a setup: {setup: {...}}, {path: a .qa403setup.json file} or {template: a name}. Returns {applied, changed, ignored}.")
    def post_setup(self):
        b = self._body()
        if b.get("path"):
            self._json(200, self.ctl.import_setup(b["path"]))
        elif b.get("template"):
            self._json(200, self.ctl.apply_template(str(b["template"])))
        else:
            self._json(200, self.ctl.apply_setup(b.get("setup")))

    @route("POST", r"/api/v1/setup/export", "Write the open project's setup to a file: {path}.")
    def post_setup_export(self):
        self._json(200, self.ctl.export_setup(str(self._body().get("path") or "")))

    @route("GET", r"/api/v1/templates", "The saved templates: [{name, from, made}].")
    def get_templates(self):
        self._json(200, {"templates": self.ctl.templates()})

    @route("POST", r"/api/v1/templates", "Save the open project's setup as a template: {name}.")
    def post_templates(self):
        self._json(200, self.ctl.save_template(self._body().get("name", "")))

    @route("DELETE", r"/api/v1/templates/(.+)", "Delete a template by name.")
    def delete_templates(self, name):
        self._json(200, self.ctl.delete_template(urllib.parse.unquote(name)))

    @route("POST", r"/api/v1/project/export", "Write the open project, runs and all, to a zip: {path}.")
    def post_project_export(self):
        self._json(200, self.ctl.export_project(str(self._body().get("path") or "")))

    @route("POST", r"/api/v1/projects/import", "Unpack a project zip into the projects folder (or {folder}) and open it: {path, folder?}.")
    def post_projects_import(self):
        b = self._body()
        self._json(200, {"project": self.ctl.import_project(str(b.get("path", "")), b.get("folder"))})

    @route("GET", r"/api/v1/log", "The open project's event log (the app's own on the welcome screen): ?after=N; ?all=1 with the older entries archived beside the project.")
    def get_log(self):
        self._json(200, {"log": self.ctl.log(self._int("after", 0), self.query.get("all", "") not in ("", "0", "false"))})

    @route("POST", r"/api/v1/report", "Make a report: {format: pdf|csv|both, runIds? | scope?: shown|latest|all | recipeRun?: q id | series?: job id, sections?: {cover, summary, grades, contents, graph, harmonics, readings, checks, settings, notes, combined, log}, views?: shown|all|[view]|{measurement: [view]}, analysis?: now|measured, marginDb?, theme?: light|bw, title?}.")
    def post_report(self):
        from .report import make_report
        b = self._body()
        self._json(200, make_report(self.ctl, b.get("format", "both"), b.get("runIds"), b.get("scope"), b.get("sections"),
                                    str(b.get("theme", "light")), b.get("title"), b.get("views"), b.get("marginDb"),
                                    b.get("recipeRun"), b.get("series"), b.get("analysis")))

    @route("GET", r"/api/v1/files", "Download a file the app made (a report): ?path= (inside the projects folder or the open project).")
    def get_file(self):
        p = Path(self.query.get("path", "")).resolve()
        if not self._allowed(p) or not p.is_file():
            raise ApiError(404, "no_such_file", "No such file in the projects folder or the open project.")
        ctype = mimetypes.guess_type(str(p))[0] or "application/octet-stream"
        self._send(200, p.read_bytes(), ctype, {"Content-Disposition": f'attachment; filename="{p.name}"'})

    def _allowed(self, p: Path) -> bool:
        """A path the API may hand out or show: inside the projects folder, the open project's own folder, or the recipe
        folder."""
        if not p.exists():
            return False
        roots = [self.ctl.store.root.resolve()]
        if self.ctl.session is not None:
            roots.append(self.ctl.session.path.resolve())
        if self.ctl.store.recipe_dir is not None:
            roots.append(self.ctl.store.recipe_dir.resolve())
        return any(r == p or r in p.parents for r in roots)

    @route("POST", r"/api/v1/reveal", "Show a file the app made in the Finder: {path} (inside the projects folder, the open project or the recipe folder).")
    def post_reveal(self):
        p = Path(str(self._body().get("path", ""))).resolve()
        if not self._allowed(p):
            raise ApiError(404, "no_such_file", "No such file in the projects folder or the open project.")
        if sys.platform != "darwin":
            raise ApiError(501, "not_supported", "Showing files works on macOS only.")
        subprocess.Popen(["open", "-R", str(p)])
        self._json(200, {"revealed": str(p)})

    @route("POST", r"/api/v1/selftest", "The window posts its self-test result here (python -m app --smoke): {mode, done, ok, steps, errors?, beat?, current?, peek?, visibility?, userAgent?}.")
    def post_selftest(self):
        self.app.selftest_done(self._body())
        self._json(200, {"received": True})

    @route("GET", r"/api/v1/selftest", "The window's last self-test result, or null.")
    def get_selftest(self):
        self._json(200, {"selftest": self.app.selftest})

    @route("POST", r"/api/v1/quit", "Quit the app: the analyzer is left at rest, the window closes.")
    def post_quit(self):
        agent = " ".join(str(self.headers.get("User-Agent") or "none given").split())[:200]
        self.ctl.stopping(f"asked over the API (POST /api/v1/quit, User-Agent {agent})")
        self._json(200, {"quitting": True})
        self.app.request_quit()

    @route("GET", r"/api/v1/quit/ask", "Whether quitting now would stop something, and the question the window puts first: {ask: true while a job runs or waits, live mode plays or the tone kept between runs plays, question: its words (null when nothing would stop), asked: the question the window is putting now, {n, question}, or null}. With the window, the red button, Cmd-W and Quit ask first; POST /quit, the signals and the headless app never do.")
    def get_quit_ask(self):
        question = self.ctl.quit_question()
        self._json(200, {"ask": question is not None, "question": question, "asked": self.ctl.quit_ask})

    @route("POST", r"/api/v1/quit/answer", "The person's answer to the question put before quitting (the state's quitAsk): {answer: quit (quit now, as POST /quit: the outputs go silent, a running job is kept as cancelled) | keep (keep running: the question goes away, nothing stops)}.")
    def post_quit_answer(self):
        b = self._body()
        out = self.ctl.answer_quit(b.get("answer"))
        if out["answer"] == "quit":
            what = "a measurement was running" if (out["asked"] or {}).get("question") == self.ctl.QUIT_JOB_QUESTION else \
                "a tone was playing" if out["asked"] else "nothing had been asked"
            self.ctl.stopping(f"Quit was chosen in the window while {what}")
            self._json(200, {"quitting": True})
            self.app.request_quit()
            return
        self._json(200, {"quitting": False})

    @route("GET", r"/api/v1/help", "The window's Guide: {topics: {key: {title, paras}}, guides, explain}.")
    def get_help(self):
        p = UI_DIR / "help.json"
        self._send(200, p.read_bytes() if p.exists() else b"{}", "application/json; charset=utf-8")

    def _png(self, m: str, results: dict, annotations=None) -> None:
        from .plots import VIEW_MAP, VIEWS, render_png
        with self.ctl.lock:
            settings = self.ctl.get_settings()
        view = self.query.get("view") or None
        if view is not None and view not in VIEWS[m]:  # the setting's label (Spectrum) is taken for the view's name, as export/png takes it
            if VIEW_MAP[m].get(view) is None:
                raise ApiError(400, "bad_view", f"view for {m} is one of {', '.join(VIEWS[m])} (or the setting's label: "
                                                f"{', '.join(VIEW_MAP[m])}).")
            view = VIEW_MAP[m][view]
        png = render_png(m, results, settings, view=view, width=self._int("width", 1200), height=self._int("height", 520),
                         theme=self.query.get("theme", "light"), annotations=annotations)
        self._send(200, png, "image/png")


class Family(tuple):
    """Body fields that are a family of their own, kept elsewhere (the settings' groups, the session settings, the
    preferences): their names, and how the reference words them."""
    words = ""

    def __new__(cls, names, words: str):
        t = super().__new__(cls, tuple(names))
        t.words = words
        return t


def unknown_fields_words(what: str, unknown, allowed, tail: str = " Nothing was done.") -> str:
    """'POST /api/v1/x doesn't take a or b: it takes c, d. Nothing was done.' for a body with fields its route doesn't
    take. A recipe's fields are listed without those GET adds (they are taken back and ignored), which are named as such."""
    def names(xs):
        xs = [str(x) for x in xs]
        return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " or " + xs[-1]
    recipe = set(RECIPE_READ_BACK) <= set(allowed)
    shown = [x for x in allowed if not (recipe and x in RECIPE_READ_BACK)]
    takes = (": it takes " + ", ".join(shown)) if shown else ": it takes no body"
    if len(shown) < len(allowed):
        takes += " (and the app's own fields a recipe read with GET carries, taken back and ignored)"
    return f"{what} doesn't take {names(unknown)}{takes}.{tail}"


# A recipe's own fields, as POST and PUT /recipes take it, and those GET adds that are the app's own: taken back and
# ignored, so a recipe read can be sent back as it is (RC.check makes a public recipe the stored form again).
RECIPE_FIELDS = ("name", "about", "needs", "device", "session", "levels", "every", "steps", "from")
RECIPE_READ_BACK = ("id", "kind", "file", "order", "made", "changed", "format", "version", "builtin", "picks",
                    "levelText") + RC.TPL_RECIPE_KEYS
RECIPE_BODY = RECIPE_FIELDS + RECIPE_READ_BACK

# Every route's body: the fields it takes, by its handler (a route not named here takes none). The one table the check
# refuses other fields by (Handler._check_fields: 400 bad_request naming them) and the reference lists them from
# (scripts/gen_api_reference.py); tests/test_app_api.py holds it to what each handler reads and its description says.
BODY: Dict[str, tuple] = {
    "post_connect": ("demo", "rate"),
    "patch_settings": Family(ST.SCHEMA, "a settings group, {group: {key: value}} (see Settings)"),
    "post_revert": ("measurement", "kind"),
    "post_settings_defaults": ("keys",),
    "post_hookup_confirm": ("checks", "key", "by"),
    "post_alerts_clear": ("kind",),
    "post_run": ("measurement", "show"),
    "post_repeat": ("measurement", "show"),
    "post_sequence": ("measurements", "show"),
    "post_recipes": RECIPE_BODY + ("ifExists",),
    "post_recipe_check": ("recipe", "original", "editing", "levels"),
    "post_recipe_import": ("path", "ifExists", "save", "name"),
    "put_speaker": ("points", "name", "path", "run"),
    "put_parts": ("loads", "dividers"),
    "put_limit_rules": ("rules",),
    "put_limit_curve": ("name", "points", "path"),
    "post_path_measure": ("what", "by"),
    "post_relock": ("by",),
    "put_recipe": RECIPE_BODY,
    "post_recipe_copy": ("name",),
    "put_recipe_levels": ("levels", "every"),
    "post_recipe_run": ("show", "levels", "every"),
    "post_recipe_export": ("path",),
    "post_job_continue": ("prompt", "by", "answer"),
    "post_live_start": ("measurement", "show"),
    "post_live_record": ("seconds",),
    "post_compare_save": ("runs", "analysis"),
    "post_run_audio": ("path", "part", "normalise"),
    "post_run_residual": ("path",),
    "post_tvf_testfile": ("path",),
    "put_run_annotations": ("annotations",),
    "post_export_png": ("runId", "measurement", "view", "theme", "width", "height", "overlays", "zoom", "title", "stamp"),
    "put_run_note": ("note",),
    "post_run_open": ("settings",),
    "post_runs_export": ("runIds", "path"),
    "post_runs_import": ("path", "runIds", "list"),
    "put_run_name": ("name",),
    "put_preset": ("name", "settings", "limit"),
    "post_preset_apply": ("name",),
    "put_overlays": ("runIds",),
    "put_view": ("page",),
    "post_window": ("command", "args", "timeout", "done", "ok", "looks"),
    "patch_project": Family(ST.SCHEMA["session"], "a session setting (the Project page's fields)"),
    "post_projects": ("name", "fields", "location", "folder", "template"),
    "post_project_open": ("path",),
    "post_project_save_as": ("name", "location", "folder", "includeRuns"),
    "delete_project": ("confirm",),
    "delete_recent": ("path",),
    "patch_prefs": Family(DEFAULT_PREFS, "a preference"),
    "post_dialog": ("start", "kind", "types", "name"),
    "post_references": ("path", "text", "name", "traces", "f0", "cycles"),
    "put_reference": ("shown", "name"),
    "put_weighting": ("name", "points", "path"),
    "post_fr_calibration": ("runId",),
    "put_fr_curve": ("name", "points", "path"),
    "post_generator_reference": ("dbv", "runId", "measurement"),
    "post_setup": ("setup", "path", "template"),
    "post_setup_export": ("path",),
    "post_templates": ("name",),
    "post_project_export": ("path",),
    "post_projects_import": ("path", "folder"),
    "post_report": ("format", "runIds", "scope", "sections", "views", "marginDb", "theme", "title", "recipeRun", "series", "analysis"),
    "post_reveal": ("path",),
    "post_selftest": ("mode", "done", "ok", "steps", "errors", "beat", "current", "peek", "visibility", "userAgent"),
    "post_quit_answer": ("answer",),
}


class _Server(ThreadingHTTPServer):
    request_queue_size = 128          # the listen queue: a burst of connections (the window and scripts at once) waits its turn, not reset


class AppServer:
    def __init__(self, ctl: Controller, port: int = DEFAULT_PORT, token: Optional[str] = None, api_file: Optional[Path] = API_FILE):
        self.ctl = ctl
        self.token = token or secrets.token_hex(16)
        try:
            self.httpd = _Server(("127.0.0.1", port), Handler)
        except OSError:
            self.httpd = _Server(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        self.httpd.app = self                                   # type: ignore[attr-defined]
        self.port = self.httpd.server_address[1]
        self.api_file = api_file
        self.thread: Optional[threading.Thread] = None
        self.selftest: Optional[dict] = None
        self.selftest_event = threading.Event()
        self.quit_event = threading.Event()
        self.on_quit: Optional[Callable[[], None]] = None
        self.dialog: Optional[Callable[[str], Optional[str]]] = None      # a folder chooser, when there is a window
        self.front: Optional[Callable[[], bool]] = None    # brings the window to the front (True once done), when there is one to show
        self.selftest_trace: Optional[list] = None   # in a self-test: (time, beat, step, steps done) per progress post
        self.request_trace: Optional[dict] = None    # in a self-test: requests in flight and the last ones done

    def selftest_done(self, report: dict) -> None:
        final = report.get("done", True)
        if not final and self.selftest is not None and self.selftest.get("done", True):
            return                                  # a progress report that arrived after the final one
        if self.selftest_trace is not None and not final:
            self.selftest_trace.append((time.strftime("%H:%M:%S"), report.get("beat"), report.get("current"),
                                        len(report.get("steps") or []), report.get("peek")))
        self.selftest = report
        if final:
            self.selftest_event.set()

    def request_quit(self) -> None:
        """Quit soon, after the reply to the request that asked has gone out."""
        def later():
            self.quit_event.set()
            if self.on_quit is not None:
                self.on_quit()
        t = threading.Timer(0.2, later)
        t.daemon = True
        t.start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> "AppServer":
        self.thread = threading.Thread(target=self.httpd.serve_forever, name="qa403-app-http", daemon=True)
        self.thread.start()
        if self.api_file is not None:
            self.api_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.api_file.with_suffix(".tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"url": self.url, "token": self.token, "pid": os.getpid(), "version": APP_VERSION,
                           "started": time.strftime("%Y-%m-%dT%H:%M:%S"), "dataDir": str(self.ctl.store.root)}, f, indent=1)
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.api_file)
        return self

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
