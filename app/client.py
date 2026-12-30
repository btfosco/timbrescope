"""A client for the app's HTTP API, for scripts (see docs/api.md).

    from app.client import Client
    c = Client()                         # finds the running app through ~/.timbrescope/api.json
    c.connect(demo=False)
    c.set(thd={"freq": 1000, "level": -6})
    print(c.hookup()["checks"])          # read out to the person at the bench
    c.confirm_hookup(by="Sam, at the bench: balanced loopback cables on both channels")
    job = c.run("thd", wait=True)
    print(c.results("thd")["results"]["channels"]["L"]["thdn"])

And from the shell: python -m app.client --help"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import settings as ST
from .settings import MEASUREMENTS

API_FILE = Path.home() / ".timbrescope" / "api.json"       # app.CONFIG_DIR (spelt out: the client stands alone)


class ClientError(Exception):
    def __init__(self, status: int, code: str, message: str, body: Optional[dict] = None):
        super().__init__(f"{status} {code}: {message}")
        self.status, self.code, self.message, self.body = status, code, message, body or {}


SERIAL_YES = ("1", "true")      # the spellings of yes the export's serial takes, as the route takes them (any case)
                                # [design F10 step 1, 5]


def _serial_yes(serial: Any) -> bool:
    """Whether an export is to carry the unit's serial number: only an explicit yes (True, or the text 1 or true in
    any case); False or None is no; anything else ("no", 0, "yes" ...) is refused, never guessed at, as the route
    refuses it."""
    if serial is None or serial is False:
        return False
    if serial is True or (isinstance(serial, str) and serial.lower() in SERIAL_YES):
        return True
    raise ClientError(400, "bad_query", f"serial is True (or 1 or true) to put the unit's serial number in the notes, "
                                        f"or False; {serial!r} isn't taken.")


class Client:
    def __init__(self, url: Optional[str] = None, token: Optional[str] = None, api_file: Path = API_FILE, timeout: float = 30.0):
        if url is None or token is None:
            try:
                info = json.loads(Path(api_file).read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                raise ClientError(0, "no_app", f"The app isn't running, or {api_file} is missing: start it with python -m app")
            url, token = url or info["url"], token or info["token"]
        self.url, self.token, self.timeout = url.rstrip("/"), token, timeout
        # what this client last read, so that a confirmation or a Continue is of what was read, never of what is up when
        # it is sent: the hookup's key (hookup()), and each job's prompt number (job(), wait())
        self.hookup_read: Optional[str] = None
        self.prompts_read: Dict[str, int] = {}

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
        """This list: the API's version and every endpoint."""
        return self.get("/api/v1")

    def state(self, after: int = -1, timeout: float = 25.0):
        """The whole app state; ?after=REV&timeout=S waits until it changes."""
        q = {"after": after, "timeout": timeout} if after >= 0 else None
        return self.request("GET", "/api/v1/state", query=q, timeout=timeout + 10)

    def status(self):
        """The analyzer: connected, demo, serial, rate, ranges, armed, output on."""
        return self.get("/api/v1/status")

    def connect(self, demo: Optional[bool] = None, rate: Optional[int] = None):
        """Connect: {demo?: bool, rate?: 48000|96000|192000}."""
        body = {k: v for k, v in {"demo": demo, "rate": rate}.items() if v is not None}
        return self.request("POST", "/api/v1/connect", body, timeout=60)

    def disconnect(self):
        """Leave the analyzer at rest and let go of it."""
        return self.request("POST", "/api/v1/disconnect", {})

    def calibration(self):
        """The calibration read from the analyzer, dB per range and channel."""
        return self.get("/api/v1/calibration")

    def schema(self):
        """Every setting: type, values, default, unit, label, help topic, kind."""
        return self.get("/api/v1/schema")

    def settings(self):
        """All settings, by group."""
        return self.get("/api/v1/settings")

    def windows(self, n: int, rate: Optional[float] = None, name: Optional[str] = None):
        """What each window costs at a transform length of n points [design F4/F5 2, 3]: {n, rate, binHz, recommended,
        windows: [{name, window, recommended, mainLobeBins, enbwBins, betweenBinsDb, worstInBinDb, highestSideLobeDb,
        sideLobeAtBins, and with a rate mainLobeHz, enbwHz, sideLobeAtHz}]}. name: one window (Hann, Kaiser 14 ...);
        left out, every one. The first ask at a long length takes a second or two a window."""
        q: Dict[str, Any] = {"n": n}
        if rate is not None:
            q["rate"] = rate
        if name is not None:
            q["name"] = name
        return self.request("GET", "/api/v1/windows", query=q, timeout=120)

    def set(self, **groups):
        """Change settings: set(thd={"freq": 1000}, path={"chan": "Both"}). While a test sequence runs this is refused (409 busy),
        except for view settings and the project's labels; wait for the run to end (wait)."""
        return self.request("PATCH", "/api/v1/settings", groups, timeout=60)

    def put_settings_back(self):
        """Put back the settings from before a test sequence, if that failed when the sequence ended (the state's settingsNotBack)."""
        return self.request("POST", "/api/v1/settings/put-back", {}, timeout=60)

    def undo(self):
        """Take back the last change to the settings: {settings, changes, did: {labels, where, n}, undo, redo}."""
        return self.request("POST", "/api/v1/settings/undo", {})

    def redo(self):
        """Make again the change last undone."""
        return self.request("POST", "/api/v1/settings/redo", {})

    def set_defaults(self, keys):
        """Put settings back to a new project's: keys like ["thd.fft", "thd.win"]."""
        return self.request("POST", "/api/v1/settings/defaults", {"keys": list(keys)})

    def revert(self, measurement: str, kind: str = "", group: str = "", key: str = ""):
        """Back to the run on show: {measurement, kind: 'run'|'applied'|'all'}, or one setting by group and key."""
        # (all that is given is sent: a kind beside a group and key is refused by the app, 400 bad_request, as raised here)
        body = {"measurement": measurement}
        if kind or not (group or key):
            body["kind"] = kind
        if group or key:
            body.update(group=group, key=key)
        return self.request("POST", "/api/v1/settings/revert", body, timeout=60)

    def hookup(self, recipe: Optional[str] = None, levels: Optional[dict] = None, every=None, only: Optional[list] = None):
        """The hookup checks for the current wiring, and whether they're confirmed. Its `key` is kept: confirm_hookup
        without one confirms the checks of this read. The key is valid only for the open project. Call hookup() again
        after you open another. `recipe`: the id of a sequence you are about to run. `levels`, `every` and `only` are as in
        run_recipe. The answer's `recipe` then says what each step will play and how loud, what the run stops for, and why
        it can't run through, if so (`blocked`). Pass its `plan` to run_recipe."""
        q: Dict[str, Any] = {}
        if recipe is not None:
            q = dict({"recipe": recipe}, **({"levels": json.dumps(levels)} if levels else {}))
            if every is not None:
                q["every"] = str(every).lower() if isinstance(every, bool) else every
            if only is not None:
                q["only"] = ",".join(str(k) for k in only)
        h = self.get("/api/v1/hookup", **q)
        self.hookup_read = h.get("key")
        return h

    def confirm_hookup(self, by: str, checks: Optional[List[bool]] = None, key: Optional[str] = None):
        """Confirm the hookup's checks. Only after the person at the bench has confirmed the hookup. `key`: the key read
        with the checks the person was given; left out, the key of this client's last hookup() read. Either way what is
        recorded is what the person was told: if the hookup has changed since, it is refused (ClientError 409
        hookup_changed) and nothing is recorded. Never the hookup as it is when this is sent: with no key given and no
        hookup() read by this client, it is refused here (ClientError 400 bad_request) and nothing is sent. `checks`
        left out: every one of that key's checks true."""
        if key is None:
            key = getattr(self, "hookup_read", None)
            if key is None:
                raise ClientError(400, "bad_request", "No hookup key: this client hasn't read the hookup's checks. Read them "
                                                      "(hookup()), have the person at the bench confirm them, then confirm "
                                                      "with the key read with them. Nothing was sent.")
        if checks is None:
            h = self.get("/api/v1/hookup")          # the count only: a key other than this one is refused whatever is sent
            checks = [True] * len(h["checks"])
        return self.request("POST", "/api/v1/hookup/confirm", {"checks": checks, "key": key, "by": by})

    def revoke_hookup(self):
        """Withdraw the hookup confirmation (stops live and the idle tone)."""
        return self.request("POST", "/api/v1/hookup/revoke", {})

    def clear_alerts(self, kind=None):
        """Clear the sticky warnings: {kind?: clipped|dropped|glitch|ranged|inputLimit} (none: all of them)."""
        return self.request("POST", "/api/v1/alerts/clear", {"kind": kind} if kind else {})

    @staticmethod
    def _shown(body: dict, show: Optional[bool]) -> dict:
        """show: whether the window goes to the measurement's page (None: as the preference followRuns has it)."""
        return body if show is None else dict(body, show=bool(show))

    def run(self, measurement: str, wait: bool = False, timeout: float = 600, show: Optional[bool] = None):
        """Run one measurement: {measurement:
        thd|fr|noise|tvf|tvl|xtalk|zout|cmrr|wave|imd|maxout|trend|pop|gen|imp|wf, show?: bool}. Returns the job.
        The window goes to the measurement's page unless show is false (left out: as the preference followRuns
        has it)."""
        job = self.request("POST", "/api/v1/run", self._shown({"measurement": measurement}, show))
        return self.wait(job["id"], timeout) if wait else job

    def repeat(self, measurement: str, show: Optional[bool] = None):
        """Run a measurement again and again; cancel(job["id"]) stops it and keeps the last pass as a run."""
        return self.request("POST", "/api/v1/repeat", self._shown({"measurement": measurement}, show))

    def sequence(self, measurements: List[str], wait: bool = False, timeout: float = 1800, show: Optional[bool] = None):
        """Several measurements one after the other as one job, each as its page is set."""
        job = self.request("POST", "/api/v1/sequence", self._shown({"measurements": list(measurements)}, show))
        return self.wait(job["id"], timeout) if wait else job

    def _read_prompt(self, j: Any) -> Any:
        """Keep the number of the prompt a job read shows (continue_job without one answers that one)."""
        n = (j.get("prompt") or {}).get("n") if isinstance(j, dict) else None
        if isinstance(n, int) and isinstance(j.get("id"), str):
            if not hasattr(self, "prompts_read"):
                self.prompts_read = {}
            self.prompts_read[j["id"]] = n
        return j

    def job(self, jid: str):
        """A job: state, progress, run ids, results, error. The number of a prompt it shows is kept for continue_job."""
        return self._read_prompt(self.get(f"/api/v1/jobs/{jid}"))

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
            j = self._read_prompt(self.request("GET", f"/api/v1/jobs/{jid}/wait", query={"timeout": max(0.1, min(60.0, left))}, timeout=75))
            if j["state"] != "running" or left <= 0:
                return j

    def cancel(self, jid: str):
        """Cancel a job (it stops at the next step, outputs silent)."""
        return self.request("POST", f"/api/v1/jobs/{jid}/cancel", {})

    def recipes(self):
        """Every recipe: built in, your own, and planned, each at its default levels."""
        return self.get("/api/v1/recipes")["recipes"]

    def recipe_folder(self):
        """The recipe folder and the files in it that can't be read as recipes: {folder, unreadable: [{file, error}]}."""
        r = self.get("/api/v1/recipes")
        return {"folder": r.get("folder"), "unreadable": r.get("unreadable") or []}

    def recipe(self, recipe_id: str, raw: bool = False, levels: Optional[dict] = None):
        """One recipe, with its steps: at its default levels, or at levels ({level: choice id or a number}); raw: as
        its file has it (levels, tokens and placeholders as written)."""
        query: Dict[str, Any] = {"raw": 1} if raw else {"levels": json.dumps(levels)} if levels else {}
        return self.request("GET", f"/api/v1/recipes/{recipe_id}", query=query or None)

    def save_recipe(self, recipe: dict, recipe_id: Optional[str] = None, if_exists: Optional[str] = None):
        """Keep a recipe of your own (recipe_id: replace that one). A new one whose name is taken: if_exists rename (the
        default: the first free id), refuse (409 recipe_exists) or replace. A step runs with the app's defaults and its
        own settings, never the measurement page's. A step's preset (a name) is saved as the preset's values, and base
        is read and not used (since 0.57.0). The answer for a recipe that names a preset has older, what saving it
        changed: {changes, missing}, as check_recipe gives it."""
        if recipe_id:
            return self.request("PUT", f"/api/v1/recipes/{recipe_id}", recipe)
        return self.request("POST", "/api/v1/recipes", dict(recipe, ifExists=if_exists) if if_exists else recipe)

    def check_recipe(self, recipe: dict, original=None, editing: Optional[str] = None, levels: Optional[dict] = None):
        """Check a recipe without keeping it: {ok, problem, problems, id, file, clash, changes, steps, picks, levelText,
        text, older}. original: an id or a recipe to set it against; editing: the id of the recipe being edited. Each of
        steps has its setup, what the step runs with; older: for a recipe that names a preset, its steps as saving it would
        make them, and what that changes (since 0.57.0)."""
        body: Dict[str, Any] = {"recipe": recipe}
        for k, v in (("original", original), ("editing", editing), ("levels", levels)):
            if v is not None:
                body[k] = v
        return self.request("POST", "/api/v1/recipes/check", body)

    def load_step_preset(self, step: dict, preset: str):
        """A step of a recipe with a preset's values in place of its measurement's own settings: {step, limitRemoved,
        text}. Nothing is saved (since 0.57.0)."""
        return self.request("POST", "/api/v1/recipes/load-preset", {"step": step, "preset": preset})

    @staticmethod
    def _whole(path):
        """A file's path made whole here, from this program's working folder (the app takes full paths only, as its own
        working folder isn't the caller's); anything but a path is sent as it is, for the app to refuse."""
        p = os.fspath(path) if isinstance(path, os.PathLike) else path
        return os.path.abspath(os.path.expanduser(p)) if isinstance(p, str) and p.strip() else p

    def import_recipe(self, path: str, if_exists: str = "refuse", save: bool = True):
        """Read a recipe file in as one of your own (if_exists refuse, replace or rename); save False: only read it,
        {recipe, id, file, clash}. A relative path is taken from this program's working folder. older: as save_recipe's."""
        return self.request("POST", "/api/v1/recipes/import", {"path": self._whole(path), "ifExists": if_exists, "save": bool(save)})

    def export_recipe(self, recipe_id: str, path: str):
        """Write a recipe out as a file of its own: {path, bytes}. A relative path is taken from this program's working
        folder."""
        return self.request("POST", f"/api/v1/recipes/{recipe_id}/export", {"path": self._whole(path)})

    def copy_recipe(self, recipe_id: str, name: Optional[str] = None):
        """A copy of any recipe as one of your own, to change: {name?}. older: as save_recipe's."""
        return self.request("POST", f"/api/v1/recipes/{recipe_id}/copy", {"name": name} if name else {})

    def delete_recipe(self, recipe_id: str):
        """Delete one of your own recipes."""
        return self.request("DELETE", f"/api/v1/recipes/{recipe_id}")

    def run_recipe(self, recipe_id: str, wait: bool = False, timeout: float = 3600, show: Optional[bool] = None,
                   levels: Optional[dict] = None, every=None, only: Optional[list] = None, plan: Optional[str] = None):
        """Run a recipe, at levels ({level: choice id or a number}); a level not given runs at the one the project keeps
        for it (set_recipe_levels), else at its default. every: a level's name (or True for the first): the recipe runs
        once at each entry of that level in turn, each pass a recipe run of its own. It waits wherever a step asks
        something (state waiting): continue_job, once the person at the bench has done it. wait: until it ends or waits.
        only: the steps (from 0) to run again alone, with the steps whose results they use; left out, every step the
        project keeps ticked (set_recipe_steps). plan: recipe.plan from hookup(recipe=...). If the sequence has changed
        since that description was read, the run is refused (409 plan_changed)."""
        body = self._shown({}, show)
        if plan is not None:
            body["plan"] = plan
        if only is not None:
            body["only"] = list(only)
        if levels:
            body["levels"] = dict(levels)
        if every is not None:                          # False: once at the pick, even where the recipe asks for every level
            body["every"] = every
        job = self.request("POST", f"/api/v1/recipes/{recipe_id}/run", body)
        return self.wait(job["id"], timeout) if wait else job

    def recipe_steps(self, recipe_id: str):
        """The steps of a recipe the open project keeps turned off: {id, off, added, dependsOn}."""
        return self.get(f"/api/v1/recipes/{recipe_id}/steps")

    def set_recipe_steps(self, recipe_id: str, off: list):
        """Keep in the open project the steps of a recipe turned off (from 0); a step that uses the result of one turned
        off is turned off with it (the answer's added)."""
        return self.request("PUT", f"/api/v1/recipes/{recipe_id}/steps", {"off": list(off)})

    def abort_step(self, jid: str, step: int, round: int = None):  # noqa: A002
        """Abort this step: end the step of a test sequence now running (its index, from 0; round: in a run at every
        level, the round running), the sequence going on."""
        return self.request("POST", f"/api/v1/jobs/{jid}/abort-step", {"step": step, "round": round})

    def skip_rest(self, jid: str, step: int, round: int = None):  # noqa: A002
        """Skip a timed rest counting down (its index, from 0; round as for abort_step)."""
        return self.request("POST", f"/api/v1/jobs/{jid}/skip-rest", {"step": step, "round": round})

    def recipe_runs(self):
        """The open project's runs of recipes, oldest first: which recipe, when, how it ended, each step's outcome."""
        return self.get("/api/v1/recipe-runs")["recipeRuns"]

    def recipe_levels(self, recipe_id: str):
        """The levels a recipe runs at in the open project: {id, levels (those kept for it, away from the default),
        picks (every level's), levelText}."""
        return self.get(f"/api/v1/recipes/{recipe_id}/levels")

    def set_recipe_levels(self, recipe_id: str, levels: Optional[dict] = None, every=None):
        """Keep in the open project the levels a recipe is to run at, as its card on the Recipes page does
        ({level: choice id or a number}; a level not given is back at its default, {} forgets them). A run that names
        no level runs at these. every: the card's tick, Run at every level in turn (a level's name, True for the
        first, False to run once), kept until changed; None leaves it as it is. levels None with every given: the
        levels stay as kept."""
        body = {} if levels is None and every is not None else {"levels": dict(levels or {})}
        if every is not None:
            body["every"] = every
        return self.request("PUT", f"/api/v1/recipes/{recipe_id}/levels", body)

    def speaker(self):
        """The project's own loudspeaker impedance: {speaker: {name, points: [[Hz, ohms, degrees]]} or None}."""
        return self.get("/api/v1/speaker")

    def set_speaker(self, points=None, name: Optional[str] = None, path: Optional[str] = None, run: Optional[str] = None):
        """Set it from points, a ZMA-style text file, or an Impedance run of the project; zout.spk "Imported" then uses it."""
        return self.request("PUT", "/api/v1/speaker", {k: v for k, v in {"points": points, "name": name, "path": self._whole(path), "run": run}.items() if v is not None})

    def delete_speaker(self):
        """Remove it."""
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

    _NO_RULE = object()

    def edit_limit_rule(self, rule=_NO_RULE, index: Optional[int] = None, was=None, project: Optional[str] = None):
        """One limit on a reading, as the list stands now: rule alone adds it; index and was (the rule as you last read
        it) change it to rule, or remove it where rule is None given explicitly (left out, no rule is sent: a 400).
        project: the project's path the edit is made in (refused, 409 project_changed, where another is open). 409
        limit_changed where the rule was changed meanwhile."""
        body = {"index": index, "was": was}
        if rule is not Client._NO_RULE:
            body["rule"] = rule
        if project is not None:
            body["project"] = project
        return self.request("PATCH", "/api/v1/limits/rules", body)

    def set_limit_curve(self, measurement: str, points=None, name: Optional[str] = None, path: Optional[str] = None):
        """A limit curve for fr or tvf: points [[Hz, lowest, highest], ...], or path to a text file of such lines."""
        body = {k: v for k, v in {"points": points, "name": name, "path": self._whole(path)}.items() if v is not None}
        return self.request("PUT", f"/api/v1/limits/curve/{measurement}", body)

    def delete_limit_curve(self, measurement: str):
        """Remove that limit curve."""
        return self.request("DELETE", f"/api/v1/limits/curve/{measurement}")

    def baseline(self):
        """The analyzer's own readings as the Analyzer baseline sequence last saved them: {baseline (None: none kept), serial, rate,
        wiring, kept: [...]}."""
        return self.get("/api/v1/baseline")

    def forget_baseline(self):
        """Forget that baseline."""
        return self.request("DELETE", "/api/v1/baseline")

    def measure_path(self, what: str = "pad", by: Optional[str] = None):
        """Measure the attenuator after the outputs ('pad') or the divider before the inputs ('divider'), alone in the
        loop with the device out: {what, at, gainsDb, probeDbv, hz, applied}. The path settings take the figure."""
        return self.request("POST", "/api/v1/path/measure", {"what": what, **({"by": by} if by else {})})

    def measure_relock(self, by: Optional[str] = None, timeout: float = 400.0):
        """Time the analyzer's clock relock at the rate in use (the rate changed away and back, THD+N read until steady):
        {rate, relockS, steady, readings, waitS}. A minute or two; the analyzer is busy throughout."""
        return self.request("POST", "/api/v1/analyzer/relock", {"by": by} if by else {}, timeout=timeout)

    # -- the DAC (a DAC fed digital codes from the computer or from test files) ------------------------------------------
    def audio_devices(self):
        """The computer's audio output devices and what each offers [design 12.6, 4.1]: {devices: [{id, name, transport,
        channels, rates, formats, volume, mute, dop, about}], source, demo}. The simulated DACs in demo mode; none yet
        on a real analyzer (words says why: the computer's audio output waits for its bench trial [design 15.2])."""
        return self.get("/api/v1/audio/devices")

    def dac(self):
        """The DAC as set up [design 12.6]: where the signal comes from, the device and whether it is held (readback,
        soleUse), the last DAC check's path checks [design 6] (each {name, word: confirmed | not shown | cannot tell |
        failed, detail}), L1 (l1Dbfs), L2 (l2V) [design 9.1], gainDbVfs, the clock (ppm, driftPpmPerS), dsdOffsetDb,
        restorePending, silent, sentence."""
        return self.get("/api/v1/dac")

    def dac_check(self, show: Optional[bool] = None, wait: bool = False, timeout: float = 600):
        """Run the DAC check (the dac measurement: the path checks, L1 and L2, the clock offset) [design 12.3, 12.4, 6],
        as a job. It needs dac.source Audio device or Test files and the DAC hookup confirmed [design 12.3]. wait: until
        it ends or stops to ask something (Test files the person plays: play the file it names). show: as for run."""
        job = self.request("POST", "/api/v1/dac/check", self._shown({}, show))
        return self.wait(job["id"], timeout) if wait else job

    def dac_release(self):
        """Give the held audio device back, its settings (rate, format, volume, mute, sole use) as they were found
        [design 4.1]: {released, device, restored, dac}."""
        return self.request("POST", "/api/v1/dac/release", {})

    def dac_dismiss(self, device: Optional[str] = None):
        """Dismiss the restore records an earlier session left for devices not attached (dac()'s restorePending)
        [design 4.1]: nothing is put back for them. device: the one device's id (deviceId); left out, every one. A
        record another running session holds is never dismissed. {dismissed: [device ids], dac}."""
        return self.request("POST", "/api/v1/dac/dismiss", {"device": device} if device is not None else {})

    def dac_testfiles(self, path: Optional[str] = None, measurements: Optional[List[str]] = None):
        """Have the app write the test files of DAC measurements (default: the DAC check's), each with its audible
        header, and their manifest [design 4.3], into the folder path (the project's recordings folder without one): the
        manifest, with folder, measurements and format."""
        body: Dict[str, Any] = {}
        if path:
            body["path"] = self._whole(path)
        if measurements is not None:
            body["measurements"] = list(measurements)
        return self.request("POST", "/api/v1/dac/testfiles", body)

    def dac_signal(self, spec: dict):
        """A signal description read as sent [design 5.1], no hardware ({"kind": "sine", "rate": 48000, "bits": 24,
        "level": -1}): its lines, the four level figures (figures.db), digest, and asSent (THD+N, noise, its own
        lines)."""
        return self.request("POST", "/api/v1/dac/signal", {"spec": spec}, timeout=120)

    def characterise(self, by: Optional[str] = None, steps: Optional[List[str]] = None, baseline: Optional[str] = None,
                     confirm: Any = None, level: Optional[float] = None, check384: Optional[bool] = None,
                     wiring: Optional[str] = None):
        """Characterise the analyzer for DAC work [design 7.6, 7.5], as a job that stops at each step to have the bench
        rewired (shorting caps, loopback, the cables swapped, a dry cell for the polarity): continue_job at each prompt,
        once done (the polarity's with choice="check" or "skip"). by: who started it; steps: the step keys
        (characterisation() lists them; left out, those marked default); baseline: "unbalanced" or "balanced" to keep
        the analyzer's baseline for analogue readings in the same job. confirm: the characterisation's own hookup at
        `level` ({key, checks}: the entry of characterisation()["sheet"]["levels"] for that level, every check true once
        the person at the bench has read them), sent as it was shown: always needed (without it, 400 confirm_needed),
        and no project is needed. level: 0, 10 or 16.5 dBV, what the run may play up to (0 left out), never above an
        open project's ceiling. Every part is read at 48, 96 and 192 kHz in the one job. check384: True to read the 384 kHz
        check with nothing playing on the shorted inputs (left out: not read; read only where the steps hold them).
        wiring: "unbalanced" (left out) or "balanced", the inputs the DAC characterisation is for (since 0.51.0)."""
        body: Dict[str, Any] = {}
        if by:
            body["by"] = by
        if steps is not None:
            body["steps"] = list(steps)
        if baseline is not None:
            body["baseline"] = baseline
        if wiring is not None:
            body["wiring"] = wiring
        if confirm is not None:
            if not isinstance(confirm, dict):
                raise ClientError(400, "bad_request", "confirm: the {key, checks} of the hookup shown to the person at the "
                                                      "bench (characterisation()['sheet']['levels']); nothing was sent.")
            body["confirm"] = confirm
        if level is not None:
            body["level"] = level
        if check384 is not None:
            body["check384"] = bool(check384)
        return self.request("POST", "/api/v1/analyzer/characterise", body)

    def characterise_prepare(self):
        """Before the characterisation sheet asks the person to disconnect anything: the outputs are disarmed and
        the page's hookup withdrawn at once, live mode and the tone kept between runs stop, and it answers (as
        characterisation()) only once nothing plays (409 still_playing if that takes too long)."""
        return self.request("POST", "/api/v1/analyzer/characterise/prepare", {})

    def characterisation(self):
        """The analyzer's characterisation [design 7.6] kept for this unit at the capture rate and input wiring in use:
        {rate, wiring, figures (None: none kept), steps}."""
        return self.get("/api/v1/analyzer/characterisation")

    def check384(self):
        """Whether 384 kHz capture is offered for the analyzer connected, and its own 384 kHz check as kept: {available,
        case, words, why, checkedAt, parts, tolerances, notMeasured}."""
        return self.get("/api/v1/analyzer/check384")

    def check384_csv(self) -> str:
        """The analyzer's own 384 kHz check as CSV text."""
        return self.request("GET", "/api/v1/analyzer/check384.csv", raw=True).decode("utf-8")

    def check384_export(self, path: str):
        """Write the analyzer's 384 kHz check out as a CSV file at path: {path, bytes}."""
        return self.request("POST", "/api/v1/analyzer/check384/export", {"path": path})

    def run_check384(self, part: str, by: Optional[str] = None):
        """Run one part of the analyzer's 384 kHz check as a job: "quiet" (nothing playing, the inputs shorted) or
        "dac" (with a DAC this computer plays to); continue_job at its prompt once the bench is as it asks."""
        body: Dict[str, Any] = {"part": part}
        if by is not None:
            body["by"] = by
        return self.request("POST", "/api/v1/analyzer/check384", body)

    def continue_job(self, jid: str, by: Optional[str] = None, answer: Optional[str] = None, prompt: Optional[int] = None,
                     choice: Optional[str] = None):
        """A waiting job: carry on, only once the person at the bench has done what its prompt asks. by: who said so, and
        how; left out, the app records the project's operator, else this computer's user. answer: what they typed, where
        the prompt asks for something to note down. choice: the id of the choice they made, where the prompt offers
        choices (prompt["choices"]); a Continue without what the prompt needs (prompt["needs"]) is refused, ClientError
        400 answer_needed, saying what is needed. prompt: the number of the prompt answered (the job's prompt["n"], as
        shown to the person), so a Continue meant for a stop already answered never answers the next one (ClientError 409
        prompt_changed, nothing carried on). Left out, the number of the last prompt this client read of the job (job(),
        wait()); never the prompt up when this is sent: with none read, it is refused here (ClientError 400 bad_request)
        and nothing is sent."""
        if prompt is None:
            prompt = getattr(self, "prompts_read", {}).get(jid)
            if prompt is None:
                raise ClientError(400, "bad_request", f"No prompt: this client hasn't read a prompt of job {jid}. Read it "
                                                      "(job(), wait()), show it to the person at the bench, and Continue with "
                                                      "its number once they have done it. Nothing was sent.")
        body = {"prompt": prompt}
        if by is not None:
            body["by"] = by
        if answer is not None:
            body["answer"] = answer
        if choice is not None:
            body["choice"] = choice
        return self.request("POST", f"/api/v1/jobs/{jid}/continue", body)

    def live_start(self, measurement: str, show: Optional[bool] = None):
        """Bench live mode: {measurement: thd|noise, show?: bool} (the window goes to its page unless show is
        false)."""
        return self.request("POST", "/api/v1/live/start", self._shown({"measurement": measurement}, show), timeout=60)

    def live_stop(self):
        """Stop live mode (the outputs go silent); its last view is held until a run, live or Keep takes its place."""
        return self.request("POST", "/api/v1/live/stop", {}, timeout=60)

    def outputs_off(self):
        """Silence the analyzer now, whatever is playing: a running job is cancelled, live and the tone between runs stop."""
        return self.request("POST", "/api/v1/outputs/off", {}, timeout=60)

    def import_ltspice(self, path=None, text=None, name=None, traces=None, f0=None, cycles=None):
        """A simulation from LTspice: an AC analysis or a transient, as a text export or the .raw file. traces: names to
        take from a .raw; f0, cycles: a transient's fundamental and how many of its last cycles to analyse."""
        return self.request("POST", "/api/v1/references", {k: v for k, v in (("path", self._whole(path)), ("text", text), ("name", name), ("traces", traces),
                                                                             ("f0", f0), ("cycles", cycles)) if v}, timeout=120)

    def reference(self, ref_id: str):
        """An imported simulation: {id, name, kind: ac|tran, traces: [{name, step, f, gain, phase}]}, or for a
        transient [{name, step, f0, cycles, vrms, dbv, dc, thd, thdPct, harmonics: [{n, hz, dbc, dbv, phase}],
        wave: {dt, v}}]."""
        return self.request("GET", f"/api/v1/references/{ref_id}")

    def show_reference(self, ref_id: str, shown: bool = True):
        """Show or hide an imported simulation, or rename it: {shown?, name?}."""
        return self.request("PUT", f"/api/v1/references/{ref_id}", {"shown": shown})

    def delete_reference(self, ref_id: str):
        """Delete an imported simulation."""
        return self.request("DELETE", f"/api/v1/references/{ref_id}")

    def fr_correction(self):
        """What the frequency response takes out: the stored loopback calibration and the correction curve, {cal,
        curve}."""
        return self.request("GET", "/api/v1/fr/correction")

    def store_fr_calibration(self, run_id: Optional[str] = None):
        """Store a Frequency response run as the loopback calibration: {runId?} (the run on show unless named)."""
        return self.request("POST", "/api/v1/fr/calibration", {"runId": run_id} if run_id else {})

    def clear_fr_calibration(self):
        """Forget the stored loopback calibration."""
        return self.request("DELETE", "/api/v1/fr/calibration")

    def set_fr_curve(self, points=None, path: Optional[str] = None, name: Optional[str] = None):
        """points [[Hz, dB] or [Hz, dB, degrees], ...], or path to a text file; neither clears the curve."""
        body = {"path": self._whole(path)} if path else {"points": points}
        if name:
            body["name"] = name
        return self.request("PUT", "/api/v1/fr/curve", body)

    def set_weighting(self, points=None, path: Optional[str] = None, name: Optional[str] = None):
        """The user weighting curve: points [[Hz, dB], ...], or path to a two-column text file; neither clears it."""
        body = {"path": self._whole(path)} if path else {"points": points}
        if name:
            body["name"] = name
        return self.request("PUT", "/api/v1/weighting", body)

    def set_generator_reference(self, dbv: Optional[float] = None, run_id: Optional[str] = None, measurement: Optional[str] = None):
        """0 dBrG: a level in dBV, or the generator level a run used (default: the Level & distortion run on show)."""
        return self.request("POST", "/api/v1/generator-reference", {k: v for k, v in (("dbv", dbv), ("runId", run_id), ("measurement", measurement)) if v is not None})

    def setup(self):
        """The open project's setup: every setting but the device's name, serial, operator and notes, the DAC's audio
        device (dac.device), and the Generator's file (gen.file) where it is a path on this computer."""
        return self.request("GET", "/api/v1/setup")

    def apply_setup(self, setup=None, path=None):
        """Apply a setup: {setup: {...}}, {path: a .qa403setup.json file} or {template: a name}. Returns {applied,
        changed, also, ignored}."""
        return self.request("POST", "/api/v1/setup", {"path": self._whole(path)} if path else {"setup": setup})

    def export_setup(self, path: str):
        """Write the open project's setup to a file: {path}."""
        return self.request("POST", "/api/v1/setup/export", {"path": self._whole(path)})

    def templates(self):
        """The saved templates, as a list: [{name, from, made}]."""
        return self.request("GET", "/api/v1/templates")["templates"]

    def save_template(self, name: str):
        """Save the open project's setup as a template: {name}."""
        return self.request("POST", "/api/v1/templates", {"name": name})

    def delete_template(self, name: str):
        """Delete a saved template (a whole setup kept under a name)."""
        return self.request("DELETE", "/api/v1/templates/" + urllib.parse.quote(name, safe=""))

    def export_project(self, path: str, serial: bool = True):
        """Write the open project, runs and all, to a zip: {path}. serial: False leaves the analyzer's serial number
        out (and the reports, which name it)."""
        body = {"path": self._whole(path)}
        if serial is not True:
            body["serial"] = serial
        return self.request("POST", "/api/v1/project/export", body, timeout=300)

    def import_project(self, path: str, folder=None):
        """Unpack a project zip into the projects folder (or {folder}) and open it: {path, folder?}."""
        body = {"path": self._whole(path)}
        if folder:
            body["folder"] = self._whole(folder)
        return self.request("POST", "/api/v1/projects/import", body, timeout=300)

    def set_note(self, run_id: str, note: str):
        """A run's note: {note} (free text; empty removes it)."""
        return self.request("PUT", f"/api/v1/runs/{run_id}/note", {"note": note})

    def export_runs(self, run_ids: List[str], path: str, serial: bool = True):
        """Runs of the open project, recordings and all, as one archive (.qa403runs.zip) another project can import.
        serial: False leaves the analyzer's serial number out."""
        body = {"runIds": run_ids, "path": self._whole(path)}
        if serial is not True:
            body["serial"] = serial
        return self.request("POST", "/api/v1/runs/export", body, timeout=300)

    def runs_in(self, path: str):
        """The runs in a runs archive, a project's export (.zip) or a project folder."""
        return self.request("POST", "/api/v1/runs/import", {"path": self._whole(path), "list": True}, timeout=120)

    def import_runs(self, path: str, run_ids: Optional[List[str]] = None):
        """Copy runs from such a source into the open project: all, or the ones named by the source's numbers."""
        body = {"path": self._whole(path)}
        if run_ids is not None:
            body["runIds"] = run_ids
        return self.request("POST", "/api/v1/runs/import", body, timeout=300)

    def set_run_name(self, run_id: str, name: str):
        """A run's own name beside its number: {name} (60 characters; empty removes it)."""
        return self.request("PUT", f"/api/v1/runs/{run_id}/name", {"name": name})

    def presets(self, measurement: Optional[str] = None):
        """Saved setups: every measurement's ({measurement: [...]}), or one measurement's list."""
        if measurement:
            return self.request("GET", f"/api/v1/presets/{measurement}")["presets"]
        return self.request("GET", "/api/v1/presets")["presets"]

    def save_preset(self, measurement: str, name: str, settings: Optional[dict] = None, limit: Optional[float] = None):
        """Save a preset: {name, settings?, limit?} (without settings: the measurement's settings in force and its
        limit)."""
        body = {"name": name}
        if settings is not None:
            body["settings"] = settings
        if limit is not None:
            body["limit"] = limit
        return self.request("PUT", f"/api/v1/presets/{measurement}", body)

    def apply_preset(self, measurement: str, name: str):
        """Apply a saved setup: {name}. Returns {changed, ignored}."""
        return self.request("POST", f"/api/v1/presets/{measurement}/apply", {"name": name})

    def delete_preset(self, measurement: str, name: str):
        """Delete one of a measurement's saved setups."""
        return self.request("DELETE", f"/api/v1/presets/{measurement}/" + urllib.parse.quote(name, safe=""))

    def trash(self):
        """The project's trash, as a list: the runs deleted, newest last."""
        return self.request("GET", "/api/v1/trash")["runs"]

    def restore_run(self, run_id: str):
        """Bring a run back from the trash."""
        return self.request("POST", f"/api/v1/trash/{run_id}/restore", {})

    def empty_trash(self):
        """Empty the trash: its runs are deleted for good."""
        return self.request("DELETE", "/api/v1/trash")

    def set_annotations(self, run_id: str, annotations: list):
        """Replace a run's notes on its graph: {annotations: [{view, x, y, text}]}."""
        return self.request("PUT", f"/api/v1/runs/{run_id}/annotations", {"annotations": annotations})

    def export_png(self, run_id=None, measurement=None, view=None, theme="light", width=None, height=None, overlays=None,
                   zoom=None, title=None, stamp=None, stimulus=None, analysis=None, fitted=None, kept=None):
        """overlays: run ids, or True for the ones on the window's graph; zoom {x0, x1, y0, y1}; stamp: True or text;
        analysis: "as measured" or "analysed again" (Level & distortion); stimulus: a DAC run's tone, fitted: its
        fitted tones as stems."""
        return self.request("POST", "/api/v1/export/png", {k: v for k, v in (
            ("runId", run_id), ("measurement", measurement), ("view", view), ("theme", theme), ("width", width), ("height", height),
            ("overlays", overlays), ("zoom", zoom), ("title", title), ("stamp", stamp), ("stimulus", stimulus),
            ("analysis", analysis), ("fitted", fitted), ("kept", kept)) if v is not None})

    def step_preview(self, run_id: str, i: int):
        """One step of a stepped sweep on file as it was recorded: its spectrum and waveform. i counts from 0."""
        return self.request("GET", f"/api/v1/runs/{run_id}/steps/{int(i)}")

    def live_record(self, seconds: float = 10.0):
        """Record the blocks that live mode analyses, one after another, to a WAV file in the project's recordings folder:
        {seconds}. pieces in the answer is the number of separate stretches in the file. To record in one piece, use
        capture()."""
        return self.request("POST", "/api/v1/live/record", {"seconds": seconds})

    def live_record_stop(self):
        """Stop the recording now (it keeps what it has)."""
        return self.request("POST", "/api/v1/live/record/stop", {})

    def capture(self, seconds: float, range: Optional[int] = None, wait: bool = False, fill: bool = False):  # noqa: A002
        """Record both inputs in one piece for `seconds` (0.5 to 600) while the analyzer only listens, to a WAV file in the
        project's recordings folder: {path, seconds, of, done, closing, why, warning, lost, lostBefore, startedAt, frames,
        rate, inputRange, job}, the same object as the state's capture. range: the input range for the recording in dBV,
        put back afterwards. wait: return only when the recording has ended. fill: also write zeros for losses that are
        only estimated from the arrival times."""
        out = self.request("POST", "/api/v1/capture", {k: v for k, v in (("seconds", seconds), ("range", range), ("fill", fill or None)) if v is not None})
        if wait:
            self.wait(out["job"])
            out = self.state()["capture"]
        return out

    def capture_stop(self):
        """End the recording of the inputs now and save what was recorded."""
        return self.request("POST", "/api/v1/capture/stop", {}, timeout=60)

    def diagnostics_bundle(self):
        """One zip of logs, settings, recent runs, the analyzer's status and calibration and versions, for someone
        helping."""
        return self.request("POST", "/api/v1/diagnostics/bundle", {}, timeout=120)

    def live_peak_reset(self):
        """Start live mode's peak hold again from the next block."""
        return self.request("POST", "/api/v1/live/peak/reset", {})

    def live_latest(self, after: int = 0):
        """The newest live result: ?after=SEQ (null when nothing newer); after a stop, the view held from it, live.stopped true."""
        return self.get("/api/v1/live/latest", after=after)["latest"]

    def live_keep(self):
        """Keep the live view (its average) as a run; after a stop, the view held from it."""
        return self.request("POST", "/api/v1/live/keep", {})

    def results(self, measurement: str, graph: bool = True):
        """The run on show for a measurement: {runId, results, verdict, ...}; results is None before any run. graph False leaves
        the graph's arrays out (the readings only)."""
        return self.get("/api/v1/results/" + measurement, **({} if graph else {"graph": 0}))

    def results_analysis(self, measurement: str, mode: str):
        """How a page built on its presentation (Level & distortion) shows its run on show: "as measured" (its stored
        results and grade) or "analysed again" (under today's analysis settings); the results as results() gives them."""
        return self.request("POST", f"/api/v1/results/{measurement}/analysis", {"mode": mode})

    def spectrum(self, measurement: str, fmin: float, fmax: float, run: Optional[str] = None,
                 stimulus: Optional[str] = None, analysis: Optional[str] = None):
        """The spectrum of the run on show between fmin and fmax Hz at full resolution (thd, noise, gen, imd); a DAC
        run's at one tone (stimulus), drawn from its raw capture; analysis: as measured or analysed again."""
        q = {"fmin": fmin, "fmax": fmax}
        for k, v in (("run", run), ("stimulus", stimulus), ("analysis", analysis)):
            if v:
                q[k] = v
        return self.request("GET", f"/api/v1/results/{measurement}/spectrum", query=q)

    def compare(self, measurement: str, runs=None, csv: bool = False, analysis=None):
        """Runs of one measurement side by side: {runs, rows: [{reading, L: [...], R: [...], deltaL, deltaR}], delta,
        analysis, analysisWords, differs}. runs: ids in column order (left out: the runs laid over the graph, then the run
        on show). analysis: "now" (the default: each run analysed as the page is set now) or "measured" (as each was made).
        csv: the table as CSV text."""
        q = {k: v for k, v in {"runs": ",".join(runs) if runs else None, "format": "csv" if csv else None, "analysis": analysis}.items() if v}
        if csv:
            return self.request("GET", f"/api/v1/compare/{measurement}", query=q, raw=True).decode("utf-8")
        return self.get(f"/api/v1/compare/{measurement}", **q)

    def save_compare(self, measurement: str, runs=None, analysis=None):
        """That table written as a CSV into the project's reports folder: {path, name, rows, runs, analysis}."""
        return self.request("POST", f"/api/v1/compare/{measurement}/save", {k: v for k, v in (("runs", list(runs) if runs else None), ("analysis", analysis)) if v})

    def readings(self, measurement: str):
        """The run on show's readings as rows of [reading, L, R], with its summary, verdict and checks."""
        return self.get(f"/api/v1/results/{measurement}/readings")

    def plot(self, measurement: Optional[str] = None, run: Optional[str] = None, view: Optional[str] = None,
             width: int = 1200, height: int = 520, theme: str = "light", out: Optional[str] = None,
             stimulus: Optional[str] = None, fitted: Optional[bool] = None) -> bytes:
        """A PNG of the run on show of a measurement, or of a run on file (run): the bytes, written to `out` when given.
        view: which of its graphs; theme: light, dark or bw; stimulus: a DAC run's tone (fitted: its fitted tones)."""
        path = f"/api/v1/runs/{run}/plot.png" if run else f"/api/v1/results/{measurement}/plot.png"
        q = {k: v for k, v in {"view": view, "width": width, "height": height, "theme": theme, "stimulus": stimulus,
                                "fitted": (1 if fitted else None)}.items() if v is not None}
        png = self.request("GET", path, query=q, raw=True, timeout=60)
        if out:
            Path(out).write_bytes(png)
        return png

    def runs(self, suspect: bool = False):
        """The project's runs; suspect: only those marked suspect (each run's `flags` says why)."""
        return self.get("/api/v1/runs", **({"suspect": 1} if suspect else {}))["runs"]

    def run_audio(self, run_id: str, out: Optional[str] = None, part: Optional[str] = None, normalise: bool = False,
                  scale: str = "volts", serial: bool = False) -> bytes:
        """A run's recording as WAV bytes (2 channels, 32-bit float, 1.0 = 1 V at the device: any gain before the inputs
        taken out), its notes in the file; out: also written there. scale "range": 1.0 for the input range's most at the
        device instead, the factor back to volts in the notes; serial: the unit's serial number in the notes, this once
        [design F10 step 1, 5]."""
        q = {k: v for k, v in (("part", part), ("normalise", 1 if normalise else None),
                               ("scale", scale if scale != "volts" else None),
                               ("serial", 1 if _serial_yes(serial) else None)) if v}
        wav = self.request("GET", f"/api/v1/runs/{run_id}/audio.wav", query=q, raw=True, timeout=120)
        if out:
            Path(out).write_bytes(wav)
        return wav

    def export_run_audio(self, run_id: str, path: Optional[str] = None, part: Optional[str] = None, normalise: bool = False,
                         scale: str = "volts", serial: bool = False):
        """Have the app write a run's recording to a WAV file, its notes in a text file beside it (the project's
        recordings folder without a path) [design F10 step 1, 5]. scale "range": 1.0 for the input range's most at the
        device; serial: the unit's serial number in the notes, this once."""
        return self.request("POST", f"/api/v1/runs/{run_id}/audio", {k: v for k, v in (
            ("path", self._whole(path)), ("part", part), ("normalise", normalise),
            ("scale", scale if scale != "volts" else None), ("serial", True if _serial_yes(serial) else None)) if v})

    def run_residual(self, run_id: str, out: Optional[str] = None) -> bytes:
        """What's left of a run, to be heard, as WAV bytes (a Level & distortion or generator run's residual, an SMPTE / DIN
        run's demodulated products); out: also written there."""
        wav = self.request("GET", f"/api/v1/runs/{run_id}/residual.wav", raw=True, timeout=120)
        if out:
            Path(out).write_bytes(wav)
        return wav

    def export_run_residual(self, run_id: str, path: Optional[str] = None):
        """Have the app write what's left of a run, to be heard, to a WAV file (the project's recordings folder without a path)."""
        return self.request("POST", f"/api/v1/runs/{run_id}/residual", {"path": self._whole(path)} if path else {})

    def run_stretch(self, run_id: str, frm_ms: float, to_ms: float):
        """A stretch of a Level & distortion, Signal generator or Noise & hum run's first block, from and to in ms: its
        own spectrum, waveform and level."""
        return self.request("GET", f"/api/v1/runs/{run_id}/stretch?from={frm_ms:g}&to={to_ms:g}")

    def tvf_testfile(self, path: Optional[str] = None):
        """Have the app write a WAV file of the frequency sweep's tones, for an outside source to play (tvf.file* settings)."""
        return self.request("POST", "/api/v1/tvf/testfile", {"path": self._whole(path)} if path else {})

    def run_csv(self, run_id: str, out: Optional[str] = None, analysis: Optional[str] = None,
                stimulus: Optional[str] = None) -> str:
        """A run's data as CSV text (details, readings, every graph point); out: also written there. analysis: "now" (as
        the window shows it, the default) or "measured" (as it was made); stimulus: a DAC run's tone, whose spectrum on
        show follows."""
        q = {k: v for k, v in (("analysis", analysis), ("stimulus", stimulus)) if v}
        text = self.request("GET", f"/api/v1/runs/{run_id}/data.csv", query=q or None,
                            raw=True, timeout=120).decode("utf-8")
        if out:
            Path(out).write_text(text, encoding="utf-8")
        return text

    def download(self, path: str, out: Optional[str] = None) -> bytes:
        """A file the app made (a report, a picture, a recording, an archive), by its path inside the projects folder or
        the open project. A relative path is taken from this script's current folder (the app's own is elsewhere)."""
        path = os.path.abspath(os.path.expanduser(str(path)))
        data = self.request("GET", "/api/v1/files", query={"path": path}, raw=True, timeout=300)
        if out:
            Path(out).write_bytes(data)
        return data

    def set_prefs(self, **prefs):
        """App preferences, e.g. set_prefs(openLastAtStart=True), set_prefs(followRuns=False), set_prefs(resultLayout="ledger")
        ("columns" or "ledger": the layout of the results on every measurement page), set_prefs(checkForRelease=False)
        (GitHub is not asked for a newer version as the window opens)."""
        return self.request("PATCH", "/api/v1/prefs", prefs)

    def forget_recent(self, path: str):
        """Take a project off the recent list (nothing on disk is touched)."""
        return self.request("DELETE", "/api/v1/projects/recent", {"path": self._whole(path)})

    def dialog(self, kind: str = "open", types: Optional[List[str]] = None, name: Optional[str] = None, start: Optional[str] = None):
        """A native dialog in the app's window (kind: folder, open, save, or project: a project folder or a project's .zip); the person at the Mac answers it."""
        return self.request("POST", "/api/v1/dialog", {k: v for k, v in (("kind", kind), ("types", types), ("name", name), ("start", start)) if v}, timeout=600)

    def run_record(self, rid: str):
        """One run: the settings it was taken with, its results, its verdict."""
        return self.get(f"/api/v1/runs/{rid}")

    def run_results(self, rid: str, graph: bool = True, analysis: Optional[str] = None):
        """A run analysed again with the current analysis settings; analysis "measured": as it was made."""
        q = {} if graph else {"graph": 0}
        if analysis:
            q["analysis"] = analysis
        return self.get(f"/api/v1/runs/{rid}/results", **q)

    def analyse_run(self, rid: str, settings: Optional[Dict[str, Dict[str, Any]]] = None, keep: bool = False,
                    graph: bool = True):
        """A run analysed again from its kept recording [design F10 step 1, 2] with its own settings (settings: analysis
        and view settings to change, {group: {key: value}}; keep: keep the result as a new run naming the run it came
        from; sent as given, the route refusing anything but true or false)."""
        return self.request("POST", f"/api/v1/runs/{rid}/analyse", {"settings": settings or {}, "keep": keep},
                            query=None if graph else {"graph": 0})

    def reveal(self, path: str):
        """Show a file the app made in the Finder: {path} (inside the data directory)."""
        return self.request("POST", "/api/v1/reveal", {"path": self._whole(path)})

    def selftest(self):
        """The window's last self-test result, or null."""
        return self.get("/api/v1/selftest")

    def selftest_report(self, report: Dict[str, Any]):
        """Post a self-test result, as the window does (python -m app --smoke): {mode, done, ok, steps, errors?, beat?,
        current?, peek?, visibility?, userAgent?}; done false is a progress report, done true (or left out) the end."""
        return self.request("POST", "/api/v1/selftest", report)

    def selftest_hold_reads(self, hold: bool):
        """The self-test's hook (refused unless the app runs its self-test): while held, a read of a run's recording
        waits before its result is shown, so the window can be watched meanwhile."""
        return self.request("POST", "/api/v1/selftest/reads", {"hold": bool(hold)})

    def quit(self):
        """Quit the app: the analyzer is left at rest, the window closes."""
        return self.request("POST", "/api/v1/quit", {})

    def uninstall_info(self):
        """What uninstalling the installed app would do, and whether it can be done now: {installed, refused, appStays,
        projectsFolder}."""
        return self.request("GET", "/api/v1/uninstall")

    def uninstall(self, confirm: str, keep_settings: bool = False):
        """Uninstall the installed app: it quits, and moves itself and what it saved for itself to the Trash. confirm is
        "Timbrescope". keep_settings: its settings, its logs and what the window saved stay. No project is touched."""
        return self.request("POST", "/api/v1/uninstall", {"confirm": confirm, "keepSettings": bool(keep_settings)})

    def quit_ask(self):
        """Whether quitting now would stop something, and the question the window puts first: {ask, question, asked}."""
        return self.request("GET", "/api/v1/quit/ask")

    def quit_answer(self, answer: str):
        """Answer the question the window puts before quitting: "quit" (quit now) or "keep" (keep running)."""
        return self.request("POST", "/api/v1/quit/answer", {"answer": answer})

    def open_run(self, rid: str, settings: Optional[str] = None):
        """Put a run on show (its page opens in the window). settings: "page" (the default) analyses it with the page's
        analysis settings; "run" first sets the page's analysis settings to the run's own, so the run shows as it was graded (refused,
        409 run_of_sequence, for a run that a test sequence's step made)."""
        return self.request("POST", f"/api/v1/runs/{rid}/open", {} if settings is None else {"settings": settings})

    def delete_run(self, rid: str):
        """Move a run and its recordings to the project's trash (it can be restored)."""
        return self.request("DELETE", f"/api/v1/runs/{rid}")

    def overlays(self, measurement: str, run_ids: List[str]):
        """Overlay earlier runs on a graph: {runIds: [...]} (at most 4)."""
        return self.request("PUT", f"/api/v1/overlays/{measurement}", {"runIds": run_ids})

    def window(self, command: str, timeout: float = 3.0, **args):
        """Ask the window to do something of its own, and hear how it then looks: window("looks"), window("theme-dark"),
        window("topic-thd"), window("zoom", x0=900, x1=1100), window("zoom-reset"), window("cursor", x=1000),
        window("pin", x=2000), window("channel", channel="R", shown=False), window("tile", tile="thdn", shown=False),
        window("fold", panel="thd:Generator"), window("dates", format="ISO"), window("layout-B"). Returns {done, reason,
        window}: window is how it looks afterwards (None when no window is open), with the cursor's and pins' readings."""
        return self.request("POST", "/api/v1/window", {"command": command, "args": args, "timeout": timeout}, timeout=timeout + 10)

    def window_front(self):
        """Bring the window to the front (back from the Dock if minimised, the app made active): {window, front};
        window is false when the app is headless."""
        return self.request("POST", "/api/v1/window/front", {})

    def view(self, page: Optional[str] = None):
        """The page the window shows; with a page, show it. With no project open: "projects" or "analyzer"."""
        if page is None:
            return self.get("/api/v1/view")
        return self.request("PUT", "/api/v1/view", {"page": page})

    def project(self):
        """The open project, or None if no project is open."""
        return self.get("/api/v1/project")["project"]

    def projects(self):
        """{folder, projects, recent, prefs}."""
        return self.get("/api/v1/projects")

    def new_project(self, name: str, location: Optional[str] = None, folder: Optional[str] = None,
                    template: Optional[str] = None, path: Optional[dict] = None, **fields):
        """Make a new project, with the default settings, and open it: {name, fields?: the Project page's settings
        (dut: none|device|jig, kind, device, model, serial, tubes, load, loadWatts, loadTol, rated, ratedUnit, ceiling, rs, operator, notes),
        path?: its wiring, {mode: Unbalanced|Balanced|Mixed, out?, in?} (if left out, the default wiring),
        location?: the project's own folder (.qa403 added), or folder?: the folder to put it in (named after the
        project), template?: a template's name}. A relative location or folder is taken from this program's working
        folder."""
        body: Dict[str, Any] = {"name": name, "fields": fields}
        if location:
            body["location"] = self._whole(location)
        if folder:
            body["folder"] = self._whole(folder)
        if template:
            body["template"] = template
        if path is not None:
            body["path"] = path
        return self.request("POST", "/api/v1/projects", body)["project"]

    def open_project(self, path: Optional[str] = None, reopen: Optional[int] = None):
        """Open a project: {path}. A relative path is taken from this program's working folder. reopen, instead of
        path: the id from reopen in GET /state."""
        return self.request("POST", "/api/v1/projects/open", {"path": self._whole(str(path or ""))} if reopen is None else {"reopen": reopen})["project"]

    def save_project_as(self, name: str = "", location: Optional[str] = None, include_runs: bool = True,
                        folder: Optional[str] = None):
        """Copy the open project and continue in the copy: {name?, location? (the copy's own folder) or folder? (the
        folder to put it in), includeRuns?: true}. A relative location or folder is taken from this program's working
        folder."""
        body: Dict[str, Any] = {"name": name, "includeRuns": include_runs}
        if location:
            body["location"] = self._whole(location)
        if folder:
            body["folder"] = self._whole(folder)
        return self.request("POST", "/api/v1/project/save-as", body)["project"]

    def delete_project(self, confirm: str):
        """Close the open project and move its folder, with everything in it, to the Trash. confirm: the project's name, as a guard."""
        return self.request("DELETE", "/api/v1/project", {"confirm": confirm})

    def delete_projects(self, projects: Dict[str, str]):
        """Move projects that aren't open to the Trash. projects: {its folder: its name}, as projects()["known"] gives them;
        the name is a guard. Returns {deleted, failed}: a project that can't be deleted is
        listed in failed, with the reason, and the others are still deleted."""
        return self.request("DELETE", "/api/v1/projects", {"projects": [{"path": self._whole(p), "confirm": n} for p, n in projects.items()]})

    def close_project(self, reopen: bool = False, project: Optional[str] = None):
        """Close the open project and show the Projects page. project: the folder of the project to close
        (project.path in GET /state). If another project is open, nothing is closed. reopen, which needs project: show the Analyzer
        page instead, with a button that opens the project again (GET /state's reopen), as the window does to
        characterise the analyzer."""
        body: Dict[str, Any] = {"reopen": True} if reopen else {}
        if project is not None:
            body["project"] = str(project)
        return self.request("POST", "/api/v1/project/close", body)

    def edit_project(self, **fields):
        """Edit the open project's fields, any of the Project page's settings: {name?, dut?, kind?, device?, model?,
        serial?, tubes?, load?, loadWatts?, loadTol?, rated?, ratedUnit?, ceiling?, rs?, operator?, notes?}."""
        return self.request("PATCH", "/api/v1/project", fields)["project"]

    def log(self, after: int = 0, everything: bool = False):
        """The project's log after entry `after`; everything: with the older entries archived beside the project."""
        return self.get("/api/v1/log", after=after, **({"all": 1} if everything else {}))["log"]

    def report(self, fmt: str = "both", run_ids: Optional[List[str]] = None, scope: Optional[str] = None,
               sections: Optional[dict] = None, theme: str = "light", title: Optional[str] = None, views=None,
               margin_db: Optional[float] = None, recipe_run: Optional[str] = None, series: Optional[str] = None,
               analysis: Optional[str] = None, tones: Optional[str] = None, stimulus=None):
        """tones: a run that played several tones (a DAC's Level & distortion) drawn at the default tone with the others
        in a table ("default"), the tone on screen ("shown", stimulus naming it) or every tone ("every").
        views: "shown" (each run's own view), "all", a list of views, or {measurement: [views]}; analysis: "now" (each
        run as the window shows it, the default) or "measured" (as it was made; a recipe run's or series' always); sections also take
        grades, contents, harmonics and combined; margin_db: how close to its limit a pass counts as marginal. The runs:
        run_ids, a scope, one recipe run (recipe_run, "q0003") or a series (series, its rounds' job, "j0004"): one of them."""
        body = {"format": fmt, "theme": theme}
        for k, v in (("runIds", run_ids), ("scope", scope), ("recipeRun", recipe_run), ("series", series), ("sections", sections),
                     ("title", title), ("views", views), ("analysis", analysis), ("tones", tones), ("stimulus", stimulus)):
            if v is not None and v != "":              # an empty list is sent: runIds [] is refused, not taken for the runs on show
                body[k] = v
        if margin_db is not None:
            body["marginDb"] = margin_db
        return self.request("POST", "/api/v1/report", body, timeout=300)

    def help(self):
        """Every help topic: {key: {title, paras}}, as the window shows them."""
        return self.get("/api/v1/help")


# -- the command line ----------------------------------------------------------------------------------------------------------
def _parse_value(v: str):
    try:
        return json.loads(v)
    except json.JSONDecodeError:
        return v


def _signal_spec(args: List[str], ap: argparse.ArgumentParser) -> dict:
    """dac-signal's description: one JSON object, or key=value pairs (values JSON where they parse, else text)."""
    if len(args) == 1 and args[0].lstrip().startswith("{"):
        try:
            spec = json.loads(args[0])
        except json.JSONDecodeError as e:
            ap.error(f"the description isn't JSON: {e}")
        if not isinstance(spec, dict):
            ap.error("the description is a JSON object: {\"kind\": \"sine\", ...}")
        return spec
    fields: Dict[str, Any] = {}
    for pair in args:
        k, eq, v = pair.partition("=")
        if not eq or not k:
            ap.error(f"{pair!r}: key=value (kind=sine rate=48000 bits=24 level=-1)")
        fields[k] = _parse_value(v)
    return fields


def _num(x) -> str:
    """A figure to 3 significant figures, never in exponent notation: -103, -60.0, 0.0200."""
    if x is None:
        return "—"
    x = float(x)
    if x == 0 or not math.isfinite(x):
        return f"{x:g}" if not math.isfinite(x) else "0"
    return f"{x:.{max(0, 2 - math.floor(math.log10(abs(x))))}f}"


def _num_up(x) -> str:
    """A top as _num says it, rounded up, as a bound is: -110.585 is -110, not -111."""
    x = float(x)
    if x == 0 or not math.isfinite(x):
        return _num(x)
    dp = max(0, 2 - math.floor(math.log10(abs(x))))
    return _num(math.ceil(x * 10 ** dp - 1e-9) / 10 ** dp)


def _shown(x, value):
    """A verdict's value for its line: the reading as shown where the verdict gives it (one figure, or "lo to hi"), else
    the value."""
    if not x or x[0] is None:
        return value
    return f"{_num(x[0])} to {_num_up(x[1])}" if len(x) > 1 else x[0]


def _row_unit(rows, name: str) -> str:
    """The unit at the end of a reading's figure (its left channel, else its right): 'dB' of '-103.0 dB', of
    '-113.9 to -110.5 dB (17 of 24 products under the noise)' and of '-78.5 dB (< -76.7 dB with what is under the
    noise)': the words after a comma or in brackets are not the figure's."""
    for row in rows or []:
        if row and row[0] == name:
            for cell in row[1:3]:
                # a dash with what it is at least ('— (not given at 8 steps: …; at least -60.4 dB)'): that figure's unit
                cell = str(cell).rsplit("at least ", 1)[-1].rstrip(")") if str(cell).startswith("—") else cell
                words = str(cell).split(",")[0].split(" (")[0].split()
                if len(words) >= 2:
                    try:
                        float(words[-1].replace("−", "-"))
                    except ValueError:
                        return words[-1]
    return ""


def _verdict_lines(v, rows) -> List[str]:
    """The readings command's verdict: the grade (PASS, MARGINAL or FAIL), then what decided it: the measurement's own
    limit, each rule read with its state, the limit curve, and each rule not read. No verdict, or one graded with the
    limits off (limitsOn false: the window, the runs list and the report show no grade for it): nothing."""
    if not v or v.get("limitsOn") is False:
        return []
    # a pass on some channels only (IMD, Crosstalk: a channel whose range straddles the limit is not graded, the
    # verdict's unsure): "PASS on L", and why the other is not graded on a line of its own (engine.partly_graded)
    unsure = v.get("unsure") or {}
    on = "".join(c for c in "LR" if c in (v.get("perChannel") or v.get("values") or {})) if v.get("pass") and unsure else ""
    off = [c for c in "LR" if c in unsure] if on else []
    out = [("FAIL" if not v.get("pass") else "MARGINAL" if v.get("marginal") else "PASS") + (f" on {on}" if off else "")]
    chans = lambda vals, unit: " (" + ", ".join(f"{c} {vals[c] if isinstance(vals[c], str) else _num(vals[c])}" for c in ("L", "R") if c in vals) + (f" {unit}" if unit else "") + ")" if vals else ""
    own = v["own"] if "own" in v else v.get("pass")        # with rules or a curve beside it, the verdict keeps its own apart
    if own is not None and v.get("limit") is not None:
        unit = _row_unit(rows, v.get("metric"))
        # an IMD read as a range (products under the noise) is said as one: its top alone is no reading (engine.imd_shown)
        shown = v.get("shown") or {}
        least = v.get("lowerBound") or {}                # only what the reading is at least (engine.imd_at_least)
        upper = v.get("upperBound") or {}                # a crosstalk bound, the worst under it: '<', whole dB rounded up
        vals = {c: "at least " + _num(y) if least.get(c) else f"< {math.ceil(float(y) - 1e-9):.0f}" if upper.get(c) else _shown(shown.get(c), y)
                for c, y in (v.get("values") or {}).items()}
        out.append(f"{v.get('metric')}, limit {_num(v['limit'])}{' ' + unit if unit else ''}: {'pass' if own else 'fail'}"
                   + (f" on {on}" if off and own else "") + chans(vals, unit))
        out += [unsure[c] for c in off]
    names = {row[0] for row in rows or [] if row}
    unread = []
    for x in v.get("more") or []:
        if x.get("state") == "not read":
            unread.append(x)
            continue
        unit = x.get("unit") or ""
        bound = ", ".join(([f"at least {_num(x['min'])}"] if x.get("min") is not None else [])
                          + ([f"at most {_num(x['max'])}"] if x.get("max") is not None else [])) + (f" {unit}" if unit else "")
        vals = {c: ("at least " + _num(y) if (x.get("least") or {}).get(c) else y) for c, y in (x.get("values") or {}).items()}
        out.append(f"{x.get('reading')}, {bound}: {x.get('state')}" + chans(vals, unit))
    cv = v.get("curve")
    if cv:
        word = "held" if cv.get("pass") is True else "broken" if cv.get("pass") is False else "not read in full"
        spans = [ch["covered"] for ch in (cv.get("channels") or {}).values() if ch.get("covered")]
        whole = all(ch.get("whole", True) for ch in (cv.get("channels") or {}).values())
        if cv.get("pass") is None and spans and not whole and cv.get("from") is not None:      # the run didn't reach the curve's ends
            word += (f": covered {_num(max(x['from'] for x in spans))} to {_num(min(x['to'] for x in spans))} Hz"
                     f" of {_num(cv['from'])} to {_num(cv['to'])} Hz")
        if cv.get("ungraded"):
            # a step inside the curve's span with no THD+N figure: named, as the window and the report name it
            from . import words as W
            word += f"{';' if ':' in word else ':'} not judged at {', '.join(W.hz(h) for h in cv['ungraded'])} (no THD+N reading there)"
        out.append(f"limit curve {cv.get('name') or ''}: {word}".replace("curve :", "curve:"))
    for x in unread:
        why = "no reading of that name in this run" if x.get("reading") not in names else "not read on the channels graded"
        out.append(f"{x.get('reading')}: not read: {why}")
    return out


CLI_EPILOG = """examples:
  python -m app.client status                         is the analyzer connected, at what rate, are the outputs on
  python -m app.client new-project "First look"       a project to save the runs in (a run needs one open)
  python -m app.client set thd.freq=1000 thd.level=-6 change settings: group.key=value, several at once
  python -m app.client hookup                         what the next run plays and what must be true of the bench
  python -m app.client confirm --by "Sam, at the bench: loopback cables on both channels"
  python -m app.client run thd --wait                 run Level & distortion and wait for it
  python -m app.client readings thd                   its readings as a table
  python -m app.client plot thd --out thd.png         its graph as a picture
  python -m app.client recipe analyzer --wait         a sequence, start to finish (it stops where a step asks something)
  python -m app.client recipe line-solid --level level=0.5v   a sequence at another of its levels

Everything prints JSON (readings prints a table). It ends 1 with {"error": {status, code, message}} when the app
refuses, when it was never started (code no_app) or isn't running now (code unreachable). The app is started with
python -m app; docs/api.md is the guide, and app.client.Client has a method for every endpoint."""


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m app.client", description="Drive the running Timbrescope app from the shell: the everyday calls of its API.",
                                 epilog=CLI_EPILOG, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True, metavar="command")
    ms = ", ".join(MEASUREMENTS)
    sub.add_parser("state", help="everything at once: analyzer, project, settings, the job, the runs")
    sub.add_parser("status", help="the analyzer: connected, rate, ranges, whether the outputs are on")
    p = sub.add_parser("connect", help="connect to the analyzer (or the simulated one)")
    p.add_argument("--demo", action="store_true", help="the simulated analyzer: no hardware needed")
    p.add_argument("--rate", type=int, help="sample rate in Hz: 48000, 96000 or 192000")
    sub.add_parser("disconnect", help="let the analyzer go: outputs off, left at rest")
    sub.add_parser("schema", help="every setting: its choices or range, unit, default, and what a change does")
    sub.add_parser("settings", help="the settings as they stand")
    p = sub.add_parser("windows", help="what each window costs at a transform length: main lobe, ENBW, error between bins, peak sidelobe level")
    p.add_argument("n", type=int, help="the transform's length in points (65536)")
    p.add_argument("--rate", type=float, help="the sample rate in Hz: widths in Hz too")
    p.add_argument("--name", help="one window (Hann, Kaiser 14 ...); left out, every one")
    p = sub.add_parser("set", help="change settings: set thd.freq=1000 thd.level=-6 path.chan=Both (refused while a test sequence "
                                  "runs, except for view settings and the project's labels; wait for the run to end)")
    p.add_argument("pairs", nargs="+", metavar="group.key=value", help="as many as wanted; the whole set is checked before any applies. Values are JSON where they parse; a text setting takes what is typed as text")
    sub.add_parser("undo", help="take back the last change of settings")
    sub.add_parser("settings-put-back", help="put back the settings from before a test sequence, if that failed when the sequence ended")
    sub.add_parser("redo", help="put back what undo took back")
    p = sub.add_parser("revert", help="one measurement's settings back to those of the run on show")
    p.add_argument("measurement", help=ms)
    p.add_argument("kind", help="run: what waits for the next run; applied: the analysis settings; all: every "
                                "change; or one setting as group.key (thd.freq)")
    p = sub.add_parser("hookup", help="what the next run plays, and the checks to be true of the bench before it does")
    p.add_argument("--recipe", metavar="ID", help="also show what each step of this sequence would play")
    p.add_argument("--level", action="append", default=[], metavar="NAME=CHOICE", help="with --recipe: the level to run at, written as for the recipe command")
    p = sub.add_parser("confirm", help="confirm the hookup (only after the person at the bench has said it is so)")
    p.add_argument("--by", required=True, help="who confirmed it, and how: saved in the project's log")
    p.add_argument("--key", required=True, help="the key the hookup command gave with the checks that were read out: refused "
                                                "if the hookup has changed since")
    sub.add_parser("revoke", help="withdraw the hookup's confirmation: nothing plays until it is confirmed again")
    sub.add_parser("outputs-off", help="silence the outputs now, whatever is playing")
    p = sub.add_parser("run", help="run a measurement once, as its page is set")
    p.add_argument("measurement", choices=list(MEASUREMENTS))
    p.add_argument("--wait", action="store_true", help="wait for it (it returns early if the job stops to ask something)")
    p.add_argument("--no-show", action="store_true", help="leave the window on the page it shows")
    p = sub.add_parser("repeat", help="run a measurement again and again until cancelled; the last pass is saved")
    p.add_argument("measurement", choices=list(MEASUREMENTS))
    p = sub.add_parser("sequence", help="run several measurements, in order, as one job")
    p.add_argument("measurements", nargs="+", choices=list(MEASUREMENTS))
    p.add_argument("--wait", action="store_true", help="wait for the job")
    p.add_argument("--no-show", action="store_true", help="leave the window on the page it shows")
    sub.add_parser("recipes", help="the sequences: built in, your own, and what is planned")
    p = sub.add_parser("recipe", help="run a sequence as one job")
    p.add_argument("id", help="the sequence's id, from recipes (analyzer, quick, line-valve, ...)")
    p.add_argument("--level", action="append", default=[], metavar="NAME=CHOICE",
                   help="a level to run it at, by its name and a choice's id or a number in its own unit (level=2v); as often as it has levels")
    p.add_argument("--wait", action="store_true", help="wait for it (it returns when a step asks something: see continue)")
    p.add_argument("--no-show", action="store_true", help="leave the window on the page it shows")
    p = sub.add_parser("recipe-import", help="read a sequence file in as one of your own")
    p.add_argument("path", help="the sequence file (.json)")
    p.add_argument("--replace", action="store_true", help="write over a sequence of yours of that name (without it, a taken name is refused)")
    p = sub.add_parser("recipe-export", help="write a sequence out as a file of its own, to post or save")
    p.add_argument("id", help="the sequence's id, from recipes")
    p.add_argument("path", help="the file to write (.json)")
    p = sub.add_parser("job", help="a job: state, progress, runs saved, what it asks while it waits")
    p.add_argument("id", help="the job's id, as run printed it (j0001)")
    p = sub.add_parser("points", help="the points of the sweep a job is running, as far as it has got")
    p.add_argument("id", help="the job's id")
    p.add_argument("--after", type=int, default=0, help="only the points after this many")
    p = sub.add_parser("wait", help="wait for a job to end, or to stop and ask something")
    p.add_argument("id", help="the job's id")
    p = sub.add_parser("cancel", help="cancel a job: it stops at the next step, the outputs silent")
    p.add_argument("id", help="the job's id")
    p = sub.add_parser("continue", help="a waiting job (a load to swap, a question): carry on, only once the person at the bench has done it")
    p.add_argument("id", help="the job's id")
    p.add_argument("--by", help="who did it, and how they said so (left out: the project's operator, else this computer's user)")
    p.add_argument("--answer", help="what the job asked to have typed (a sequence's note, a reading taken by hand)")
    p.add_argument("--choice", help="the id of the choice made, where the prompt offers choices (the job command lists "
                                    "them: check or skip at the characterisation's polarity, finish for readings by hand)")
    p.add_argument("--prompt", type=int, required=True, help="the number of the prompt answered (the job's prompt.n, as the job "
                                                             "command showed it): refused if the job asks something else now")
    p = sub.add_parser("live", help="live mode on Level & distortion or Noise & hum: live start thd, live latest, live keep, live stop")
    p.add_argument("action", choices=["start", "stop", "latest", "keep"], help="start it, stop it, the latest block's readings, save what is on show as a run")
    p.add_argument("measurement", nargs="?", choices=["thd", "noise"], help="with start: which")
    p = sub.add_parser("capture", help="record both inputs in one piece to a WAV file while the analyzer only listens")
    p.add_argument("seconds", type=float, help="how long: 0.5 to 600 s")
    p.add_argument("--range", type=int, help="input range for the recording in dBV: 0, 6, 12, 18, 24, 30, 36 or 42 (default: the current range)")
    p.add_argument("--fill", action="store_true", help="also write zeros for losses that are only estimated from the arrival times")
    p.add_argument("--wait", action="store_true", help="wait for it to end")
    sub.add_parser("capture-stop", help="end the recording now and save what was recorded")
    p = sub.add_parser("results", help="the run on show: every reading (without the graph's arrays unless --graph)")
    p.add_argument("measurement", help=ms)
    p.add_argument("--graph", action="store_true", help="include the graph's arrays")
    p = sub.add_parser("readings", help="the run on show as a table: reading, left, right")
    p.add_argument("measurement", help=ms)
    p = sub.add_parser("run-results", help="a run on file, analysed with the settings as they stand")
    p.add_argument("run", help="the run's id (r0001)")
    p = sub.add_parser("run-analyse", help="a run on file recalculated from its recording with its own settings, nothing played")
    p.add_argument("run", help="the run's id (r0001)")
    p.add_argument("--set", action="append", default=[], metavar="GROUP.KEY=VALUE",
                   help="an analysis or view setting to read it with instead of its own (thd.win=Hann); repeat for more")
    p.add_argument("--keep", action="store_true", help="save the result as a new run naming the run it came from")
    p = sub.add_parser("plot", help="save a PNG of the run on show, or of a run on file")
    p.add_argument("measurement", nargs="?", help="the run on show of this measurement; or give --run")
    p.add_argument("--run", help="a run on file by its id")
    p.add_argument("--view", help="which of the measurement's graphs (spectrum, waveform, gain, phase, ...; the page's label, Spectrum, is taken too): the page's own unless given")
    p.add_argument("--out", required=True, help="the file to write")
    p.add_argument("--theme", default="light", choices=["light", "dark", "bw"], help="light, dark, or black and white")
    sub.add_parser("runs", help="the open project's runs, oldest first")
    p = sub.add_parser("open", help="put a run on file on show (its page comes up in the window)")
    p.add_argument("run", help="the run's id")
    p = sub.add_parser("view", help="the page the window shows; with --page, show that one")
    p.add_argument("--page", help=ms + ", project, recipes, analyzer or signal")
    p = sub.add_parser("window", help="ask the window for something of its own, and print how it then looks: window looks, window theme-dark, window zoom x0=900 x1=1100, window cursor x=1000")
    p.add_argument("command", help="looks, a menu command, topic-KEY, zoom, cursor, pin, channel, tile, fold, dates, sort ... (docs/api.md lists them)")
    p.add_argument("args", nargs="*", metavar="key=value", help="what the command takes")
    sub.add_parser("front", help="bring the app's window to the front (back from the Dock if it was minimised)")
    p = sub.add_parser("report", help="a report of the project's runs: a PDF, a CSV of every reading, or both")
    p.add_argument("format", nargs="?", default="both", choices=["pdf", "csv", "both"])
    p = sub.add_parser("log", help="the open project's log")
    p.add_argument("--after", type=int, default=0, help="only the entries after this number")
    sub.add_parser("projects", help="the projects folder, the recent list, the preferences")
    sub.add_parser("project", help="the open project")
    p = sub.add_parser("new-project", help="make a project and open it")
    p.add_argument("name", help="the project's name: its folder is Name.qa403")
    p.add_argument("--location", help="the folder to make it in, as Name.qa403 (the projects folder unless given)")
    p = sub.add_parser("open-project", help="open a project folder")
    p.add_argument("path", help="the project's folder (Name.qa403)")
    sub.add_parser("close-project", help="close the open project and show the Projects page")
    sub.add_parser("selftest", help="the window's last self-test: its steps and how each ended")
    sub.add_parser("quit", help="quit the app (the analyzer is left at rest)")
    # the DAC [design 12.6]: a DAC fed digital codes, from the computer's audio output or from test files played at
    # the bench
    sub.add_parser("audio-devices", help="the computer's audio output devices and what each offers (the simulated DACs in demo mode)")
    sub.add_parser("dac", help="the DAC as set up: device, format, the last DAC check's path checks, L1, L2, the clock offset")
    p = sub.add_parser("dac-check", help="run the DAC check (path checks, L1 and L2, the clock): needs the DAC hookup confirmed")
    p.add_argument("--wait", action="store_true", help="wait for it (it returns early if the job stops to ask something)")
    p.add_argument("--no-show", action="store_true", help="leave the window on the page it shows")
    sub.add_parser("dac-release", help="give the held audio device back, its settings as they were found")
    p = sub.add_parser("dac-dismiss", help="dismiss the restore records an earlier session left for devices not attached (dac's restorePending)")
    p.add_argument("--device", metavar="ID", help="the one device whose record to dismiss (its deviceId); left out, every one")
    p = sub.add_parser("dac-testfiles", help="write the test files of DAC measurements, and their manifest, for a player at the bench")
    p.add_argument("--path", help="the folder to write them into (the project's recordings folder unless given)")
    p.add_argument("--measurement", action="append", default=None, metavar="M",
                   help="a DAC measurement whose files to write (dac, nmod, oob, lowlevel, jtest, impulse, thd, noise, "
                        "tvf, tvl, xtalk, imd, trend); can be repeated. Default: dac")
    p = sub.add_parser("dac-signal", help="a signal description read as sent, no hardware: dac-signal kind=sine rate=48000 bits=24 level=-1")
    p.add_argument("spec", nargs="+", metavar="key=value",
                   help="the description's fields (kind, rate, bits, level, freq, channels, dither, zero, seed, params; "
                        "values are JSON where they parse), or the whole description as one JSON object")
    p = sub.add_parser("characterise", help="characterise the analyzer for DAC work (its own hookup confirmed with --confirm): a job that stops to have the bench rewired")
    p.add_argument("--by", help="who started it, for the log")
    p.add_argument("--step", action="append", default=None, metavar="KEY",
                   help="a step to run (shorted, loopback, rate-wait, swap, polarity: characterisation lists them); as "
                        "often as wanted; left out: those marked default")
    p.add_argument("--baseline", choices=["unbalanced", "balanced"],
                   help="also save the analyzer's baseline for analogue readings, for this wiring, in the same job")
    p.add_argument("--wiring", choices=["unbalanced", "balanced"],
                   help="the inputs the DAC characterisation is for, each step cabled for them (left out: unbalanced)")
    p.add_argument("--check384", action="store_true",
                   help="also read the 384 kHz check with nothing playing on the shorted inputs (left out: not read); "
                        "every part is read at 48, 96 and 192 kHz in the one job")
    p.add_argument("--confirm", action="store_true",
                   help="confirm the characterisation's own hookup (always needed): with --key, the key read out to the "
                        "person at the bench earlier (sheet.levels in the characterisation); without it, its checks are shown "
                        "here and a typed yes confirms them. Nothing is ever ticked unseen")
    p.add_argument("--key", help="with --confirm: the hookup's key as it was read out (one changed since is refused)")
    p.add_argument("--level", type=float, default=None, choices=[0.0, 10.0, 16.5],
                   help="with --confirm: what the run may play up to, dBV (0 left out)")
    sub.add_parser("characterisation", help="the analyzer's characterisation saved for this unit, rate and input wiring, and its steps")
    a = ap.parse_args(argv)
    if a.cmd == "live" and a.action == "start" and not a.measurement:
        ap.error("live start needs the measurement: thd or noise")
    if a.cmd == "plot" and not a.measurement and not a.run:
        ap.error("plot needs a measurement (the run on show) or --run")
    spec = _signal_spec(a.spec, ap) if a.cmd == "dac-signal" else None      # a bad description is said before anything is sent
    try:
        c = Client()
        if a.cmd in ("set", "window"):
            groups: Dict[str, Dict[str, Any]] = {}
            flat: Dict[str, Any] = {}
            for pair in (a.pairs if a.cmd == "set" else a.args):
                k, eq, v = pair.partition("=")
                g, dot, key = k.partition(".")
                if not eq or (a.cmd == "set" and not (dot and key)):
                    ap.error(f"{pair!r}: " + ("group.key=value" if a.cmd == "set" else "key=value"))
                val = _parse_value(v)
                if a.cmd == "set" and getattr(ST.SCHEMA.get(g, {}).get(key), "type", None) == "text" and not isinstance(val, str):
                    val = v                            # a text setting takes what was typed as text: model 300, operator 1e3
                groups.setdefault(g, {})[key] = val
                flat[k] = val
            out = c.set(**groups) if a.cmd == "set" else c.window(a.command, **flat)
        elif a.cmd == "connect":
            out = c.connect(demo=True if a.demo else None, rate=a.rate)
        elif a.cmd == "confirm":
            out = c.confirm_hookup(a.by, key=a.key)
        elif a.cmd == "run":
            out = c.run(a.measurement, wait=a.wait, show=False if a.no_show else None)
        elif a.cmd == "repeat":
            out = c.repeat(a.measurement)
        elif a.cmd == "sequence":
            out = c.sequence(a.measurements, wait=a.wait, show=False if a.no_show else None)
        elif a.cmd in ("recipe", "hookup"):
            levels = {}
            for pair in a.level:
                k, eq, v = pair.partition("=")
                if not eq or not k:
                    ap.error(f"--level {pair!r}: NAME=CHOICE")
                levels[k] = v
            out = (c.hookup(a.recipe, levels or None) if a.cmd == "hookup" else
                   c.run_recipe(a.id, wait=a.wait, show=False if a.no_show else None, levels=levels or None))
        elif a.cmd == "recipe-import":
            out = c.import_recipe(a.path, if_exists="replace" if a.replace else "refuse")
        elif a.cmd == "recipe-export":
            out = c.export_recipe(a.id, a.path)
        elif a.cmd == "continue":
            out = c.continue_job(a.id, a.by, a.answer, a.prompt, a.choice)
        elif a.cmd == "points":
            out = c.job_points(a.id, after=a.after)
        elif a.cmd in ("job", "wait", "cancel"):
            out = {"job": c.job, "wait": c.wait, "cancel": c.cancel}[a.cmd](a.id)
        elif a.cmd == "live":
            out = {"start": lambda: c.live_start(a.measurement), "stop": c.live_stop, "latest": c.live_latest,
                   "keep": c.live_keep}[a.action]()
        elif a.cmd == "capture":
            out = c.capture(a.seconds, range=a.range, wait=a.wait, fill=a.fill)
        elif a.cmd == "results":
            out = c.results(a.measurement, graph=a.graph)
        elif a.cmd == "readings":
            r = c.readings(a.measurement)
            if r.get("runId") is None:                 # nothing to print: say so, and end 1
                print(f"{r.get('measurement', a.measurement)}: no run on show. Run it first (run {a.measurement} --wait), or open a run of it.")
                return 1
            width = max([len(x[0]) for x in r["rows"]] + [8])
            print(f"{r['measurement']} {r['runId']}: {r['summary']}")
            for row in r["rows"]:
                print(f"  {row[0]:<{width}}  {row[1]:>16}  {row[2]:>16}")
            lines = _verdict_lines(r["verdict"], r["rows"])
            for line in lines:
                print("  " + line)
            if lines:                                  # (what the verdict was graded against: the one rule for a verdict)
                print("  " + ("Graded against today's limits (a regrade, not saved)" if r.get("gradedNow") else
                              "Recalculated: graded against today's limits" if r.get("analysis") == "analysed again" else
                              "The verdict saved with the run"))
            for chk in r["checks"]:
                print(f"  [{chk['level']}] {chk['text']}")
            return 0
        elif a.cmd == "run-results":
            out = c.run_results(a.run, graph=False)
        elif a.cmd == "run-analyse":
            changes: Dict[str, Dict[str, Any]] = {}
            for pair in a.set:
                k, eq, v = pair.partition("=")
                g, dot, key = k.partition(".")
                if not (eq and dot and g and key):
                    ap.error(f"{pair!r}: group.key=value")
                changes.setdefault(g, {})[key] = _parse_value(v)
            out = c.analyse_run(a.run, changes, keep=a.keep, graph=False)
        elif a.cmd == "plot":
            c.plot(a.measurement, run=a.run, view=a.view, out=a.out, theme=a.theme)
            out = {"saved": a.out}
        elif a.cmd == "open":
            out = c.open_run(a.run)
        elif a.cmd == "view":
            out = c.view(a.page)
        elif a.cmd == "revert":
            out = c.revert(a.measurement, group=a.kind.split(".", 1)[0], key=a.kind.split(".", 1)[1]) if "." in a.kind else c.revert(a.measurement, a.kind)
        elif a.cmd == "report":
            out = c.report(a.format)
        elif a.cmd == "log":
            out = c.log(a.after)
        elif a.cmd == "new-project":
            out = c.new_project(a.name, folder=a.location)       # --location is the folder to make it in, as its help says
        elif a.cmd == "open-project":
            out = c.open_project(a.path)
        elif a.cmd == "dac-check":
            out = c.dac_check(show=False if a.no_show else None, wait=a.wait)
        elif a.cmd == "dac-dismiss":
            out = c.dac_dismiss(a.device)
        elif a.cmd == "dac-testfiles":
            out = c.dac_testfiles(a.path, a.measurement)
        elif a.cmd == "dac-signal":
            out = c.dac_signal(spec)
        elif a.cmd == "characterise":
            conf = None
            if a.confirm:
                # never ticked unseen: the key the person was shown earlier (--key: one changed since
                # is refused by the app), or the checks shown here and a typed yes at this terminal
                lv = 0.0 if a.level is None else a.level
                sheet = c.characterisation().get("sheet") or {}
                hk = next((x["hookup"] for x in sheet.get("levels") or [] if x.get("dbv") == lv), None)
                if hk is None:
                    raise ClientError(409, "not_connected", "No characterisation sheet: is the analyzer connected?")
                if a.key:
                    conf = {"key": a.key, "checks": [True] * len(hk["checks"])}
                elif sys.stdin is not None and sys.stdin.isatty():
                    print("The characterisation's hookup (key " + hk["key"] + "), for the person at the bench:", file=sys.stderr)
                    for i, t in enumerate(hk["checks"], 1):
                        print(f"  {i}. {t}", file=sys.stderr)
                    if input("Type yes once each of these holds: ").strip().lower() != "yes":
                        raise ClientError(400, "not_confirmed", "Not confirmed: nothing was started.")
                    conf = {"key": hk["key"], "checks": [True] * len(hk["checks"])}
                else:
                    raise ClientError(400, "not_confirmed", "--confirm needs --key KEY (the key read out to the person at "
                                                            "the bench, from characterisation) or a terminal to answer at: "
                                                            "nothing is ticked unseen, and nothing was started.")
            out = c.characterise(by=a.by, steps=a.step, baseline=a.baseline, confirm=conf, level=a.level,
                                 check384=True if a.check384 else None, wiring=a.wiring)
        elif a.cmd == "windows":
            out = c.windows(a.n, rate=a.rate, name=a.name)
        else:
            out = getattr(c, {"state": "state", "status": "status", "disconnect": "disconnect", "schema": "schema",
                              "settings": "settings", "revoke": "revoke_hookup", "runs": "runs",
                              "projects": "projects", "project": "project", "close-project": "close_project",
                              "selftest": "selftest", "quit": "quit", "undo": "undo", "redo": "redo", "settings-put-back": "put_settings_back", "recipes": "recipes",
                              "outputs-off": "outputs_off", "capture-stop": "capture_stop", "front": "window_front", "audio-devices": "audio_devices",
                              "dac": "dac", "dac-release": "dac_release", "characterisation": "characterisation"}[a.cmd])()
    except ClientError as e:
        print(json.dumps({"error": {"status": e.status, "code": e.code, "message": e.message}}, indent=1))
        return 1
    print(json.dumps(out, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
