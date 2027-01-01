"""The app's HTTP API (and the server for its window). See docs/api.md for the reference.

Local only: it listens on 127.0.0.1, answers only requests whose Host is this machine, refuses API calls carrying
another site's Origin, and every /api call needs the token (Authorization: Bearer <token>, or X-QA403-Token). The
token, port and URL are written to ~/.timbrescope/api.json (readable by this user only) each time the app starts."""
from __future__ import annotations

import contextlib
import json
import mimetypes
import os
import re
import secrets
import socketserver
import subprocess
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from . import APP_VERSION, CONFIG_DIR, app_build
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


# While a test sequence runs, from the moment the run is accepted until its end has put the pages back, every request that
# writes is refused (Handler._held_by_sequence: 409 busy, Controller.HELD_WORDS), but these, by the name of their route: a
# route that is not here is refused then, so one added later has to be put here on purpose. None: answered by its own rules
# as at any time; else what its body must be, that it writes nothing. The run's own thread asks nothing here.
WHILE_A_SEQUENCE_RUNS: Dict[str, Optional[Callable[[dict], bool]]] = {
    # Stop, Outputs off, the hookup withdrawn, quitting
    "post_job_cancel": None, "post_outputs_off": None, "post_live_stop": None, "post_hookup_revoke": None, "post_quit": None, "post_quit_answer": None,
    # the run's own prompts: Continue with its answer, Abort this step, Skip on a rest, the hookup's confirmation
    "post_job_continue": None, "post_job_abort_step": None, "post_job_skip_rest": None, "post_hookup_confirm": None,
    # the settings, decided one by one (Controller._need_no_recipe): what only shows, and the project's labels
    "patch_settings": None, "patch_project": None,
    # the verdict that a page shows, saved or against today's limits (nothing of it is saved, and no step reads it)
    "post_results_analysis": None,
    # the labels of a run: its name, its note, the notes on its graph
    "put_run_name": None, "put_run_note": None, "put_run_annotations": None,
    # what the window shows
    "put_view": None, "put_overlays": None, "put_reference": None, "patch_prefs": None, "post_alerts_clear": None, "post_window": None,
    "post_window_front": None, "post_dialog": None, "post_reveal": None, "post_selftest": None, "post_selftest_reads": None,
    # what only returns data in its answer
    "post_recipe_check": None, "post_recipe_load_preset": None, "post_dac_signal": None, "post_recipe_import": lambda b: b.get("save", True) is False,
    "post_run_analyse": lambda b: b.get("keep", False) is False, "post_runs_import": lambda b: bool(b.get("list")),
}
# The words of a refusal, by what is asked (Controller.HELD_WORDS): a run, an export, a setting; every other route, "other"
HELD_AS: Dict[str, str] = {name: kind for kind, names in {
    "run": ("post_run", "post_repeat", "post_sequence", "post_recipe_run", "post_live_start", "post_dac_check", "post_path_measure", "post_relock",
            "post_characterise", "post_characterise_prepare", "post_check384"),
    "export": ("post_recipe_export", "post_tvf_testfile", "post_dac_testfiles", "post_runs_export", "post_compare_save", "post_run_audio", "post_run_residual",
               "post_export_png", "post_report", "post_diagnostics_bundle", "post_setup_export", "post_project_export", "post_check384_export"),
    "settings": ("patch_settings", "patch_project", "post_settings_defaults", "post_revert", "post_settings_undo", "post_settings_redo", "put_speaker",
                 "delete_speaker", "put_parts", "put_limit_rules", "patch_limit_rules", "put_limit_curve", "delete_limit_curve", "put_preset",
                 "post_preset_apply", "delete_preset", "put_weighting", "post_fr_calibration", "delete_fr_calibration", "put_fr_curve",
                 "post_generator_reference", "post_setup"),
}.items() for name in names}


def show_in_finder(path: str) -> None:
    """The Finder, on a file or a folder. No test reaches it: tests/conftest.py puts a stand-in here, and an app that a test
    starts as a process of its own is told not to open it (TIMBRESCOPE_FINDER=off)."""
    if os.environ.get("TIMBRESCOPE_FINDER", "").strip().lower() != "off":
        subprocess.Popen(["open", "-R", path])


# GET /windows [design F4/F5 2]: the transform lengths it works the costs out at (the program's bounds). 64 points is
# the shortest at which every window's main lobe lies inside half the length (the flat top's is 10 bins wide); 1,048,576
# the longest FFT the program offers (FFT_ALL).
WINDOW_N_LEAST = 64
WINDOW_N_MOST = 1048576
WINDOW_RATE_MOST = 50e6        # Hz: the fastest stream a spectrum may be of (DSD1024's 1-bit rate is 49.152 MHz at most [design 4.4])
# GET /runs/{id}/audio.wav ?serial=: the only spellings that put the unit's serial number in the export (any case)
# [design F10 step 1, 5]
SERIAL_YES = ("1", "true")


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

    def _held_by_sequence(self, method: str, name: str) -> None:
        """While a test sequence runs, whatever would write is refused, but what WHILE_A_SEQUENCE_RUNS names: the one place that
        every request passes."""
        if method in ("GET", "HEAD"):
            return
        only = WHILE_A_SEQUENCE_RUNS.get(name, lambda b: False)
        if only is None or only(self._body()):
            return
        with self.ctl.lock:
            if self.ctl._recipe_running() is not None:
                self.ctl._need_no_recipe(kind=HELD_AS.get(name, "other"))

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
        with self.app.trace_lock:                  # one writer at a time, and never while a bundle copies it
            trace["inflight"][key] = (time.strftime("%H:%M:%S"), method, self.path.split("?")[0])
        try:
            return self._dispatch1(method)
        finally:
            with self.app.trace_lock:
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
                    self._held_by_sequence(method, name)
                    with self.app.changing(method, path):
                        return getattr(self, name)(*mt.groups())
            if any(re.fullmatch(p, path) for _, p, _, _ in ROUTES):
                return self._error(405, "method_not_allowed", f"{method} isn't allowed on {path}.")
            return self._error(404, "not_found", f"No API endpoint {path}. GET /api/v1 lists them.")
        except ApiError as e:
            return self._json(e.status, {"error": e.public()})
        except (BrokenPipeError, ConnectionResetError):
            return None
        except Exception as e:                               # a bug: say so rather than drop the connection
            refused = dac_refusal(e)                         # unless a DAC refusal got past the controller's own answer
            if refused is not None:
                return self._json(refused.status, {"error": refused.public()})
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

    def _form(self):
        """?wait=0, the window's form: a read of a recording this request needs that has not ended answers 409
        still_reading (or held_for_measurement) at once (Controller.at_once); without it, the request waits as before."""
        return self.ctl.at_once() if self.query.get("wait") == "0" else contextlib.nullcontext()

    def _int(self, name: str, default: int) -> int:
        try:
            return int(self.query.get(name, default))
        except ValueError:
            raise ApiError(400, "bad_query", f"{name} must be a whole number.")

    def _levels(self) -> Optional[dict]:
        """?levels=: the levels a sequence is asked for at, as JSON, the same object a run's body has, so that a choice named
        "1" and a value of 1 stay two things; None when left out."""
        if "levels" not in self.query:
            return None
        try:
            out = jsonin.loads(self.query["levels"])
        except (ValueError, RecursionError):
            out = None
        if not isinstance(out, dict):
            raise ApiError(400, "bad_query", 'levels must be a JSON object, such as {"level": "2.83v"} or {"level": 1.5}.')
        return out

    def _float(self, name: str, default: float) -> float:
        try:
            return float(self.query.get(name, default))
        except ValueError:
            raise ApiError(400, "bad_query", f"{name} must be a number.")

    def _serial_asked(self) -> bool:
        """?serial= on the WAV export [design F10 step 1, 5]: the unit's serial number goes into the notes only on an
        explicit yes, exactly 1 or true (any case); left out, no; any other value (no, 0, yes, off ...) is refused rather
        than guessed at."""
        v = self.query.get("serial")
        if v is None:
            return False
        if v.lower() in SERIAL_YES:                     # exactly: " 1" or "true " is not a yes either
            return True
        raise ApiError(400, "bad_query", f"serial is 1 or true to put the unit's serial number in the notes, or left out; "
                                         f"{v!r} isn't taken.")

    def _normalise_asked(self) -> bool:
        """?normalise= on the WAV export [design F10 step 1, 5]: the file says its scale, so 1 or true (any case)
        normalises, 0 or false (any case) or left out keeps 1.0 = 1 V, and any other value is refused rather than
        guessed at, as the POST's normalise is."""
        v = self.query.get("normalise")
        if v is None or v.lower() in ("0", "false"):
            return False
        if v.lower() in ("1", "true"):
            return True
        raise ApiError(400, "bad_query", f"normalise is 1 or true, 0 or false, or left out; {v!r} isn't taken.")

    # -- the API -------------------------------------------------------------------------------------------------------
    @route("GET", r"/api/v1/?", "This list: the API's version and every endpoint.")
    def api_index(self):
        self._json(200, {"version": APP_VERSION, "build": app_build(), "api": "v1", "docs": "docs/api.md",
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

    @route("POST", r"/api/v1/connect", "Connect: {demo?: bool, rate?: 48000|96000|192000}. 409 settings_not_back if the settings from before a test sequence have not been put back.")
    def post_connect(self):
        b = self._body()
        self._json(200, self.ctl.connect(b.get("demo"), b.get("rate")))

    @route("POST", r"/api/v1/disconnect", "Leave the analyzer at rest and let go of it.")
    def post_disconnect(self):
        self._json(200, self.ctl.disconnect())

    @route("GET", r"/api/v1/calibration", "The calibration read from the analyzer, dB per range and channel.")
    def get_calibration(self):
        self._json(200, self.ctl.calibration())

    def _defaults_now(self) -> dict:
        """{"limits.thd": {"default": -46.0, "sequence": "Line stage, valve"}, ...}: the project's own limits whose
        default its Test sequence gives otherwise than the schema (Controller.limit_defaults)."""
        with self.ctl.lock:
            d = self.ctl.limit_defaults()
        return {f"limits.{k}": {"default": v, "sequence": d["name"]} for k, v in d["values"].items()
                if v != ST.SCHEMA["limits"][k].default}

    @route("GET", r"/api/v1/schema", "Every setting: type, values, default, unit, label, help topic, kind.")
    def get_schema(self):
        from .engine import ISO_POINTS
        self._json(200, {"kinds": {"run": "needs a new acquisition (Next run, amber)",
                                   "analysis": "worked out again from the run on show (Applied, blue)",
                                   "view": "what is shown; not marked", "label": "describes the project; not marked"},
                         "ceilingDbv": ST.CEILING_DBV, "measurements": {m: ST.TITLES[m] for m in ST.MEASUREMENTS},
                         "levelSides": {f"{g}.{k}": v for (g, k), v in ST.LEVEL_SIDE.items()},
                         # what a recipe's step that sets its own level plays beside it (RC.alone; the app's defaults, as every step's)
                         "alone": RC.ALONE,
                         # (since 0.57.0) what a sequence's step leaves as the project has it unless it states it itself
                         # (RC.PROJECT_OWN), and what of that a step can't state (RC.NOT_IN_STEPS)
                         "steps": {"projectOwn": {g: list(v) for g, v in RC.PROJECT_OWN.items()},
                                   "notInSteps": {g: list(v) for g, v in RC.NOT_IN_STEPS.items()}},
                         # (a default that hangs on other settings of its group: settings.DEFAULT_WHEN)
                         "defaultWhen": {f"{g}.{k}": [{"when": dict(w), "default": v} for w, v in rows] for (g, k), rows in ST.DEFAULT_WHEN.items()},
                         "isoPoints": {k: list(v) for k, v in ISO_POINTS.items()},
                         # (a setting named otherwise as the settings stand: the noise limit is the SNR limit, in dB,
                         # where Noise & hum's limit metric is the SNR)
                         "labelsNow": {f"{g}.{k}": dict(zip(("label", "unit"), ST.label_now(g, k, self.ctl.settings)))
                                       for g, k in (("limits", "noise"),) if ST.label_now(g, k, self.ctl.settings)[0] != ST.SCHEMA[g][k].label},
                         # (the project's own limits' defaults where its Test sequence gives one other than the schema's
                         # `default`, which stays the program's own: 0.27.0)
                         "defaultsNow": self._defaults_now(),
                         "groups": ST.schema_public()})

    @route("GET", r"/api/v1/windows", "What each window costs at a transform length: ?n= (points, " + f"{WINDOW_N_LEAST:,} to {WINDOW_N_MOST:,}"
           + "), ?rate= (Hz: each width in Hz too), ?name= (one window; left out, every one). {n, rate, binHz, recommended, "
           "windows: [{name, window, recommended, mainLobeBins, mainLobeHz, enbwBins, enbwHz, betweenBinsDb, worstInBinDb, "
           "highestSideLobeDb, sideLobeAtBins, sideLobeAtHz}]}. The first ask at a long length takes a second or two a window.")
    def get_windows(self):
        self._json(200, windows_answer(self.query))

    @route("GET", r"/api/v1/settings", "All settings, by group.")
    def get_settings(self):
        self._json(200, self.ctl.get_settings())

    @route("PATCH", r"/api/v1/settings", "Change settings: {group: {key: value}}. Returns settings and changes, and dacPlan (the converter run's plan for those settings). While a test sequence runs, only view settings and the project's labels can be changed, and analyzer.idle only to Off (409 busy); nearly every other request that writes is refused then too.")
    def patch_settings(self):
        self._json(200, self.ctl.patch_settings(self._body(), person=True))

    @route("POST", r"/api/v1/settings/revert", "Put one measurement's settings back to those of the run on show: {measurement, kind: 'run' (what waits for the next run) | 'applied' (the analysis settings) | 'all' (every change)}, or {measurement, group, key}: that one setting. Refused for a run that a test sequence's step made (409 run_of_sequence).")
    def post_revert(self):
        b = self._body()
        self._json(200, self.ctl.revert(b.get("measurement", ""), b.get("kind", ""), b.get("group", ""), b.get("key", "")))

    @route("POST", r"/api/v1/settings/put-back", "Put back the settings from before a test sequence, if that failed when the sequence ended (the state's settingsNotBack). Returns {settings, changes, needs}; 409 settings_not_back if it fails again, 409 nothing_to_put_back if they are in force.")
    def post_settings_put_back(self):
        self._json(200, self.ctl.put_settings_back())

    @route("POST", r"/api/v1/settings/undo", "Take back the last change to the settings (graph views aren't steps).")
    def post_settings_undo(self):
        self._json(200, self.ctl.undo())

    @route("POST", r"/api/v1/settings/redo", "Make again the change last undone.")
    def post_settings_redo(self):
        self._json(200, self.ctl.redo())

    @route("POST", r"/api/v1/settings/defaults", "Put settings back to a new project's: {keys: ['thd.fft', ...]}.")
    def post_settings_defaults(self):
        self._json(200, self.ctl.set_defaults(self._body().get("keys")))

    @route("GET", r"/api/v1/hookup", "The hookup checks for the current wiring, and whether they're confirmed. With ?recipe=<id>, the answer also has recipe, which says what a run of that sequence would play and stop for: {id, name, before, lead, plan, blocked: null or {step, code, words}, rounds, levels, rests, steps: [{round, step, plays: dac | analyzer | nothing, neverAboveDbv, search, probe, rewired, putBack, load, hookup, load2}]}. Only the steps that will run are listed. It takes the same options as the run: levels=<JSON object>, every=<a level's name, true or false>, only=<step numbers from 0, such as 1,2>. What the run would refuse in them is refused here too. blocked says why the run would certainly be refused, or stop before a step plays. plan is a digest to send with the run (POST /recipes/{id}/run).")
    def get_hookup(self):
        rid, q = self.query.get("recipe"), self.query
        if not rid:
            return self._json(200, self.ctl.hookup_info())
        every = {"true": True, "false": False, "": None}.get(q.get("every", ""), q.get("every"))
        only = None
        asked = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query, keep_blank_values=True).get("only")
        if asked:                                      # (sent empty, it names no step: refused, never taken for left out)
            try:
                only = [int(x) for x in asked[-1].split(",")]
            except ValueError:
                raise ApiError(400, "bad_query", "only must be a list of step numbers, counted from 0 and separated by commas, such as 1,2.") from None
        self._json(200, self.ctl.hookup_for(rid, self._levels(), every, only))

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

    @route("POST", r"/api/v1/repeat", "Run one measurement again and again: {measurement}. Each pass replaces the results on show; cancel the job to stop, and the last pass is saved as a run. Returns the job (kind repeat, with cycle). show?: as for a run.")
    def post_repeat(self):
        body = self._body()
        self._json(202, self.ctl.repeat(body.get("measurement", ""), body.get("show")))

    @route("POST", r"/api/v1/sequence", "Run several measurements one after the other as one job, each as its page is set: {measurements: [...], show?: bool}. Returns the job. The window goes to each measurement as its turn comes unless show is false. (Steps with settings, loads and questions of their own: a saved test sequence, POST /api/v1/recipes/{id}/run, job kind recipe.)")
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

    @route("GET", r"/api/v1/recipes", "Every sequence: the built-in ones, your own, and what is planned (kind planned: not to be run), each at its default levels; folder: the sequence folder; unreadable: [{file, error}], the files in it that can't be read as sequences.")
    def get_recipes(self):
        recipes, unreadable = self.ctl._recipe_listing()
        self._json(200, {"recipes": recipes, "folder": self.ctl.recipe_folder(), "unreadable": unreadable})

    @route("POST", r"/api/v1/recipes", "Save a sequence of your own, as a file in the sequence folder: {name, about?, needs?, before? (what to know or set before it starts: shown on the Run sheet, never a stop), device?, session?, levels?, every?, everyFormat?, steps: [{meas, name?, settings?, load?, ask?, askAfterPrevious?, note?, limit?, onFail?, series?, switch?}] (each runs with the app's defaults and its settings; preset and base, of a file before 0.57.0, are read and never written: a preset's values are saved in the step, and the answer's older says what that changes), from?, ifExists?: rename (the default: the first free id) | refuse (409 recipe_exists when the name is taken) | replace}. A sequence as GET gives it may be sent back as it is: the fields that are the app's own (id, kind, file, order, made, changed, format, version, builtin, picks, beforeAsks, levelText, aboutTpl, needsTpl, beforeTpl, older) are taken and ignored.")
    def post_recipes(self):
        b = self._body()
        self._json(200, self.ctl.save_recipe(b, if_exists=b.get("ifExists")))

    @route("POST", r"/api/v1/recipes/check", "Check a sequence without saving it: {recipe, original?: an id or a sequence, editing?: the id being edited, levels?: {level: choice}} -> {ok, problem, problems, id, file, clash, changes, steps, picks, levelText, worked, text, older}. Needs no project. Each step's setup is what it runs with. older: for a sequence that names a preset, the steps as saving it would make them, and what that changes.")
    def post_recipe_check(self):
        b = self._body()
        out = self.ctl.check_recipe(b.get("recipe"), b.get("original"), b.get("editing"), b.get("levels"))
        unknown = [k for k in b["recipe"] if k not in RECIPE_BODY] if isinstance(b.get("recipe"), dict) else []
        if unknown:                                  # what saving it would refuse first (POST and PUT /recipes take these fields only)
            out = dict(out, ok=False, problem={"step": None, "field": unknown[0],
                                               "message": unknown_fields_words("A sequence", unknown, RECIPE_BODY, "")})
        self._json(200, out)

    @route("POST", r"/api/v1/recipes/load-preset", "A step of a sequence with a preset's values in place of its measurement's own settings: {step, preset: a name} -> {step, limitRemoved, text}. Saves nothing. The step's limit is removed if the preset changes it from a noise level to an SNR, or back. 404 no_preset.")
    def post_recipe_load_preset(self):
        b = self._body()
        self._json(200, self.ctl.load_step_preset(b.get("step"), b.get("preset")))

    @route("POST", r"/api/v1/recipes/import", "Read a sequence file in as one of your own: {path, ifExists?: refuse (the default) | replace | rename, save?: true}. With save false, only read: {recipe, id, file, clash}. older: for a file that names a preset, what saving it changed, as in the check. name is not taken (the sequence keeps the name its file gives) and is ignored.")
    def post_recipe_import(self):
        b = self._body()
        self._json(200, self.ctl.import_recipe(b.get("path"), b.get("ifExists"), b.get("save", True) is not False))

    @route("GET", r"/api/v1/recipe-runs", "The open project's runs of sequences, oldest first: which sequence, when, how it ended, each step's outcome.")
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

    @route("PUT", r"/api/v1/limits/rules", "Replace the limits on readings: {rules: [{meas, reading, under?, nth?, channel?, min?, max?, margin?}]}.")
    def put_limit_rules(self):
        self._json(200, self.ctl.set_limit_rules(self._body().get("rules")))

    @route("PATCH", r"/api/v1/limits/rules", "Add, change or remove one limit on a reading, as the list stands now: {rule} adds it; {index, was, rule} changes the rule that was `was` (rule null removes it; a rule left out is 400 bad_limit); project?: the path of the project the edit was made in, 409 project_changed where another is open; 409 limit_changed where that rule was changed meanwhile.")
    def patch_limit_rules(self):
        b = self._body()
        edit = {"index": b.get("index"), "was": b.get("was")}
        if "rule" in b:                                # (a rule left out is no removal: only an explicit null removes)
            edit["rule"] = b.get("rule")
        if "project" in b:                             # (the project it was made in: refused where another is open)
            edit["project"] = b.get("project")
        self._json(200, self.ctl.edit_limit_rule(edit))

    @route("PUT", r"/api/v1/limits/curve/" + M_RE, "Set the limit curve of the frequency response (fr) or the frequency sweep (tvf): {name?, points: [[Hz, lowest, highest]]} or {path} to a text file of such lines.")
    def put_limit_curve(self, m):
        b = self._body()
        if not (isinstance(b.get("points"), list) or b.get("path")):        # never a removal: that is DELETE
            raise ApiError(400, "bad_limit", "Give points [[Hz, lowest, highest], ...] or a path; DELETE removes the curve.")
        self._json(200, self.ctl.set_limit_curve(m, b if isinstance(b.get("points"), list) else ({"name": b.get("name")} if b.get("name") else None), b.get("path")))

    @route("DELETE", r"/api/v1/limits/curve/" + M_RE, "Remove a measurement's limit curve (fr or tvf).")
    def delete_limit_curve(self, m):
        self._json(200, self.ctl.set_limit_curve(m, None))

    @route("GET", r"/api/v1/baseline", "The connected analyzer's own readings as the Analyzer baseline sequence last saved them, for the sample rate and wiring in use.")
    def get_baseline(self):
        self._json(200, self.ctl.baseline())

    @route("POST", r"/api/v1/path/measure", "Measure the attenuator after the outputs or the divider before the inputs, alone in the loop: {what: 'pad' | 'divider', by?}. The figure goes into the path settings and the project saves the reading.")
    def post_path_measure(self):
        b = self._body()
        self._json(200, self.ctl.measure_path(str(b.get("what") or "pad"), b.get("by")))

    @route("POST", r"/api/v1/analyzer/relock", "Time this unit's clock relock at the rate in use (the rate changed away, held there 10 s with the outputs silent, and back, THD+N read until steady; a minute or two, the analyzer busy throughout, Outputs off stops it: 409 relock_stopped; no tone: 409 no_tone; an input past its limit: 409 input_limit): {by?}. Saved with the baseline; the wait after a change of sample rate follows the longest figure at the rate on Measured. The characterisation's rate-wait step times the same figure.")
    def post_relock(self):
        self._json(200, self.ctl.measure_relock(self._body().get("by")))

    @route("DELETE", r"/api/v1/baseline", "Forget the connected analyzer's baseline for the rate and wiring in use.")
    def delete_baseline(self):
        self._json(200, self.ctl.forget_baseline())

    # -- the DAC [design 12.6] -----------------------------------------------------------------------------------------
    @route("POST", r"/api/v1/analyzer/characterise", "Characterise the analyzer for DAC work, as a job (202): its own noise per range and capture rate, harmonics, low frequencies, modulation distortion, range steps, channels and polarity, the bench rewired at each prompt (POST /jobs/{id}/continue; the polarity prompt takes a choice, check or skip). {by?: who started it, steps?: the step keys to run (GET /analyzer/characterisation lists them; left out, every step marked default), baseline?: unbalanced or balanced (the analyzer's baseline for analogue readings read in the same job, where the bench is in that loopback), confirm: {key, checks} of the characterisation's own hookup at level as GET /analyzer/characterisation's sheet.levels gives it, read out to the person at the bench, level?: 0, 10 or 16.5, dBV, the level chosen on the sheet (0 left out), check384?: true to read the 384 kHz check with nothing playing on the shorted inputs, by the check's own code (left out: false; read only where steps hold shorted), wiring?: unbalanced or balanced, the inputs the DAC characterisation is for, each step read on that wiring's loopback and swap and saved for it alone (left out: unbalanced; since 0.51.0)}. Every part is read at 48, 96 and 192 kHz in one job, each prompt once, and the analyzer put back at its rate however it ends. In order: a part that plays (loopback, swap, rate-wait, the baseline) while the signal comes from a DAC is 409 dac_source_set (the shorted inputs and the polarity alone are not); no confirm is 400 confirm_needed (the only way to start one); a level the sheet doesn't offer 400 bad_request; one above an open project's ceiling 409 level_above_ceiling (close the project, or raise its ceiling on its Project page: never changed here); an analyzer whose serial can't be read 409 unit_unknown; another key 409 hookup_changed; a check not confirmed 400 hookup_incomplete; nothing to run 400 nothing_ticked. No project is needed. Starting withdraws the page's hookup. The job stops at once if the source becomes a DAC, the open project's ceiling drops under its level, or the analyzer opened again after a change of rate is another one. Each part saved per rate beside the unit's baselines when it is finished (one that can't be saved stops the job); the job's result says how it ended (ending: endingLead, then endingRates, a line per rate) with each rate's readout (readouts).")
    def post_characterise(self):
        b = self._body()
        self._json(202, self.ctl.characterise(b.get("by"), b.get("steps"), b.get("baseline"), b.get("confirm"), b.get("level"),
                                                   b.get("check384"), b.get("wiring")))

    @route("POST", r"/api/v1/analyzer/characterise/prepare", "Before the characterisation sheet asks for anything to be disconnected: the outputs are disarmed and the page's hookup withdrawn at once (logged), live mode and the tone kept between runs stop, and it answers (as GET /analyzer/characterisation does) only once nothing plays any more; 409 still_playing if that takes longer than a few seconds (the sheet then doesn't open). 409 busy while a job runs.")
    def post_characterise_prepare(self):
        self._json(200, self.ctl.characterise_prepare())

    @route("GET", r"/api/v1/analyzer/characterisation", "The analyzer's own figures for the connected unit: {rate, wiring, figures (the characterisation saved at the capture rate and input wiring in use; null: none saved, words say why), steps: [{key, ask, needs, default, do, reads}], connected, unit {label}, wirings (per wiring: state current, outOfDate, skipped, none or notBuilt, made, rates, words, short, action), readout, baseline, baselines, others (other units with figures saved, by label), hookup {key, checks, lead} (the characterisation's own), sheet {parts, options, stages}, and since 0.37.0 charRates, chars (per wiring and kind, a state per rate, each from that rate's own record), check384 (the 384 kHz line), dacJudged (the state at the rate DAC measurements capture at) and readouts (each rate's), and since 0.51.0 stepsBalanced (the steps as the balanced procedure asks for them) and readoutsByWiring (each wiring's readouts by rate)}. The unit's serial is never in it.")
    def get_characterisation(self):
        self._json(200, self.ctl.characterisation())

    @route("GET", r"/api/v1/analyzer/check384", "Whether the 384 kHz sample rate is offered for the analyzer connected, and the analyzer's own 384 kHz check that decides it: {available, case (noAnalyzer, notChecked, partMissing, failed, notJudged, otherFirmware, passed), words (the case in twelve words at most, as the greyed control says it), why (two or three sentences), checkedAt (the date of the check it rests on, when available), connected, parts: [{key (quiet or dac), name, hint, state (none: not saved, or saved in a shape this version can't read; failed: saved but not whole or not passed; notJudged: part of a recording may be missing; otherFirmware; passed), made, madeWords (its day, in words), firmware, rows: [{id, figure, where, input, at384, at192, readUnit (the unit of at384 and at192), value (the figure judged), unit (its unit), limit, verdict (pass, fail, not read or not judged)}], notes, head, steps, reads}], tolerances: [{name, figure, value, unit, from}], notMeasured (what the check does not measure, in words), figureHints ({figure: its hint}), running (the check's job when it is the program's latest job, else null: its state says whether it still runs)}. While a part runs or waits the settings can't be changed (409 busy). GET /state's capture384 begins as this does, its parts a dict {quiet, dac} of each part's state. Saved for the unit (its serial, never in it), not for a project.")
    def get_check384(self):
        self._json(200, self.ctl.check_384_info())

    @route("GET", r"/api/v1/analyzer/check384\.csv", "The analyzer's own 384 kHz check as CSV: one row per figure (part, figure, where, input, at_384_khz, at_192_khz, read_unit, figure_judged, unit, limit, verdict: the figure as read at each rate in read_unit, the figure judged in unit, its limit in words, pass, fail, not read or not judged), then a row for each thing it does not measure.")
    def get_check384_csv(self):
        self._send(200, self.ctl.check_384_csv().encode("utf-8"), "text/csv; charset=utf-8",
                   {"Content-Disposition": 'attachment; filename="384 kHz check.csv"'})

    @route("POST", r"/api/v1/analyzer/check384/export", "Write the analyzer's own 384 kHz check out as a CSV file (as GET /analyzer/check384.csv gives it): {path} -> {path, bytes}; a path that is a folder, or can't be written, 400 bad_path.")
    def post_check384_export(self):
        self._json(200, self.ctl.check_384_export(self._body().get("path")))

    @route("POST", r"/api/v1/analyzer/check384", "Run one part of the analyzer's own 384 kHz check, as a job (202) whose first prompt says what to connect (POST /jobs/{id}/continue): {part: quiet (nothing playing: the inputs shorted; no project needed) or dac (with a DAC this computer plays to, by the DAC routes in force: a project, a digital Signal source, the DAC hookup confirmed and the DAC checked, as for any DAC test), by?: who started it}. The analyzer's outputs never play in it. Each part is saved for the unit, passed or failed, with the firmware it runs; the 384 kHz sample rate is offered once both have passed with that firmware. In order: another part 400 bad_request; no analyzer 409 not_connected; 409 rate_mismatch; a job running 409 busy; a serial that can't be read 409 unit_unknown; then for dac: 400 dac_source_needed, 409 no_project, 409 dac_hookup_not_confirmed, 409 dac_not_checked, a DSD format 400 bad_request. Starting quiet withdraws the page's hookup.")
    def post_check384(self):
        b = self._body()
        self._json(202, self.ctl.check_384(b.get("part"), b.get("by")))

    @route("GET", r"/api/v1/audio/devices", "The computer's audio output devices and what each offers: {devices: [{id, name, transport, channels, rates, formats, volume, mute, dop, about, transportAllowed}], source, demo}. The simulated DACs in demo mode; on a real analyzer the computer's audio output devices, each also with default, inUse and heldElsewhere, and default (the id of the computer's default output); none, with words saying why, where the program has no access to them.")
    def get_audio_devices(self):
        self._json(200, self.ctl.audio_devices())

    @route("GET", r"/api/v1/dac", "The DAC as set up: {source, route, devices, device, open, readback, soleUse, computerPlays (how this computer plays test files: device, system, failed with audioWords, or simulated), checks: the last DAC check's path checks [{name, word, detail, figures}], checkedAt, runId, l1Dbfs, l2V, l1Why, l2Why (why L1 or L2 has no figure, as the check recorded it), gainDbVfs, ppm, driftPpmPerS, dsdOffsetDb, restorePending, silent, sentence, plan (what the next converter sweep, crosstalk sweep and Data logging will play: {points, parts}, {samples, spacingS, parts} or {refused})}; checkedWords when the device and format in force have no DAC check.")
    def get_dac(self):
        self._json(200, self.ctl.dac_info())

    @route("POST", r"/api/v1/dac/check", "Run the DAC check (the dac measurement: the path checks, L1 and L2, the clock), as a job (202): {show?: bool}. Needs dac.source Audio device or Test files (400 dac_source_needed) and the DAC hookup confirmed (409 dac_hookup_not_confirmed).")
    def post_dac_check(self):
        self._json(202, self.ctl.dac_check(self._body().get("show")))

    @route("POST", r"/api/v1/dac/release", "Give the held audio device back: the stream stopped and closed, its rate, format, volume, mute and sole use put back as they were found. {released, device, restored, dac}.")
    def post_dac_release(self):
        self._json(200, self.ctl.dac_release())

    @route("POST", r"/api/v1/dac/dismiss", "Dismiss the restore records saved from an earlier session for devices not attached (restorePending): nothing is put back for them. {device?: the device's id; left out, every one}. One another running session holds is never dismissed. {dismissed: [device ids], dac}.")
    def post_dac_dismiss(self):
        device = self._body().get("device")
        if device is not None and (not isinstance(device, str) or not device):   # a number would match no record: say so
            raise ApiError(400, "bad_request", "device is the identifier of a device, as restorePending gives it (deviceId).")
        self._json(200, self.ctl.dac_dismiss(device))

    @route("POST", r"/api/v1/dac/testfiles", "Write the test files of DAC measurements, each with its audible header, and their manifest: {path?: a folder (the project's recordings folder without one), measurements?: [dac, thd, ...] (left out: dac)}. Returns the manifest with folder, measurements and format.")
    def post_dac_testfiles(self):
        b = self._body()
        self._json(200, self.ctl.dac_testfiles(b.get("path"), b.get("measurements")))

    @route("POST", r"/api/v1/dac/signal", "A signal description read as sent, no hardware: {spec: {kind, rate, bits, level?, freq?, channels?, params?, dither?, zero?, seed?}}. Returns its description, period, lines, the four level figures (figures.db: rmsDbfs, peakFormulaDb, largestSampleDb, truePeakDb), notes, rounding, digest and asSent (THD+N, noise, its own strongest lines).")
    def post_dac_signal(self):
        self._json(200, self.ctl.dac_signal(self._body().get("spec")))

    @route("GET", r"/api/v1/recipes/([A-Za-z0-9_-]+)", "One sequence, with its steps, at its default levels, or at those in ?levels=<JSON object> ({\"level\": \"2v\"}) or ?pick.<level>=<choice id or a number> (pick.level=2v); ?raw=1: as its file has it (levels, tokens and placeholders as written).")
    def get_recipe(self, rid):
        raw = self.query.get("raw", "") not in ("", "0", "false", "no")
        picks = {k[len("pick."):]: v for k, v in self.query.items() if k.startswith("pick.") and len(k) > len("pick.")}
        self._json(200, self.ctl.recipe(rid, raw=raw, levels=None if raw else self._levels() or picks or None))

    @route("PUT", r"/api/v1/recipes/([A-Za-z0-9_-]+)", "Replace one of your own sequences: the sequence, as POST /recipes takes it but without ifExists ({name, about?, needs?, before?, device?, session?, levels?, every?, everyFormat?, steps, from?}, and the app's own fields id, kind, file, order, made, changed, format, version, builtin, picks, beforeAsks, levelText, aboutTpl, needsTpl, beforeTpl, older taken and ignored); its id and file stay what they are (a built-in one can't be changed: copy it). older: for a sequence that names a preset, what saving it changed, as in the check.")
    def put_recipe(self, rid):
        self._json(200, self.ctl.save_recipe(self._body(), rid))

    @route("DELETE", r"/api/v1/recipes/([A-Za-z0-9_-]+)", "Delete one of your own sequences.")
    def delete_recipe(self, rid):
        self._json(200, self.ctl.delete_recipe(rid))

    @route("POST", r"/api/v1/recipes/([A-Za-z0-9_-]+)/copy", "A copy of any sequence as one of your own, to change: {name?}. older: for a sequence that names a preset, what saving the copy changed, as in the check.")
    def post_recipe_copy(self, rid):
        self._json(200, self.ctl.copy_recipe(rid, self._body().get("name")))

    @route("GET", r"/api/v1/recipes/([A-Za-z0-9_-]+)/levels", "The levels a sequence runs at in the open project: {id, levels: those the project saves for it (chosen on its card, only those away from the default), picks: every level's, levelText: their words, every: the level it runs through in turn as its card's tick was left, or null, worked: what each entry from the project comes to, in words, series: what a run at every level would make of it as the project stands, {level, rounds, entries, skipped: [{entry, same, id, sameId}], unmet: [{entry, id}] (entries the project can't give yet: the run is refused until it does)}, or null}. Without a project, its defaults.")
    def get_recipe_levels(self, rid):
        self._json(200, self.ctl.recipe_levels(rid))

    @route("PUT", r"/api/v1/recipes/([A-Za-z0-9_-]+)/levels", "Save in the open project the levels a sequence is to run at, as chosen on its card: {levels: {level: choice id or a number in its own unit}, every?: a level's name, true or false}; a level not given is back at its default ({} forgets them); every is the card's tick Run at every level in turn, saved until changed (with every sent, levels may be left out). Saved in the project file per sequence id; a run that names no level, or no every, runs at these. Answers as GET.")
    def put_recipe_levels(self, rid):
        b = self._body()
        self._json(200, self.ctl.set_recipe_levels(rid, b.get("levels"), **({"every": b["every"]} if "every" in b else {})))

    @route("POST", r"/api/v1/recipes/([A-Za-z0-9_-]+)/run", "Run a sequence as one job (202). It waits wherever a step asks something: POST /jobs/{id}/continue. {show?: bool, levels?: {level: choice id or a number}, every?: a level's name or true, only?: [steps, from 0], plan?: recipe.plan from GET /hookup?recipe=<id>}. If plan is sent and the sequence has changed since that description was read, the run is refused, 409 plan_changed, and the hookup's confirmation ends. only (since 0.52.0) runs those steps alone, with the steps whose results they use, each in its place, through the same checks as a whole run (the window's Run again what failed); without it, the steps the project has saved as turned off (PUT /recipes/{id}/steps) don't run (every step off: 409 all_steps_off); a timed rest runs before the step after it; with every, the sequence runs at each entry of that level in turn, a round each, saved as a sequence run of its own (a step that doesn't follow the level runs once; an entry that comes to the same level as one before is left out); left out, every is as the project saves it for the sequence: the window goes to the Test sequences page as it starts, and stays there, unless show is false; a level not given runs at the one the project saves for the sequence (PUT /recipes/{id}/levels), else at its default.")
    def post_recipe_run(self, rid):
        b = self._body()
        self._json(202, self.ctl.run_recipe(rid, b.get("show"), b.get("levels"), b.get("every"), b.get("only"), b.get("plan")))

    @route("GET", r"/api/v1/recipes/([A-Za-z0-9_-]+)/steps", "Which steps of a sequence the open project has saved as turned off (since 0.52.0): {id, off: [steps, from 0], added: [], dependsOn: [{step, uses, words}]} (dependsOn: a step that uses another step's result, and which).")
    def get_recipe_steps(self, rid):
        self._json(200, self.ctl.recipe_steps(rid))

    @route("PUT", r"/api/v1/recipes/([A-Za-z0-9_-]+)/steps", "Save in the open project the steps of a sequence turned off, its ticks on the Test sequences page (since 0.52.0): {off: [steps, from 0]} ([] turns every step on). A step that uses the result of one turned off is turned off with it: added lists those, and sending the earlier list undoes it. A timed rest has no tick (400). Saved in the project file per sequence id; a sequence file is never written. Answers as GET.")
    def put_recipe_steps(self, rid):
        self._json(200, self.ctl.set_recipe_steps(rid, self._body().get("off")))

    @route("POST", r"/api/v1/recipes/([A-Za-z0-9_-]+)/export", "Write a sequence out as a file of its own, to post or save: {path} -> {path, bytes}.")
    def post_recipe_export(self, rid):
        self._json(200, self.ctl.export_recipe(rid, self._body().get("path")))

    @route("POST", r"/api/v1/jobs/([A-Za-z0-9]+)/abort-step", "Abort this step (since 0.52.0): end the step of a test sequence now running, {step: its index, from 0, as the job's progress.index names it, round?: the round, as progress.recipe.round names it, required in a run at every level}, the outputs silenced at once and made sure of; it is saved as a Stop would save it (a sweep saved as far as it got, not graded), reads aborted, and the sequence goes on with the next step; a step that uses its result is skipped. On a timed rest it skips the rest. Taken only while the step measures or waits at its prompt: once its result is being saved, a second time, another step or another round, 409 step_changed; no step running: 409 not_running. A Stop (POST /jobs/{id}/cancel) still ends the whole sequence.")
    def post_job_abort_step(self, jid):
        b = self._body()
        self._json(200, self.ctl.abort_step(jid, b.get("step"), b.get("round")))

    @route("POST", r"/api/v1/jobs/([A-Za-z0-9]+)/skip-rest", "Skip a timed rest counting down (since 0.52.0): {step: the rest's index, from 0, round? as for abort-step}; the sequence goes on at once. Another step, a rest already skipped or ended: 409 step_changed; not a rest: 409 not_resting.")
    def post_job_skip_rest(self, jid):
        b = self._body()
        self._json(200, self.ctl.skip_rest(jid, b.get("step"), b.get("round")))

    @route("POST", r"/api/v1/jobs/([A-Za-z0-9]+)/continue", "A waiting job (state waiting, its prompt says what to do at the bench): carry on, {prompt, by?, answer?, choice?}. Only once the person at the bench has done it. prompt: the number of the prompt answered (the job's prompt.n, as shown to them): one no longer up is 409 prompt_changed and nothing carries on. by: who said so, and how; without a usable one it is recorded as the project's operator, else this computer's user. A plain Continue is never taken as an answer: a prompt whose needs is choice takes choice (the id of one of its choices), answer takes something typed in answer (its note names what), choice or answer either; without it the Continue is refused, 400 answer_needed, saying what is needed, and the prompt stays up.")
    def post_job_continue(self, jid):
        body = self._body()
        if body.get("prompt") is None:                 # which prompt it answers: a Continue for a stop already answered never answers the next
            raise ApiError(400, "bad_request", "prompt: the number of the prompt answered (prompt.n of the job) is needed: "
                                               "a Continue says which prompt it answers.")
        self._json(200, self.ctl.continue_job(jid, body.get("by"), body.get("answer"), body.get("prompt"), body.get("choice")))

    @route("POST", r"/api/v1/live/start", "Start live mode, readings that keep updating until stopped: {measurement: thd|noise, show?: bool} (the window goes to its page unless show is false).")
    def post_live_start(self):
        body = self._body()
        self._json(200, self.ctl.live_start(body.get("measurement", ""), body.get("show")))

    @route("POST", r"/api/v1/live/peak/reset", "Start live mode's peak hold again from the next block.")
    def post_live_peak_reset(self):
        self._json(200, self.ctl.live_peak_reset())

    @route("POST", r"/api/v1/live/record", "Record the blocks that live mode analyses, one after another, to a WAV file in the project's recordings folder: {seconds}. pieces is the number of separate stretches in the file (1 means one piece). For a recording in one piece, use POST /capture.")
    def post_live_record(self):
        self._json(200, self.ctl.live_record(self._body().get("seconds", 10)))

    @route("POST", r"/api/v1/live/record/stop", "Stop the recording now (it saves what it has).")
    def post_live_record_stop(self):
        self._json(200, self.ctl.live_record_stop())

    @route("POST", r"/api/v1/capture", "Record both inputs in one piece to a WAV file in the project's recordings folder, as a job (202). The analyzer only listens. Every frame that it delivers is written, and nothing is analysed. {seconds: 0.5 to 600, range?: the input range for the recording, in dBV (0, 6, 12, 18, 24, 30, 36 or 42; default: the current range), fixed during the recording and put back afterwards, fill?: true to write zeros for estimated losses too (default: false)}. Returns {path, seconds, of, done, closing, why, warning, lost: [{frame, frames, cause, estimated, filled, withinFrames, placeWithinFrames}], lostBefore, startedAt, frames, rate, inputRange, job}. GET /state has the same object as its capture field. The conditions are those of continuous mode when it only listens, and no hookup confirmation is needed. Refusals: 409 no_project, not_connected, busy, rate_mismatch, dac_live_not_offered.")
    def post_capture(self):
        b = self._body()
        self._json(202, self.ctl.capture(b.get("seconds"), b.get("range"), b.get("fill", False)))

    @route("POST", r"/api/v1/capture/stop", "End the recording of the inputs now and save what was recorded. The answer comes once the file is closed, or after 10 s with done false and closing true if it is not closed by then. 409 not_recording if nothing is recording.")
    def post_capture_stop(self):
        self._json(200, self.ctl.capture_stop())

    @route("POST", r"/api/v1/diagnostics/bundle", "One zip of logs, settings, recent runs, the analyzer's status and calibration and versions, for someone helping.")
    def post_diagnostics_bundle(self):
        self._json(200, self.ctl.diagnostics_bundle(self.app.trace_snapshot()))

    @route("POST", r"/api/v1/outputs/off", "Silence the analyzer now: cancels a running job, stops live and the tone kept between runs.")
    def post_outputs_off(self):
        self._json(200, self.ctl.outputs_off())

    @route("POST", r"/api/v1/live/stop", "Stop live mode (the outputs go silent); its last view is held until a run, live or a save (POST /live/keep) takes its place.")
    def post_live_stop(self):
        self._json(200, self.ctl.live_stop())

    @route("GET", r"/api/v1/live/latest", "The newest live result: ?after=SEQ (null when nothing newer); after a stop, the view held from it, live.stopped true.")
    def get_live_latest(self):
        self._json(200, {"latest": self.ctl.live_latest(self._int("after", 0))})

    @route("POST", r"/api/v1/live/keep", "Save the live view (its average) as a run; after a stop, the view held from it.")
    def post_live_keep(self):
        self._json(200, self.ctl.live_keep())

    @route("GET", r"/api/v1/results/" + M_RE, "The run on show for a measurement, analysed with the current settings (?graph=0: readings only). It waits while its recording is being read (an analysis again, a DAC tone's spectrum, the spectrum's columns for another axis); ?wait=0 answers at once with what is to hand, reading: what is being read and for what.")
    def get_results(self, m):
        self._json(200, self._strip(self.ctl.results(m, wait=self.query.get("wait") != "0")))

    @route("POST", r"/api/v1/results/" + M_RE + r"/analysis", "How a page built on its presentation (Level & distortion) shows its run on show: {mode: \"as measured\" (its stored results and the grade saved with it) or \"analysed again\" (under today's analysis settings), regrade?: with \"as measured\", true grades it against today's limits (gradedNow, never saved; 409 regrade_needs_recalculate where it was graded by another rule), false shows the saved grade again, run: the run it is for, needed with regrade (400 without it; 409 not_on_show where that is not the run on show; a refusal leaves no regrade asked), wait?: false (answered at once while its recording is read, reading saying so; true, the default: once it is in)}; the results as GET gives them.")
    def post_results_analysis(self, m):
        b = self._body()
        self._json(200, self._strip(self.ctl.set_analysis(m, b.get("mode"), wait=b.get("wait") is not False, regrade=b.get("regrade"), run=b.get("run"))))

    @route("GET", r"/api/v1/results/" + M_RE + r"/spectrum", "The spectrum of the run on show between ?fmin= and ?fmax= Hz (?wait=0: 409 still_reading or held_for_measurement at once while its recording is read), at the graph's full number of columns: every bin of a narrow stretch (thd, noise, gen, imd at one level). ?run= for another run; Level & distortion: ?analysis= (as measured, analysed again: the page's by default), and for a DAC run ?stimulus= (one tone, drawn from its raw capture for display).")
    def get_spectrum_zoom(self, m):
        q = self.query
        try:
            fmin, fmax = float(q.get("fmin", "")), float(q.get("fmax", ""))
        except ValueError:
            raise ApiError(400, "bad_range", "fmin and fmax in Hz.")
        with self._form():
            self._json(200, self.ctl.spectrum_zoom(m, fmin, fmax, q.get("run") or None, q.get("stimulus") or None,
                                                   q.get("analysis") or None))

    @route("GET", r"/api/v1/results/" + M_RE + r"/readings", "The run on show's readings as rows of [reading, L, R] text, as the report prints them, and places: where a limit rule finds each row ({reading, under?, nth?}, or null) (?wait=0: at once, as GET /results?wait=0).")
    def get_results_readings(self, m):
        from .readings import readings_rows
        res = self.ctl.results(m, wait=self.query.get("wait") != "0")
        # (the rows said with the external gain the page draws this run with: one truth, extGainShown)
        g = dict(self.ctl.settings.get(m) or {}, **({"extGain": res["extGainShown"]} if res.get("extGainShown") is not None else {}))
        from .limits import offered_places
        rows = readings_rows(m, res["results"], g) if res["results"] else []
        # (where a limit rule finds each row: its name, and the rows it sits under or which of a repeated name it is)
        self._json(200, {"measurement": m, "runId": res["runId"], "summary": (res["results"] or {}).get("summary"),
                         "verdict": res["verdict"], "analysis": res.get("analysis"), "gradedNow": bool(res.get("gradedNow")),
                         "checks": (res["results"] or {}).get("checks", []), "rows": rows,
                         "places": offered_places(m, res["results"], rows) if res["results"] else []})

    @route("GET", r"/api/v1/compare/" + M_RE, "Runs of one measurement side by side (?wait=0: 409 still_reading or held_for_measurement at once while a run's recording is read): every reading, a column per run, and their difference (?runs=r0001,r0002; left out: the runs laid over the graph and the run on show; ?analysis=now|measured: each run analysed as the page is set now, the default, or as it was made; ?format=csv: the same table, its names and cells in the page's words as the window's table says them, a minus sign the hyphen-minus and no cell beginning with a plus sign).")
    def get_compare(self, m):
        from . import compare as CP
        ids = [x for x in (self.query.get("runs") or "").split(",") if x]
        with self._form():
            t = self.ctl.compare(m, ids or None, self.query.get("analysis") or "now")
        if self.query.get("format") == "csv":
            self._send(200, CP.to_csv(t, self.ctl.compare_words(m, t)).encode("utf-8"), "text/csv; charset=utf-8")
        else:
            self._json(200, t)

    @route("POST", r"/api/v1/compare/" + M_RE + r"/save", "Write the side-by-side table of runs as a CSV into the project's reports folder: {runs?, analysis?: now|measured}.")
    def post_compare_save(self, m):
        b = self._body()
        self._json(200, self.ctl.save_compare(m, [str(x) for x in b["runs"]] if isinstance(b.get("runs"), list) and b["runs"] else None,
                                              str(b["analysis"]) if b.get("analysis") is not None else "now"))

    @route("GET", r"/api/v1/results/" + M_RE + r"/plot\.png", "A PNG of the run on show: ?view=&width=&height=&theme=; a DAC run that played several tones: ?stimulus= (the default tone by default), ?fitted=1 (its fitted tones as stems).")
    def get_results_plot(self, m):
        res = self.ctl.results(m)
        if res["results"] is None:
            raise ApiError(404, "nothing_on_show", f"No {ST.TITLES[m]} run is shown yet.")
        self._png(m, res["results"], res.get("annotations"), res.get("runId"), res.get("analysis"))

    @route("GET", r"/api/v1/runs", "The open project's runs, oldest first: {runs: [...]}; ?suspect=1: only those marked suspect (flags).")
    def get_runs(self):
        self._json(200, {"runs": self.ctl.runs(self.query.get("suspect", "") not in ("", "0", "false"))})

    @route("GET", r"/api/v1/runs/(r[0-9]+)/audio\.wav", "A run's recording as a WAV file (2 channels, 32-bit float, 1.0 = 1 V at the device, any gain before the inputs taken out), carrying its notes: ?part= (main, or another pair the run saved), ?normalise=1 or ?normalise=true (0, false or left out keeps the volts; any other value is refused, 400 bad_query), ?scale=range (1.0 for the input range's most at the device, the factor back to volts in the notes), ?serial=1 or ?serial=true (the unit's serial number in the notes, this once; any other value is refused, 400 bad_query).")
    def get_run_audio(self, rid):
        q = self.query
        wav, info = self.ctl.run_audio(rid, q.get("part") or None, self._normalise_asked(),
                                       scale=q.get("scale") or "volts", serial=self._serial_asked())
        tail = "_range" if info["scale"] == "range" else ""
        self._send(200, wav, "audio/wav", {"Content-Disposition": f'attachment; filename="{rid}_{info["measurement"]}{tail}.wav"'})

    @route("POST", r"/api/v1/runs/(r[0-9]+)/audio", "Write a run's recording to a WAV file, its notes in a text file beside it: {path?, part?, normalise?, scale?, serial?} (the project's recordings folder without a path; scale volts or range; serial: the unit's serial number in the notes, this once). Returns {path, bytes, rate, frames, seconds, part, parts, peakV, fullScaleV, extDb, scale, voltsAtOne, inputRange, unitLabel, serialIncluded, unitLabelKept, unitLabelWords, notesPath}.")
    def post_run_audio(self, rid):
        b = self._body()
        norm = b.get("normalise")
        if norm is not None and not isinstance(norm, bool):    # "false" is not false: the export says its scale [design F10 step 1, 5]
            raise ApiError(400, "bad_request", f"normalise is true or false, or left out; {norm!r} isn't taken.")
        self._json(200, self.ctl.export_run_audio(rid, b.get("path"), b.get("part"), norm is True,
                                                  scale=b.get("scale") or "volts", serial=b.get("serial") is True))

    @route("GET", r"/api/v1/runs/(r[0-9]+)/residual\.wav", "What's left of a run, to be heard: a Level & distortion or Signal generator run's residual (the record less its fundamental, in the band), or an SMPTE / DIN IMD run's demodulated products; a WAV, 2 channels, 16 bits, raised to a comfortable level (the X-Gain-Db header says how far). 409 nothing_to_hear for other runs.")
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

    @route("GET", r"/api/v1/runs/(r[0-9]+)/data\.csv", "A run's data as CSV (what a report's CSV holds): its details and notices; every reading as the window's All results gives it, one a row (reading, L, R, how it stands, table); its page's tables, each a block (table, title); its checks (check, word, detail, at) and each check's evidence, a record a row (evidence, name); every run's readings at full precision, a reading and channel a row, its number, unit and bound each in a column (their procedure, key and channel the ids; an analogue run's keys its figures' presentation ids); every point of its graphs; its words the window's, its numbers as they always were, every minus sign the hyphen-minus and no cell beginning with a plus sign (for programs and spreadsheets): ?analysis=now (as the window shows it, the default) or measured; a DAC run that played several tones: ?stimulus= adds the spectrum shown at that tone (the file named by it).")
    def get_run_csv(self, rid):
        rec = self.ctl.run_record(rid)
        stim = self.query.get("stimulus") or None
        text = self.ctl.run_csv(rid, self.query.get("analysis") or "now", stim)
        tone = ""
        if stim:
            from . import present as PR
            from .controller import picture_tag
            name = next((x["name"] for x in PR.dac_stimuli(rec.get("results") or {}) if x["id"] == stim), stim)
            tone = picture_tag({"id": stim, "name": name}, "analysed again" if (self.query.get("analysis") or "now") == "now" else None)
        self._send(200, text.encode("utf-8"), "text/csv; charset=utf-8",
                   {"Content-Disposition": f'attachment; filename="{rid}_{rec["meas"]}{tone}.csv"'})

    @route("GET", r"/api/v1/runs/(r[0-9]+)/plot\.png", "A PNG of one run as it was taken: ?view=&width=&height=&theme=; a DAC run that played several tones: ?stimulus=, ?fitted=1.")
    def get_run_plot(self, rid):
        rec = self.ctl.run_record(rid)
        self._png(rec["meas"], rec["results"], rec.get("annotations"), rid, "as measured")

    @route("PUT", r"/api/v1/runs/(r[0-9]+)/annotations", "Replace a run's notes on its graph: {annotations: [{view, x, y, text}]}.")
    def put_run_annotations(self, rid):
        self._json(200, {"annotations": self.ctl.set_annotations(rid, self._body().get("annotations"))})

    @route("POST", r"/api/v1/export/png", "Save a graph as a PNG in the project's reports/graphs folder: {runId? | measurement?, view?, theme: light|dark|bw, width?, height?, overlays?: [runId] or true (the window's), zoom?: {x0, x1, y0, y1}, title?, stamp?: true or text, analysis?: as measured|analysed again (Level & distortion), stimulus?, fitted?, kept?, channels? (a DAC run's tone, its fitted tones as stems, what the run saved of it, the channels drawn: L, R or LR; a picture of one tone draws no overlay), axes? (the window's axes: {x, y: {lo, hi, unit, ticks: [[value, words]]}} in data coordinates; each put into the picture's unit, or left as the picture draws it where the units can't be compared)}.")
    def post_export_png(self):
        b = self._body()
        width, height = b.get("width", 1800), b.get("height", 780)
        for k, v in (("width", width), ("height", height)):
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not float(v).is_integer():
                raise ApiError(400, "bad_request", f"{k} is a whole number of pixels.")
        self._json(200, self.ctl.export_png(b.get("runId"), b.get("measurement"), b.get("view"), str(b.get("theme", "light")),
                                            int(width), int(height), b.get("overlays"), b.get("zoom"),
                                            b.get("title"), b.get("stamp"), b.get("stimulus"), b.get("analysis"),
                                            bool(b.get("fitted", False)), bool(b.get("kept", False)), b.get("channels"),
                                            b.get("axes")))

    @route("GET", r"/api/v1/runs/(r[0-9]+)/steps/([0-9]+)", "A stepped sweep's step (from 0): its spectrum and triggered waveform.")
    def get_run_step(self, rid, i):
        self._json(200, self.ctl.step_preview(rid, int(i)))

    @route("GET", r"/api/v1/runs/(r[0-9]+)/results", "One run analysed with the current analysis settings (as an overlay shows it; ?wait=0: 409 still_reading or held_for_measurement at once while its recording is read); ?analysis=measured: as it was made (an overlay on a page showing its own run as measured).")
    def get_run_results(self, rid):
        with self._form():
            self._json(200, self._strip(self.ctl.run_results(rid, self.query.get("analysis") or "now")))

    @route("POST", r"/api/v1/runs/(r[0-9]+)/analyse", "Analyse a saved run again from its recording with its own settings, with no analyzer opened and nothing played: {settings?: {group: {key: value}}, analysis and view settings only (a capture setting is 400 capture_setting), keep?: true stores the result as a new run naming the run it came from}.")
    def post_run_analyse(self, rid):
        b = self._body()
        from . import reanalyse as RA
        self._json(200, self._strip(RA.for_app(self.ctl, rid, {"settings": b.get("settings"), "keep": b.get("keep", False)})))

    @route("POST", r"/api/v1/runs/(r[0-9]+)/open", "Put a run on show (its page opens in the window): {settings?, wait?} (settings page, the default: analysed with the page's analysis settings; run: the page's analysis settings are first set to the run's own; refused (409 run_of_sequence) for a run made by a test sequence; wait false: answered at once while its recording is read, as GET /results?wait=0).")
    def post_run_open(self, rid):
        b = self._body()
        self._json(200, self.ctl.open_run(rid, str(b.get("settings", "page")), wait=b.get("wait") is not False))

    @route("DELETE", r"/api/v1/runs/(r[0-9]+)", "Move a run and its recordings to the project's trash (it can be restored).")
    def delete_run(self, rid):
        self._json(200, self.ctl.delete_run(rid))

    @route("PUT", r"/api/v1/runs/(r[0-9]+)/note", "A run's note: {note} (free text; empty removes it).")
    def put_run_note(self, rid):
        self._json(200, self.ctl.set_note(rid, self._body().get("note")))

    @route("POST", r"/api/v1/runs/export", "Write runs of the open project, recordings and all, to an archive another project can import: {runIds, path, serial?} (serial: true, the default, keeps the analyzer's serial number as the runs record it; false leaves it out, and any file that still holds it). Returns {path, bytes, runs, serialIncluded}.")
    def post_runs_export(self):
        b = self._body()
        self._json(200, self.ctl.export_runs(b.get("runIds"), str(b.get("path", "")), b.get("serial", True)))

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

    @route("GET", r"/api/v1/presets", "Every measurement's presets: {presets: {measurement: [{name, made, settings, limit}]}}.")
    def get_presets(self):
        self._json(200, {"presets": self.ctl.presets()})

    @route("GET", r"/api/v1/presets/" + M_RE, "One measurement's presets.")
    def get_presets_of(self, m):
        self._json(200, {"measurement": m, "presets": self.ctl.presets(m)})

    @route("PUT", r"/api/v1/presets/" + M_RE, "Save a preset: {name, settings?, limit?} (without settings: the measurement's settings in force and its limit).")
    def put_preset(self, m):
        b = self._body()
        self._json(200, self.ctl.save_preset(m, b.get("name"), b.get("settings"), b.get("limit")))

    @route("POST", r"/api/v1/presets/" + M_RE + r"/apply", "Apply a preset: {name}. Returns {changed, ignored}.")
    def post_preset_apply(self, m):
        self._json(200, self.ctl.apply_preset(m, str(self._body().get("name", ""))))

    @route("DELETE", r"/api/v1/presets/" + M_RE + r"/(.+)", "Delete a preset by name.")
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

    @route("GET", r"/api/v1/view", "What the window shows: {page}. With no project open, page is projects (the Projects page) or analyzer (the Analyzer page).")
    def get_view(self):
        with self.ctl.lock:
            self._json(200, self.ctl._view())

    @route("PUT", r"/api/v1/view", "Show a page in the window: {page: " + M_LIST + "|project|recipes|analyzer|signal|projects}. With no project open, projects and analyzer are shown at once. Any other page is shown when a project is next opened; the answer gives the page shown now. With a project open, projects is refused (409 project_open): use POST /project/close.")
    def put_view(self):
        self._json(200, self.ctl.set_view(self._body()))

    @route("POST", r"/api/v1/window", "Ask the window to do something of its own, and hear how it then looks: {command, args?, timeout?}. command: looks (nothing but the answer); a menu command (run, once, stop, check, guide, explain, find, undo, redo, mono-toggle, layout-A|B|C|D, layout-next, theme-dark|light|auto|toggle, run-older, run-newer); topic-KEY (open a Guide topic), topic-close, page-PAGE; on the graph on show, in its own units: zoom {x0, x1, y0?, y1?}, zoom-back, zoom-reset, cursor {x}, cursor-clear, pin {x}, pin-remove {n}, pins-clear, marker {id}, marker-close, channel {channel: L|R, shown?}, snap {on?}, plot-height {px}; and dates {format: Auto|ISO|Day first|Month first}, descriptions {on?} (Show descriptions), fold {panel: 'page:Title', folded?}, tile {tile, shown?}, tiles-all, sort {table, column, descending?}. The window answers an ask with {done: n, ok, looks}. Returns {n, command, done, reason, window}: done false when no window is open (window null) or the command had nothing to do; window: {page, layout, theme, appearance, dates, mono, channels, snap, guide, topic, descriptions, folded, tiles, tilesOff, sort, plotHeight, graph: {kind, title, view, x, y, zoomed, markers, marker}, cursor: {x, readings}, pins: [{x, readings}]}.")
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

    @route("GET", r"/api/v1/project", "The open project ({id, name, path, created, fields, runs}), or null if no project is open.")
    def get_project(self):
        with self.ctl.lock:
            self._json(200, {"project": self.ctl.project_info()})

    @route("PATCH", r"/api/v1/project", "Edit the open project's fields: {name?, dut?, device?, model?, serial?, tubes?, operator?, notes?, or any other of the session settings}.")
    def patch_project(self):
        self.ctl._need_project("edit it")
        self.ctl.patch_settings({"session": self._body()})
        with self.ctl.lock:
            self._json(200, {"project": self.ctl.project_info()})

    @route("GET", r"/api/v1/projects", "The projects in the projects folder, the recent list, both combined as known (most recently opened first), and the preferences.")
    def get_projects(self):
        self._json(200, self.ctl.projects())

    @route("DELETE", r"/api/v1/projects", "Move projects that are not open to the Trash, runs and all (since 0.56.0): {projects: [{path: its folder, confirm: its name, who?: its identity, as known in GET /projects gives it (null matches no project)}]}. Returns {deleted: [paths], failed: [{path, name, code, say}]}: a project that can't be deleted is named there and the others are still deleted. 409 busy while anything measures, continuous mode included.")
    def delete_projects(self):
        self._json(200, self.ctl.delete_projects(self._body().get("projects")))

    @route("POST", r"/api/v1/projects", "Make a new project, with the default settings, and open it: {name, fields?: {dut, device, ...}, path?: its wiring, {mode, out?, in?} (if left out, the default wiring), location?: its folder, or folder?: the folder to put it in, template?: a template's name, shown? (since 0.56.0): what the form that asked for the wiring showed, {kind, dac, changed?}: 409 sequence_changed if that sequence is now for another kind of device}. With a template, the answer's ignored lists the settings of the template that were not used, each with the reason.")
    def post_projects(self):
        b = self._body()
        made = self.ctl.new_project(b.get("name", ""), b.get("fields"), b.get("location"), b.get("folder"), b.get("template"),
                                    b.get("path"), b.get("shown"))
        left = made.pop("ignored", None)
        self._json(200, {"project": made} if left is None else {"project": made, "ignored": left})

    @route("POST", r"/api/v1/projects/open", "Open a project: {path}, its folder; or, since 0.54.0, {reopen: id}, with the id from reopen in GET /state, to open the project that Reopen offers. 409 project_open if a project is open; 409 offer_gone if the offer is no longer valid.")
    def post_project_open(self):
        b = self._body()
        self._json(200, {"project": self.ctl.open_project(str(b.get("path") or ""), b.get("reopen"))})

    @route("POST", r"/api/v1/project/save-as", "Copy the open project and continue in the copy: {name?, location? or folder?, includeRuns?: true}.")
    def post_project_save_as(self):
        b = self._body()
        self._json(200, {"project": self.ctl.save_project_as(b.get("name", ""), b.get("location"),
                                                               bool(b.get("includeRuns", True)), b.get("folder"))})

    @route("POST", r"/api/v1/project/close", "Close the open project and show the Projects page: {reopen?: false, project?: the folder of the project to close}. If another project is open, nothing is closed (409 project_changed). With reopen true, which needs project, as the window's Close the project and characterise sends it, the Analyzer page is shown instead, and GET /state's reopen offers the project to be opened again (since 0.54.0). It answers when the outputs have stopped. If that takes more than a few seconds, the project stays open (409 still_playing).")
    def post_project_close(self):
        b = self._body()
        self._json(200, self.ctl.close_project(b.get("reopen", False), b.get("project")))

    @route("DELETE", r"/api/v1/project", "Close the open project and move its folder, with everything in it, to the Trash: {confirm: its name}.")
    def delete_project(self):
        self._json(200, self.ctl.delete_project(str(self._body().get("confirm", ""))))

    @route("DELETE", r"/api/v1/projects/recent", "Take a project off the recent list (nothing on disk is touched): {path}, as the list gives it or one that comes to the same place (404 no_such_project: none on the list is there).")
    def delete_recent(self):
        self._json(200, self.ctl.forget_recent(str(self._body().get("path", ""))))

    @route("PATCH", r"/api/v1/prefs", "App preferences: {openLastAtStart?: bool, followRuns?: bool (the window goes to whatever starts running; on unless turned off), resultLayout?: columns or ledger (the layout of the results on every measurement page), checkForRelease?: bool (GitHub is asked once, as the window opens, whether a newer version is out; on unless turned off)}.")
    def patch_prefs(self):
        self._json(200, self.ctl.set_prefs(self._body()))

    @route("POST", r"/api/v1/dialog", "Ask the person at the window to choose: {start?, kind?: folder|open|save|project (a project folder, or a project exported as a .zip), types?: ['Setups (*.json)'], name?} -> {path} (null if cancelled); for project, {path, folder: whether it is a folder} (since 0.56.0). Window only.")
    def post_dialog(self):
        if self.app.dialog is None:
            raise ApiError(409, "no_window", "There is no window to show a dialog in (the app is headless): give the path.")
        b = self._body()
        kind = str(b.get("kind") or "folder")
        if kind not in ("folder", "open", "save", "project"):
            raise ApiError(400, "bad_request", "kind is folder, open, save or project")
        start = str(b.get("start") or "")
        path = self.app.dialog(start) if kind == "folder" else self.app.dialog(start, kind, b.get("types"), b.get("name"))
        # (a project's folder or a .zip: told by what it is, never by its name)
        self._json(200, {"path": path, "folder": Path(path).is_dir()} if kind == "project" and path else {"path": path})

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

    @route("GET", r"/api/v1/setup", "The open project's setup: every setting but the device's name, serial, operator and notes, the DAC's audio device (dac.device), and the Generator's file (gen.file) where it is a path on this computer. noiseLimitAs (since 0.59.0) is {limit, level}: level is true if the noise limit was set as a level, and false if it was set as an S/N.")
    def get_setup(self):
        self._json(200, self.ctl.setup())

    @route("POST", r"/api/v1/setup", "Apply a setup to the open project: {setup: {...}}, {path: a .qa403setup.json file} or {template: a name}. Returns {applied, changed, also (since 0.56.0: the curves and limits that changed, by name), ignored, settings, changes}. Since 0.56.0, in all three forms: the hookup must be confirmed again; Open-circuit measurement is never turned on; the request is refused (409 busy) while a measurement runs, continuous mode included. project?, who? (since 0.56.0): the folder and identity of the project it is meant for, from project in GET /state (409 project_changed if another is open). With path and neither of them, it is meant for the project that is open when the request arrives.")
    def post_setup(self):
        b = self._body()
        meant = {"project": b.get("project"), "who": b.get("who")}
        if b.get("path"):
            self._json(200, self.ctl.import_setup(b["path"], **meant))
        elif b.get("template"):
            self._json(200, self.ctl.apply_template(str(b["template"]), **meant))
        else:
            self._json(200, self.ctl.apply_setup(b.get("setup"), **meant))

    @route("POST", r"/api/v1/setup/export", "Write the open project's settings to a file: {path}. The Project page's fields (session) and the demo device (analyzer.demoDevice) are not in the file (since 0.56.0).")
    def post_setup_export(self):
        self._json(200, self.ctl.export_setup(str(self._body().get("path") or "")))

    @route("GET", r"/api/v1/templates", "The saved templates: [{name, from, made, path: the wiring a project made from it starts with, source: its Signal source, dacOutput: how the DAC's outputs are wired, if the source is a DAC}].")
    def get_templates(self):
        self._json(200, {"templates": self.ctl.templates()})

    @route("POST", r"/api/v1/templates", "Save the open project's setup as a template: {name}.")
    def post_templates(self):
        self._json(200, self.ctl.save_template(self._body().get("name", "")))

    @route("DELETE", r"/api/v1/templates/(.+)", "Delete a template by name.")
    def delete_templates(self, name):
        self._json(200, self.ctl.delete_template(urllib.parse.unquote(name)))

    @route("POST", r"/api/v1/project/export", "Write the open project, runs and all, to a zip: {path, serial?} (serial: true, the default, keeps the analyzer's serial number as the project records it; false leaves it out, with the reports and any file that still holds it). Returns {path, bytes, serialIncluded}.")
    def post_project_export(self):
        b = self._body()
        self._json(200, self.ctl.export_project(str(b.get("path") or ""), b.get("serial", True)))

    @route("POST", r"/api/v1/projects/import", "Unpack a project zip into the projects folder (or {folder}) and open it: {path, folder?}.")
    def post_projects_import(self):
        b = self._body()
        self._json(200, {"project": self.ctl.import_project(str(b.get("path", "")), b.get("folder"))})

    @route("GET", r"/api/v1/log", "The open project's event log (the app's own with no project open): ?after=N; ?all=1 with the older entries archived beside the project.")
    def get_log(self):
        self._json(200, {"log": self.ctl.log(self._int("after", 0), self.query.get("all", "") not in ("", "0", "false"))})

    @route("POST", r"/api/v1/report", "Make a report: {format: pdf|csv|both, runIds? | scope?: shown|latest|all | recipeRun?: q id | series?: job id, sections?: {cover, summary, grades, contents, graph, harmonics, readings, checks, settings, notes, combined, log, record (off unless asked: a run's full record, every reading procedure by procedure and the confirmed checks' evidence; its CSV holds it always)}, views?: shown|all|[view]|{measurement: [view]}, analysis?: now|measured, marginDb?, theme?: light|bw, title?, tones?: default|shown|every (a run that played several tones: the default tone with the others in a table, the tone on screen, every tone), stimulus? (the tone on screen, or {measurement: tone}), selection? ({measurement: what the window's graph drew of the run on show: {runId, view, analysis, stimulus, kept, fitted, channels}}, taken whole)}.")
    def post_report(self):
        from .report import make_report
        b = self._body()
        self._json(200, make_report(self.ctl, b.get("format", "both"), b.get("runIds"), b.get("scope"), b.get("sections"),
                                    str(b.get("theme", "light")), b.get("title"), b.get("views"), b.get("marginDb"),
                                    b.get("recipeRun"), b.get("series"), b.get("analysis"), b.get("tones"), b.get("stimulus"),
                                    b.get("selection")))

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

    @route("POST", r"/api/v1/reveal", "Show a file the app made in the Finder: {path} (inside the projects folder, the open project or the sequence folder).")
    def post_reveal(self):
        asked = self._body().get("path")
        if not isinstance(asked, str) or not asked.strip():       # (nothing is no place: never the folder the program runs in)
            raise ApiError(400, "bad_request", "path is the file or folder to show in the Finder, as the app gave it.")
        p = Path(asked).resolve()
        if not self._allowed(p):
            raise ApiError(404, "no_such_file", "No such file in the projects folder or the open project.")
        if sys.platform != "darwin":
            raise ApiError(501, "not_supported", "Showing files works on macOS only.")
        show_in_finder(str(p))
        self._json(200, {"revealed": str(p)})

    @route("POST", r"/api/v1/selftest", "The window posts its self-test result here (python -m app --smoke): {mode, done, ok, steps, errors?, beat?, current?, peek?, visibility?, userAgent?}.")
    def post_selftest(self):
        self.app.selftest_done(self._body())
        self._json(200, {"received": True})

    @route("POST", r"/api/v1/selftest/reads", "The self-test's hook, refused unless the app runs its self-test (python -m app --smoke): {hold: bool}. While held, a read of a run's recording waits before its result is shown, so the window can be watched meanwhile.")
    def post_selftest_reads(self):
        if self.app.selftest_trace is None:
            raise ApiError(409, "not_a_self_test", "Only the self-test holds the reads of a recording (python -m app --smoke).")
        hold = self._body().get("hold") is True
        if hold:
            with self.ctl.lock:
                if self.ctl._reads.gate is None:
                    self.ctl._reads.gate = threading.Event()
            # (a hold lapses on its own: a self-test that lost its window never leaves every later read waiting)
            threading.Timer(self.app.READS_HOLD_S, self.app.release_reads).start()
        else:
            self.app.release_reads()
        self._json(200, {"held": hold})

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

    @route("POST", r"/api/v1/quit/answer", "The person's answer to the question put before quitting (the state's quitAsk): {answer: quit (quit now, as POST /quit: the outputs go silent, a running job is saved as cancelled) | keep (keep running: the question goes away, nothing stops)}.")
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

    def _png(self, m: str, results: dict, annotations=None, rid: Optional[str] = None, analysis: Optional[str] = None) -> None:
        from .plots import VIEW_MAP, render_png, views_of
        with self.ctl.lock:
            settings = self.ctl.get_settings()
        stim = self.ctl.picture_stimulus(m, rid, results, self.query.get("stimulus") or None, analysis,
                                         self.query.get("fitted", "") not in ("", "0", "false"))
        view = self.query.get("view") or None
        # (a DAC run's generic result is drawn in its own views by name too: views_of)
        # (the IMD page's three tones: their capture drawn in the view Three-tone spectrum, as export/png draws it)
        three = view == "three" and bool(stim and stim.get("three") and stim.get("spectrum"))
        if view is not None and view not in views_of(m, results) and not three:  # the setting's label (Spectrum) is taken for the view's name, as export/png takes it
            if VIEW_MAP[m].get(view) is None:
                raise ApiError(400, "bad_view", f"view for {m} is one of {', '.join(views_of(m, results))} (or the setting's label: "
                                                f"{', '.join(VIEW_MAP[m])}).")
            view = VIEW_MAP[m][view]
        png = render_png(m, results, settings, view=view, width=self._int("width", 1200), height=self._int("height", 520),
                         theme=self.query.get("theme", "light"), annotations=annotations, stimulus=stim)
        self._send(200, png, "image/png")


def windows_answer(query: dict) -> dict:
    """GET /windows' answer for the query {n, rate?, name?}: each window's four costs at n points [design F4/F5 2], from
    qa403.measure.window_costs (worked out once per window and length and kept), in bins and, with a rate, in Hz, and
    whether it is one of the four recommended (ST.WINDOWS_RECOMMENDED) [design F4/F5 3]. A length, rate or name it can't
    take is 400 bad_query in words."""
    from qa403 import measure as MS
    raw = str(query.get("n", ""))
    # digits alone: int() would also take "1_024", " 4096 " and "+4096"
    if not re.fullmatch(r"[0-9]+", raw):
        raise ApiError(400, "bad_query", f"n is the transform's length in points, a whole number from {WINDOW_N_LEAST:,} to "
                                         f"{WINDOW_N_MOST:,}" + (f", not {raw!r}." if raw else ": give it as ?n=65536."))
    n = int(raw)
    if not WINDOW_N_LEAST <= n <= WINDOW_N_MOST:
        raise ApiError(400, "bad_query", f"n is {n:,} points: the costs are worked out from {WINDOW_N_LEAST:,} to {WINDOW_N_MOST:,}.")
    rate = None
    if str(query.get("rate", "")).strip():
        try:
            rate = float(query["rate"])
        except ValueError:
            raise ApiError(400, "bad_query", f"rate is the sample rate in Hz, not {query['rate']!r}.") from None
        if not (0 < rate <= WINDOW_RATE_MOST):            # (a NaN fails this too)
            raise ApiError(400, "bad_query", f"rate is the sample rate in Hz, above 0 and at most {WINDOW_RATE_MOST:,.0f}.")
    name = query.get("name")
    if name is not None:
        hit = [w for w in ST.WINDOWS if w.lower() == str(name).strip().lower()]
        if not hit:
            raise ApiError(400, "bad_query", f"No window {name!r}: the windows are {', '.join(ST.WINDOWS)}.")
        names = hit
    else:
        names = list(ST.WINDOWS)
    hz = (lambda bins: bins * rate / n) if rate else (lambda bins: None)
    out = []
    for w in names:
        try:
            c = MS.window_costs(ST.WINDOW_KEYS[w], n)
        except ValueError as e:                            # a window whose lobe the length can't hold, said as such
            raise ApiError(400, "bad_query", f"{w} at {n:,} points: {e}.") from None
        d = c.to_json()
        out.append(dict(name=w, recommended=w in ST.WINDOWS_RECOMMENDED, **d, mainLobeHz=hz(d["mainLobeBins"]),
                        enbwHz=hz(d["enbwBins"]), sideLobeAtHz=hz(d["sideLobeAtBins"])))
    return {"n": n, "rate": rate, "binHz": (rate / n) if rate else None, "recommended": list(ST.WINDOWS_RECOMMENDED),
            "windows": out}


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
        takes += " (and the app's own fields a sequence read with GET carries, taken back and ignored)"
    return f"{what} doesn't take {names(unknown)}{takes}.{tail}"


# A recipe's own fields, as POST and PUT /recipes take it, and those GET adds that are the app's own: taken back and
# ignored, so a recipe read can be sent back as it is (RC.check makes a public recipe the stored form again).
RECIPE_FIELDS = ("name", "about", "needs", "before", "device", "session", "levels", "every", "everyFormat", "steps", "from")
RECIPE_READ_BACK = ("id", "kind", "file", "order", "made", "changed", "format", "version", "builtin", "picks", "beforeAsks",
                    "levelText", "older") + RC.TPL_RECIPE_KEYS
RECIPE_BODY = RECIPE_FIELDS + RECIPE_READ_BACK

# Every route's body: the fields it takes, by its handler (a route not named here takes none). The one table the check
# refuses other fields by (Handler._check_fields: 400 bad_request naming them) and the reference lists them from
# (scripts/gen_api_reference.py); tests/test_app_api.py holds it to what each handler reads and its description says.
BODY: Dict[str, tuple] = {
    "post_results_analysis": ("mode", "regrade", "run", "wait"),
    "post_connect": ("demo", "rate"),
    "patch_settings": Family(ST.SCHEMA, "a settings group, {group: {key: value}} (see Settings)"),
    "post_revert": ("measurement", "kind", "group", "key"),
    "post_settings_defaults": ("keys",),
    "post_hookup_confirm": ("checks", "key", "by"),
    "post_alerts_clear": ("kind",),
    "post_run": ("measurement", "show"),
    "post_repeat": ("measurement", "show"),
    "post_sequence": ("measurements", "show"),
    "post_recipes": RECIPE_BODY + ("ifExists",),
    "post_recipe_check": ("recipe", "original", "editing", "levels"),
    "post_recipe_load_preset": ("step", "preset"),
    "post_recipe_import": ("path", "ifExists", "save", "name"),
    "put_speaker": ("points", "name", "path", "run"),
    "put_parts": ("loads", "dividers"),
    "put_limit_rules": ("rules",),
    "patch_limit_rules": ("index", "was", "rule", "project"),
    "put_limit_curve": ("name", "points", "path"),
    "post_path_measure": ("what", "by"),
    "post_relock": ("by",),
    "post_characterise": ("by", "steps", "baseline", "confirm", "level", "check384", "wiring"),
    "post_check384": ("part", "by"),
    "post_check384_export": ("path",),
    "post_dac_check": ("show",),
    "post_dac_dismiss": ("device",),
    "post_dac_testfiles": ("path", "measurements"),
    "post_dac_signal": ("spec",),
    "put_recipe": RECIPE_BODY,
    "post_recipe_copy": ("name",),
    "put_recipe_levels": ("levels", "every"),
    "post_recipe_run": ("show", "levels", "every", "only", "plan"),
    "put_recipe_steps": ("off",),
    "post_job_abort_step": ("step", "round"),
    "post_job_skip_rest": ("step", "round"),
    "post_recipe_export": ("path",),
    "post_job_continue": ("prompt", "by", "answer", "choice"),
    "post_live_start": ("measurement", "show"),
    "post_live_record": ("seconds",),
    "post_capture": ("seconds", "range", "fill"),
    "post_compare_save": ("runs", "analysis"),
    "post_run_audio": ("path", "part", "normalise", "scale", "serial"),
    "post_run_residual": ("path",),
    "post_tvf_testfile": ("path",),
    "put_run_annotations": ("annotations",),
    "post_export_png": ("runId", "measurement", "view", "theme", "width", "height", "overlays", "zoom", "title", "stamp", "stimulus", "analysis", "fitted", "kept", "channels", "axes"),
    "put_run_note": ("note",),
    "post_run_open": ("settings", "wait"),
    "post_run_analyse": ("settings", "keep"),
    "post_runs_export": ("runIds", "path", "serial"),
    "post_runs_import": ("path", "runIds", "list"),
    "put_run_name": ("name",),
    "put_preset": ("name", "settings", "limit"),
    "post_preset_apply": ("name",),
    "put_overlays": ("runIds",),
    "put_view": ("page",),
    "post_window": ("command", "args", "timeout", "done", "ok", "looks"),
    "patch_project": Family(ST.SCHEMA["session"], "a session setting (the Project page's fields)"),
    "post_projects": ("name", "fields", "path", "location", "folder", "template", "shown"),
    "post_project_open": ("path", "reopen"),
    "post_project_save_as": ("name", "location", "folder", "includeRuns"),
    "post_project_close": ("reopen", "project"),
    "delete_project": ("confirm",),
    "delete_projects": ("projects",),
    "delete_recent": ("path",),
    "patch_prefs": Family(DEFAULT_PREFS, "a preference"),
    "post_dialog": ("start", "kind", "types", "name"),
    "post_references": ("path", "text", "name", "traces", "f0", "cycles"),
    "put_reference": ("shown", "name"),
    "put_weighting": ("name", "points", "path"),
    "post_fr_calibration": ("runId",),
    "put_fr_curve": ("name", "points", "path"),
    "post_generator_reference": ("dbv", "runId", "measurement"),
    "post_setup": ("setup", "path", "template", "project", "who"),
    "post_setup_export": ("path",),
    "post_templates": ("name",),
    "post_project_export": ("path", "serial"),
    "post_projects_import": ("path", "folder"),
    "post_report": ("format", "runIds", "scope", "sections", "views", "marginDb", "theme", "title", "recipeRun", "series", "analysis", "tones", "stimulus", "selection"),
    "post_reveal": ("path",),
    "post_selftest": ("mode", "done", "ok", "steps", "errors", "beat", "current", "peek", "visibility", "userAgent"),
    "post_selftest_reads": ("hold",),
    "post_quit_answer": ("answer",),
}

# The refusals of DAC work [design 12.6], each with its status. The controller answers them by the
# sink's and app.dacsource's own codes (Controller._dac_error), so they are also written out here, as the reference's
# errors table is gathered from the code (scripts/gen_api_reference.py); tests/test_dac_api.py holds each status to
# what the controller answers. One raised inside a job ends it failed, its error the refusal's words.
DAC_REFUSALS = (
    ApiError(400, "dac_source_needed", "{title} measures a DAC fed a digital signal: under Signal source, choose Audio device or File playback (the analyzer's own outputs play nothing in it)."),
    ApiError(409, "dac_hookup_not_confirmed", "Confirm the DAC hookup before anything plays to the DAC: GET /api/v1/hookup, then POST /api/v1/hookup/confirm."),
    ApiError(409, "dac_not_checked", "The DAC has not been checked for the device and format in force: run the DAC check first (POST /api/v1/dac/check)."),
    ApiError(409, "dac_path_not_exact", "The path to the DAC can't be made exact: {words} (condition names the one that failed: rate, format, volume, sole_use or transport)."),
    ApiError(409, "dac_device_busy", "Another session has this device open, or sole use of it is held by another program."),
    ApiError(409, "dac_device_gone", "No device with the identifier {id} is attached."),
    ApiError(400, "dac_format_not_offered", "Timbrescope does not send DSD to {device}, because it is not known to accept DSD over DoP. Choose PCM, or set Signal source to File playback and Playback mode to Manual."),
    ApiError(409, "dop_not_locked", "The DAC did not lock to the DoP stream: the DSD it carries was not decoded."),
    ApiError(409, "dac_not_built", "Playing through the computer's audio output waits for its bench trial with a real DAC: it is not built yet. Test files work now."),
    ApiError(409, "dac_file_not_heard", "File {number}, {name}, was not heard: {why}"),
    ApiError(409, "dac_no_person", "Test files are played by someone at the bench, file by file, when asked: this run has no one to ask, so it can't use them."),
    ApiError(409, "dac_file_too_long", "The sweeps, marks and silences of the test file last {secs}, but one recording at {rate} holds {most}. Choose fewer sweep averages, a shorter time window or a shorter sweep."),
    ApiError(409, "dac_older_test_files", "The test file played for {part} was written with other settings ({said}). The run was stopped. Write the test files again and play the new ones. Stop your player now."),
    ApiError(409, "dac_peak_over_limit", "{part} would put {volts} V peak on IN {channel}. The limit is 40 V peak. The figure comes from the DAC's full-scale voltage as {source} measured it. {then} Lower the DAC's output level, or put an attenuator after the DAC and enter its loss under Probe / preamp gain on the Signal path page. Then run the DAC check again."),
    ApiError(409, "dac_refused", "The DAC's path refused: {words} (condition is the refusal behind it, one with no code of its own here)."),
)
DAC_CODES = frozenset(e.code for e in DAC_REFUSALS)


def dac_refusal(e: Exception) -> Optional[ApiError]:
    """A refusal of DAC work that reached a route unanswered, as the controller answers its own (its code, the status of
    DAC_REFUSALS, its words, the condition that failed); None for anything else."""
    from dac.errors import NotBuilt, OpenRefused, Refused
    DS = sys.modules.get("app.dacsource")        # never loaded: none of its own refusals can have been raised
    if isinstance(e, OpenRefused) and not isinstance(e, NotBuilt):
        from . import dacsource as DS            # a device's refusal ("busy", "rate") as app.dacsource words it for the API
        e = DS._refusal_of(e)
    elif not (isinstance(e, Refused) or (DS is not None and isinstance(e, DS.Refusal))):
        return None
    err = Controller._dac_error(e)
    if err.code not in DAC_CODES:                # a code of the sink's own ("over_full_scale"): never answered as an API code
        return ApiError(409, "dac_refused", err.message, condition=err.code)
    return err


class _Server(ThreadingHTTPServer):
    request_queue_size = 128          # the listen queue: a burst of connections (the window and scripts at once) waits its turn, not reset

    def server_bind(self):
        """As Python's own HTTP server binds, but without asking the network for this address's name, which nothing here
        uses: in the installed app macOS left that question unanswered, and every start waited 35 s for it."""
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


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
        self.held = False                            # no request that would change something is taken any more (app.uninstall)
        self._changing: Dict[int, str] = {}          # the requests under way that change or write something, by thread
        self._change_lock = threading.Lock()
        self.selftest_trace: Optional[list] = None   # in a self-test: (time, beat, step, steps done) per progress post
        self.request_trace: Optional[dict] = None    # in a self-test: requests in flight and the last ones done
        self.trace_lock = threading.Lock()           # held by whoever changes request_trace or copies it

    def trace_snapshot(self) -> Optional[dict]:
        """request_trace as it stands now, copied under its lock: {inflight: [...], done: [...]}, or None."""
        trace = self.request_trace
        if trace is None:
            return None
        with self.trace_lock:
            return {"inflight": list(trace["inflight"].values()), "done": list(trace["done"])}

    READS_HOLD_S = 60.0                   # how long the self-test's hold on the reads lasts at most

    def release_reads(self) -> None:
        """The self-test's hold on the reads let go (its step's end, its final report, the hold's own time)."""
        reads = self.ctl._reads
        with self.ctl.lock:
            gate, reads.gate = reads.gate, None
        if gate is not None:
            gate.set()

    def selftest_done(self, report: dict) -> None:
        final = report.get("done", True)
        if final:
            self.release_reads()
        if not final and self.selftest is not None and self.selftest.get("done", True):
            return                                  # a progress report that arrived after the final one
        if self.selftest_trace is not None and not final:
            self.selftest_trace.append((time.strftime("%H:%M:%S"), report.get("beat"), report.get("current"),
                                        len(report.get("steps") or []), report.get("peek")))
        self.selftest = report
        if final:
            self.selftest_event.set()

    def hold(self, on: bool) -> None:
        """While the installed app is being uninstalled: every request is refused but the look at who runs here
        (GET /api/v1), by which another Timbrescope started meanwhile knows not to start."""
        with self._change_lock:
            self.held = on

    @contextlib.contextmanager
    def changing(self, method: str, path: str):
        """A request being carried out: refused while the API is held, and counted while it may change or write something (a
        file saved, a report, an archive, the diagnostics)."""
        me = threading.get_ident()
        with self._change_lock:
            if self.held and (method, path) != ("GET", "/api/v1"):
                raise ApiError(409, "busy", "Timbrescope is being uninstalled.")
            if method not in ("GET", "HEAD"):
                self._changing[me] = path
        try:
            yield
        finally:
            with self._change_lock:
                self._changing.pop(me, None)

    def nothing_at_work(self) -> None:
        """app.uninstall.Refused while a request that changes or writes something is still being carried out."""
        with self._change_lock:
            at = sorted(self._changing.values())
        if at:
            from . import uninstall as UN
            what = "The diagnostics are being written. Wait until they are finished" if any("diagnostics" in p for p in at) else \
                "A report is being written. Wait until it is finished" if any(p.endswith("/report") for p in at) else \
                "A file is being written. Wait until it is finished" if any(re.search(r"export|/audio|/residual|/save|testfile", p) for p in at) else \
                "A dialog is open, or a change is being made. Close the dialog, or wait until the change is made,"
            raise UN.Refused(f"{what} before you uninstall Timbrescope.")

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
                json.dump({"url": self.url, "token": self.token, "pid": os.getpid(), "version": APP_VERSION, "build": app_build(),
                           "started": time.strftime("%Y-%m-%dT%H:%M:%S"), "dataDir": str(self.ctl.store.root)}, f, indent=1)
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.api_file)
        return self

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
