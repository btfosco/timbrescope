"""The app's one controller: it owns the analyzer, the settings, the session and its runs, the run on show for each
measurement, the job running (a measurement or a sequence), Bench live mode, and the hookup confirmation.

The window and the HTTP API both drive the app through these methods, so anything one can do the other can. Every
method returns JSON-able data or raises ApiError (an HTTP status, a stable code, a message to show). State changes bump
a revision number; state(after=rev, timeout) waits for the next change, so a client can follow along cheaply.

Safety, on top of the engine's (qa403.analyzer, qa403.live): nothing plays unless the hookup has been confirmed for the
current wiring, channels and device; nothing plays above CEILING_DBV at the device; the output is disarmed after
every job and whenever live mode stops; any error leaves the outputs silent."""
from __future__ import annotations

import collections
import contextlib
import copy
import dataclasses
import datetime as _dt
import errno
import functools
import inspect
import json
import math
import os
import shutil
import sys
import re
import stat as _stat
import threading
import time
import traceback
import types
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple

import numpy as np

from qa403 import QA403, AnalyzerBusy, AnalyzerNotFound, QA403Error, Unplugged
from qa403.errors import NotArmed, OtherUnit
from qa403 import protocol as P
from qa403.dut import DEMO_DEVICES as DEMO_DEVICE_PRESETS, demo_fake_kwargs
from qa403 import measure as M
from qa403.fake import FakeAnalyzer, LoudspeakerDriver
from qa403.sweep import LOOPBACK_DELAY_FRAMES

from . import APP_VERSION, CONFIG_DIR, app_build
from . import baseline as BL
from . import canned
from . import terms as TM
from . import engine as E
from . import headline as HL
from . import hookupdraw as HD
from . import jsonin
from . import levels as LV
from . import limits as LM
from . import present as PR
from . import reads as RD
from . import recipes as RC
from . import settings as ST
from . import words as W
from .store import NESTED_WORDS, ProjectExists, ProjectInUse, Session, SessionUnreadable, Store, project_folder_name, read_taken


ANALYSIS_EXTRAS = ("userWeighting", "frCorrection", "speaker")     # kept in the settings beside the groups, and applied to a run analysed again
# What earlier versions offered as "What it is" that is no recipe now (the headphone amplifier before it was two, the phono
# stages before they were named valve and solid-state): forgotten when a project is opened, as before
RETIRED_KINDS = ("headphone", "phono-mm", "phono-mc")
IMPORT_MAX = 1_000_000          # a recipe file bigger than this isn't one


def _wiring_of(settings: dict) -> str:
    w = ST.wiring(settings["path"])
    return f"{w['out']} out, {w['in']} in"


# The words of a route that plays to a device of this computer's, when it can't (_dac_device_missing)
AUDIO_FAILED_WORDS = ("This computer's audio devices can't be reached ({why}), so the program can't play to a device "
                      "itself: nothing was played. Manual playback (Playback mode) still works.")
CHOOSE_DEVICE_WORDS = "Choose the playback device: under Signal source, choose the output the DAC is on."
NOT_ATTACHED_WORDS = ("The playback device chosen is not attached: plug it in, or choose the output the DAC is on under "
                      "Signal source.")


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, **extra):
        super().__init__(message)
        self.status, self.code, self.message, self.extra = status, code, message, extra

    def public(self) -> dict:
        return dict({"code": self.code, "message": self.message}, **self.extra)


def _now() -> str:
    return _dt.datetime.now().isoformat(timespec="seconds")


def _bad_recipe(e: "RC.RecipeError", where: str = "") -> ApiError:
    """A recipe the check refuses, as the API answers it: 400 bad_recipe with the step at fault (counting from 0, as the
    check's problem does; null when it isn't one step's) and the field; `where` (a file's name) said before it."""
    return ApiError(400, "bad_recipe", f"{where}: {e}" if where else str(e), step=e.step, field=e.field)


def picture_tag(stim: Optional[dict], mode: Optional[str]) -> str:
    """What a picture's or a CSV's file name carries beside the run and view, so no export overwrites another: the
    tone's stable part (its level beside it), the fitted tones, what the run kept, and a run shown analysed again."""
    bits = []
    if stim and stim.get("id") is not None:
        bits.append(re.sub(r"[^0-9A-Za-z.+-]+", "-", str(stim["id"])).strip("-") + "_"
                    + re.sub(r"[^0-9A-Za-z.+-]+", "", str(stim["name"]).replace("\u2212", "-")))
        if stim.get("fitted"):
            bits.append("fitted")
        if stim.get("kept"):
            bits.append("kept")
    if mode == "analysed again":
        bits.append("analysed-again")
    return "".join("_" + b for b in bits)


_NOTHING = object()                                    # (a kept read's result that isn't there)
_REQUEST = threading.local()                           # (the request's own form: the window's ?wait=0, Controller.at_once)


class _Unread(Exception):
    """A run's recording that can't be read (its words say which and why), as an analysis again meets it."""


class Shown(dict):
    """The results on show, by measurement, with a count beside each that goes up whenever they are replaced or set
    aside to be analysed again (a first analysis, filling an empty place, doesn't count: the run's own id says that).
    The state carries the counts (stamps), so whoever shows the results knows to fetch them again, whatever the cause:
    a setting, a curve, a calibration, something a script changed."""

    def __init__(self, stamps: Dict[str, int], keys):
        super().__init__({k: None for k in keys})
        self.stamps = stamps
        for k in keys:
            stamps[k] = stamps.get(k, 0) + 1

    def __setitem__(self, k, v):
        if v is None or self.get(k) is not None:
            self.stamps[k] = self.stamps.get(k, 0) + 1
        super().__setitem__(k, v)


class Job:
    def __init__(self, jid: str, kind: str, measurements: List[str]):
        self.id, self.kind, self.measurements = jid, kind, measurements
        self.state = "running"
        self.created = _now()
        self.finished: Optional[str] = None
        self.cancel = threading.Event()
        self.cancel_why: Optional[str] = None          # why it was cancelled, when something other than a Stop did it (the app quitting)
        self.done = threading.Event()
        self.resume = threading.Event()               # Continue, after the person did what the prompt asked
        self.prompt: Optional[dict] = None             # while state is "waiting": {text, n, ...}
        self.prompt_n = 0                              # the prompts shown so far: each has its number (prompt.n), and a Continue names the one it answers
        self.asked = False                             # a prompt was shown: the bench may no longer match the hookup
        self.asked_step = None                         # what the last prompt asked for (a load, the series resistors...)
        self.hookup_key: Optional[str] = None          # the hookup confirmed when it started: playing again needs it
        self.step = {"measurement": None, "index": 0, "of": len(measurements), "k": 0, "n": 1, "message": "Starting"}
        self.capture: Optional[Tuple[float, float]] = None       # a block streaming now: (when it started, how long it should take)
        self.run_ids: List[str] = []
        self.results: List[dict] = []
        self.error: Optional[str] = None
        self.thread: Optional[threading.Thread] = None
        self.show = False                              # the window goes to each measurement as it starts
        # The points of the sweep now running, as they are measured (engine.Ctx.point), and which series they are:
        # the count goes up with every new measurement of the job, pass of a repeat and value of a nested sweep.
        self.points: List[dict] = []
        self.series = 0
        self.points_of: Optional[str] = None
        self.x_unit: Optional[str] = None
        self.cycle = 0                                 # a repeat job: passes finished so far
        self.recipe: Optional[dict] = None             # a recipe job: the recipe as it stood when it started
        self.answer: Optional[str] = None              # what the person typed with the last Continue
        self.choice: Optional[str] = None              # the choice they made with it, where the prompt offered choices
        self.last_prompt: Optional[dict] = None        # the last prompt shown (job.prompt goes once it is answered)
        self.own_hookup = False                        # the characterisation: its own hookup confirmed on its sheet
        self.char_baseline: Optional[str] = None       # ... and the baseline it reads too (its wiring), or None
        self.char_base_kept: Optional[dict] = None     # ... kept: {wiring, rate, flags}
        self.char_settings: Optional[dict] = None      # ... the settings it started with, taken under the start's lock
        self.char_unit: Tuple[bool, str] = (False, "") # ... the analyzer that owns it: (demo, serial)
        self.char_plays = False                        # ... a part of it plays from the analyzer's outputs
        self.char_stored: List[str] = []              # ... the parts that reached storage
        self.char_unsaved = False                      # ... a part that couldn't be kept stopped it
        self.char_level: Optional[float] = None        # ... the level chosen on its sheet (its own hookup), dBV
        self.answers: Dict[str, str] = {}              # a recipe's typed answers so far, by what was asked for
        self.note: Optional[str] = None                # how a recipe ended, when not at its last step
        self.recipe_run: Optional[str] = None          # the id the recipe's run is kept under in the project
        self.passes: Optional[List[dict]] = None       # a recipe run at every level in turn: the recipe bound to each round's entry, in order
        self.pass_index = 0                            # which round is running (0 for a single run)
        self.every: Optional[str] = None               # the level the rounds go through
        self.plan: Optional[List[Tuple[int, int]]] = None      # a recipe's steps as they run: (round, step), in order
        self.round_steps: Dict[int, List[int]] = {}    # the steps each round runs, in the order it runs them
        self.once_in: Dict[int, int] = {}              # a step that doesn't follow the level: the round it runs in, once
        self.after: List[int] = []                     # those of them that change the bench: run once at the end of the last round
        # those of them whose analysis settings follow the level (a noise step's SNR reference): recorded once, in the
        # round once_in says, and in every other round that recording analysed with the round's own settings (R3's
        # second pass, (a)); recorded: {step: [{run, round, nest}]}, the recording's runs (one per value of a nested sweep)
        self.refer: set = set()
        self.recorded: Dict[int, List[dict]] = {}
        self.unreferred: set = set()                   # (round, step): its recording was never made, so nothing to refer
        self.setup_shown = False                       # a series: the recipe's first step's ask (its setup) was shown
        self.restore_due: Optional[dict] = None        # the step before left the bench changed: put back before the next step that can run
        self.skipped: List[dict] = []                  # entries left out, coming to the same level as one before: [{entry, same}]
        self.couldnt: Dict[Tuple[int, int], str] = {}  # (round, step): a step that couldn't run, and why (the rest went on)
        self.stopped_passes: set = set()               # rounds (0 for a single run) that stopped at a failed step, as the recipe says
        self.stopped_at: Dict[int, int] = {}           # round: the step it stopped at
        self.stop_once: Optional[int] = None           # a step that doesn't follow the level failed and stopped there: every round stops there
        self.stop_why: Optional[str] = None            # that step couldn't be graded (the input clipped, no signal): why, for the note
        self.entries: List[dict] = []                  # the recipe runs this job kept, as kept in the project (a series' marks settled at its end)
        self.series_note: Optional[str] = None         # how the series went, where there is more to say than each round's own
        self.final_note: Optional[str] = None          # a single run that reached its end: its note (where it stopped, the steps that couldn't run)
        # a step changed the bench and left it so ({text, kind, load}: load, the one a put-back puts on): put back before the
        # next step that runs, in its round, the next or after the rounds (final pass, L1)
        self.bench_off: Optional[dict] = None
        # the load on the bench by the job's own record (ohms, 0 for none): the Project page's when it started, then each a
        # stop asked for (a step's load connected or taken off, the first put back) and Output impedance's second load while
        # it is on; a stop that swaps or takes off a load names this one, never the page's when they differ (L2). bench_by:
        # the measurement whose own stop put it on ("zout"), else None
        self.bench_load: Optional[float] = None
        self.bench_by: Optional[str] = None
        self.after_grouped = False                     # a series: the steps after the last round grouped from the load on (L2)
        self.checked: Optional[tuple] = None           # (the recipe checked, the settings) the check before it started worked from
        # (round, step): a step run once that a stopped round moved into this round, where it no longer fits as the check
        # before the run worked it out: kept as couldn't run there, with why, nothing asked or played (_stopped_before)
        self.moved_unfit: Dict[Tuple[int, int], str] = {}
        self.pass_started: Optional[str] = None        # when the round now running began (a single run: when the job did)
        self.kept: List[dict] = []                     # the recipe runs this job kept, in order: {id, state, passed, failed, level}
        self.session = None                            # the project the job runs in: its records go there, whatever is open later
        # what the step taken up last changed on the bench, still to be put back: {step, after, ask}, the recipe's next step
        # (askAfterPrevious) and its ask, shown before anything else runs (_recipe_step_setup)
        self.owed: Optional[dict] = None
        self.step_meta: dict = {}                      # what the step now running set up that its run says (_recipe_step_setup)
        # the step now running leaves its limit to the project, whose noise limit is the other quantity: a level in dBV
        # where the step grades the S/N, or an S/N floor where it grades the level (_recipe_step_setup): not graded
        self.limit_unfit = False
        # Show limits (limits.on) as it was when the run started: a step that leaves its limit to the project is graded
        # against the project's limits only while they were shown
        self.limits_on0 = False
        # the device's gain as the job's steps read it, in the order they read it: {load, hz, gain} (ohms, 0 for none; the
        # frequency read at; dB, the channel with more), a probe's reading kept whether or not its level could be reached
        # (_gain_so_far)
        self.gains: List[dict] = []
        # a step's note held back until the step has found its level (_recipe_step_setup, asked by Ctx.ready): {text, info, note}
        self.note_due: Optional[dict] = None
        # a recipe's steps' own settings of the groups that hold a level token, as written: {step: {group: settings}}
        self.level_tokens: Dict[int, Dict[str, dict]] = {}
        # what the check before the run worked out each step plays, {(round, step): {plays, by}} (Controller._plays_as;
        # by: the step the check had leave each of those as it was, (round, step, its name), or None), for the walk
        # `expect_key` (the plan as the check took it, without what the run skipped); the saved setups as that check read
        # them; and the settings the person changed on the pages while the recipe ran, (group, key): the run works each
        # step out again and keeps one that would play otherwise as couldn't run (the follow-up pass, N1)
        self.expect: Dict[Tuple[int, int], dict] = {}
        self.expect_key: Optional[tuple] = None
        # the load on the bench as the last load stop named it: {load, on_it {(round, step)}, top (the most power those
        # steps reach, W, of those whose power is known, or None), hard (one of them drives the device to its limit),
        # unknown (one of them has a power not known before it plays)}, or
        # None (the load the run started on, or none): a step the plan now runs into it that the stop didn't name, with
        # more power or a clipping search, has the load asked for again first (the follow-up pass, N4 and N5)
        self.load_named: Optional[dict] = None
        # the rating the Project page gave each load as a step of the run took it off (W by ohms, 0 for none): one typed
        # by hand during the run is the load's own from then on, when a step connects it again (_step_load_rating)
        self.load_ratings: Dict[float, float] = {}
        self.presets_seen: Optional[dict] = None
        self.page_edits: set = set()
        # of those, the ones changed since the step now running had its settings set (its note, asked after that, or a
        # change through the API before the run took its copy of the page), None before they are: said so where the step
        # then plays otherwise
        self.set_edits: Optional[set] = None
        # a DAC measurement playing to an audio device [design 12.6]: the held stream it plays on, and its playback as
        # last read ({device, seconds, underruns}), kept once the stream is no longer the job's
        self.dac_stream = None
        self.dac_player = None                         # the player of the test files the program plays (app.dacplayer)
        # [design 4.3]: the parts a test-file run left out unheard, with every play's timings, where the run ended
        # without a result to carry them (a failed run, a recipe's step that couldn't run): {measurement, step?, leftOut}
        self.left_out: List[dict] = []
        self.playback: Optional[dict] = None
        self.dac_switched: Optional[dict] = None       # the analyzer switched to the DAC capture rate for it [design 7.1]: {fromHz, toHz}

    def _playback(self) -> Optional[dict]:
        """The playback's state while a DAC measurement plays to a device [design 12.6]: the device, the seconds played
        and the underruns, from the stream's own status; the last read once it no longer plays."""
        st = self.dac_stream
        if st is not None:
            try:
                s = st.status()
                req = getattr(st, "req", None)
                rate = float(getattr(req, "device_rate", 0) or 0)
                dev = getattr(st, "device", None)
                self.playback = {"device": getattr(dev, "name", None) or getattr(dev, "id", None),
                                 "seconds": round(s.frames_played / rate, 1) if rate > 0 else None,
                                 "underruns": int(s.underruns)}
            except Exception:                          # noqa: BLE001  a stream closed under it: the last reading stands
                pass
        return self.playback

    def in_series(self) -> bool:
        """A recipe run at every level in turn (even one whose entries all came to the same level: a single round)."""
        return self.kind == "recipe" and self.every is not None and bool(self.passes)

    def pass_rows(self) -> List[dict]:
        """The results of the round now running (a recipe run at every level keeps every round's rows in `results`)."""
        return [r for r in self.results if r.get("pass", 0) == self.pass_index]

    def public(self) -> dict:
        progress = dict(self.step, points=len(self.points), series=self.series)
        if self.capture is not None:                 # how far into the block being recorded: "38 s of 90 s"
            at, of = self.capture
            progress["capture"] = {"s": round(min(time.monotonic() - at, of), 1), "of": round(of, 1)}
        playback = self._playback()
        if playback is not None:
            progress["playback"] = dict(playback)
        if self.recipe is not None and self.step.get("measurement") is not None:
            # a recipe's step: what the progress line names (the window words it: "Line stage, round 2 of 3 at 0.3 V · step
            # 2 of 9 · Frequency response"); index and of above are the step's place in the recipe
            steps = self.recipe["steps"]
            i = int(self.step.get("index") or 0)
            series = self.in_series()
            progress["recipe"] = {"name": self.recipe["name"], "stepName": steps[i]["name"] if 0 <= i < len(steps) else "",
                                  "round": self.pass_index if series else None, "rounds": len(self.passes) if series else None,
                                  "level": (self.recipe.get("levelText") or {}).get(self.every, "") if series else None}
        out = {"id": self.id, "kind": self.kind, "measurements": self.measurements, "state": self.state, "cycle": self.cycle,
               "created": self.created, "finished": self.finished, "progress": progress,
               "runIds": list(self.run_ids), "results": list(self.results), "error": self.error, "prompt": self.prompt}
        if self.recipe is not None:
            # the note: how the series went (entries left out, rounds with steps that couldn't run: each round's own reason
            # is on its kept run), else how this round or run ended when not at its last step
            out["recipe"] = {"id": self.recipe["id"], "name": self.recipe["name"], "run": self.recipe_run, "note": self.series_note or self.final_note or self.note,
                             "before": self.recipe.get("before") or None,
                             "steps": [dict({"name": st["name"], "meas": st["meas"], "load": st["load"]},
                                            **({"off": True} if st.get("off") else {}))      # its switch off: it doesn't run
                                       for st in self.recipe["steps"]]}
            if self.recipe.get("levels"):              # only a recipe that offers levels: the ones it runs at, in words
                out["recipe"]["levels"] = dict(self.recipe.get("levelText") or {})
            if self.in_series():                       # a run at every level in turn: which round this is
                out["series"] = {"level": self.every, "index": self.pass_index, "of": len(self.passes),
                                 "entries": [(p.get("levelText") or {}).get(self.every) or "" for p in self.passes],
                                 "skipped": [dict(x) for x in self.skipped],
                                 # each step: null where it has a run in every round (it follows the level, or it is
                                 # recorded once and referred to each round's level), else the round it runs once in
                                 # and whether that is after the last round
                                 "once": [{"round": self.once_in[i], "after": i in self.after}
                                          if i in self.once_in and i not in self.refer else None
                                          for i in range(len(self.recipe["steps"]))],
                                 # each step: the round it is recorded in, where each other round refers that recording
                                 # to its own level, else null
                                 "referred": [{"round": self.once_in[i], "after": i in self.after} if i in self.refer else None
                                              for i in range(len(self.recipe["steps"]))]}
        if self.left_out:
            out["leftOut"] = [dict(x) for x in self.left_out]
        if self.state == "cancelled" and self.cancel_why:
            out["cancelReason"] = self.cancel_why       # stopped by something other than a Stop: the hookup withdrawn, the app quitting
        return out


TOGGLE_CHECK = "word length (toggle)"       # dac.pathcheck.wordlength_toggle's name for path.toggle's check [design 6.2]
TOGGLE_WORD_FOUND = ("confirmed", "failed")  # its words whose bitsInUse is the word length found, not a lower bound
DAC_WORD_LENGTH_CHECKS = "word length"        # the start of the names of [design 6.2]'s three word-length checks
# a recording's part name that may name a file (_audio_parts): a DAC run's are its parts' ("toggle:12:", "ladder:-10:")
# and their second-range and repeated captures' ("t1@up:", "t1@again:", app.dacsource._raw)
_PART_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:+@-]*")


def _publish_pair(staged: List[Tuple[Path, Path]], present: Optional[set] = None) -> None:
    """Put files written beside their names in place together: staged is [(written, its name)], each pair in one
    folder. What stood under the names (present: the names found in use when they were checked; None, those in use
    now) is moved aside first and removed once all are in place; when any move fails,
    what was put in place is taken away and what stood there is put back, or, where it can't be, kept where it was set
    aside and the answer says so (ApiError 400 bad_path). The program's own
    way: an export's WAV and its notes stand together or not at all."""
    aside: List[Tuple[Path, Path]] = []
    placed: List[Path] = []
    try:
        for tmp, final in staged:
            if final in present if present is not None else final.exists():
                was = tmp.with_name(tmp.name + ".was")      # beside the written file, in the export's own folder
                os.replace(final, was)
                aside.append((was, final))
                # a folder put at the name since it was checked is never kept aside: it is put back, and nothing placed
                if _stat.S_ISDIR(os.lstat(was).st_mode):
                    raise IsADirectoryError(errno.EISDIR, "a folder is at that name", str(final))
        for tmp, final in staged:
            # a name that was free is taken only while it still is: a file another program put there meanwhile is
            # left as it is (a hard link fails on a name in use); where the folder can't hold hard links, a rename
            try:
                os.link(tmp, final)
                tmp.unlink()
            except FileExistsError:
                raise
            except OSError:
                os.replace(tmp, final)
            placed.append(final)
    except OSError as e:
        for final in placed:
            final.unlink(missing_ok=True)
        stuck: List[Tuple[Path, Path]] = []            # earlier files that couldn't be put back: kept where set aside
        for was, final in aside:
            try:
                os.replace(was, final)
            except OSError:
                stuck.append((was, final))
        for tmp, _ in staged:
            tmp.unlink(missing_ok=True)
        names = " and ".join(str(f) for _, f in staged)
        if stuck:
            kept = "; ".join(f"the earlier {final.name} is kept as {was}" for was, final in stuck)
            raise ApiError(400, "bad_path", f"Couldn't put {names} in place: {e}. What was there before couldn't all be "
                                            f"put back: {kept}.")
        raise ApiError(400, "bad_path", f"Couldn't put {names} in place: {e}. What was there before is as it was.")
    for was, _ in aside:
        try:
            was.unlink()
        except OSError:
            pass


def _wav_header(fs: int, frames: int) -> bytes:
    """A WAVE header for 2-channel 32-bit float (format 3), `frames` long."""
    import struct
    data = frames * 8
    return (b"RIFF" + struct.pack("<I", 36 + data) + b"WAVE" + b"fmt " + struct.pack("<IHHIIHH", 16, 3, 2, fs, fs * 8, 8, 32)
            + b"data" + struct.pack("<I", data))


def _cut_short(results: Optional[dict]) -> bool:
    """A run a cancel cut short (a sweep kept as far as it got: `stopped` reads "cancelled before step k of n", or "during"): it has
    no verdict, wherever it is shown, and never counts as passed."""
    stopped = (results or {}).get("stopped")
    return isinstance(stopped, str) and stopped.startswith("cancelled")


def rid_here(sess: Any, rid: Any) -> bool:
    """Whether a run's record is among the project's runs now (not in the Trash, not gone)."""
    try:
        return (Path(sess.path) / "runs" / f"{rid}.json").exists()
    except (AttributeError, TypeError, OSError):
        return False


def _graded(m: str, results: dict, limits: dict, more: Any, marginal: bool = True) -> Optional[dict]:
    """A run's verdict against the limits, or None for one a cancel cut short. marginal False: a recipe's step that
    grades pass or fail only."""
    return None if _cut_short(results) else LM.grade(m, results, limits, more, marginal=marginal)


_VPP_TOP = round(2 * math.sqrt(2) * 10 ** (ST.CEILING_DBV / 20), 4)     # the ceiling at the device as volts peak to peak


def _held_to_ceiling(patch: dict, held: Optional[List[dict]] = None) -> dict:
    """A step's settings patch with each level the generator plays straight into the device (a setting in dBV whose top
    is the ceiling at the device, or its volts peak to peak) held to that top where it comes within engine.CEILING_TOL_DB
    above it: decision W-07, a level within 0.1 dB of the ceiling is taken as at it (an input entry of 1.005 V plays
    1 V). Further above, it is left as it is, for the settings' own check to refuse. `held`: a list each level held is
    added to, {group, key, label, unit, asked, played, ceilingDbv}, for the run to say so (round three, R12)."""
    out: dict = {}
    for g, kv in patch.items():
        fields = ST.SCHEMA.get(g) if isinstance(kv, dict) else None
        if not fields:
            out[g] = kv
            continue
        row = dict(kv)
        for k, v in kv.items():
            f = fields.get(k)
            if f is None or f.type != "number" or f.hi is None or isinstance(v, bool) or not isinstance(v, (int, float)) or v <= f.hi:
                continue
            if f.unit == "dBV" and f.hi == ST.CEILING_DBV and v <= f.hi + E.CEILING_TOL_DB + 1e-9:
                row[k] = f.hi
            elif f.unit == "Vpp" and f.hi == _VPP_TOP and v <= f.hi * 10 ** (E.CEILING_TOL_DB / 20) + 1e-9:
                row[k] = f.hi
            else:
                continue
            if held is not None:
                held.append({"group": g, "key": k, "label": f.label, "unit": f.unit, "asked": float(v), "played": float(f.hi),
                             "ceilingDbv": ST.CEILING_DBV})
        out[g] = row
    return out


def _clipped(results: dict) -> bool:
    """Whether a run's input overloaded: at its one block, or at any step it kept."""
    if results.get("overloaded"):
        return True
    return any(isinstance(st, dict) and st.get("overloaded") for st in results.get("steps") or [])


def _resolved(v: Any, s: dict) -> Any:
    """A step's setting with every bound level token in it worked out against the project `s` (a token that can't be
    is left as why, which then matches nothing but itself)."""
    if LV.is_bound(v):
        try:
            return LV.resolve(v, s)
        except LV.LevelError as e:
            return ("unresolved", str(e))
    if isinstance(v, dict):
        return {k: _resolved(x, s) for k, x in v.items()}
    return v


def _unresolved(v: Any) -> bool:
    """Whether worked-out settings (_resolved, at any depth) hold a level token that couldn't be worked out."""
    if isinstance(v, tuple):
        return len(v) == 2 and v[0] == "unresolved"
    if isinstance(v, dict):
        return any(_unresolved(x) for x in v.values())
    if isinstance(v, list):
        return any(_unresolved(x) for x in v)
    return False


SAME_LEVEL_DB = 0.03            # two entries whose every setting comes within this are the same level ("2.83 V" is 1 W into 8 Ω)
# A recipe run once for each format of the DAC page's list (its everyFormat) [design 12.5] goes through its rounds
# as a run at every level does, under this name in place of a level's: a level's name can't hold a dot (levels.PID)
FORMAT_EVERY = "dac.formats"

# What a recipe's step plays, beside the load it plays into, as the check before the run works it out and the run works
# it out again before the step (the follow-up pass, N1): of its measurement's settings, those that say where its level
# goes and how much it is (the side, the second load, the drive, the levels, a sweep's plan and stop, the generator's
# shaping, the tones' source, the extra levels), in this order, the first that differs being the one said.
PLAYS_KEYS = ("side", "openOk", "load2", "mode", "wave", "drive", "plan", "stopAt", "source", "emph", "emphTop", "level",
              "outV", "outW", "from", "to", "fromV", "toV", "fromW", "toW", "list", "startLevel", "top", "vpp", "outVpp", "nest")
_ABSENT = object()              # a setting not in force


def _same_value(a: Any, b: Any, dbv: bool) -> bool:
    """Two settings' values the same, a level within SAME_LEVEL_DB (`dbv`: the setting is in dBV; else a voltage or a
    power, held to the ratio SAME_LEVEL_DB is in volts, half that in dB for a power)."""
    if isinstance(a, bool) or isinstance(b, bool):
        return a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        if dbv:
            return abs(float(a) - float(b)) <= SAME_LEVEL_DB
        return math.isclose(float(a), float(b), rel_tol=10 ** (SAME_LEVEL_DB / 20) - 1, abs_tol=1e-12)
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same_value(a[k], b[k], dbv) for k in a)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(_same_value(x, y, dbv) for x, y in zip(a, b))
    return a == b


def _same_step(a: dict, b: dict) -> bool:
    """A step's settings, worked out for two rounds, the same (see _same_value)."""
    if a.keys() != b.keys():
        return False
    for g in a:
        ga, gb = a[g], b[g]
        if not (isinstance(ga, dict) and isinstance(gb, dict)):
            if ga != gb:
                return False
            continue
        if ga.keys() != gb.keys() or not all(_same_value(ga[k], gb[k], LV.setting_unit(g, k) == "dBV") for k in ga):
            return False
    return True


def _played(sig: dict) -> dict:
    """A step's settings worked out for a round (_round_signature) without those of the schema's analysis and view kinds:
    what the step plays and records. Two rounds alike in this, and unlike only in the rest, record the same thing and
    read it differently (a noise step's SNR reference, applied to the same recording): R3's second pass, (a)."""
    out: dict = {}
    for g, kv in sig.items():
        fields = ST.SCHEMA.get(g) if isinstance(kv, dict) else None
        if not fields:
            out[g] = kv
            continue
        out[g] = {k: v for k, v in kv.items() if not (k in fields and fields[k].kind in ("analysis", "view"))}
    return out


def _level_order(volts: List[Any]) -> List[int]:
    """Indices into `volts` (each round's level, worked out: None where it can't be; or a tuple of levels, compared in
    turn, the next where the one before is the same) from the lowest level to the highest, those within SAME_LEVEL_DB
    of each other in the order given, those that can't be worked out last."""
    def cmp(a: int, b: int) -> int:
        va, vb = volts[a], volts[b]
        if va is None or vb is None:
            return (va is None) - (vb is None)
        for x, y in zip(va if isinstance(va, tuple) else (va,), vb if isinstance(vb, tuple) else (vb,)):
            d = 20 * math.log10(x / y) if x > 0 and y > 0 else x - y
            if abs(d) > SAME_LEVEL_DB:
                return -1 if d < 0 else 1
        return 0
    return sorted(range(len(volts)), key=functools.cmp_to_key(cmp))


def _numbers(xs: List[int]) -> str:
    """Numbers in words, runs of three or more joined: [9, 12, 13, 14, 16] -> "9, 12 to 14 and 16"."""
    xs = sorted(dict.fromkeys(xs))
    runs: List[str] = []
    k = 0
    while k < len(xs):
        j = k
        while j + 1 < len(xs) and xs[j + 1] == xs[j] + 1:
            j += 1
        runs += [f"{xs[k]} to {xs[j]}"] if j - k >= 2 else [str(x) for x in xs[k:j + 1]]
        k = j + 1
    return runs[0] if len(runs) == 1 else ", ".join(runs[:-1]) + " and " + runs[-1]


def XP_unit_label(store, serial):
    """The unit's label as its exports carry it (app.export.unit_label), for a characterisation's ending."""
    from . import export as XP
    return XP.unit_label(store, serial)


class _CharNotKept(Exception):
    """A finished part of the characterisation couldn't be kept: the job stops there (its words carry no path)."""


class _HookupLost(E.MeasureError):
    """The hookup lapsed mid-job (withdrawn, or the wiring or what's connected changed): nothing more may play, so the
    job ends here rather than going on to the next step."""


def _reach_reset(qa) -> None:
    """Start counting what the analyzer's inputs reach (QA403.reach), for a run or live mode starting."""
    f = getattr(qa, "reach_reset", None)
    if f is not None:
        f()


def _reach_keep(qa, raw) -> None:
    """Keep what the run's every block reached (QA403.reach_summary) with its recording, as meta 'reach': the after-run
    checks (engine.parts_checks) read it, however often the run is analysed again."""
    f = getattr(qa, "reach_summary", None)
    reach = f() if f is not None else None
    if reach:
        raw.meta["reach"] = reach


class LiveBench:
    """Bench mode for Level & distortion or Noise: the analyzer streams, and every block (averaged over the last N, as
    the settings say) is analysed exactly as a single run would be."""

    def __init__(self, ctl: "Controller", meas: str):
        self.ctl, self.meas = ctl, meas
        self.id = ctl.lives                            # this session's number: the window tells one session from the next
        self.qa = ctl.qa
        self.settings = copy.deepcopy(ctl.settings)
        self.session = None
        self.blocks: Deque = collections.deque()
        self.meta: dict = {}
        self.seq = 0
        self.lost = 0                                  # drops and underruns already counted in the alerts
        self.underruns = 0                             # underruns seen: a new one restarts the average
        self.glitch_log: List[dict] = []               # the last 20 glitches caught (see engine.glitches)
        self._glitch_seen: Deque = collections.deque(maxlen=400)   # where glitches were: overlapping blocks see each again
        self.rec: Optional[dict] = None                # the stream recorder: {path, file, frames, until, done}
        self.peak: Optional[dict] = None               # peak hold since live started: {cols, L, R}
        self.peak_blocks = 0
        self.latest: Optional[dict] = None
        self.error: Optional[str] = None
        self.reader: Optional[threading.Thread] = None
        self.started = time.monotonic()
        self.drive: Optional[dict] = None             # set at the device's output: the probe's findings, once it has run
        self.probing: Optional[str] = None            # what the probe is doing, while it runs
        self._cancel = threading.Event()              # this start's own: a restart gives the next probe a fresh one
        self._start()

    def _tone(self, s: dict):
        g = s["thd"]
        if self.meas != "thd" or g["wave"] != "Sine":
            return None
        w = ST.wiring(s["path"])
        return float(g["freq"]), float(g["level"]), w["channels"]

    def _start(self) -> None:
        s = self.settings
        g = s[self.meas]
        fft = int(g["fft"])
        rng = g["range"]
        # Range on Auto: Level & distortion starts where a single run does, on the top range, and comes down from what it
        # sees (see _auto_range); Noise & hum starts on the most sensitive and goes up only if it clips.
        self._down_from, self._range_asked, self._ranged_once = None, None, False
        top = P.INPUT_RANGES_DBV[-1]
        self.qa.set_input_range((top if self.meas == "thd" else 0) if rng == "Auto" else int(rng)) if not self.session else None
        tone = self._tone(s)
        if tone and not self.ctl.hookup_holds(s):     # a restart (a new FFT size, the signal turned on) included
            raise E.MeasureError("the hookup isn't confirmed for these settings: confirm it and start again")
        drive = E.drive_of(self.meas, s) if tone else None       # raises MeasureError before anything plays
        # live started again (a new FFT size, the signal turned on or off, a new target): the blocks go, and with them
        # the comparison in _read that starts the peak hold again, so it starts again here. Only once the checks above
        # have passed, and the blocks with their meta together: a restart they refuse leaves the view held as it was,
        # its blocks with the meta that says how they were read, so Keep still keeps it
        self.reset_peak()
        self.meta = {}
        self.blocks = collections.deque(maxlen=self._keep(g))
        kw = {}
        if tone:
            self.qa.arm(E.arm_dbv(self.meas, s), output=ST.wiring(s["path"])["out"], channels=self.ctl.hookup_outputs(s))
            kw = dict(tone_hz=tone[0], tone_dbv=tone[1], channels=tone[2], round_to_bin=g.get("round", "On") == "On")   # live honours Round Off
        self.qa.input_wiring = ST.wiring(s["path"])["in"]
        E.set_bench(self.qa, s)
        _reach_reset(self.qa)                          # what live reaches from here, the probe included (raw(), analyse)
        self._over_before = getattr(self.qa, "input_over", None)     # a stop from before (listening only): not this session's
        self._cancel = threading.Event()
        if drive:
            # Set at the output: probe the gain first (single acquisitions, on the reader thread so the window carries
            # on), then stream at the level the probe says.
            self.drive, self.probing = None, "Probing the gain"
            self.reader = threading.Thread(target=self._probe_then_read, args=(drive, fft, kw, self._cancel),
                                           name="qa403-app-live", daemon=True)
            self.reader.start()
            return
        self.drive, self.probing = None, None
        self.session = self.qa.live(block=fft, queue_blocks=4, hop=self._hop(g), **kw)
        self.session.settle_s = float(g.get("liveSettle", 0) or 0)     # blocks within this of a change count as settling (E7)
        self.reader = threading.Thread(target=self._read, args=(self.session,), name="qa403-app-live", daemon=True)
        self.reader.start()

    def _locked(self, cancel: threading.Event) -> bool:
        """Take the controller's lock unless this start is cancelled first: a restart or stop holds the lock while it
        waits for this thread, so blocking on it here would stall them both."""
        while not self.ctl.lock.acquire(timeout=0.05):
            if cancel.is_set():
                return False
        if cancel.is_set():
            self.ctl.lock.release()
            return False
        return True

    def _probe_then_read(self, drive: dict, fft: int, kw: dict, cancel: threading.Event) -> None:
        def note(k, n, msg):
            if self._locked(cancel):
                try:
                    self.probing = msg
                    self.ctl._bump()
                finally:
                    self.ctl.lock.release()

        ctx = E.Ctx(self.qa, self.settings, should_stop=cancel.is_set, progress=note)
        try:
            pr = E.probe_gain(ctx, drive["targetDbv"], kw["tone_hz"], kw["channels"])
            gen = E.drive_generator(drive, pr)
            gen, trim = E.trim_level(ctx, drive, gen, kw["tone_hz"], kw["channels"])
        except E.Cancelled:
            return
        except Exception as e:
            if cancel.is_set() or not self._locked(cancel):
                return                                 # stopped meanwhile: whoever stopped it owns the outputs now
            try:
                self.error, self.probing = str(e), None
                self.ctl._input_limit_hit(self.qa, f"live {ST.TITLES[self.meas]}")    # a probe block past the inputs' limit
                if isinstance(e, Unplugged):
                    self.ctl._lost(self.qa)
                try:
                    self.qa.disarm()
                except Exception:
                    pass
                self.ctl._bump()
            finally:
                self.ctl.lock.release()
            return
        if not self._locked(cancel):
            return
        try:
            drive.update(pr, generatorDbv=gen, trimDb=trim)
            rng = self.settings[self.meas]["range"]           # the latest: a range change may have come meanwhile
            try:
                self.qa.set_input_range(E.auto_range(self.qa, drive["targetDbv"]) if rng == "Auto" else int(rng))
                session = self.qa.live(block=fft, queue_blocks=4, hop=self._hop(self.settings[self.meas]), **dict(kw, tone_dbv=gen))
                session.settle_s = float(self.settings[self.meas].get("liveSettle", 0) or 0)
            except Exception as e:
                self.error, self.probing = str(e), None
                self.qa.disarm()
                self.ctl._input_limit_hit(self.qa, f"live {ST.TITLES[self.meas]}")
                self.ctl._bump()
                return
            self.drive, self.probing, self.session = drive, None, session
            self.ctl._bump()
        finally:
            self.ctl.lock.release()
        self._read(session)

    def _lock_unless_stopped(self, session) -> bool:
        """Take the controller's lock for a block of this session. False if the session was stopped while waiting: its
        stopper holds the lock and waits for this thread to end, and waiting for the lock here cost every Stop three seconds
        whenever a block had just come in."""
        while not self.ctl.lock.acquire(timeout=0.02):
            if self.session is not session:
                return False
        return True

    def _read(self, session) -> None:
        while True:
            time.sleep(0.001)                           # whoever waits for the lock gets it between blocks (with blocks that
            try:                                        # arrive at once, as an unpaced simulation's do, this loop kept it: Stop took seconds)
                blk = session.next_block()              # waits as long as a block takes to fill, and then some
            except Exception as e:
                # A failed session has silenced itself; one that is merely late (no block in time) is still playing:
                # stop it either way, so a live error never leaves a tone on the outputs.
                try:
                    session.stop()
                except Exception:
                    pass
                try:
                    self.qa.disarm()
                except Exception:
                    pass
                # stopped meanwhile (Stop, Disconnect): its stopper holds the lock and waits for this thread, and owns
                # what comes next; a failure of the session it ended is not this session's to say, nor a loss to mark
                if not self._lock_unless_stopped(session):
                    return
                try:
                    if self.session is session and self.ctl.qa is self.qa:
                        self.error = str(e)
                        if isinstance(e, Unplugged) or isinstance(getattr(session, "error", None), Unplugged):
                            self.ctl._lost(self.qa)
                        self.ctl._bump()
                finally:
                    self.ctl.lock.release()
                return
            over = getattr(self.qa, "input_over", None)
            if over is not None and over is not self._over_before:
                # a block read past what the analyzer's inputs take: the session has faded its outputs out and the driver
                # is disarmed; live stops, saying why, and the hookup is asked again
                if not self._lock_unless_stopped(session):
                    return                            # stopped meanwhile: the next thing to play is refused, and says why
                try:
                    if self.session is session:
                        self.session = None
                        try:
                            session.stop()
                        except Exception:
                            pass
                        self.error = self.ctl._input_limit_hit(self.qa, f"live {ST.TITLES[self.meas]}")
                        self.ctl._bump()
                finally:
                    self.ctl.lock.release()
                return
            if blk is None:
                return
            if not blk.settled or self.qa.clock_settling() > 0:
                continue                              # not yet: the output just changed, or the clock is re-locking
            if not self._lock_unless_stopped(session):
                return                                # stopped meanwhile: whoever stopped it holds the lock and waits for this thread
            try:
                if self.session is not session:
                    return
                if self.blocks and (self.meta.get("f") != blk.tone_hz or self.meta.get("dbv") != blk.tone_dbv
                                    or self.meta.get("channels") != blk.channels or self.meta.get("input_range") != blk.input_range):
                    self.blocks.clear()               # the signal or the range changed: start the average again
                    self.reset_peak()
                if self._auto_range(blk, session):
                    continue                          # the range is changing: this block was read on the wrong one
                self.blocks.append((blk.left.astype(np.float32), blk.right.astype(np.float32), blk.frame_start, blk.tone_phase, bool(blk.overloaded)))
                if blk.overloaded:
                    self.ctl._alert("clipped", f"live {ST.TITLES[self.meas]}")
                self._record(blk)
                if not blk.overloaded:
                    for c, x in (("L", blk.left), ("R", blk.right)):
                        if self.meas == "thd" and blk.tone_hz is None:
                            continue
                        if blk.channels and self.meas == "thd" and c not in blk.channels:
                            continue
                        gl = E.glitches(x, blk.fs, blk.tone_hz)
                        # where it is in the stream, to 10 ms: overlapping blocks all see the same glitch
                        where = (blk.segment, c, int((blk.frame_start + gl["at"] * blk.fs) // (blk.fs / 100))) if gl else None
                        if gl is not None and not any((where[0], where[1], where[2] + d) in self._glitch_seen for d in (-1, 0, 1)):
                            self._glitch_seen.append(where)
                            gl.update(channel=c, block=blk.index, when=_now())
                            self.glitch_log.append(gl)
                            del self.glitch_log[:-20]
                            self.ctl._alert("glitch", f"live {ST.TITLES[self.meas]}, {('left', 'right')[c == 'R']} input, "
                                                      f"{gl['peakV'] * 1e3:.3g} mV, {gl['times']:.0f} x its noise")
                st = getattr(session, "stats", None)
                lost = (st.dropped + st.underruns) if st is not None else 0
                if lost > self.lost:
                    self.ctl._alert("dropped", f"live {ST.TITLES[self.meas]}", lost - self.lost)
                    self.lost = lost
                under = int(st.underruns) if st is not None else 0
                if under > self.underruns:
                    # the output gapped: the blocks spanning it aren't the tone as played, so the average and the peak
                    # hold start again (the help promised as much; nothing cleared them). Drops (the reader lagging)
                    # lose blocks but don't spoil the ones kept.
                    self.underruns = under
                    self.blocks.clear()
                    self.reset_peak()
                    self.blocks.append((blk.left.astype(np.float32), blk.right.astype(np.float32), blk.frame_start, blk.tone_phase, bool(blk.overloaded)))
                clipped = sum(1 for b in self.blocks if len(b) > 4 and b[4])
                self.meta = {"live": True, "tone": blk.tone_hz is not None, "f": blk.tone_hz, "dbv": blk.tone_dbv, "channels": blk.channels,
                             "input_range": blk.input_range, "output_range": blk.output_range,
                             # any block in the average clipped: the flag was the newest block's, so a clipped block stayed
                             # in the average for N updates unflagged, and Keep stored it so
                             "overloaded": clipped > 0, "overloaded_blocks": clipped,
                             "fft": len(blk.left), "avg": len(self.blocks), "block_starts": [b[2] for b in self.blocks],
                             "phase0": self.blocks[0][3], "out_wiring": blk.output_wiring, "in_wiring": blk.input_wiring,
                             "drive": self.drive, "load_ohms": E.load_ohms(self.settings),
                             # the gain before IN L, IN R the driver divided the blocks by (set_bench), as a run's meta
                             # carries it: without it a kept run said nothing sat before the inputs and judged near-clip
                             # against the device-side level
                             "ext_db": [float(x) for x in getattr(self.qa, "ext_db", None) or E.ext_db(self.settings)],
                             # a tone played as typed (Round to FFT bin Off) falls between bins: read by resampling it, as a run is
                             "exact": bool(blk.tone_hz is not None and not getattr(session, "round_to_bin", True))}
                try:
                    res = self.analyse(self.ctl.settings)
                except Exception as e:
                    self.error = f"analysis failed: {str(e) or type(e).__name__}"
                    self.ctl._bump()
                    continue
                self.seq += 1
                self._hold(res)
                res["live"] = {"seq": self.seq, "index": blk.index, "averaged": len(self.blocks), "of": self.blocks.maxlen,
                               "segment": blk.segment, "peakBlocks": self.peak_blocks}
                self.latest = res
                self.ctl._bump()
            finally:
                self.ctl.lock.release()

    LIVE_DOWN_S = 2.0              # live, Range on Auto: the signal sits a range lower this long before the range follows it down

    def _auto_range(self, blk, session) -> bool:
        """Live with Range on Auto. Up at once: a block that clips sends Level & distortion to the top range (the level is
        unknown, so nothing less is safe to assume) and Noise & hum one range up; a block that comes within the headroom
        goes up to the range that clears it. Down only after the signal has sat a range lower for LIVE_DOWN_S, except the
        first time, when the top range was only the starting point. True when a change was asked for: the block is
        dropped. (It used to sit on 0 dBV whatever came in, and a device with gain just clipped.)"""
        if self.ctl.settings[self.meas].get("range") != "Auto":
            self._down_from = self._range_asked = None
            return False
        ranges = P.INPUT_RANGES_DBV
        cur = blk.input_range
        if self._range_asked is not None:
            if cur != self._range_asked:
                return True                          # blocks still arriving from before the change
            self._range_asked = None

        def ask(r):
            self._range_asked, self._down_from = r, None
            session.set_input_range(r)
            return True
        if blk.overloaded:
            if cur >= ranges[-1]:
                return False                         # nothing higher: the alert says it clipped
            if self.meas == "noise":
                # said, so a plug-in pop that raised the floor for the session isn't taken for the device's noise (C23)
                self.ctl._alert("ranged", f"Noise & hum live: {cur:+d} to {ranges[ranges.index(cur) + 1]:+d} dBV after a block clipped")
            return ask(ranges[ranges.index(cur) + 1] if self.meas == "noise" else ranges[-1])
        # Noise & hum used only to go up, so one plug-in pop raised the floor for the session (2-5 dB a range, 20 at
        # the attenuator): it now comes down as Level & distortion does, after the signal has sat a range lower for
        # LIVE_DOWN_S (C23)
        seen = cur + 20 * math.log10(max(blk.adc_peak_fraction, 1e-9))      # dBV at the analyzer, as a sine with that peak
        need = E.SW.auto_range(seen)
        if need > cur:
            return ask(need)
        lower = E.SW.auto_range(seen + 1.0)            # a decibel of hysteresis, so a level on the edge doesn't hunt
        if lower < cur:
            if not self._ranged_once:
                self._ranged_once = True
                return ask(lower)
            here = (blk.segment, blk.frame_start)
            if self._down_from is None or self._down_from[0] != blk.segment:
                self._down_from = here
            elif (blk.frame_start - self._down_from[1]) / blk.fs >= self.LIVE_DOWN_S:
                return ask(lower)
        else:
            self._down_from = None
            self._ranged_once = True
        return False

    def _hold(self, res: dict) -> None:
        """Peak hold across every block since live started (or the last reset, or a change of signal or range): each
        column's loudest, carried into the result."""
        sp = (res.get("graph") or {}).get("spectrum")
        if not sp:
            return
        # the hold is keyed on the axis and the window as well as the column count: switching Log to Linear, zooming or
        # changing the window maxed old columns into new ones (a 1 kHz tone reappeared at 14.2 kHz)
        key = (sp.get("fmin"), sp.get("fmax"), bool(sp.get("lin")), (self.ctl.settings.get(self.meas) or {}).get("win"))
        if self.peak is not None and self.peak.get("key") != key:
            self.peak = None
        if self.peak is None:
            self.peak, self.peak_blocks = {"cols": sp["cols"], "key": key}, 0
        if not sp:
            return
        if self.peak is not None and self.peak.get("cols") != sp["cols"]:
            self.peak = None
        if self.peak is None:
            self.peak, self.peak_blocks = {"cols": sp["cols"]}, 0
        self.peak_blocks += 1
        for c in "LR":
            cur = np.asarray(sp.get(c + "pk") or sp[c + "mx"])
            self.peak[c] = np.maximum(self.peak[c], cur) if c in self.peak else cur
            sp[c + "pk"] = self.peak[c].tolist()

    # -- the stream recorder: what the inputs hear, to a WAV file --------------------------------------------------------
    def start_recording(self, path: Path, seconds: float) -> dict:
        path.parent.mkdir(parents=True, exist_ok=True)
        f = open(path, "wb")
        f.write(_wav_header(self.qa.sample_rate, 0))
        self.rec = {"path": str(path), "file": f, "frames": 0, "want": int(seconds * self.qa.sample_rate), "done": False,
                    "seconds": float(seconds), "next": None}
        return self.recording()

    def recording(self) -> Optional[dict]:
        r = self.rec
        if r is None:
            return None
        return {"path": r["path"], "seconds": round(r["frames"] / self.qa.sample_rate, 2), "of": r["seconds"], "done": r["done"]}

    def _record(self, blk) -> None:
        """Append the block's frames not yet written (overlapping blocks repeat most of the last); a new segment (after
        a range change) starts where it starts."""
        r = self.rec
        if r is None or r["done"]:
            return
        key = (blk.segment, blk.frame_start)
        nxt = r["next"]
        if nxt is None or nxt[0] != blk.segment:
            first = 0
        else:
            first = max(0, nxt[1] - blk.frame_start)
        n = len(blk.left)
        if first >= n:
            return
        take = min(n - first, r["want"] - r["frames"])
        data = np.empty((take, 2), dtype="<f4")
        data[:, 0], data[:, 1] = blk.left[first:first + take], blk.right[first:first + take]
        r["file"].write(data.tobytes())
        r["frames"] += take
        r["next"] = (blk.segment, blk.frame_start + first + take)
        if r["frames"] >= r["want"]:
            self.stop_recording()
        del key

    def stop_recording(self) -> Optional[dict]:
        r = self.rec
        if r is None or r["done"]:
            return self.recording()
        f = r["file"]
        f.seek(0)
        f.write(_wav_header(self.qa.sample_rate, r["frames"]))
        f.close()
        r["done"] = True
        self.ctl._log("live", f"Recorded {r['frames'] / self.qa.sample_rate:.1f} s of the inputs to {r['path']}")
        return self.recording()

    def reset_peak(self) -> None:
        self.peak, self.peak_blocks = None, 0

    def _hop(self, g: dict) -> int:
        """Frames between live blocks: the block itself, or with Live updates Faster, an eighth of it or a quarter of a
        second, whichever is longer (each update analyses a whole block)."""
        fft = int(g["fft"])
        if g.get("liveHop", "Faster") != "Faster":
            return fft
        return max(256, min(fft, max(fft // 8, self.qa.sample_rate // 4)))

    @staticmethod
    def _keep(g: dict) -> int:
        """Blocks to keep: the averages, but never more than a single run may hold (8M frames: 64 MB a channel)."""
        n = int(g["avg"]) * (E.EXP_KEEP if g.get("avgType") == "Exponential" and int(g["avg"]) > 1 else 1)   # the fading tail too
        return max(1, min(n, E.MAX_FRAMES // int(g["fft"])))

    def raw(self) -> E.Raw:
        L = np.stack([b[0] for b in self.blocks])
        R = np.stack([b[1] for b in self.blocks])
        raw = E.Raw(self.meas, self.qa.sample_rate, {"L": L, "R": R}, dict(self.meta))
        _reach_keep(self.qa, raw)                      # what every block reached since live started, read or dropped
        return raw

    def analyse(self, settings: dict) -> dict:
        """As a single run is analysed, the after-run checks included (the load's rating, the inputs' peak). A streaming
        update: it skips the block spectrogram, which a kept run (live_keep analyses its own raw) works out. The other
        mains nominal is said only where the update before found it too (engine.other_mains_held)."""
        raw = self.raw()
        raw.meta["streaming"] = True
        raw.meta["otherMainsBefore"] = getattr(self, "_other_mains", None)
        res = E.ANALYSE[self.meas](raw, settings)
        self._other_mains = raw.meta.get("otherMainsNow")
        return res

    @staticmethod
    def _shown_only(old: dict, new: dict) -> bool:
        """Whether a change is of what is shown alone: every setting it changes a view setting the analysis doesn't read
        (not the frequency scale, whose spectrum columns the analysis makes, nor a limit, which the checks read).
        Live's blocks are then not analysed again: a second reading of the same samples moves the other-mains memory,
        and with it the hum readings."""
        changed = [(g, k) for g in set(old) | set(new) for k in set((old.get(g) or {}) if isinstance(old.get(g), dict) else ())
                   | set((new.get(g) or {}) if isinstance(new.get(g), dict) else ())
                   if ((old.get(g) or {}).get(k) if isinstance(old.get(g), dict) else None) != ((new.get(g) or {}).get(k) if isinstance(new.get(g), dict) else None)]
        changed += [(g, None) for g in set(old) | set(new) if not isinstance(old.get(g), dict) and not isinstance(new.get(g), dict) and old.get(g) != new.get(g)]
        return all(k is not None and ST.shown_only(g, k) for g, k in changed)       # (nothing changed: nothing to analyse)

    def apply(self, old: dict, new: dict) -> Optional[str]:
        """Apply a settings change while live. Returns why live had to stop, if it did."""
        g0, g1 = old[self.meas], new[self.meas]
        if ST.wiring(old["path"]) != ST.wiring(new["path"]) or old["session"]["dut"] != new["session"]["dut"]:
            return "the wiring, channels or device changed: confirm the hookup and start again"
        if E.load_ohms(old) != E.load_ohms(new):
            return "the load changed: confirm the hookup and start again"
        dac_why = E.live_digital_words(self.meas, new)
        if dac_why:                                    # a digital source chosen while live: live stops, nothing plays on
            return dac_why
        if self.ctl.hookup_key_of(old) != self.ctl.hookup_key_of(new):
            return ("the hookup changed (the load's rating, the attenuator after the outputs, the gain before the inputs or "
                    "the ceiling): confirm the hookup and start again")
        driven = lambda st: self._tone(st) is not None and st["thd"].get("drive", "Generator") != "Generator"  # noqa: E731
        # Round to FFT bin too: the session plays the tone on a bin or exactly as typed from its start, so a change
        # restarts it (the page said 1000.0 Hz while 1001.95 Hz played)
        restart = any(g0[k] != g1[k] for k in ("fft", "wave", "liveHop", "round") if k in g0) or old["analyzer"] != new["analyzer"]
        if self.meas == "thd" and (driven(old) or driven(new)) and E.drive_key("thd", old) != E.drive_key("thd", new):
            restart = True                         # a new target at the output: probe again
        if restart:
            self.stop_session()
            self.settings = copy.deepcopy(new)
            try:
                self._start()
            except E.MeasureError as e:
                return str(e)
            return None
        if g0["avg"] != g1["avg"] or g0.get("avgType") != g1.get("avgType"):
            self.blocks = collections.deque(list(self.blocks)[-self._keep(g1):], maxlen=self._keep(g1))
        tone0, tone1 = self._tone(old), self._tone(new)
        if tone1 and tone1 != tone0 and not driven(new) and self.session is not None:
            self.session.set_tone(*tone1)
        if g0["range"] != g1["range"] and g1["range"] != "Auto" and self.session is not None:
            self.session.set_input_range(int(g1["range"]))
        if g0.get("liveSettle") != g1.get("liveSettle") and self.session is not None:
            # at once, as the help promises of live's settings (it reached the session only when the session was made);
            # a session the probe makes later reads the latest settings itself
            self.session.settle_s = float(g1.get("liveSettle", 0) or 0)
        self.settings = copy.deepcopy(new)
        if self.blocks and not self._shown_only(old, new):
            try:
                res = self.analyse(new)
            except Exception:
                return None
            self.seq += 1                              # the window fetches the new analysis at once
            res["live"] = dict((self.latest or {}).get("live") or {}, seq=self.seq)
            self.latest = res
        return None

    def stop_session(self) -> None:
        if self.rec is not None and not self.rec["done"]:
            self.stop_recording()
        self._cancel.set()
        s, self.session = self.session, None
        if s is not None:
            s.stop()
        if self.reader is not None and self.reader is not threading.current_thread():
            self.reader.join(timeout=3)

    def stop(self) -> None:
        self.stop_session()
        self.qa.disarm()

    def public(self) -> dict:
        st = self.session.stats if self.session is not None else None
        return {"measurement": self.meas, "id": self.id, "running": self.session is not None and self.session.running and self.error is None,
                "seq": self.seq, "error": self.error, "averaged": len(self.blocks), "of": self.blocks.maxlen,
                "blocks": st.blocks if st else 0, "dropped": st.dropped if st else 0, "underruns": st.underruns if st else 0,
                "toneOn": bool(self._tone(self.settings)), "clockSettling": round(self.qa.clock_settling(), 1),
                "probing": self.probing, "drive": self.drive, "starting": self.probing is not None and self.error is None,
                "recording": self.recording(), "glitches": self.glitch_log[-5:]}


def _dsd_rate_readings(figs: dict, results: Any) -> dict:
    """[design 10.3 S10]: a run's dsdRateFigures with each figure's whole reading. A run made before the readings
    were kept beside the numbers has them rebuilt from its own results (dac.meas.dsd.rate_figures), so a bound or a
    standing it gave reads the same; where its results can't give them the numbers stay alone (the table says
    what is then not known)."""
    from dac.meas import dsd as DSDM
    from dac.model import Result
    if not isinstance(results, list) or all(not isinstance(row, dict) or DSDM.RATE_READINGS in row
                                            for row in figs.values()):
        return figs
    got = []
    for x in results:
        try:
            got.append(Result.from_json(x))
        except Exception:                          # noqa: BLE001  a result that can't be read gives nothing
            continue
    out = dict(figs)
    for rate_s, row in figs.items():
        try:
            again = DSDM.rate_figures(got, int(rate_s)).get(str(int(rate_s)))
        except (TypeError, ValueError):
            continue
        if isinstance(row, dict) and again and again.get(DSDM.RATE_READINGS):
            out[rate_s] = {**row, DSDM.RATE_READINGS: again[DSDM.RATE_READINGS]}
    return out



def _failed_words(e: BaseException) -> str:
    """Why an analysis failed, in words the window can show: a part of the recording missing (a key or an index the
    code looked for) said so, never the key itself; any other error by its own words."""
    if isinstance(e, (KeyError, IndexError)):
        return "its recording lacks part of what the analysis reads"
    return str(e) or type(e).__name__

class _either:
    """A method handed the controller it is called on, or the class where it is called on the class (the hookup's key
    and checks, worded from the settings alone): what one controller has (its audio layer) never answers for another."""

    def __init__(self, f):
        self.f = f
        functools.update_wrapper(self, f)

    def __get__(self, obj, cls=None):
        return functools.partial(self.f, obj if obj is not None else cls)


class Controller:
    def __init__(self, store: Store, demo: bool = False, fake_realtime=True, project: Optional[str] = None,
                 fake_factory=None, capture_384: Optional[bool] = None, reconnect_demo: bool = False,
                 audio_layer: Optional[str] = None):
        # audio_layer: the computer's audio layer by name (_audio_hal): "coreaudio" on a Mac as the app starts it,
        # "fake:<state file>" for the fake, None for none (the tests)
        self.audio_layer = audio_layer
        self._AUDIO_ON = bool(audio_layer)             # this controller's own (0.31.0: one flag for the whole process)
        self._AUDIO_NAMES: Dict[str, Tuple[str, str, bool]] = {}   # the devices it listed, its own too (0.31.0)
        # fake_realtime: the demo analyzer's pace (qa403.fake): True at real time, a number n that many times faster
        # (the self-test's shards that don't watch the clock: the same data, sooner), False not paced at all (the tests)
        # reconnect_demo: look for a lost analyzer again in demo mode too (the tests' simulated one comes back)
        self.reconnect_demo = bool(reconnect_demo)
        self._reconnect: Optional[threading.Thread] = None
        self._reconnect_stop = threading.Event()
        # capture_384: for tests alone, 384 kHz capture offered (True) or not (False) whatever the analyzer's own 384 kHz
        # check says; None (the program, always): offered for the analyzer connected once its check has passed in both
        # parts with the firmware it runs now (capture_384_state, app.check384; the owner, 15 December 2026)
        self._384_forced: Optional[bool] = None if capture_384 is None else bool(capture_384)
        self._384_last: Optional[Tuple[str, Any, bool]] = None    # the last unit seen: (serial, firmware, available)
        self._384_wanted: Optional[dict] = None       # settings that asked for 384 kHz, kept aside until it is known (_stash_384)
        self.lock = threading.RLock()
        self.cond = threading.Condition(self.lock)
        # archives being written (export_project, export_runs): the project's files taken with the lock held, the
        # archive written without it; a move of a run's files (to the trash, back, or away for good) waits for them
        self._exports = 0
        self._exports_cv = threading.Condition(threading.Lock())
        self._capture_ticker: Optional[threading.Thread] = None     # bumps the state once a second during a capture
        self._tick_lock = threading.Lock()                           # guards the ticker's start and end
        self._stop_lock = threading.RLock()            # (its own: said from a signal or the window's thread, never waiting on the app's lock)
        self._stopping: Optional[str] = None           # why the app is stopping, once something has said so
        self._log_timer: Optional[threading.Timer] = None      # writes the project file with the log lines since its last save
        self.rev = 0
        self.store = store
        self.fake_realtime = fake_realtime
        self.fake_factory = fake_factory
        self.settings = ST.defaults()
        self.settings["analyzer"]["demo"] = bool(demo)
        self.session: Optional[Session] = None          # the open project; None: the welcome screen
        self.app_log: List[dict] = []                   # what happens while no project is open
        self.app_log_count = 0                          # its numbering, which goes on past the 200 entries kept
        self._file_log = None                           # the app's own log on disk, across projects, turned over as it fills
        if store.config_dir is not None:
            import logging
            import logging.handlers
            try:
                store.config_dir.mkdir(parents=True, exist_ok=True)
                self._turn_over_console_log(store.config_dir / "app.log")
                handler = logging.handlers.RotatingFileHandler(store.config_dir / "events.log", maxBytes=self.APP_LOG_BYTES,
                                                               backupCount=self.APP_LOG_FILES, encoding="utf-8")
                handler.setFormatter(logging.Formatter("%(message)s"))
                self._file_log = logging.Logger(f"qa403.app.{id(self)}", logging.INFO)     # its own: nothing else writes here
                self._file_log.addHandler(handler)
            except OSError:
                self._file_log = None
        self._canned_pub: Optional[List[dict]] = None   # the built-in recipes as listed (they don't change while the app runs)
        self._canned_steps: Optional[Dict[str, list]] = None    # and their steps as written
        self._own_cache: Optional[tuple] = None          # (the folder's stamp, the user's recipes checked, the unreadable, as listed)
        self._series_cache: Optional[tuple] = None       # (what the series previews were worked out from, the previews): _series_listed
        self._log_recipe_sync(getattr(store, "recipe_sync", None) or {})
        if project is None and store.prefs().get("openLastAtStart"):
            last = next((e for e in store.recent() if e["exists"]), None)
            project = last["path"] if last else None
        if project:
            try:
                self.session = store.open_project(project)
                self.session.log_later = self._save_log_soon
            except (KeyError, SessionUnreadable) as e:
                self._log("project", f"Couldn't open {project}: {e}")
        left = []                                      # what the project opened at launch carried that couldn't be used
        if self.session is not None:
            self.settings = self._stash_384(self._merge_defaults(self.session.data.get("settings") or {}))
            self.settings["analyzer"]["demo"] = bool(demo)
            left = self._left_out(self.session.data.get("settings") or {})   # logged, as when one is opened later
        self.qa: Optional[QA403] = None
        self.current: Dict[str, Optional[str]] = {m: None for m in ST.MEASUREMENTS}
        self._stamps: Dict[str, int] = {}
        self.window_ask: Optional[dict] = None        # the last thing asked of the window itself: {n, command, args}
        self._ask_n = 0
        self.quit_ask: Optional[dict] = None          # the question the window puts before quitting while something plays: {n, question}
        self._quit_n = 0
        self._asks: Dict[int, list] = {}              # asks waiting for the window's answer: n -> [event, done]
        self._results: Dict[str, Optional[dict]] = Shown(self._stamps, ST.MEASUREMENTS)
        self._fresh_modes()
        self.overlays: Dict[str, List[str]] = {m: [] for m in ST.MEASUREMENTS}
        self._no_project: dict = {}                    # what a project keeps of its own beyond its settings, with none open (noiseLimitAs)
        self._undo: List[dict] = []                    # settings changes to step back through, oldest first, and those undone
        self._redo: List[dict] = []
        # settings a recipe's step set ({(group, key): {recipe, id, name, step, stepName}}), until the person changes them:
        # the page says so, and Undo doesn't step back through them; while a step is being set up, who is setting them
        self.recipe_set: Dict[Tuple[str, str], dict] = {}
        self._setting_for: Optional[dict] = None
        self._set_seq = 0
        self.view = {"page": "thd"}
        self.hookup: Optional[dict] = None
        # Sticky warnings, until cleared: "clipped" (a run's or a live block's input overloaded) and "dropped" (live mode
        # lost data: the Mac fell behind, or the output queue ran dry). Each {count, first, last, where}.
        self.alerts: Dict[str, dict] = {}
        # held while a WAV and its notes are put in place (export_run_audio): two exports never interleave their files
        self._publish_lock = threading.Lock()
        self.job: Optional[Job] = None
        self.char_job: Optional[Job] = None            # the last characterisation, its ending kept apart from a project's job
        self.jobs: Dict[str, Job] = {}
        self.job_count = 0
        self.reports_writing = 0                       # reports being written of the open project: it stays open meanwhile
        self._relocking: Optional[threading.Event] = None    # the relock being measured: set to stop it
        if self.session is not None:                   # a project opened at launch: its jobs' ids go on from its count
            self.job_count = self._jobs_used(self.session)
        self.live: Optional[LiveBench] = None
        self.lives = 0                                 # live sessions started: each one's number (state's live.id)
        # live mode's last view, held after it stopped (Stop, the output light, a stop the app made): what the window
        # drew last, and what Keep needs to keep it. None while live runs, and once a run, live, Keep or another project
        # has taken its place (_freeze_live)
        self.frozen: Optional[dict] = None
        self.idle = None
        self._left_said: Optional[str] = self._left_out_said(left)  # what the open project left out (a Connect keeps it on show)
        self.error: Optional[str] = self._left_said                # said in the window too, not only in the log
        self._connect_said: Optional[str] = None         # what the last Connect that failed said (kept across a project change)
        for r in self.session.runs if self.session else []:     # a reopened project shows each measurement's last run
            self.current[r["meas"]] = r["id"]
        # DAC work [design 12.3, 4.1]: the stream held for the session (opened on first use, given back on Release or at
        # quitting), a folder made for it when the store has no config folder, the last `dac` run read, and the restore
        # records an earlier session left, applied now where their device is attached
        self._dac_held: Optional[dict] = None
        # [design 12.6]: DAC checks that could not be made, by their key (_dac_key): (when, why); one kept since clears it
        self._dac_check_failed: Dict[tuple, Tuple[str, str]] = {}
        # [design 4.3]: a player of test files whose process could not be confirmed to have ended: no other plays
        # until it has
        self._dac_stuck_player: Any = None
        self._dac_tmp: Optional[Path] = None
        self._dac_last_cache: Optional[tuple] = None
        self._dac_restore_at_start(bool(demo))

    def capture_384_state(self) -> dict:
        """Whether 384 kHz capture is offered for the analyzer connected, and why (app.check384.state): offered once
        its own 384 kHz check has passed in both parts with the firmware it runs now (the owner, 15 December 2026).
        {available, case, words, why, checkedAt, parts}. A test may force it (the constructor's capture_384)."""
        from . import check384 as CK
        qa = getattr(self, "qa", None)
        connected = bool(qa is not None and qa.connected)
        serial = ((qa.info.serial if qa.info else "") or "") if connected else ""
        firmware = self._unit_firmware(qa) if connected else None
        parts = None
        if connected and serial:
            if getattr(self, "_baselines", None) is None:
                self._baselines = self.store.baselines()
            parts = CK.kept_in(self._baselines, self._c384_key((bool(self.settings["analyzer"].get("demo")), serial)))
        st = CK.state(parts, connected=connected, firmware=firmware)
        forced = getattr(self, "_384_forced", None)
        if forced is True:
            st.update(available=True, case="forced", words="Offered without a check, for tests only", why=CK.WHY["forced"])
        elif forced is False and st["available"]:
            st.update(available=False, case="notChecked", words="Not checked on this analyzer", why=CK.WHY["notChecked"])
        if connected:
            self._384_last = (serial, firmware, bool(st["available"]))
        return st

    def _c384_job(self) -> Optional[Job]:
        """The 384 kHz check's job while it is running or waiting, else None."""
        j = self.job
        return j if j is not None and j.kind == "check384" and j.state in ("running", "waiting") else None

    def _need_no_check384(self, what: str) -> None:
        """(the lock held) While the 384 kHz check runs or waits, no settings change (the owner's decision of 16 December
        2026): 409 busy, the words naming the check."""
        j = self._c384_job()
        if j is not None:
            raise ApiError(409, "busy", f"The 384 kHz check is running (job {j.id}): wait for it or cancel it before you {what}.")

    def _vp(self, s: dict, patch: dict, **kw) -> dict:
        """ST.validate_patch with 384 kHz as offered for the analyzer connected now, and the words of its case."""
        st = self.capture_384_state()
        return ST.validate_patch(s, patch, capture_384=bool(st["available"]), why_384=st["words"], **kw)

    def _capture_384(self) -> bool:
        """384 kHz capture may be turned on now (capture_384_state)."""
        return bool(self.capture_384_state()["available"])

    def _refused_384(self) -> str:
        """Why 384 kHz capture is refused now, in words that say which case (ST.refused_384_words)."""
        return ST.refused_384_words(self.capture_384_state()["words"])

    _384_KEYS = (("analyzer", "rate"), ("analyzer", "capture384"), ("dac", "capture"), ("dac", "bandEdge"))
    _384_GROUPS = {"analyzer": ("rate", "capture384"), "dac": ("capture", "bandEdge")}    # each pair goes together

    def _stash_384(self, s: dict) -> dict:
        """(the lock held) Settings that ask for 384 kHz, before an analyzer is identified (at launch, a project opened,
        every connection): what they ask kept aside, key group by key group (_384_wanted: the analyzer's rate and switch;
        a DAC's capture and band edge), for the open project (in its file meanwhile: _kept_settings), and the settings
        shown at 192 kHz. Nothing is opened at 384 kHz on them until _honour_384."""
        a, d = s.get("analyzer") or {}, s.get("dac") or {}
        asks = {"analyzer": a.get("capture384") == "On" or int(a.get("rate") or 0) == P.CAPTURE_RATE,
                "dac": str(d.get("capture")) == str(P.CAPTURE_RATE)}
        if any(asks.values()):
            w = dict(getattr(self, "_384_wanted", None) or {})
            for g, ks in self._384_GROUPS.items():
                if asks[g]:
                    for k in ks:
                        w[f"{g}.{k}"] = copy.deepcopy((s.get(g) or {}).get(k))
            self._384_wanted = w
            s = self._no_384(s, allowed=False)
        return s

    def _drop_wanted(self, groups: Any) -> None:
        """What was kept aside for these key groups goes (a change the person made to them, saved)."""
        w = getattr(self, "_384_wanted", None)
        if not w or not groups:
            return
        w = {gk: v for gk, v in w.items() if gk.partition(".")[0] not in groups}
        self._384_wanted = w or None

    def _kept_settings(self, s: dict, without: Any = ()) -> dict:
        """The settings as the project's file keeps them: with what asked for 384 kHz, while it waits to be honoured (but
        the key groups `without`, which a change being saved names)."""
        w = getattr(self, "_384_wanted", None)
        if not w:
            return s
        out = copy.deepcopy(s)
        for gk, v in w.items():
            g, _, k = gk.partition(".")
            if g not in (without or ()) and isinstance(out.get(g), dict):
                out[g][k] = copy.deepcopy(v)
        return out

    def _honour_384(self) -> None:
        """(the lock held) The analyzer just opened (at 192 kHz or below, or already running) and identified: settings
        kept aside that ask for 384 kHz are put back where its own check has passed with the firmware it runs, the
        analyzer opened again at 384 kHz where they ask for that rate and it isn't there already (the same unit, by its
        serial and firmware); else they stay at 192 kHz and the log says which case. A unit lost on the way does not use
        the request up: it waits for the next analyzer identified."""
        w = getattr(self, "_384_wanted", None)
        if not w:
            return
        if self.qa is None or not self.qa.connected:
            return
        self._384_wanted = None
        st = self.capture_384_state()
        if not st["available"]:
            self._log("analyzer", f"The settings asked for the 384 kHz sample rate, greyed out for this analyzer "
                                  f"({st['words']}): at 192 kHz.")
            return
        a, d = self.settings["analyzer"], self.settings.get("dac")
        if "analyzer.capture384" in w or "analyzer.rate" in w:
            a["capture384"] = "On" if (w.get("analyzer.capture384") == "On"
                                       or int(w.get("analyzer.rate") or 0) == P.CAPTURE_RATE) else a.get("capture384", "Off")
        if isinstance(d, dict) and w.get("dac.capture") is not None:
            d["capture"], d["bandEdge"] = w["dac.capture"], w.get("dac.bandEdge", d.get("bandEdge"))
        if int(w.get("analyzer.rate") or 0) == P.CAPTURE_RATE:
            if int(self.qa.sample_rate) == P.CAPTURE_RATE:
                a["rate"] = P.CAPTURE_RATE             # already there (and found passed): the settings follow
            else:
                try:
                    self._rate_in_job(types.SimpleNamespace(qa=self.qa), P.CAPTURE_RATE)
                except Exception as e:                 # noqa: BLE001  another unit answered, or it was lost on the way
                    self.settings = self._no_384(self.settings, allowed=False)
                    self._log("analyzer", f"The 384 kHz sample rate the settings asked for could not be opened "
                                          f"({e or type(e).__name__}): at 192 kHz.")
                    if self.qa is None or not self.qa.connected:
                        # not used up: the next analyzer identified judges it. But an analyzer that opens at 192 kHz
                        # and is lost each time it is opened again at 384 kHz is tried twice, no more: the request is
                        # then given up, said, and it is connected at 192 kHz (never a connection that cannot end)
                        tries = getattr(self, "_384_tries", 0)
                        self._384_wanted = w if tries == 0 else None
                        if tries:
                            self._log("analyzer", "The analyzer was lost twice as it was opened at 384 kHz: the settings' "
                                                  "request for that rate is given up, at 192 kHz.")
                        self._384_tries = tries + 1
                        try:
                            self.connect()
                        except ApiError:
                            pass
                        finally:
                            self._384_tries = tries
                    return
        self._log("analyzer", f"The 384 kHz sample rate as the settings asked: {st['words'].rstrip('.')}.")

    @staticmethod
    def _held_384(s: dict) -> bool:
        """Settings that hold 384 kHz capture: turned on, at that rate, or a DAC's capture there."""
        a, d = s.get("analyzer") or {}, s.get("dac") or {}
        return (a.get("capture384") == "On" or int(a.get("rate") or 0) == P.CAPTURE_RATE
                or str(d.get("capture")) == str(P.CAPTURE_RATE))

    def _no_384(self, s: dict, allowed: Optional[bool] = None) -> dict:
        """Settings as they may stand while 384 kHz capture is greyed out (capture_384_state, unless `allowed` says):
        off, and no rate above 192 kHz (the analyzer's and a DAC's capture alike), whatever a project, a setup or a
        template saved earlier says."""
        if not (self._capture_384() if allowed is None else allowed):
            a = s["analyzer"]
            a["capture384"] = "Off"
            if int(a.get("rate") or 0) == P.CAPTURE_RATE:
                a["rate"] = 192000
            d = s.get("dac")
            if isinstance(d, dict) and str(d.get("capture")) == str(P.CAPTURE_RATE):
                # a DAC's capture too ([design 12.8]: one switch), and the band it reads to within what 192 kHz reads
                # (0.45 of it)
                d["capture"] = 192000
                d["bandEdge"] = min(float(d.get("bandEdge") or 0.0), ST.DAC_READ_SHARE * 192000)
        return s

    @staticmethod
    def _merge_defaults(saved: dict) -> dict:
        s = ST.defaults()
        saved = ST.renamed_keys(saved)                      # keys renamed since the version that saved it
        for g, kv in saved.items():
            if g in s and isinstance(kv, dict):
                for k, v in kv.items():
                    if k in s[g] and not ST.retired_choice(g, k, v):     # (a choice no longer offered: its default)
                        s[g][k] = v
        kind = s["session"].get("kind")
        if not isinstance(kind, str) or (kind and not RC.ID_RE.match(kind)) or kind in RETIRED_KINDS:
            s["session"]["kind"] = ""                # a kind that is no longer one (the headphone amplifier before it was two): none put forward
        # any other recipe's id is kept, even one that isn't in the recipe folder here: it comes back when the file does
        imd = saved.get("imd")
        if isinstance(imd, dict) and "sum" not in imd and imd.get("ccifRef") == "One tone":
            # Saved before the IMD conventions became settings (November 2026), when "One tone" was simply the default:
            # it takes today's default with the rest. A choice of "One tone" made since is saved beside `sum`, and stays.
            s["imd"]["ccifRef"] = ST.SCHEMA["imd"]["ccifRef"].default
        # the project's own weighting curve, its response calibration and correction curve, and its limits on other
        # readings and limit curves, beside the settings: each passes the same check as when it is set, and one that
        # fails is dropped (one NaN written into project.json had GET /state answer 500 for good)
        checked, _ = Controller._checked_extras(saved)
        s.update(checked)
        if isinstance(saved.get("speaker"), dict):           # and the loudspeaker impedance it predicts responses into
            s["speaker"] = saved["speaker"]
        return s

    # -- revisions ------------------------------------------------------------------------------------------------------
    def _bump(self) -> None:
        if getattr(self, "quit_ask", None) is not None:
            self._quit_ask_follows()
        self.rev += 1
        self.cond.notify_all()

    def _on_capture(self, seconds: Optional[float]) -> None:
        """The analyzer's word that a block started streaming (and should take this long) or ended (None): the job on
        show carries it, and while one runs the state is bumped once a second so a long capture visibly moves."""
        job = self.job
        if job is None or job.state not in ("running", "waiting"):
            return
        # This runs on the analyzer's own thread, whose end the lock's holder may be waiting for (a live restart joining
        # its probe): never wait on the lock here. The ticker bumps within a second anyway. The capture changes under
        # the ticker's lock, where the ticker takes its last look: a block that starts as it retires starts the next
        with self._tick_lock:
            job.capture = (time.monotonic(), float(seconds)) if seconds else None
            if job.capture is not None and self._capture_ticker is None:
                self._capture_ticker = threading.Thread(target=self._tick_capture, name="qa403-app-capture", daemon=True)
                self._capture_ticker.start()
        if self.lock.acquire(timeout=0.02):
            try:
                self._bump()
            finally:
                self.lock.release()

    def _tick_capture(self) -> None:
        while True:
            time.sleep(1.0)
            with self._tick_lock:                      # looked at where a capture is published (_on_capture)
                job = self.job
                if job is None or job.capture is None or job.state != "running":
                    self._capture_ticker = None
                    return
            with self.lock:
                self._bump()

    def wait(self, after: int, timeout: float) -> int:
        with self.cond:
            end = time.monotonic() + max(0.0, min(timeout, 60.0))
            while self.rev <= after:
                left = end - time.monotonic()
                if left <= 0:
                    break
                self.cond.wait(left)
            return self.rev

    # -- the analyzer ---------------------------------------------------------------------------------------------------
    def connect(self, demo: Optional[bool] = None, rate: Optional[int] = None) -> dict:
        with self.lock:
            self._need_idle_analyzer("connect")
            patch = {}
            if demo is not None and not isinstance(demo, bool):    # "false" is not false: only true or false is taken
                raise ApiError(400, "bad_request", "demo is true (the simulated analyzer) or false (the real one).")
            if demo is not None:
                patch["demo"] = demo
            if rate is not None:
                patch["rate"] = rate
            new = self.settings
            if patch:
                st384 = self.capture_384_state()
                try:
                    new = ST.validate_patch(self.settings, {"analyzer": patch}, capture_384=bool(st384["available"]),
                                            why_384=st384["words"])
                except ST.Refused384 as e:                 # 384 kHz where it is not offered: which case, said
                    raise ApiError(409, "not_available", "The 384 kHz sample rate is greyed out: " + ST.refused_384_rest(st384["words"]),
                                   group=e.group, key=e.key, case=st384["case"]) from None
                except ST.SettingsError as e:              # a rate that isn't one: the caller's mistake, and nothing is let go of
                    raise ApiError(400, "invalid_setting", str(e), group=e.group, key=e.key) from None
                if patch.get("rate") is not None and int(new["analyzer"]["rate"]) == P.CAPTURE_RATE:
                    new["analyzer"]["capture384"] = "On"   # (asked by its rate: the switch that offers it, with it)
                if patch.get("rate") is not None:
                    self._drop_wanted({"analyzer"})        # a rate asked now wins over what was kept aside
            # the owner's decision (16 December 2026): every connection opens at 192 kHz or below; settings that ask
            # for 384 kHz are kept aside meanwhile (nothing lost), and honoured once the analyzer that opened has been
            # identified and its own check found passed (_honour_384, below)
            new = self._stash_384(copy.deepcopy(new))
            self._stop_live_and_idle("the analyzer was connected again")
            self._close_qa()
            switched = bool(self.settings["analyzer"].get("demo")) != bool(new["analyzer"].get("demo"))
            self._demo_withdraw(self.settings, new)
            self.settings = new
            if switched:                               # as the same switch made by a settings patch (patch_settings),
                if self._dac_held is not None:         # before the new connection is tried [design 4.1]: the held DAC
                    self._dac_settle_hold("demo mode was switched")     # let go of, the records waiting tried
                self._dac_restore_at_start(bool(new["analyzer"].get("demo")))
            a = self.settings["analyzer"]
            try:
                if a["demo"]:
                    self._demo_stage = None
                    if self.fake_factory:
                        fake = self.fake_factory()
                    else:
                        kw, self._demo_stage = demo_fake_kwargs(a.get("demoDevice", "Loopback"))
                        fake = FakeAnalyzer(realtime=self.fake_realtime, **kw)
                    qa = QA403(fake, sample_rate=int(a["rate"]), settle_s=BL.settle_wait(a["settle"], None), relock_s=0.0,
                               keepalive_s=P.KEEPALIVE_S, capture_384=False)
                else:
                    qa = QA403(sample_rate=int(a["rate"]), settle_s=BL.settle_wait(a["settle"], None), relock_s=BL.relock_wait(a["relock"], None),
                               keepalive_s=P.KEEPALIVE_S, capture_384=False)
                qa.output_pin = None if a.get("outRange", "Auto") == "Auto" else int(a["outRange"])
                qa.on_lost = self._keepalive_lost(qa)
                qa.connect()
            except AnalyzerNotFound as e:
                self.error = str(e)
                self._connect_said = self.error
                self._bump()
                raise ApiError(409, "analyzer_not_found", str(e), demoAvailable=True)
            except AnalyzerBusy as e:
                self.error = str(e)
                self._connect_said = self.error
                self._bump()
                raise ApiError(409, "analyzer_busy", str(e), demoAvailable=True)
            except QA403Error as e:
                self.error = str(e)
                self._connect_said = self.error
                self._bump()
                raise ApiError(502, "analyzer_error", str(e))
            except Exception as e:                    # noqa: BLE001  anything else on the way (libusb's own, a missing library): said the same way
                self.error = f"The analyzer couldn't be opened: {type(e).__name__}: {e}"
                self._connect_said = self.error
                self._bump()
                raise ApiError(502, "analyzer_error", self.error) from None
            self.qa = qa
            qa.on_capture = self._on_capture
            if self.error != self._left_said:          # what the project left out is the project's, not the analyzer's: it stays
                self.error = None
            self._apply_unit(qa)
            self._unit_label_for(qa)                  # the unit gets its random label when the program first sees it [design F10 step 1, 5]
            self._log("analyzer", f"Connected: {'simulated QA403 (demo)' if a['demo'] else 'QA403 ' + (qa.info.serial if qa.info else '')} at {a['rate'] // 1000} kHz")
            self._honour_384()
            try:
                self._save_settings()
            except OSError as e:                       # (connected: what could not be written is said, never "not changed")
                self.error = f"Connected, but the project file couldn't be written ({self._os_words(e)})."
            self._bump()
            return self.status()

    def _demo_withdraw(self, old: dict, new: dict) -> None:
        """(the lock held) Demo mode turned on or off: the analyzer the hookup was confirmed on is let go of, so the
        confirmation goes with it (one given to the simulation, where nothing is wired, never lets the real outputs play)."""
        was, now = bool(old["analyzer"].get("demo")), bool(new["analyzer"].get("demo"))
        if was != now and self.hookup is not None:
            self.hookup = None
            self._log("hookup", f"Hookup withdrawn: demo mode turned {'on' if now else 'off'}. Confirm it again before anything plays.")

    def disconnect(self) -> dict:
        with self.lock:
            self._need_idle_analyzer("disconnect")
            self._reconnect_stop.set()                 # and stop looking for one that was lost
            self._stop_live_and_idle("the analyzer was disconnected")
            self._close_qa()
            if self.error == self.LOOKING:
                self.error = None
            self._log("analyzer", "Disconnected")
            if self.hookup is not None:                # let go of, the analyzer may be rewired or swapped before Connect
                self.hookup = None
                self._log("hookup", "Hookup withdrawn: the analyzer was disconnected. Confirm it again before anything plays.")
            self._bump()
            return self.status()

    def _keepalive_lost(self, qa):
        """For the analyzer's keepalive thread: it found the analyzer gone. Marked from a thread of its own, so the
        keepalive thread never waits on the controller's lock."""
        def mark():
            with self.lock:
                if self.qa is qa and qa.connected:
                    self._lost(qa)
                    self._bump()
        return lambda err: threading.Thread(target=mark, name="qa403-app-lost", daemon=True).start()

    def analyzer_record(self, qa=None) -> dict:
        """What made a run: stored with it, so a report or a re-analysis later describes the analyzer that measured."""
        qa = qa or self.qa
        if qa is None:
            return {}
        out = {"serial": qa.info.serial if qa.info else "", "firmware": qa.firmware,
               "demo": bool(self.settings["analyzer"]["demo"]), "rate": qa.sample_rate,
               "calibrated": qa.calibration is not None, "telemetry": qa.telemetry,
               # the unit's own loopback delay where Check the analyzer fitted one at this rate (D4), else the constant
               "loopbackDelayFrames": (getattr(qa, "unit", None) or {}).get("loopbackDelayFrames") or LOOPBACK_DELAY_FRAMES.get(qa.sample_rate),
               "loopbackDelayOwn": (getattr(qa, "unit", None) or {}).get("loopbackDelayFrames") is not None}
        if int(qa.sample_rate) == P.CAPTURE_RATE:
            # a run at 384 kHz says which of the analyzer's own 384 kHz checks it rested on (its date), so that a report
            # can say it; a run at another rate keeps what it kept before
            st = self.capture_384_state()
            out["check384"] = {"checkedAt": st.get("checkedAt"), "case": st.get("case")}
        if qa.calibration is not None:
            # each range's most it records, volts at the input (the ADC's full count by this unit's calibration): the
            # range form of the export puts 1.0 there, whenever it is exported and whatever is connected then
            from . import export as XP
            try:
                out["adcPeakV"] = XP.adc_peaks(qa.calibration)
            except (KeyError, TypeError, ValueError, AttributeError):
                pass
        return out

    def _lost(self, qa) -> None:
        """The analyzer stopped answering (unplugged): mark it gone, so status says so and Connect starts afresh."""
        try:
            qa.unplugged()
        except Exception:
            pass
        self.error = "The QA403 stopped answering: is it unplugged? Plug it in and connect again."
        self._log("analyzer", "Lost the analyzer")
        if self.hookup is not None:                    # the bench is no longer as it was confirmed
            self.hookup = None
            self._log("hookup", "Hookup withdrawn: the analyzer was unplugged. Confirm it again before anything plays.")
        job = self.job
        if job is not None and job.state in ("running", "waiting"):
            # nothing plays on for it: a DAC's feed or the program's player of the test files stops now, not when the
            # job's next call to the analyzer fails
            self._silence_job(job)
        if job is not None and job.state == "waiting":
            # a job waiting at the bench ends here, as revoke_hookup ends one: cancelled, saying why (a running one fails on
            # its own next call to the analyzer). Else it would wait on, and the looking below would never try.
            job.cancel_why = job.cancel_why or self.LOST
            job.cancel.set()
            job.resume.set()
        self._start_reconnect()

    # -- a lost analyzer is looked for again --------------------------------------------------------------------------------
    RECONNECT_EVERY_S, RECONNECT_FOR_S = 2.0, 900.0
    LOST = "the analyzer stopped answering (unplugged?)"
    LOOKING = ("The QA403 stopped answering: is it unplugged? Plug it back in: the app is looking for it and reconnects by "
               "itself (nothing plays until the hookup is confirmed again).")

    def _start_reconnect(self) -> None:
        """After a loss (the lock held): try to connect again every two seconds, for a quarter of an hour, unless that is
        turned off on the Analyzer page. A job is never interrupted for it, and Disconnect stops the looking."""
        a = self.settings["analyzer"]
        if a.get("reconnect", "On") != "On" or (a["demo"] and not self.reconnect_demo) or getattr(self, "_closing", False):
            return
        if self._reconnect is not None and self._reconnect.is_alive():
            return
        self._reconnect_stop = stop = threading.Event()
        self.error = self.LOOKING
        self._reconnect = threading.Thread(target=self._reconnect_loop, args=(stop,), name="qa403-app-reconnect", daemon=True)
        self._reconnect.start()

    def _reconnect_loop(self, stop: threading.Event) -> None:
        t0 = time.monotonic()
        said = None                                    # the last thing a try said that is worth a line in the log (once each)
        while not stop.wait(self.RECONNECT_EVERY_S):
            with self.lock:
                if stop.is_set() or (self.qa is not None and self.qa.connected):
                    return
                if self.job is not None and self.job.state in ("running", "waiting"):
                    t0 = time.monotonic()              # the quarter of an hour counts from when a try can first be made
                    continue
                if time.monotonic() - t0 > self.RECONNECT_FOR_S:
                    self.error = "The QA403 stopped answering and hasn't come back in a quarter of an hour: the app has stopped looking. Plug it in and press Connect."
                    self._log("analyzer", "Stopped looking for the analyzer")
                    self._bump()
                    return
                try:
                    self.connect()
                except Exception as e:                 # noqa: BLE001  whatever a try meets, the looking goes on
                    self.error = self.LOOKING          # still away: say what is happening, not what the last try said
                    words = None if isinstance(e, ApiError) and e.code == "analyzer_not_found" else \
                        e.message if isinstance(e, ApiError) else f"{type(e).__name__}: {e}"
                    if words and words != said:        # (not there at all is what looking means: no line for it)
                        said = words
                        self._log("analyzer", f"Looking for the analyzer: a try to connect failed ({words}). Still looking.")
                    continue
                self._log("analyzer", "The analyzer is back: reconnected by itself. The hookup has to be confirmed again.")
                self._bump()
                return

    def reconnecting(self) -> bool:
        if self.qa is not None and self.qa.connected:       # found: the looking is over, whatever its thread is still finishing
            return False
        return self._reconnect is not None and self._reconnect.is_alive() and not self._reconnect_stop.is_set()

    def _close_qa(self) -> None:
        if self.qa is not None:
            try:
                self.qa.close()
            except Exception:
                pass
            self.qa = None

    def _need_qa(self) -> QA403:
        if self.qa is None or not self.qa.connected:
            raise ApiError(409, "not_connected", "Not connected to an analyzer: connect first (POST /api/v1/connect).")
        return self.qa

    def _need_idle_analyzer(self, what: str) -> None:
        if getattr(self, "_closing", False):           # shutdown has begun: nothing new starts
            raise ApiError(409, "busy", f"The app is quitting: it doesn't {what} now.")
        if self.job is not None and self.job.state in ("running", "waiting"):
            raise ApiError(409, "busy", f"A measurement is running (job {self.job.id}): wait for it or cancel it before you {what}.")
        if self._relocking is not None:
            raise ApiError(409, "busy", f"The relock is being measured: wait for it, or turn the outputs off to stop it, before you {what}.")

    def _need_no_report(self, what: str) -> None:
        """Refused while a report of the open project is being written: the report and its log line are that project's."""
        if self.reports_writing:
            raise ApiError(409, "busy", f"A report of this project is being written: wait for it before you {what}.")

    def _unit_label_for(self, qa) -> Optional[str]:
        """The connected unit's random label (app.export.unit_label), the one its exports carry: given the first time
        the program sees the unit, at connect, and shown beside its serial in the status so the owner can tell which
        unit an export's label names. Kept here once read, so a status doesn't read the settings file."""
        serial = (qa.info.serial if qa is not None and qa.info else "") or ""
        if not serial:
            return None
        seen = self.__dict__.setdefault("_unit_labels_seen", {})
        if serial not in seen:
            from . import export as XP
            said: List[str] = []
            try:
                seen[serial] = XP.unit_label(self.store, serial, said)
            except (OSError, ValueError, TypeError):
                return None
            finally:
                for w in said:                 # a table of labels set aside is said, never passed over in silence
                    self._log("analyzer", w)
        return seen[serial]

    def status(self) -> dict:
        qa = self.qa
        connected = bool(qa and qa.connected)
        # the line naming what the open project's settings left out is the project's (the state's error carries it), not
        # why the analyzer isn't connected: after a Disconnect it stood as the analyzer's reason in the window
        said = None if self.error is not None and self.error == self._left_said else self.error
        out = {"connected": connected, "demo": bool(self.settings["analyzer"]["demo"]), "error": said}
        if connected:
            out.update(serial=qa.info.serial if qa.info else "", rate=qa.sample_rate, inputRange=qa.input_range,
                       outputRange=qa.output_range, armed=qa.armed, outputWiring=qa.output_wiring if qa.armed else None,
                       firmware=qa.firmware, telemetry=qa.telemetry, clockSettling=round(qa.clock_settling(), 1),
                       linkError=qa.link_error, settleS=round(float(qa.settle_s), 3), unitLabel=self._unit_label_for(qa))
        out["outputOn"] = self._output_on()
        out["reconnecting"] = self.reconnecting()
        return out

    @staticmethod
    def _sounding(session) -> bool:
        """A live session (live mode's, or the tone kept between runs) that is still streaming: one that has failed or
        lost the analyzer has ended its thread and silenced the outputs, whether or not anyone has stopped it yet."""
        return session is not None and bool(getattr(session, "running", False)) and getattr(session, "error", None) is None

    def _output_on(self) -> Optional[str]:
        """What the outputs are playing, in a few words, or None when they are silent. Read from what plays it: a
        live session only while it streams, and a single acquisition while the driver has its block in flight (a block
        already handed to the analyzer plays to its end after a Stop or a withdrawal, armed or not)."""
        lv, qa = self.live, self.qa
        if lv is not None and lv.probing and qa is not None and (qa.armed or getattr(qa, "playing", False)):
            return f"live · {lv.probing}"
        # lv.error is not asked: an analysis that failed leaves the stream, and so the tone, running
        if lv is not None and self._sounding(lv.session) and lv._tone(lv.settings):
            f, dbv, ch = lv._tone(lv.settings)
            drive = lv.drive                               # read once: quit_question comes here without the lock
            if drive:
                dbv = drive["generatorDbv"]
            return f"live · {f:g} Hz · {dbv:+.1f} dBV · {ch}"
        if self._sounding(self.idle):
            return "idle tone"
        job = self.job
        running = job is not None and job.state in ("running", "waiting")
        if qa is not None and getattr(qa, "playing", False):
            if running:
                return f"measuring · {ST.TITLES.get(job.step.get('measurement') or '', '')}"
            if self._relocking is not None:
                return "relock · 1000 Hz · -10.0 dBV"     # the tone measure_relock plays
            return "playing"
        if running and qa is not None and qa.armed:     # between the blocks of a running job
            return f"measuring · {ST.TITLES.get(job.step.get('measurement') or '', '')}"
        if self._relocking is not None and qa is not None and qa.armed:
            return "relock · 1000 Hz · -10.0 dBV"         # the tone measure_relock plays
        return None

    def calibration(self) -> dict:
        with self.lock:
            qa = self._need_qa()
            cal = qa.calibration
            return {"inputs": [{"rangeDbv": r, "L": round(cal.adc_db[r][0], 4), "R": round(cal.adc_db[r][1], 4)} for r in P.INPUT_RANGES_DBV],
                    "outputs": [{"rangeDbv": r, "L": round(cal.dac_db[r][0], 4), "R": round(cal.dac_db[r][1], 4)} for r in P.OUTPUT_RANGES_DBV]}

    # -- settings -------------------------------------------------------------------------------------------------------
    def get_settings(self) -> dict:
        with self.lock:
            return copy.deepcopy(self.settings)

    # -- undo and redo of settings, and a panel's defaults -------------------------------------------------------------------
    UNDO_DEPTH = 60
    UNDO_SKIP = {("analyzer", "demo"), ("analyzer", "demoDevice"), ("analyzer", "capture384")}       # not a setting to step back through

    @staticmethod
    def _undo_keys(old: dict, new: dict) -> List[tuple]:
        """The settings a change touched that undo steps back through: everything but how a graph is looked at (the
        limits count: they are kept as view settings only because they need no new run)."""
        out = []
        for g, fields in ST.SCHEMA.items():
            for k, f in fields.items():
                if (g, k) in Controller.UNDO_SKIP or (f.kind == "view" and g != "limits"):
                    continue
                if old[g].get(k) != new[g].get(k):
                    out.append((g, k))
        return out

    def _undo_entry(self, keys: List[tuple], values: dict) -> dict:
        return {"patch": {g: {k: copy.deepcopy(values[g][k]) for gg, k in keys if gg == g} for g in dict.fromkeys(g for g, _ in keys)},
                "labels": list(dict.fromkeys(ST.label_now(g, k, self.settings)[0] for g, k in keys))[:6], "n": len(keys),
                "where": list(dict.fromkeys(ST.TITLES.get(g, {"session": "Project", "path": "Signal path", "analyzer": "Analyzer",
                                                               "limits": "Limits"}.get(g, g)) for g, _ in keys))[:3]}

    def _recipe_running(self) -> Optional[Job]:
        job = self.job
        return job if job is not None and job.kind == "recipe" and job.state in ("running", "waiting") else None

    def _no_undo_in_recipe(self, what: str) -> None:
        job = self._recipe_running()
        if job is not None:
            raise ApiError(409, "busy", f"A sequence is running (job {job.id}, {job.recipe['name']}): its steps set the settings, so "
                                        f"nothing is {what} until it ends.")

    def undo_info(self) -> dict:
        """What Undo and Redo would do: {"undo": {labels, where, n} or None, "redo": ...}. While a recipe runs, neither is
        offered (its steps are setting the settings); `recipe` is then true."""
        with self.lock:
            pub = lambda st: None if not st else {k: st[-1][k] for k in ("labels", "where", "n")}        # noqa: E731
            if self._recipe_running() is not None:
                return {"undo": None, "redo": None, "depth": len(self._undo), "recipe": True}
            return {"undo": pub(self._undo), "redo": pub(self._redo), "depth": len(self._undo), "recipe": False}

    def _forget_undo(self, keys: set) -> None:
        """Undo and Redo no longer step back through these settings (a recipe set them): each step that touched them
        keeps only its other settings, and a step left with none goes (the lock held)."""
        for stack in (self._undo, self._redo):
            kept = []
            for entry in stack:
                left = [(g, k) for g, kv in entry["patch"].items() for k in kv if (g, k) not in keys]
                if len(left) == entry["n"]:
                    kept.append(entry)
                elif left:
                    kept.append(self._undo_entry(left, {g: dict(kv) for g, kv in entry["patch"].items()}))
                    if ("limits", "noise") in left and "noiseLimitAs" in entry:     # what the limit was set as goes with it
                        kept[-1]["noiseLimitAs"] = entry["noiseLimitAs"]
            stack[:] = kept

    def _mark_recipe_set(self, patch: dict) -> None:
        """A recipe's step set these (the lock held): the page says so until the person changes them, and Undo doesn't
        step back through them."""
        by = self._setting_for
        keys = {(g, k) for g, kv in patch.items() if isinstance(kv, dict) and g in ST.SCHEMA for k in kv if k in ST.SCHEMA[g]}
        for gk in keys:
            self.recipe_set[gk] = dict(by)
        self._forget_undo(keys)

    def recipe_set_info(self) -> Dict[str, dict]:
        """The settings recipes set and nobody has changed since, by group: {group: {text, recipe, name, step, stepName,
        keys}} (`step` counting from 1; `text`: "Set by the sequence “Line stage”, step 2"). The last step to set any of a
        group's settings names it."""
        with self.lock:
            out: Dict[str, dict] = {}
            for (g, k), by in self.recipe_set.items():
                e = out.get(g)
                if e is None or (by["seq"] > e["seq"]):
                    e = out[g] = dict(by, keys=list(e["keys"]) if e else [])
                e["keys"].append(k)
            for e in out.values():
                e.pop("seq", None)
                e["text"] = f"Set by the sequence “{e['name']}”, step {e['step']}"
            return out

    def _step(self, back: bool) -> dict:
        with self.lock:
            self._need_no_check384("undo or redo a change")
            self._no_undo_in_recipe("undone or made again")
            src, dst = (self._undo, self._redo) if back else (self._redo, self._undo)
            if not src:
                raise ApiError(409, "nothing_to_undo" if back else "nothing_to_redo", "Nothing to undo." if back else "Nothing to redo.")
            entry = src[-1]                            # taken off only once it has gone through (a busy refusal keeps it)
            keys = [(g, k) for g, kv in entry["patch"].items() for k in kv]
            other = self._undo_entry(keys, self.settings)            # the way back from where this step lands
            if ("limits", "noise") in keys:            # and what the noise limit there was set as (a floor or a ceiling)
                self._noise_limit_as()
                other["noiseLimitAs"] = dict((self.session.data if self.session is not None else self._no_project)["noiseLimitAs"])
            try:
                r = self.patch_settings(entry["patch"], record=False, limit_as=entry.get("noiseLimitAs"))
            except ApiError as e:
                if e.code in ("busy", "not_saved"):    # passing: the step stays, to be tried again
                    then = "The step is kept: try again when it ends." if e.code == "busy" else "The step is kept: try again."
                else:                                  # never to pass: dropped, so the older steps can still be reached
                    src.pop()
                    then = f"The step was dropped from {'Undo' if back else 'Redo'}."
                done, why = "undone" if back else "made again", str(e).rstrip(" .")
                raise ApiError(409, "cannot_undo", f"That change can't be {done} as things stand: {why}. {then}")
            src.pop()
            dst.append(other)
            self._bump()
            return dict(r, did={"labels": entry["labels"], "where": entry["where"], "n": entry["n"]}, **self.undo_info())

    def undo(self) -> dict:
        """Take back the last change to the settings (one step of up to sixty; graph views aren't steps)."""
        return self._step(True)

    def redo(self) -> dict:
        """Make again the change last undone (until something else is changed)."""
        return self._step(False)

    def set_defaults(self, keys: List[str]) -> dict:
        """Put settings back to what a new project has: keys are "group.key" (a panel of a measurement's page sends its
        own). One step for Undo."""
        if not isinstance(keys, list) or not keys:
            raise ApiError(400, "bad_request", "keys: a list of group.key.")
        patch: Dict[str, dict] = {}
        for item in keys:
            g, _, k = str(item).partition(".")
            k = ST.renamed_key(g, k)                         # (a key renamed since an earlier version: its new name)
            if g not in ST.SCHEMA or k not in ST.SCHEMA[g]:
                raise ApiError(400, "invalid_setting", f"No setting {item}.")
            if g in ("session", "analyzer"):
                raise ApiError(400, "bad_request", f"{item}: the project's and the analyzer's own details have no defaults to go back to.")
            if g != "limits" or k == "on":
                with self.lock:
                    if self.settings[g].get(k) != ST.SCHEMA[g][k].default:
                        patch.setdefault(g, {})[k] = ST.SCHEMA[g][k].default
        # a limit's: its project's kind's (limit_defaults), worked out against the settings as this call leaves them (a
        # Noise limit metric put back with it); a limit with no default in its metric is left as it is
        with self.lock:
            after = copy.deepcopy(self.settings)
            for g, kv in patch.items():
                after[g].update(kv)
            d = self.limit_defaults(after)["values"]
            for item in keys:
                g, _, k = str(item).partition(".")
                if g == "limits" and k != "on" and k in d and self.settings["limits"].get(k) != d[k]:
                    patch.setdefault("limits", {})[k] = d[k]
        if not patch:
            return {"settings": self.get_settings(), "changes": self.all_changes(), "changed": 0}
        return dict(self.patch_settings(patch), changed=sum(len(v) for v in patch.values()))

    def patch_settings(self, patch: dict, record: bool = True, limit_as: Optional[dict] = None, person: bool = False) -> dict:
        """Change settings. `person`: the route that answers a person's change (PATCH /settings): a reconnect that fails
        once the change is saved goes into the error line and the change is answered as made; every other caller (the
        program's own: a DAC run's change of rate, Undo, a sequence's step) gets that failure raised. Every change is
        written into the open project before any of it is made (0.31.0): one the file can't take is 500 not_saved."""
        renamed: List[str] = []
        patch = ST.renamed_keys(patch, renamed)          # a key renamed since an earlier version: taken, and said
        with self.lock:
            self._need_no_check384("change a setting")
            rate = self.qa.sample_rate if self.qa is not None else None
            asked = patch.get("analyzer") if isinstance(patch, dict) and isinstance(patch.get("analyzer"), dict) else {}
            if isinstance(patch, dict) and isinstance(patch.get("session"), dict) and "kind" in patch["session"]:
                self._check_kind(patch["session"]["kind"], self.settings["session"].get("kind"))
            st384 = self.capture_384_state()
            try:
                new = ST.validate_patch(self.settings, patch, rate=None, capture_384=bool(st384["available"]),
                                        why_384=st384["words"])
                unit = self._unit_for_kind(new["session"], self.settings["session"], patch.get("session") if isinstance(patch, dict) else None)
                if unit:
                    new = ST.validate_patch(new, {"session": {"ratedUnit": unit}})
            except ST.Refused384 as e:
                # the value as taken asks for 384 kHz where it is not offered: which case, said (the analyzer's two keys
                # 409 not_available; a DAC's capture a 400, as a setting it can't take, its case carried too)
                if e.group == "analyzer":
                    raise ApiError(409, "not_available", "The 384 kHz sample rate is greyed out: " + ST.refused_384_rest(st384["words"]),
                                   group=e.group, key=e.key, case=st384["case"]) from None
                raise ApiError(400, "invalid_setting", str(e), group=e.group, key=e.key, case=st384["case"]) from None
            except ST.SettingsError as e:
                raise ApiError(400, "invalid_setting", str(e), group=e.group, key=e.key)
            # a rate chosen now wins over what was kept aside, key group by key group, once the change is saved
            named384 = {g for g, ks in self._384_GROUPS.items() if isinstance(patch.get(g), dict) and any(k in patch[g] for k in ks)}
            old = self.settings
            a0, a1 = old["analyzer"], new["analyzer"]
            device_changed = a0.get("demoDevice") != a1.get("demoDevice")
            if device_changed:                         # the demo device's own details fill the Project page's empty fields
                extra = self._demo_fill(new, a0.get("demoDevice"), a1["demoDevice"], patch.get("session") if isinstance(patch, dict) else None)
                if extra:
                    new = ST.validate_patch(new, extra)
            said = patch.get("session") if isinstance(patch, dict) and isinstance(patch.get("session"), dict) else {}
            if "ratedLoad" not in said:
                # only the person naming a load puts the rating into it (F4): editing the rating, its unit or what is
                # connected leaves it into the load it is into, the one named with it while a recipe's step has left
                # another on the page (ratedLoad kept: "20 W into 8 Ω" with the 16 Ω a step left), or none (a recipe's
                # own patch, connecting another load, says ratedLoad itself). Naming one, the one a step left connected
                # too (Rated into sends it again), puts it into that one, whether the rating was into none (no step's
                # load stands in for it) or into the one named with it; a load filled in by the demo device too
                if "load" in said or new["session"].get("load") != old["session"].get("load"):
                    new["session"]["ratedLoad"] = 0.0
            if self._setting_for is None:
                self._project_held(old["session"], new["session"], said)
            reconnect = self.qa is not None and (a0["rate"] != a1["rate"] or a0["demo"] != a1["demo"]
                                                 or (a1["demo"] and device_changed))
            if reconnect or (self.qa is None and a0["demo"] != a1["demo"]):
                self._need_idle_analyzer("change the analyzer")
            # a person's change written into the project before anything of it is made, the driver and live among it:
            # one the file can't take is no change (0.31.0); with it saved, the change is made and said as made
            presaved = self.session is not None
            if presaved:
                self._saved_first(old, new, without=named384)
            self._drop_wanted(named384)
            if (self.qa is not None and not reconnect and not self._acquiring()
                    and (a0["settle"] != a1["settle"] or a0["relock"] != a1["relock"] or a0.get("outRange") != a1.get("outRange"))):
                # the output range pinned or Auto, and the waits (by hand, or "Measured" from the unit's own figures): onto
                # the driver now, before live starts again on them. While a measurement runs it plays by the settings it is
                # recorded with: the change reaches the driver when it ends (_job_main, _repeat_main, measure_relock)
                self._driver_from(self.qa, new)
            stop_reason = None
            if self.live is not None and reconnect:   # live isn't started again on the connection about to be let go of
                stop_reason = ("the sample rate changed" if a0["rate"] != a1["rate"] else
                               "the analyzer changed" if a0["demo"] != a1["demo"] else "the demo device changed") + ": start live again"
                self._stop_live_and_idle(stop_reason)
            elif self.live is not None:
                try:
                    stop_reason = self.live.apply(old, new)
                except (QA403Error, ValueError) as e:
                    stop_reason = str(e)
                if stop_reason:
                    self._stop_live_and_idle(stop_reason)
                    self.error = "Live stopped: " + stop_reason
            by_recipe = self._setting_for is not None
            touched = self._undo_keys(old, new) if record and not by_recipe else []
            limit_was = None
            if not by_recipe:                          # what the noise limit was set as, before a grade switched by hand
                self._noise_limit_as()
                limit_was = dict((self.session.data if self.session is not None else self._no_project)["noiseLimitAs"])
            kept_as = copy.deepcopy(self.session.data.get("noiseLimitAs")) if self.session is not None else None
            self._demo_withdraw(old, new)
            self.settings = new
            if self.hookup is not None and self.hookup_key_of(new) != self.hookup["key"]:
                # a confirmation covers one hookup: once the settings need another it is gone, and putting the setting
                # back (by hand, by Undo) doesn't bring it back; only a new confirmation does. A recipe's load change
                # confirms its own straight after (by Continue); a running measurement's own check stands as it is
                self.hookup = None
                if not by_recipe:
                    self._log("hookup", f"Hookup confirmation lapsed: {self._hookup_changed_words(old, new)}. "
                                        "Confirm it again before anything plays.")
                    job = self.job if self.job is not None and self.job.state in ("running", "waiting") else None
                    # (the characterisation plays on its own sheet's confirmation only, never this one;
                    # what stops it is below, _char_unsafe)
                    if job is not None and job.kind != "characterise" and (
                            getattr(job, "dac_player", None) is not None or getattr(job, "dac_stream", None) is not None
                            or ST.dac_digital(old)):
                        # [design 4.3]: the program plays to what the confirmation named: with it gone (who plays the
                        # files, the route, the device, the DAC) a DAC run stops, its player or stream with it, as a
                        # withdrawal does, whether it already plays or is still preparing (since 0.30.0: both routes)
                        job.cancel_why = job.cancel_why or self.WITHDRAWN
                        job.cancel.set()
                        job.resume.set()
                        self._silence_job(job)
            cj = self.job if self.job is not None and self.job.kind == "characterise" and self.job.state in ("running", "waiting") else None
            if cj is not None:
                why = self._char_unsafe(cj, new)
                if why:                                # a DAC chosen, or the project's ceiling lowered under its level
                    cj.cancel_why = cj.cancel_why or why
                    cj.cancel.set()
                    cj.resume.set()
                    if self.qa is not None:
                        self.qa.disarm()
                    self._log("job", why, job=cj.id)
            if self._dac_held is not None:
                # the held DAC given back once nothing plays to it (in demo it is the simulated analyzer's source, which
                # analogue runs would otherwise read); a job playing on it lets go at its end
                self._dac_settle_hold("the signal no longer comes from that audio device" if a0["demo"] == a1["demo"]
                                      else "demo mode was switched")
            if a0["demo"] != a1["demo"]:               # [design 4.1]: the devices attached changed: records waiting for one are tried
                self._dac_restore_at_start(bool(a1["demo"]))
            if not by_recipe and isinstance(patch, dict) and isinstance(patch.get("limits"), dict) and "noise" in patch["limits"]:
                if isinstance(limit_as, dict) and limit_as.get("limit") == new["limits"].get("noise"):
                    # Undo or Redo putting a limit back: as it was set then, not as the page grades now
                    (self.session.data if self.session is not None else self._no_project)["noiseLimitAs"] = dict(limit_as)
                else:
                    self._noise_limit_as(retag=True)   # set by hand: as the page now grades
            if touched:                                # one step for Undo: the values these settings had
                self._undo.append(self._undo_entry(touched, old))
                if ("limits", "noise") in touched and limit_was is not None:
                    self._undo[-1]["noiseLimitAs"] = limit_was      # and what the noise limit was set as
                del self._undo[:-self.UNDO_DEPTH]
                self._redo.clear()
            if by_recipe:                              # a recipe's step: said on the page, and not a step for Undo
                self._mark_recipe_set(patch)
            elif self.recipe_set and isinstance(patch, dict):      # the person changed some: no longer the recipe's
                for g, kv in patch.items():
                    for k in (kv if isinstance(kv, dict) else ()):
                        self.recipe_set.pop((g, k), None)
            running = None if by_recipe else self._recipe_running()
            if running is not None and isinstance(patch, dict):   # changed by hand while a recipe runs: said if a step then plays otherwise (N1)
                for g, kv in patch.items():
                    for k in (kv if isinstance(kv, dict) else ()):
                        if (old.get(g) or {}).get(k) != (new.get(g) or {}).get(k):
                            running.page_edits.add((g, k))
                            if running.set_edits is not None:
                                running.set_edits.add((g, k))
            if self.idle is not None and (a1.get("idle") != "Keep playing" or self._idle_tone(old) != self._idle_tone(new)
                                          or not self.hookup_holds(new)):
                # "Between runs: outputs off" means now, not after the next run; and the tone plays only at the Level &
                # distortion page's sine, frequency and level, while the hookup stands: a change to either stops it
                self._stop_live_and_idle()
            if reconnect:
                try:
                    self.connect()                     # (it says what fails in the error line; the change stands, saved)
                except ApiError as e:
                    if not person:                     # (the program's own change, a DAC run's rate: it stops on it)
                        raise
                    self.error = str(e)
                if stop_reason:                        # said once connected again (connecting clears the error line)
                    self.error = "Live stopped: " + stop_reason
                    self._log("live", self.error)
            for m in ST.MEASUREMENTS:                   # analysis settings: work the run on show out again
                if self.current[m] and self._analysis_changed(m, old, new):
                    if m in PR.PAGES and not self._analysis_changed(m, self._drawn_alike(m, old, new), new):
                        continue                       # a unit: drawn from the reading on show, nothing of a read moved
                    self._move_token(m)                # (an analysis at work under the settings before: never written)
                    if m in PR.PAGES and self._reads_otherwise(m, old, new) and not self._as_its_own(m, new):
                        self._set_mode(m, "analysed again")     # its readings now are today's analysis's: said
                    if m in PR.PAGES and getattr(self, "_quiet_pages", False):
                        self._set_mode(m, "as measured")       # (a run opened with its own settings: no page analysed)
                        self._results[m] = None
                    elif m in PR.PAGES and self._mode_of(m, self.current[m]) == "as measured":
                        self._results[m] = None        # (shown from its record: nothing analysed, the window fetches it)
                    elif m in PR.PAGES:
                        # read off the window's path (app.reads): the last analysis stays on show, said so, till it is in
                        self._start_analysis(m)
                    else:
                        self._reanalyse(m)             # (the spectrum's columns are made for its frequency axis: log or linear)
            if not presaved or (self.session is not None and self.session.data.get("noiseLimitAs") != kept_as):
                # one write for a person's change (written first) but where what the noise limit was set as moved since;
                # a write failing here leaves the change made and saved, but for that record: said, never "not changed"
                try:
                    self._save_settings()
                except OSError as e:
                    if not presaved:
                        raise
                    self.error = (f"The project file couldn't be written after the change ({self._os_words(e)}): what the "
                                  "noise limit was set as is kept for this session only.")
            self._bump()
            out = {"settings": copy.deepcopy(self.settings), "changes": self.all_changes(), "liveStopped": stop_reason, "stamps": dict(self._stamps)}
            # (the converter run's plan for these settings, so the window draws the reply with its own plan, 0.31.0)
            out["dacPlan"] = self._dac_plan_now(self.settings) if ST.dac_digital(self.settings) else {}
            if renamed:
                out["notes"] = renamed
            return out

    # what a recipe's run was checked against before anything played, held while it runs (final pass, L4)
    HELD_WHILE_RECIPE = ("rated", "ratedUnit", "ratedLoad", "load", "dut")

    def _project_held(self, was: dict, now: dict, said: dict) -> None:
        """While a recipe runs (the lock held): 409 busy for a change of the person's (not a recipe step's own) to what its
        run was checked against before anything played, the Project page's rated output, its unit, the load the rating
        is into, the load on the device's output and what's connected (final pass, L4): the check has to stay true for
        the whole run, as Undo isn't offered then either. A change that would move one of them by itself counts (the
        unit following the kind of device while no rating is given; naming a load the rating then is into). The load a
        recipe's step connects is the run's own change, made through its own patch, and goes through."""
        job = self._recipe_running()
        if job is None:
            return
        moved = [k for k in self.HELD_WHILE_RECIPE if now.get(k) != was.get(k)]
        if not moved:
            return
        why = ""
        if "ratedUnit" in moved and "ratedUnit" not in said:
            why = ", and the rating's unit follows the kind of device while no rating is given"
        elif "ratedLoad" in moved and not any(k in said for k in ("ratedLoad", "rated", "ratedUnit", "dut")):
            why = ", and naming a load puts the rating into it"
        first = moved[0]
        # the field's label quoted, as the page shows it: "“Rated output in” can't be changed", never "Rated output in can't"
        raise ApiError(409, "busy", f"“{ST.SCHEMA['session'][first].label}” can't be changed while a sequence runs (job {job.id}, "
                                    f"{job.recipe['name']}){why}. Its run was checked against the Project page's rated output, "
                                    "its unit, the load the rating is into, the load on the device's output and what's connected "
                                    "as they stood, and they stay so until it ends. Stop it to change them.",
                       group="session", key=first)

    # the rated output's unit, by kind of device: a DAC's is its full-scale output in volts [design 12.5]
    RATED_UNIT_OF = {"amp": "W", "headphone": "mW", "line": "V", "phono": "V", "dac": "V"}

    @classmethod
    def _unit_for_kind(cls, sess: dict, was: Optional[dict], sent: Optional[dict]) -> Optional[str]:
        """The rated output's unit when the kind of device ("What it is") changes and no rating is given (decision W-36):
        W for a power amplifier, mW for a headphone amplifier, V for a line or phono stage; None to leave it (a rating is
        given, the unit was sent with the change, the kind didn't change, or it names no kind the app knows). A new
        project (`was` None) has no unit anyone chose: it follows the kind whenever the unit isn't sent, rating or not."""
        sent = sent if isinstance(sent, dict) else {}
        if "ratedUnit" in sent or (was is not None and sess.get("kind") == was.get("kind")):
            return None
        try:
            if was is not None and float(sess.get("rated") or 0.0) > 0:
                return None
        except (TypeError, ValueError):
            return None
        from . import zout as ZO
        unit = cls.RATED_UNIT_OF.get(ZO.device_of(sess.get("kind")) or "")
        return unit if unit and unit != sess.get("ratedUnit") else None

    DEMO_FILLS = ("device", "model", "tubes", "load", "rs")   # the Project page's fields a demo device fills, where empty

    @staticmethod
    def _demo_fill(settings: dict, was: Optional[str], now: str, sent: Optional[dict]) -> dict:
        """What choosing the demo device `now` (in place of `was`) puts on the project (decision W-22): it fills only the
        Project page's fields that are empty, or that still hold what the demo device before put there; it never
        overwrites a device, model, valves, load or jig resistor typed in (nor one sent with the same change), nor a rating. What's
        connected follows only when no device of one's own is named. The Signal path a device needs (the feedback loop's
        unbalanced wiring) is set as before."""
        new_p = DEMO_DEVICE_PRESETS.get(now) or {}
        old_s = (DEMO_DEVICE_PRESETS.get(was) or {}).get("session") or {}
        want = dict(new_p.get("session") or {})
        sess = settings["session"]
        sent = sent if isinstance(sent, dict) else {}
        defaults = ST.defaults()["session"]

        def free(k):                                   # empty, or the demo device's before, and not just typed
            if k in sent:
                return False
            v = sess.get(k)
            return v in ("", None, 0, 0.0, defaults.get(k)) or (k in old_s and v == old_s[k])
        out: Dict[str, dict] = {}
        fill = {}
        own = not free("device")                       # a device of one's own is named: its model and valves are its own too
        for k in Controller.DEMO_FILLS:
            if free(k) and not (own and k in ("model", "tubes")):
                v = want.get(k, defaults.get(k))         # a field the new device doesn't name: back to empty
                if v != sess.get(k):
                    fill[k] = v
        if "dut" in want and "dut" not in sent and not own and want["dut"] != sess.get("dut"):
            fill["dut"] = want["dut"]
        if fill:
            out["session"] = fill
        if new_p.get("path"):
            out["path"] = dict(new_p["path"])
        return out

    # what each measurement's analysis reads of ANALYSIS_EXTRAS (_analysis_settings gives them all; these read them)
    EXTRAS_READ = {"frCorrection": ("fr", "tvf", "tvl"), "speaker": ("zout",)}

    # the settings a page built on `present` draws its run's readings in, never reads them by: a ratio in dB or %, a level
    # in dBV, dBu, V, dBr or W and the dBr's reference; changed, the reading on show is drawn in it, nothing analysed again
    DRAWN_IN = ("thdUnit", "units", "dbrRef", "dbrVal")

    def _drawn_alike(self, m: str, old: dict, new: dict) -> dict:
        """`old` with today's units of m: what differs from `new` beyond them is what is read otherwise."""
        return dict(old, **{m: dict(old.get(m) or {}, **{k: (new.get(m) or {})[k] for k in self.DRAWN_IN if k in (new.get(m) or {})})})

    def _as_its_own(self, m: str, new: dict) -> bool:
        """Whether `new` holds m's run on show's own analysis settings (the lock held): analysed with them it reads as
        it was measured (a recipe step opened with its own), so it is shown as measured."""
        try:
            snap = (self.session.run_record(self.current[m]) or {}).get("settings") or {}
            return not self._reads_otherwise(m, snap, new)
        except (KeyError, AttributeError, TypeError):
            return False

    def _reads_otherwise(self, m: str, old: dict, new: dict) -> bool:
        """Whether a change between `old` and `new` can move a reading of m's run on show (not its grade, nor its
        frequency axis): what makes a page built on `present` show the run analysed again."""
        return self._analysis_changed(m, dict(old, limits=new["limits"], **{m: dict(old.get(m) or {}, fscale=(new.get(m) or {}).get("fscale"))}),
                                      new)

    def _analysis_changed(self, m: str, old: dict, new: dict) -> bool:
        """Whether a run of m analysed with `new` can read otherwise than with `old`: everything _analysis_settings takes
        from the settings in force is an input, the page's analysis settings, its frequency axis (the spectrum's columns
        are made for it), the limits, the bench's mains frequency (every run is analysed with today's) and what rides
        beside the settings that m reads (the user weighting curve where m weights with it, in either)."""
        # a digital run on show of a DAC-capable page reads of its own page's analysis settings only ST.dac_own_reads
        digital = m in ST.DAC_CAPABLE and ST.dac_reads(m, self._snapshot(m))
        # (a value the run on show's record does not hold but it was made with is its own whatever is set: ST.inferred)
        held = ST.inferred(self._snapshot(m), m)
        own = [k for k, f in ST.SCHEMA[m].items() if f.kind == "analysis" and (not digital or k in ST.dac_own_reads(m))
               and (m, k) not in held]
        if any(old[m][k] != new[m][k] for k in own) or old["limits"] != new["limits"]:
            return True
        if any((old.get("dac") or {}).get(k) != (new.get("dac") or {}).get(k) for k in ST.DAC_ANALYSIS_KEYS) \
                and (ST.dac_reads(m, old) or ST.dac_reads(m, new) or ST.dac_reads(m, self._snapshot(m))):
            return True                                # a digital run's band edge, notch or clock gate (the run on show's own source)
        if (old.get(m) or {}).get("fscale") != (new.get(m) or {}).get("fscale"):
            return True
        if (old.get("noise") or {}).get("mains") != (new.get("noise") or {}).get("mains"):
            return True
        for k, ms in self.EXTRAS_READ.items():
            if m in ms and old.get(k) != new.get(k):
                return True
        if old.get("userWeighting") != new.get("userWeighting"):
            return any((s.get(m) or {}).get("weight") == "User" or (s.get(m) or {}).get("weightUser") == "On" for s in (old, new))
        return False

    def _noise_limit_as(self, retag: bool = False, save: bool = False) -> bool:
        """What the project's noise limit was set as (the lock held): True a level in dBV, False an S/N floor in dB. It is
        the Noise & hum page's grade when the limit was last set, by hand (Undo and Redo put back what the limit they put back was set as), or by a recipe's step (its own limit,
        or its saved setup's: as the step grades), kept in the project (`noiseLimitAs`) so it holds across runs and a
        grade switched since, by hand or by a step. `retag`: set now, as the page grades now. A limit the project holds
        no record of (one made before it was kept, or changed some other way) is read as the page grades when first
        looked at, and kept so (with no project open, while the app runs). `save`: the project saved where it changed."""
        keep = self.session.data if self.session is not None else self._no_project
        nl = self.settings["limits"].get("noise")
        rec = keep.get("noiseLimitAs")
        if retag or not isinstance(rec, dict) or rec.get("limit") != nl or not isinstance(rec.get("level"), bool):
            now = {"limit": nl, "level": self.settings["noise"].get("grade") == "Level"}
            if now != rec:
                keep["noiseLimitAs"] = rec = now
                if save:
                    self._save_settings()
        return rec["level"]

    def _save_settings(self) -> None:
        if self.session is not None:
            self.session.data["settings"] = self._kept_settings(self.settings)
            self.session.save()

    def _saved_first(self, old: dict, new: dict, without: Any = ()) -> None:
        """(the lock held) A settings change written into the open project's file before it is made (0.31.0): one the
        file can't take (the disk full, the folder gone or read-only) is refused, 500 not_saved, and nothing of it is
        made, its keys all or none as they were checked; the file and the settings stay as they were. Before, the
        change was made and the failed save left it in force, unsaved."""
        if self.session is None:
            return
        try:
            self.session.data["settings"] = self._kept_settings(new, without)
            self.session.save()
        except OSError as e:
            self.session.data["settings"] = old
            raise ApiError(500, "not_saved", f"The change couldn't be saved in the project ({self._os_words(e)}): nothing "
                                             "was changed.") from None

    ALERT_TEXT = {"clipped": "The input clipped", "dropped": "Live mode lost data", "glitch": "Live mode caught a glitch",
                  "ranged": "A transient raised the input range",
                  "inputLimit": "The analyzer's inputs read more than they take",
                  "dacRestored": "A DAC's settings were put back as an earlier session found them",
                  "dacNotPutBack": "A playback device could not be put back whole",
                  "dacOutputMoved": "This computer's sound output moved while the program held a device"}

    def _input_limit_hit(self, qa, where: str, job: Optional["Job"] = None) -> Optional[str]:
        """(The lock held.) After anything that played: when a block read past what the analyzer's inputs take, the
        driver has stopped the outputs (qa.input_over); the first time it is seen here the hookup is withdrawn, so nothing
        plays again until it is confirmed afresh, and the log and the alerts say why. The words, or None."""
        over = getattr(qa, "input_over", None) if qa is not None else None
        if not isinstance(over, dict):
            return None
        if not over.get("told"):
            over["told"] = True
            self._alert("inputLimit", f"{where}: {over['read']}")
            self.hookup = None
            self._log("hookup", f"Hookup withdrawn: {over['read']}, more than the analyzer's inputs take "
                                f"({E.INPUT_PEAK_LIMIT_V:g} V peak). Lower the level, or put a divider before them "
                                "(Signal path), then confirm the hookup again.",
                      **({"job": job.id} if job is not None else {}))
            self._bump()
        return over["words"]

    def _alert(self, kind: str, where: str, n: int = 1) -> None:
        """Count a clip or a drop (the lock held): the first of a kind goes in the log, every one in the count."""
        a = self.alerts.get(kind)
        now = _now()
        if a is None:
            self.alerts[kind] = {"count": n, "first": now, "last": now, "where": where}
            self._log("alert", f"{self.ALERT_TEXT[kind]}: {where}.")
        else:
            a.update(count=a["count"] + n, last=now, where=where)

    RUN_ALERTS = ("clipped", "dropped", "glitch", "ranged", "inputLimit")     # the warnings a run or live mode raises

    def _clear_for_new_run(self, jid: Optional[str]) -> None:
        """(the lock held) A run starts (a measurement, a sequence, a recipe, the characterisation, live mode): the
        messages left on the screen by the run before (its error, its warnings) go, so an old message is never read as
        the new run's (the owner, 26 November). Each is said in the log first, under the new job, so it stays
        reachable there; the error itself was logged when it happened, and the run's own record keeps its checks."""
        gone = []
        if self.char_job is not None and self.char_job.id != jid and self.char_job.done.is_set():
            self.char_job = None                       # the characterisation's ending goes as the next run starts
        # what a project's settings left out (said as it opened) is the project's, not a run's: it stays
        if self.error and not self._error_is_analyzers() and self.error != getattr(self, "_left_said", None):
            gone.append(self.error)
            self.error = None
        for kind in self.RUN_ALERTS:
            if kind == "inputLimit" and self.qa is not None and getattr(self.qa, "input_over", None) is not None:
                continue                               # the trip is still latched: it stays said until it is resolved
            a = self.alerts.pop(kind, None)
            if a is not None:
                n = int(a.get("count") or 1)
                gone.append(f"{self.ALERT_TEXT[kind]} {'once' if n == 1 else f'{n} times'}, last in {a.get('where')} at "
                            f"{str(a.get('last') or '')[11:16]}")
        for g in gone:
            self._log("job", f"Cleared as {'job ' + jid if jid else 'live mode'} started: {g.rstrip('.')}.", job=jid)

    def clear_alerts(self, kind: Optional[str] = None) -> dict:
        with self.lock:
            if kind is None:
                self.alerts.clear()
            elif kind in self.ALERT_TEXT:
                self.alerts.pop(kind, None)
            else:
                raise ApiError(400, "bad_request", f"kind is one of {', '.join(self.ALERT_TEXT)}")
            self._bump()
            return dict(self.alerts)

    APP_LOG_BYTES, APP_LOG_FILES = 1_000_000, 3       # ~/.timbrescope/events.log and app.log: turned over at this size, this many old ones kept

    def _turn_over_console_log(self, p: Path) -> None:
        """app.log is what the app prints when Timbrescope.app starts it (the launcher appends to it, and holds it open): past
        the size, its contents are copied to app.log.1 (the older ones moving up) and the file emptied in place, so the
        launcher carries on writing to the same file."""
        try:
            if not p.exists() or p.stat().st_size <= self.APP_LOG_BYTES:
                return
            for k in range(self.APP_LOG_FILES, 1, -1):
                older = p.with_name(f"{p.name}.{k - 1}")
                if older.exists():
                    older.replace(p.with_name(f"{p.name}.{k}"))
            shutil.copyfile(p, p.with_name(p.name + ".1"))
            with open(p, "r+b") as f:
                f.truncate(0)
        except OSError:
            pass

    # -- the app's own life, in its log -----------------------------------------------------------------------------------
    def log_started(self, port: Optional[int]) -> None:
        """The first line of a run of the app: which process, on which port, in which mode, with which projects folder."""
        mode = "demo" if self.settings["analyzer"].get("demo") else "hardware"
        text = f"Timbrescope {APP_VERSION} started: pid {os.getpid()}, port {port}, {mode}, data {self.store.root}"
        self._to_file("app", text)

    def stopping(self, cause: str) -> bool:
        """The app is about to stop, and why: said once (the first cause given) in the app's log and on its console.
        Each way of stopping says it as it begins (the quit route, the window closing, Quit, a signal). True the first
        time."""
        with self._stop_lock:
            if self._stopping is not None:
                return False
            self._stopping = cause
        text = f"Stopping: {cause}"
        self._to_file("app", text)
        print(text, flush=True)
        return True

    def stopped(self, code: int) -> None:
        """The last line: the app has shut down and leaves with this exit code."""
        text = f"Stopped (exit {code})"
        self._to_file("app", text)
        print(text, flush=True)

    # -- asking before quitting while something plays ---------------------------------------------------------------------------
    QUIT_JOB_QUESTION = "A measurement is running. Quit anyway? The outputs go silent and the run is kept as cancelled."
    QUIT_TONE_QUESTION = "A tone is playing. Quit anyway? The outputs go silent."

    def quit_question(self) -> Optional[str]:
        """What a person who closes the window or quits is asked first: while a job runs or waits at the bench, the
        measurement's question; while live mode or the tone kept between runs is still streaming, or a block still plays
        out, the tone's (as status outputOn says); None when quitting would stop nothing. Read without the app's lock (the window's close asks on the main thread, which must never
        wait on a long call): a value a moment old is good enough to decide whether to ask."""
        job = self.job
        if job is not None and job.state in ("running", "waiting"):
            return self.QUIT_JOB_QUESTION
        if self._output_on() is not None:              # live or the tone between runs still streaming, or a block in flight
            return self.QUIT_TONE_QUESTION
        return None

    def ask_before_quitting(self, how: str) -> bool:
        """The person at the window asked to close it or to quit (`how`: which, in words). While something plays, True:
        the close is called off and the question goes out with the state (quitAsk {n, question}) for the window to put,
        with Quit and Keep running (answered by answer_quit). False: nothing would stop, so the close goes ahead; and
        likewise when the question is already out and unanswered (closing or quitting again is the person's answer, and
        a window that can't show the question never keeps the app from quitting). Returns at once; the state is changed
        on a thread of its own, since the caller is the window's main thread."""
        question = self.quit_question()
        asked = self.quit_ask
        if question is None or (asked is not None and asked.get("question") == question):
            return False                               # nothing would stop; or asked already and not answered: closing again is the answer
        self._quit_n += 1
        ask = {"n": self._quit_n, "question": question}
        self.quit_ask = ask

        def tell():
            with self.lock:
                if (self.quit_ask or {}).get("n") == ask["n"]:     # (still out, its words perhaps changed since)
                    self._to_file("app", f"Asked to quit ({how}) while {'a measurement was running' if question == self.QUIT_JOB_QUESTION else 'a tone was playing'}: the window asks first")
                    self._bump()
        threading.Thread(target=tell, name="qa403-quit-ask", daemon=True).start()
        return True

    def _quit_ask_follows(self) -> None:
        """The question put before quitting follows what plays (at every change of the state, under the app's lock):
        taken back when nothing would stop any more (the run ended, the tone stopped), reworded when what plays changed
        (a run that ended with the tone kept on). Asked once, it stays asked: closing again is still the answer."""
        question = self.quit_question()
        if question is None:
            self.quit_ask = None
        elif self.quit_ask.get("question") != question:
            self.quit_ask = dict(self.quit_ask, question=question)

    def answer_quit(self, answer: Any) -> dict:
        """The person's answer to the question put before quitting: "quit" (the caller quits, as POST /quit does) or
        "keep" (the question is taken away; nothing stops). Either way the question is closed."""
        if answer not in ("quit", "keep"):
            raise ApiError(400, "bad_request", "answer is quit (quit now: the outputs go silent, a running job is kept as "
                                               "cancelled) or keep (keep running).")
        with self.lock:
            asked = self.quit_ask
            self.quit_ask = None
            if answer == "keep" and asked is not None:
                self._to_file("app", "Kept running: Keep running was chosen in the window")
            self._bump()
        return {"answer": answer, "asked": asked}

    def _to_file(self, kind: str, text: str, **extra) -> None:
        if self._file_log is None:
            return
        try:
            sess = getattr(self, "session", None)
            # the project's name, and its own mark (two projects of one name in different places are two)
            if sess is not None and getattr(self, "_ident_of", (None,))[0] is not sess:
                self._ident_of = (sess, self._project_ident(sess))
            where = f"{sess.name}] #{self._ident_of[1]}" if sess is not None else "-]"
            tail = (" " + json.dumps(extra, ensure_ascii=False, default=str)) if extra else ""
            self._file_log.info(f"{_now()} [{where} {kind}: {text}{tail}")
        except Exception:                               # noqa: BLE001  (the log must never stop the app)
            pass

    LOG_SAVE_S = 2.0                                  # a log line reaches the project file within this, with the lines after it

    def _save_log_soon(self) -> None:
        """A log line was added to the open project: its file is written once, LOG_SAVE_S from now, with every line
        that comes meanwhile (or sooner, by any save of the project, a change of project or the app's shutdown), rather
        than whole at every line."""
        with self.lock:
            if self._log_timer is None:
                t = threading.Timer(self.LOG_SAVE_S, self._save_log_now)
                t.daemon = True
                t.name = "qa403-app-log-save"
                self._log_timer = t
                try:
                    t.start()
                except RuntimeError:                   # no thread to be had (the interpreter on its way out): written now
                    self._save_log_now()

    def _save_log_now(self) -> None:
        """The open project's file written now if it has log lines not yet in it."""
        with self.lock:
            t, self._log_timer = self._log_timer, None
            if t is not None and t is not threading.current_thread():
                t.cancel()
            s = self.session
            if s is not None and s.dirty:
                try:
                    s.save()
                except OSError:                        # left as it is: the next save writes them (the log must never stop the app)
                    pass

    def _log(self, kind: str, text: str, local: Optional[Dict[str, Any]] = None, **extra) -> dict:
        """An event in the open project's log, or the app's own while no project is open; and in the app's log file.
        `local`: what the app's log file on this computer keeps besides (a playback's file path), never the project's
        log, its archive or an export; a diagnostics bundle puts it out (_bundle_events)."""
        self._to_file(kind, text, **dict(extra, **(local or {})))
        if self.session is not None:
            return self.session.log(kind, text, **extra)
        self.app_log_count += 1
        entry = dict({"n": self.app_log_count, "at": _now(), "kind": kind, "text": text}, **extra)
        self.app_log.append(entry)
        del self.app_log[:-200]
        return entry

    def _log_retakes(self, job: "Job", m: str, results: dict, run_id: str) -> None:
        """A stepped sweep's points taken twice or left out, once in the job's log: "3 points retaken: 2 kHz, 5 kHz, 8 kHz"."""
        line = E.proof_line(results or {}, E.proof_unit(m, results))
        if line:
            self._log("job", f"{ST.TITLES[m]}: {line}", job=job.id, run=run_id)

    def _need_project(self, what: str) -> Session:
        if self.session is None:
            raise ApiError(409, "no_project", f"Open or create a project before you {what}: POST /api/v1/projects "
                                              "{name} makes one, POST /api/v1/projects/open {path} opens one.")
        return self.session

    def _snapshot(self, m: str) -> Optional[dict]:
        rid = self.current[m]
        if not rid or self.session is None:
            return None
        try:
            return self.session.run_record(rid)["settings"]
        except KeyError:
            return None

    def _run_on_show(self, m: str) -> Optional[dict]:
        """The record of the run on show of `m`, or None (as _snapshot reads it)."""
        rid = self.current[m]
        if not rid or self.session is None:
            return None
        try:
            return self.session.run_record(rid)
        except KeyError:
            return None

    def _limits_moved(self, m: str, snap: Optional[dict]) -> bool:
        """Whether the limits a run of `m` is graded against now differ from those kept with its run on show (`snap`,
        its settings): Limits on or off, the measurement's own limit, the rules on its readings and its limit curve. The
        runs list's verdict was graded against the kept ones."""
        if not snap:
            return False
        now, then = self.settings.get("limits") or {}, snap.get("limits") or {}
        if bool(now.get("on")) != bool(then.get("on")) or now.get(m) != then.get(m):
            return True
        mn, mt = self.settings.get("moreLimits") or {}, snap.get("moreLimits") or {}
        rules = lambda x: [r for r in (x.get("rules") or []) if isinstance(r, dict) and r.get("meas") == m]     # noqa: E731
        curve = lambda x: (x.get("curves") or {}).get(m) if isinstance(x.get("curves"), dict) else None       # noqa: E731
        return rules(mn) != rules(mt) or curve(mn) != curve(mt)

    def _extras_moved(self, snap: Optional[dict]) -> bool:
        """Whether what analysis takes beside the page's own settings (ANALYSIS_EXTRAS: the user weighting curve, the
        response correction, the loudspeaker; and the bench's mains frequency) differs now from what was kept with the
        run on show (`snap`, its settings). The runs list's figure and verdict were worked out with the kept ones."""
        if not snap:
            return False
        if any(self.settings.get(k) != snap.get(k) for k in ANALYSIS_EXTRAS):
            return True
        return (self.settings.get("noise") or {}).get("mains") != (snap.get("noise") or {}).get("mains")

    def all_changes(self) -> dict:
        """Each measurement's settings changed since its run on show ({run, applied}); an item a recipe's step set says
        so in `recipe` ("Set by the sequence “Line stage”, step 2"), and offers no Undo in the window; an applied item says
        in `inReadings` whether the readings on show use it (false on a run shown as measured, but for what every page
        draws its run in with today's settings: DRAWN_IN, as patch_settings has it). `limits`: true when the limits it is graded against have moved since
        that run was kept (_limits_moved), so the runs list's verdict for it is not the page's. `extras`: true when what
        analysis takes beside the page's settings has (_extras_moved, for any measurement whatever it makes of them), so
        its figure and verdict there may not be."""
        return {m: self._changes_of(m) for m in ST.MEASUREMENTS}

    def _changes_of(self, m: str) -> dict:
        """all_changes' entry for one measurement (the lock held or not: it reads settings and the run on show)."""
        fz = self.frozen
        if self.live is not None and self.live.meas == m:
            return {"run": [], "applied": [], "limits": False, "extras": False}     # live applies every change at once
        if fz is not None and fz["meas"] == m:
            # live's view held after a stop is on show: it isn't analysed again, so every change since it stopped
            # is for the next run (and for Keep, which keeps it with the settings it stopped with)
            ch = ST.changes(m, self.settings, fz["settings"])
            return {"run": ch["run"] + ch["applied"], "applied": [], "limits": False, "extras": False}
        rec = self._run_on_show(m)
        snap = rec.get("settings") if rec is not None else None
        out = ST.changes(m, self.settings, snap, ST.not_used_by(m, snap, rec.get("results")) if rec is not None else ())
        out["limits"] = self._limits_moved(m, snap)
        out["extras"] = self._extras_moved(snap)
        rid = self.current.get(m)
        measured = m in PR.PAGES and bool(rid) and self._mode_of(m, rid) == "as measured"
        for item in out["applied"]:
            item["inReadings"] = not measured or (item["group"] == m and item["key"] in self.DRAWN_IN)
        if self.recipe_set:
            for item in out["run"] + out["applied"]:
                by = self.recipe_set.get((item["group"], item["key"]))
                if by is not None:
                    item["recipe"] = f"Set by the sequence “{by['name']}”, step {by['step']}"
        return out

    def revert(self, meas: str, kind: str = "", group: str = "", key: str = "") -> dict:
        """Put settings of `meas` back as its run on show has them (a held live view: as it stopped). It puts back only
        what `changes` lists for `meas` now: with nothing listed (no change, or a live view of it running, which applies
        every change at once) nothing changes. By `kind`: "run" or "applied", that kind's changes (as ever); "all", every
        change but one a recipe's step set (that stays, as the window's Undo all leaves it). By `group` and `key` (no
        kind): that one setting, if listed; one a recipe's step set is refused (409 set_by_recipe). Where putting back
        would move another setting by the rules that tie settings together (a weighting and its detector), the answer
        names it in `with`; where that other setting is one a recipe's step set, nothing changes (409 set_by_recipe);
        where what is put back is not valid with what stays (a sweep's start above its stop), nothing changes (400
        invalid_setting, naming the setting and why). Asks of the wrong type are refused (400 bad_request)."""
        for name, v in (("measurement", meas), ("kind", kind), ("group", group), ("key", key)):
            if v is not None and not isinstance(v, str):
                raise ApiError(400, "bad_request", f"{name} is text: a measurement's id, a kind, a group or a key")
        with self.lock:
            self._need_no_check384("put a setting back")
            self._no_undo_in_recipe("put back")
            one = bool(group or key)
            key = ST.renamed_key(group, key) if one else key  # (a key renamed since an earlier version: its new name)
            if meas not in ST.MEASUREMENTS or (kind not in ("run", "applied", "all") if not one else kind not in ("", None)):
                raise ApiError(400, "bad_request", "measurement is one of " + ", ".join(ST.MEASUREMENTS)
                               + "; then kind (run, applied or all), or group and key (one setting), not both")
            if one and (group not in ST.SCHEMA or key not in ST.SCHEMA[group]):
                raise ApiError(400, "bad_request", f"{group}.{key} is not a setting")
            live = self.live is not None and self.live.meas == meas
            fz = self.frozen if self.frozen is not None and self.frozen["meas"] == meas else None
            snap = fz["settings"] if fz is not None else self._snapshot(meas)     # a held live view: as it stopped
            if not snap and not live:
                raise ApiError(409, "nothing_on_show", f"No {ST.TITLES[meas]} run is shown to go back to.")
            ch = self._changes_of(meas)                   # what the window and every caller are told changed
            by_recipe = {(c["group"], c["key"]) for c in ch["run"] + ch["applied"] if c.get("recipe")}
            recipe_held = set(self.recipe_set or {}) if fz is None else set()
            if one or kind == "all":
                items = ch["run"] + ch["applied"]
                if one:
                    items = [c for c in items if c["group"] == group and c["key"] == key]
                    if items and (group, key) in by_recipe:
                        raise ApiError(409, "set_by_recipe", f"{ST.SCHEMA[group][key].label} was set by a sequence’s step: change it "
                                                             "and it is yours again; it is not put back.", group=group, key=key)
                else:
                    items = [c for c in items if (c["group"], c["key"]) not in by_recipe]
            else:
                items = ch[kind]
            patch: Dict[str, dict] = {}
            for c in items:
                patch.setdefault(c["group"], {})[c["key"]] = c["was"]
            if not patch:
                return {"settings": self.get_settings(), "changes": self.all_changes(), "reverted": [], "with": [],
                        "history": self.undo_info()}
            asked = {(g, k) for g, kv in patch.items() for k in kv}
            try:
                trial = self._vp(self.settings, patch, rate=None)
                # by kind (Undo all, and the older kinds): nothing left behind. A setting `changes` skips today (not
                # relevant to what is chosen now) can be listed once the rest is back: it goes back with them, worked
                # out to a fixed point on the trial settings before anything is applied
                if not one:
                    for _ in range(8):
                        snap_now = fz["settings"] if fz is not None else snap
                        again = ST.changes(meas, trial, snap_now)
                        more = [c for c in (again["run"] + again["applied"] if kind == "all" or fz is not None else again[kind])
                                if (c["group"], c["key"]) not in asked and (c["group"], c["key"]) not in recipe_held]
                        if not more:
                            break
                        for c in more:
                            patch.setdefault(c["group"], {})[c["key"]] = c["was"]
                            asked.add((c["group"], c["key"]))
                        trial = self._vp(self.settings, patch, rate=None)
            except ST.SettingsError as e:
                raise ApiError(400, "invalid_setting", str(e), group=e.group, key=e.key)
            # the load and the rating's load: a change of the load said alone puts the rating into none (patch_settings).
            # Putting the load back alone keeps the rating into the load it is into; putting everything back puts the
            # rating's load back too, as the run had it
            if "load" in patch.get("session", {}) and "ratedLoad" not in patch.get("session", {}):
                rl = self.settings["session"].get("ratedLoad")
                if not one and snap and "ratedLoad" in (snap.get("session") or {}):
                    rl = snap["session"]["ratedLoad"]
                patch["session"]["ratedLoad"] = rl
                trial = self._vp(self.settings, patch, rate=None)
            # what else putting these back moves (the rules that tie settings together), before anything changes: a
            # recipe's step's setting never moves
            moved = [(g, k) for g in trial for k in trial[g] if (g, k) not in asked and trial[g][k] != self.settings.get(g, {}).get(k)]
            held = [gk for gk in moved if gk in recipe_held]
            if held:
                g, k = held[0]
                raise ApiError(409, "set_by_recipe", f"Putting this back would change {ST.SCHEMA[g][k].label} too, which a sequence’s "
                                                     "step set: nothing was put back.", group=g, key=k)
            before = copy.deepcopy(self.settings)
        out = self.patch_settings(patch)
        # `with`: what really moved besides what was asked (settings before against after), whatever rule moved it
        with self.lock:
            after = self.settings
            also = [{"group": g, "key": k, "label": ST.SCHEMA[g][k].label, "value": after[g][k]}
                    for g in after for k in after[g] if (g, k) not in asked and after[g][k] != before.get(g, {}).get(k)
                    and g in ST.SCHEMA and k in ST.SCHEMA[g]]
            hist = self.undo_info()
        return dict(out, reverted=[{"group": g, "key": k} for g, k in sorted(asked)], history=hist, **{"with": also})

    # -- the hookup -----------------------------------------------------------------------------------------------------
    def _hookup_key(self) -> str:
        return self.hookup_key_of(self.settings)

    @staticmethod
    def _hookup_parts(settings: dict) -> Dict[str, Any]:
        """The parts of the hookup a set of settings needs confirmed, by name: the outputs' and inputs' wiring, the
        channels, what's connected, the device's name, its load, the load's rating (None when no load is named or no rating
        given: the check then says "rated for the power these tests reach"), the jig's series resistor (None but on the
        jig), the gain before the inputs (None for none), a raised ceiling (None unless raised), the attenuator after the
        outputs (None for none) and whether it is the simulated analyzer (demo mode) or the real one: everything the
        checks of hookup_info say, so that checks reading otherwise always have another key. Never the serial: GET /hookup
        shows the key."""
        w = ST.wiring(settings["path"])
        s = settings["session"]
        ext = E.ext_db(settings)
        top = ST.ceiling(settings)
        pad = E.pad_db(settings)
        load = E.load_ohms(settings)
        watts = float(s.get("loadWatts") or 0.0) if load > 0 else 0.0
        return {"out": w["out"], "in": w["in"], "channels": w["channels"], "dut": s["dut"], "device": s["device"].strip(),
                "load": load, "watts": watts if watts > 0 else None,  # the load check states the rating and the volts it allows
                "rs": float(s.get("rs") or 0) if s["dut"] == "jig" else None,
                "ext": ext if any(ext) else None, "ceiling": top if top > ST.CEILING_DBV else None,
                "pad": pad if pad else None,           # fitted or taken out, the device gets that much less or more: confirm again
                # one device output to both inputs by a splitter, for cross-correlation (Level & distortion's or Noise &
                # hum's Averaging type): the channel split ("L" or "R"), None for none
                "split": Controller._split_of(settings),
                # given to the simulation, where nothing is wired, it says nothing of the analyzer's own outputs (nor the other way)
                "demo": bool(settings["analyzer"].get("demo"))}

    @staticmethod
    def _split_of(settings: dict) -> Optional[str]:
        """The channel fed to both inputs by a splitter: where Level & distortion or Noise & hum averages by
        Cross-correlation, the one Generator channels names (the left where both play); none with the impedance jig,
        which wires IN R itself."""
        if (settings.get("session") or {}).get("dut") == "jig":
            return None
        if not any(E.xcorr_chosen(m, settings) for m in ("thd", "noise")):
            return None
        return E.xcorr_split(settings)

    @_either
    def hookup_key_of(cls, settings: dict) -> str:
        """The hookup a set of settings needs confirmed: the wiring, channels, what's connected, its load and the load's
        rating, and what sits
        around it (the gain before the inputs, a raised ceiling, the attenuator after the outputs), and whether it is the
        simulated analyzer (demo mode) or the real one. Never the serial: GET /hookup shows the key.

        When the signal comes from a DAC (ST.dac_digital: an audio device or test files) [design 12.3] the hookup is the
        DAC's: "dac|<route>|<device id>|<PCM or DSD>|<output>|in <the inputs' wiring>", then "|fs <volts>" when the
        DAC's stated full-scale output is given (and "|demo" in demo mode), whose checks are those of [design 12.3]. The
        inputs' wiring and the stated output are in it because those checks state them: checks reading otherwise always
        have another key, as for the analogue hookup (the program's own rule)."""
        if ST.dac_digital(settings):
            d = cls._dac_hookup_parts(settings)
            return (f"dac|{d['route']}|{d['device']}|{d['family']}|{d['output']}|in {d['in']}"
                    # who plays the test files: this computer's sound output is another destination than a player's
                    + (f"|player {d['player']}" if d["player"] else "")
                    # the device this computer plays the files to itself (since 0.30.0; none: as before)
                    + (f"|to {d['to']}" if d.get("to") else "")
                    # the extra check of a device that drives something aloud, where it was shown (since 0.30.0)
                    + ("|drives" if d.get("drives") else "")
                    # a gain or divider before the inputs, as the analogue hookup's key has it
                    + (f"|ext {d['ext'][0]:g} {d['ext'][1]:g}" if d.get("ext") else "")
                    # the stated output exactly as set: two that the checks show differently never share a key
                    + (f"|fs {d['fs']!r}" if d["fs"] is not None else "") + ("|demo" if d["demo"] else ""))
        p = cls._hookup_parts(settings)
        rated = f"|rated {p['watts']:g}" if p["watts"] is not None else ""
        jig = f"|rs {p['rs']:g}" if p["rs"] is not None else ""
        before = f"|ext {p['ext'][0]:g} {p['ext'][1]:g}" if p["ext"] is not None else ""
        raised = f"|ceiling {p['ceiling']:g}" if p["ceiling"] is not None else ""
        padded = f"|pad {p['pad']:g}" if p["pad"] is not None else ""
        split = f"|split {p['split']}" if p.get("split") else ""
        demo = "|demo" if p["demo"] else ""
        return f"{p['out']}|{p['in']}|{p['channels']}|{p['dut']}|{p['device']}|{p['load']:g}{rated}{jig}{before}{raised}{padded}{split}{demo}"

    _HOOKUP_PART_WORDS = {"out": "the outputs' wiring", "in": "the inputs' wiring", "channels": "the channels",
                          "dut": "what's connected", "device": "the device's name", "load": "the load",
                          "watts": "the load's rating",
                          "rs": "the jig's series resistor", "ext": "the gain before the inputs",
                          "ceiling": "the raised ceiling", "pad": "the attenuator after the outputs",
                          "split": "the splitter to both inputs", "demo": "demo mode"}

    @_either
    def _hookup_changed_words(cls, was: dict, now: dict) -> str:
        """What changed between the hookups two sets of settings need, in words: "the attenuator after the outputs, from 40 dB
        to none; the channels, from both to left". A DAC's hookup names its own parts (route, device, format, output)."""
        if ST.dac_digital(was) or ST.dac_digital(now):
            da, db = cls._dac_hookup_parts(was), cls._dac_hookup_parts(now)
            if not (ST.dac_digital(was) and ST.dac_digital(now)):
                return f"{cls._DAC_PART_WORDS['route']}, from {da['route']} to {db['route']}"
            return cls._dac_moved_words(da, db)
        a, b = cls._hookup_parts(was), cls._hookup_parts(now)

        def say(k: str, v: Any) -> str:
            if k in ("out", "in"):
                return str(v)
            if k == "channels":
                return {"LR": "both", "L": "left", "R": "right"}.get(v, str(v))
            if k == "dut":
                return {"none": "nothing (loopback)", "device": "a device", "jig": "the impedance jig"}.get(v, str(v))
            if k == "demo":
                return "on" if v else "off"
            if k == "device":
                return f"“{v}”" if v else "none"
            if k in ("load", "rs"):
                return W.ohms(v) if v else "none"
            if k == "watts":
                return f"{v:g} W" if v is not None else "not given"
            if k == "split":
                return {"L": "the left output", "R": "the right output"}.get(v, "none")
            if v is None:
                return "none"
            if k == "ext":
                return " and ".join(f"{g:+g} dB before IN {c}" if g else f"none before IN {c}" for c, g in zip("LR", v))
            if k == "ceiling":
                return f"{v:+g} dBV"
            return f"{v:g} dB"

        moved = [f"{cls._HOOKUP_PART_WORDS[k]}, from {say(k, a[k])} to {say(k, b[k])}" for k in a if a[k] != b[k]]
        return "; ".join(moved) if moved else "the hookup these settings need is another"

    # -- the DAC's hookup [design 12.3] --------------------------------------------------------------------------------
    _DAC_PART_WORDS = {"route": "where the signal comes from", "device": "the DAC", "family": "the format",
                       "output": "the DAC's output", "in": "the analyzer's inputs' wiring",
                       "player": "who plays the files", "to": "the device this computer plays the files to",
                       "ext": "the gain before the inputs",
                       "fs": "the DAC's stated full-scale output", "demo": "demo mode"}

    @staticmethod
    def _dac_player_of(settings: dict) -> Optional[str]:
        """Who plays the test files (dac.player) where the signal comes from them, else None. Settings kept before it
        was a setting have the person playing them, as every run then did [design 4.3]."""
        d = settings.get("dac") or {}
        if d.get("source") != "Test files":
            return None
        return str(d.get("player") or "I play them")

    @_either
    def _dac_files_device(cls, settings: dict) -> str:
        """The audio device this computer plays the test files to itself, with sole use of it (app.dacplayer.
        DevicePlayer), by its identifier: dac.device where the files come from this computer (dac.player "This
        computer") on the real analyzer; "" otherwise (the person plays them, the demo's simulated player, or none
        chosen). One rule, from the settings alone, for the hookup's key, its checks and the run."""
        d = settings.get("dac") or {}
        if d.get("source") != "Test files" or str(d.get("player") or "I play them") != "This computer":
            return ""
        if settings["analyzer"].get("demo") or not cls._AUDIO_ON:
            return ""                                  # (the demo's player, or macOS's own: no device of ours)
        return str(d.get("device") or "").strip()

    @staticmethod
    def _dac_device_id(settings: dict) -> str:
        """The device a DAC's hookup names: the test-file route's own; else the audio device set (dac.device), or in demo
        mode with none set the first simulated DAC (the one a run then opens)."""
        d = settings.get("dac") or {}
        if d.get("source") == "Test files":
            from dac.sink.files import DEVICE_ID
            return DEVICE_ID
        dev = str(d.get("device") or "").strip()
        if not dev and settings["analyzer"].get("demo"):
            from dac.sim.presets import DEMO_DACS
            dev = DEMO_DACS[0][0].id
        return dev

    @_either
    def _dac_device_name(cls, settings: dict) -> str:
        """The DAC's name as the checks word it: a simulated DAC's own name in demo mode, else what identifies it."""
        d = settings.get("dac") or {}
        return cls._dac_name_of({"route": str(d.get("source") or ""), "device": cls._dac_device_id(settings),
                                 "demo": bool(settings["analyzer"].get("demo"))})

    @_either
    def _dac_name_of(cls, parts: Dict[str, Any]) -> str:
        """The DAC's name from the parts of its hookup (_dac_hookup_parts: the route, the device's id, demo mode), so
        the checks and the drawing name it from what the key holds."""
        if parts.get("route") == "Test files":
            return "the DAC"
        dev = str(parts.get("device") or "")
        if parts.get("demo"):
            from dac.sim.presets import DEMO_DACS
            for device, _ in DEMO_DACS:
                if device.id == dev:
                    return device.name
        # a device of this computer's by its name and connection, never its identifier (which can carry a serial)
        return cls._audio_words(dev) if dev else "the DAC"

    @_either
    def _dac_drives(cls, s: dict) -> bool:
        """Whether the device a real route plays to drives something aloud (a display, a receiver, a headphone output),
        as last listed: its hookup then has one more check, and its key says so."""
        if s["analyzer"].get("demo") or not ST.dac_digital(s):
            return False
        d = s.get("dac") or {}
        to = cls._dac_files_device(s) if d.get("source") == "Test files" else (
            str(d.get("device") or "") if cls._AUDIO_ON else "")
        return bool(to) and bool(cls._AUDIO_NAMES.get(to, ("", "", False))[2])

    _TRANSPORT_WORDS = {"usb": "USB", "built-in": "built in", "hdmi": "HDMI", "displayport": "DisplayPort",
                        "thunderbolt": "Thunderbolt", "firewire": "FireWire", "pci": "PCI"}

    @_either
    def _audio_words(cls, uid: Any) -> str:
        """A device of this computer's in words: its name and how it is connected ("Bench DAC (USB)"), from the
        devices last listed; "the playback device chosen" for one not listed."""
        got = cls._AUDIO_NAMES.get(str(uid or ""))
        if not got or not got[0]:
            return "the playback device chosen"
        how = cls._TRANSPORT_WORDS.get(got[1])
        return f"{got[0]} ({how})" if how else got[0]

    @staticmethod
    def _dac_shown_name(parts: Dict[str, Any]) -> str:
        """The DAC's name as the drawing shows it: the name the DAC page shows (a simulated DAC's own, in demo mode),
        else "The DAC"; never the identifier its settings keep, which can carry a serial or a path."""
        if parts.get("demo") and parts.get("route") != "Test files":
            from dac.sim.presets import DEMO_DACS
            for device, _ in DEMO_DACS:
                if device.id == str(parts.get("device") or ""):
                    return device.name
        return "The DAC"

    @_either
    def hookup_drawing_of(cls, settings: dict, bench: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """The hookup a set of settings needs, drawn (app/hookupdraw.py): made from the same parts as its key
        (hookup_key_of), so it shows nothing the key and its checks do not hold. `bench`: a change a prompt asks for at
        the bench, drawn as the state to reach with the change marked."""
        if ST.dac_digital(settings):
            p = cls._dac_hookup_parts(settings)
            return HD.dac(p, cls._dac_shown_name(p), bench)
        return HD.analogue(cls._hookup_parts(settings), bench)

    @_either
    def hookup_drawings_of(cls, settings: dict) -> Dict[str, Any]:
        """The drawings a page draws beside the hookup's own where its measurement wires the bench otherwise: Noise &
        hum's, the device's input as noise.input has it (shorted; terminated, with inputOhms; or the generator
        connected and silent), a device only. Not part of what the hookup's confirmation covers: the wiring of that
        reading."""
        if ST.dac_digital(settings) or settings["session"]["dut"] != "device":
            return {}
        g = settings.get("noise") or {}
        return {"noise": HD.analogue(cls._hookup_parts(settings), {"noise": {"input": g.get("input") or "Not stated",
                                                                            "ohms": g.get("inputOhms")}})}

    @_either
    def _dac_hookup_parts(cls, settings: dict) -> Dict[str, Any]:
        """The parts of a DAC's hookup ([design 12.3]: the route, the device, the format family and the output wiring),
        the analyzer's inputs' wiring and the DAC's stated full-scale output in volts (None when not given), which its
        checks state, and whether it is the simulation."""
        d = settings.get("dac") or {}
        fs = float(d.get("fullScaleV") or 0.0)
        return {"route": str(d.get("source") or "Analyzer outputs"),
                "device": cls._dac_device_id(settings) if ST.dac_digital(settings) else "",
                "player": cls._dac_player_of(settings),
                "to": cls._dac_files_device(settings) or None,
                "drives": cls._dac_drives(settings),
                "family": "DSD" if d.get("format") == "DSD" else "PCM",
                "output": str(d.get("output") or "Unbalanced"), "in": ST.wiring(settings["path"])["in"],
                # the gain or divider before the inputs: a DAC's readings are scaled for it (E.set_bench), as an
                # analogue run's are, so its hookup names it (None for none: the keys of 0.4.0 stand)
                "ext": (tuple(E.ext_db(settings)) if any(E.ext_db(settings)) else None) if ST.dac_digital(settings) else None,
                "fs": fs if fs > 0 else None, "demo": bool(settings["analyzer"].get("demo"))}

    @_either
    def _dac_family_apart(cls, key: str, s: dict) -> bool:
        """Whether the DAC hookup settings s need is another than the hookup `key` in its format family alone (PCM for
        DSD or the other way) [design 12.3]: a recipe run once for each format confirms it before that family's first
        round (_recipe_step_setup)."""
        if not ST.dac_digital(s):
            return False
        d = s.get("dac") or {}
        other = dict(s, dac=dict(d, format="PCM" if d.get("format") == "DSD" else "DSD"))
        return cls.hookup_key_of(s) != key and cls.hookup_key_of(other) == key

    @_either
    def _dac_moved_words(cls, a: Dict[str, Any], b: Dict[str, Any]) -> str:
        def say(k: str, v: Any) -> str:
            if k == "demo":
                return "on" if v else "off"
            if k == "device":
                return f"“{v}”" if v else "none"
            if k == "to":                              # (never its identifier, which can carry a serial)
                return "a device chosen" if v else "none (macOS's own player)"
            if k == "fs":
                try:
                    return W.volts(float(v)) if v is not None else "not given"
                except (TypeError, ValueError):
                    return str(v)
            if k == "ext":
                if not v:
                    return "none"
                if isinstance(v, (tuple, list)) and len(v) == 2:
                    return " and ".join(f"{float(g):+g} dB before IN {c}" if g else f"none before IN {c}" for c, g in zip("LR", v))
            return str(v)
        moved = [(f"{cls._DAC_PART_WORDS[k]}, changed" if k == "to" and a.get(k) and b.get(k) else
                  f"{cls._DAC_PART_WORDS[k]}, from {say(k, a.get(k))} to {say(k, b.get(k))}")
                 for k in cls._DAC_PART_WORDS if a.get(k) != b.get(k)
                 # who plays the files belongs to the test-file route: a change of route says it all
                 and not (k in ("player", "to") and a.get("route") != b.get("route"))]
        return "; ".join(moved) if moved else "the hookup these settings need is another"

    @_either
    def _dac_hookup_lines(cls, s: dict) -> List[str]:
        """The five checks of a DAC's hookup [design 12.3], in words: the wiring, nothing else on the DAC's outputs, its
        volume, its output within the analyzer's limits, and sole use of the device."""
        d = s.get("dac") or {}
        files = d.get("source") == "Test files"
        # [design 4.3]: the files played by this computer, to its sound output (dac.player), or by the person
        computer = files and cls._dac_player_of(s) == "This computer"     # one default for both (_dac_player_of)
        # (since 0.30.0) the program plays the files itself to the device chosen, with sole use of it
        itself = bool(cls._dac_files_device(s))
        real = not s["analyzer"].get("demo") and d.get("source") == "Audio device" and cls._AUDIO_ON
        to = cls._dac_files_device(s) if itself else str(d.get("device") or "") if real else ""
        pd = cls._audio_words(to) if to else ""
        drives = cls._dac_drives(s)
        dev = cls._dac_device_name(s)
        Dev = dev[:1].upper() + dev[1:]
        bal = str(d.get("output") or "Unbalanced") == "Balanced"
        w = ST.wiring(s["path"])
        stated = float(d.get("fullScaleV") or 0.0)
        # the pins as the drawing has them (hookupdraw.dac): each lead, and the cap on each unused leg
        pins = ("left across IN L+ and IN L-, right across IN R+ and IN R-" if bal and w["in"] == "balanced" else
                "left to IN L+ with its return (the shield) on IN L-, right to IN R+ with its return on IN R-"
                if w["in"] == "balanced" else
                "left to IN L+, right to IN R+, with a 50 ohm terminator on IN L- and another on IN R-")
        return [
            f"{Dev}'s {'balanced' if bal else 'unbalanced'} outputs go to the analyzer's {w['in']} inputs: {pins}; "
            "nothing is connected to the analyzer's outputs.",
            *cls._ext_lines(s, f"{dev}'s outputs", f"{dev}'s outputs"),
            f"Nothing else is on {dev}'s outputs: no amplifier, loudspeakers or headphones, only a load you have described "
            "with its rating. The program plays tones at full scale, signals that go past full scale between samples, and "
            "DSD streams that are a hiss near −50 dBFS where the DAC doesn't recognise them.",
            (f"The program unmutes {pd} and sets its volume to full (0 dB) for each run, and puts both back as they "
             f"were found afterwards; {dev}'s own volume is at 0 dB for the session, and you put it back afterwards."
             if itself else
             f"The program unmutes {pd} and sets its volume to full (0 dB) for the session, and puts both back as they "
             "were found afterwards (when it is released, when the program quits, or at its next start if it stops "
             "unexpectedly)." if real else
             f"This computer's volume and {dev}'s are at full (0 dB) for the session, and you put them back as they were "
             "afterwards." if computer else
             f"The player's and {dev}'s volume are at 0 dB for the session, and you put them back as they were afterwards."
             if files else
             f"{Dev}'s volume will be set to 0 dB for the session and put back as it was found afterwards (when it is "
             "released, when the program quits, or at its next start if it stops unexpectedly)."),
            f"{Dev}'s stated output" + (f" ({W.volts(stated)} RMS at full scale)" if stated > 0 else "")
            + " is within what the analyzer's inputs take, and nothing connected to the analyzer is above +/-50 V.",
            (f"The program may take sole use of {pd}, which feeds {dev}, and set its sample rate to each "
             "file's, read back before the file plays; nothing else plays to it while a run plays. (Not yet confirmed "
             "exact on a real DAC at the bench.)" if itself else
             f"The program may take sole use of {pd} and change its sample rate. (Not yet confirmed exact on a real "
             "DAC at the bench.)" if real else
             f"{Dev} is this computer's sound output, set (Audio MIDI Setup) to the rate and word length on the DAC "
             "page, with no effects or other sounds between it and the DAC: the program's player plays each part to it "
             "as written." if computer
             else
             "The player plays each file as written, at its own rate and word length, with no volume control, "
             "resampling or effects between it and the DAC." if files else
             f"The program may take sole use of {dev} and change its sample rate."),
            # (since 0.30.0) a device that plays what it drives aloud (a display or receiver, a headphone or line
            # output of this computer's): one more check, naming it
            *([f"Anything {pd} drives (a display's or receiver's loudspeakers, headphones) plays the test signals at "
               "full level: nothing is connected to it but the DAC."] if drives else []),
        ]

    def hookup_holds(self, settings: Optional[dict] = None) -> bool:
        """(the lock held) Whether the confirmed hookup is the one these settings (the page's, by default) need."""
        return self.hookup is not None and self.hookup["key"] == self.hookup_key_of(self.settings if settings is None else settings)

    @staticmethod
    def hookup_outputs(s: dict) -> str:
        """The outputs the hookup a set of settings needs names, as hookup_lines_of words them ("L", "R" or "LR"): those
        Generator channels gives, and OUT L alone on the impedance jig. The driver is armed for these and no other."""
        return "L" if s["session"]["dut"] == "jig" else ST.wiring(s["path"])["channels"]

    @staticmethod
    def _ext_lines(s: dict, between: str, at: str) -> List[str]:
        """The check of the gain or divider before the inputs, where one is set (none: no line): what sits between
        `between` and each input, and where the readings are given (`at`)."""
        ext = E.ext_db(s)
        if not any(ext):
            return []

        def what(g):
            return "nothing" if not g else f"a {'divider, probe or attenuator' if g < 0 else 'preamp'} of {g:+g} dB"
        return [f"Between {between} and IN L there is {what(ext[0])}, and before IN R {what(ext[1])}: "
                f"readings are given at {at}."]

    @_either
    def hookup_lines_of(self, s: dict) -> List[str]:
        """The checks of the hookup a set of settings (`s`) needs, in words and in order, as GET /hookup gives them: what's
        connected, the outputs' and the inputs' wiring, the attenuator after the outputs, the gain before the inputs, the
        load, the terminators, the jig, a raised ceiling. Two sets of settings compared line by line give what a change
        between them changes at the bench (a recipe's step that sets the wiring it needs: _rewire_words). When the signal
        comes from a DAC, the five checks of [design 12.3] (_dac_hookup_lines)."""
        if ST.dac_digital(s):
            return self._dac_hookup_lines(s)
        w = ST.wiring(s["path"])
        outs = list(w["channels"])
        bal_out, bal_in = w["out"] == "balanced", w["in"] == "balanced"
        dut = s["session"]["dut"]
        dev = s["session"]["device"].strip() or "The device"
        checks = [
            ("Only cables and the attenuator between the analyzer's outputs and its inputs: this session is a loopback check, "
             "no device." if E.pad_db(s) else
             "Nothing but cables between the analyzer's outputs and its inputs: this session is a loopback check, no device.")
            if dut == "none" else f"{dev} is the only thing between the outputs and the inputs, and it is powered and warmed up.",
            ("; ".join(f"OUT {c}+ and OUT {c}-" for c in outs) + " go to the device's balanced input" + ("s, left and right" if len(outs) == 2 else "")
             + " (XLR: + to pin 2, - to pin 3, the shells to pin 1).") if bal_out else
            ("; ".join(f"OUT {c}+" for c in outs) + (" go to the device's inputs, left and right" if len(outs) == 2 else " goes to the device's input") + "; OUT- stays open."),
            # said of any output, an XLR's pins or a speaker terminal's two posts alike: which side goes where
            "The device's outputs go across IN L+ and IN L-, and IN R+ and IN R-: each output's hot (+) side to IN+, its "
            "common (-) side to IN-, with no terminators." if bal_in
            else "The device's outputs go to IN L+ and IN R+: each output's hot side to the centre pin, its common side to the shell.",
            "An input pair with nothing on it is terminated; nothing but the device is connected to an output.",
            "Nothing connected to the analyzer is above +/-50 V.",
        ]
        if dut == "none" and bal_out != bal_in:
            # a loopback between balanced and unbalanced: pin by pin, as its drawing's words say it (one description)
            checks[1:3] = HD.mixed_loop_lines(bal_out, w["channels"], E.pad_db(s), E.ext_db(s))
        split = Controller._split_of(s)
        if split:
            # cross-correlation: one output to both inputs by a splitter, the other output connected to nothing
            side, other = ("left", "right") if split == "L" else ("right", "left")
            what = f"The device's {side} output" if dut != "none" else f"OUT {split}"
            said = (f"{what} goes to both inputs through a splitter (a Y lead or a splitter box): its hot (+) side to IN L+ and "
                         f"IN R+, its common (-) side to IN L- and IN R-" if bal_in else
                         f"{what} goes to both IN L+ and IN R+ through a splitter (a Y lead): its hot side to both centre pins, "
                         "its common side to both shells") + (
                f"; the device's {other} output is connected to nothing. Cross-correlation (Averaging type) reads the "
                f"{side} channel on both inputs." if dut != "none" else
                f". Cross-correlation (Averaging type) reads OUT {split} on both inputs.")
            if dut == "none" and bal_out != bal_in:
                checks.insert(3, said)                 # (the mixed loopback's pin-by-pin lines stand: the splitter added)
            else:
                checks[2] = said
        if not bal_in:                                # the unused half of each input pair: its own box to tick, and drawn
            checks.insert(3, "A 50 ohm terminator is on IN L- and another on IN R-: unbalanced, those two inputs have nothing else on "
                             "them, and left open they pick up hum and noise that is read as the device's.")
        pad = E.pad_db(s)
        if pad:
            gets = "the device" if dut != "none" else "the inputs"
            checks.insert(2, f"An attenuator of {pad:g} dB is between each output that plays and {gets}, at {gets}{"'s" if dut != 'none' else "'"} end of the "
                             f"lead. The analyzer plays {pad:g} dB more than {gets} {'is' if dut != 'none' else 'are'} to get "
                             f"({10 ** (pad / 20):.3g} times the voltage): without the attenuator in place {gets} would get all of it.")
        for x in (Controller._ext_lines(s, "the device", "the device") if dut != "none" else
                  Controller._ext_lines(s, "the cable from the outputs", "the analyzer's outputs")):
            checks.insert(3, x)
        load = E.load_ohms(s)
        if load > 0:
            watts = float(s["session"].get("loadWatts") or 0.0)
            checks.insert(3, f"Each output of {dev} that is measured has its {load:g} ohm load across it, "
                             + (f"rated for {watts:g} W ({math.sqrt(watts * load):.4g} V RMS across it: a level set at the output "
                                "beyond that is refused, a sweep or a search stops before a step that would pass it or once one "
                                "has, and a level set at the generator that passes it is shown in red after the run), "
                                if watts > 0 else "rated for the power these tests reach, ")
                             + "and the analyzer's inputs are across the load.")
        if dut == "jig":
            part = s["session"]["device"].strip() or "The part"
            rs = float(s["session"].get("rs") or 0)
            checks = [
                f"{part} is connected from the jig's node to ground, with nothing else connected to it, and it holds no "
                "charge: a transformer's amplifier unplugged and its capacitors discharged, a capacitor discharged.",
                f"OUT L+ drives the {rs:g} ohm series resistor; its other end is the node. OUT L- and OUT R stay open.",
                "IN L+ is at OUT L+, before the resistor, and IN R+ at the node.",
                "IN L- and IN R- each carry a 50 ohm terminator (or go to ground).",
                *Controller._ext_lines(s, "the jig", "the jig"),
                "Nothing connected to the analyzer is above +/-50 V.",
            ]
        top = ST.ceiling(s)
        if top > ST.CEILING_DBV:
            volts = 10 ** (top / 20)
            checks.append(f"This project's ceiling is raised to {top:+g} dBV: {dev if dut != 'none' else 'whatever the outputs drive'} "
                          f"takes {volts * math.sqrt(2):.2f} V peak at its input without harm (a sine of {volts:.2f} V RMS, a "
                          f"square of {volts * math.sqrt(2):.2f} V RMS), each output sees 200 ohms or more, and no "
                          "terminator or shorting cap is on an output.")
        return checks

    def _audio_refresh(self, s: Optional[dict] = None) -> None:
        """(the lock held) A fresh listing of the computer's devices where a real route plays to one, so the hookup's
        checks and key are made from what is attached now (never a cold or old cache)."""
        s = self.settings if s is None else s
        if getattr(self, "audio_layer", None) and not s["analyzer"].get("demo") and ST.dac_digital(s):
            self._audio_list(fresh=True)

    def hookup_info(self) -> dict:
        with self.lock:
            self._audio_refresh()
            s = self.settings
            checks = self.hookup_lines_of(s)
            bal_out = ST.wiring(s["path"])["out"] == "balanced"
            top = ST.ceiling(s)
            ok = self.hookup is not None and self.hookup["key"] == self._hookup_key()
            if ST.dac_digital(s):                     # a DAC's hookup [design 12.3]: the DAC plays, the analyzer's outputs stay silent
                return {"key": self._hookup_key(), "confirmed": ok, "checks": checks, "ceilingDbv": top, "dac": True,
                        "drawing": self.hookup_drawing_of(s),
                        "confirmedAt": self.hookup["at"] if ok else None, "confirmedBy": self.hookup["by"] if ok else None,
                        "lead": "Nothing plays to the DAC until every check is confirmed. The analyzer's outputs stay "
                                "silent: the DAC plays the test signals, at levels up to its full scale."}
            return {"key": self._hookup_key(), "confirmed": ok, "checks": checks, "ceilingDbv": top,
                    "drawing": self.hookup_drawing_of(s), "drawings": self.hookup_drawings_of(s), "confirmedAt": self.hookup["at"] if ok else None, "confirmedBy": self.hookup["by"] if ok else None,
                    "lead": f"Tones play only after every check is confirmed, and never above {top:+.1f} dBV at the device, "
                            f"counted at the peak: no signal goes past {math.sqrt(2) * 10 ** (top / 20):.3g} V peak, a sine's at that level"
                            + (" (half of it on each output leg)." if bal_out else ".")
                            + (f" Above {ST.CEILING_DBV:+.1f} dBV the app goes only where it has measured the gain first."
                               if top > ST.CEILING_DBV else "")}

    BY_MIN = 3                                         # the shortest `by` taken: who at the bench said so, in a few words

    @classmethod
    def _by(cls, by: Any, what: str) -> str:
        """`by` as it is kept (stripped, at most 200 characters), or 400 bad_request when it isn't a usable one: a string
        of at least BY_MIN characters saying who at the bench said so, and how. `what`: what it records, in words."""
        text = by.strip() if isinstance(by, str) else ""
        if len(text) < cls.BY_MIN:
            sent = "" if by is None else repr(by) if len(repr(by)) <= 40 else repr(by)[:39] + "…"
            raise ApiError(400, "bad_request", f"by says who at the bench {what}, and how (\"Sam, at the bench\"): a text of at "
                                               f"least {cls.BY_MIN} characters" + (f", not {sent}" if sent else "") + ".")
        return text[:200]

    def _continued_by(self, by: Any) -> Tuple[str, Optional[str]]:
        """Who a Continue is recorded as (round three, R2: never refused): a usable `by` as sent (see _by; the project's
        operator as typed is one, however short: initials, as the window sends them), else the project's operator
        (Project page, session.operator) when one is typed, else the name this computer's user signs in under. (who, how
        it was found: None for one sent, else words for the log)."""
        text = by.strip() if isinstance(by, str) else ""
        op = str((self.settings.get("session") or {}).get("operator") or "").strip()
        if len(text) >= self.BY_MIN or (text and text == op):
            return text[:200], None                    # the project's operator says who, however short (initials, as typed)
        # why the Continue's own name wasn't used: none sent, one too short to say who, or one that isn't text
        why = (f"the name the Continue sent (“{text}”) is too short to say who" if text else
               "the name the Continue sent isn't text" if by is not None and not isinstance(by, str) else "the Continue named no one")
        if op:
            return op[:200], f"the project's operator: {why}"
        try:
            import getpass
            user = (getpass.getuser() or "").strip()
        except Exception:                              # noqa: BLE001  (no user name to be had: said as such)
            user = ""
        if user:
            return user[:200], f"this computer's user: {why}, and the Project page names no operator"
        return "someone at the bench", f"{why}, and neither the Project page nor this computer gives a name"

    @staticmethod
    def _hookup_key_parts(key: str) -> Optional[Dict[str, Any]]:
        """The parts a hookup key names, as text (as hookup_key_of writes them: the outputs', the inputs', the channels,
        what's connected, the device's name, the load, then the load's rating, the jig's resistor, the gain before the
        inputs, a raised ceiling, the attenuator and demo mode where there are), or None when it isn't one."""
        bits = key.split("|")
        if len(bits) < 6:
            return None
        parts: Dict[str, Any] = dict(zip(("out", "in", "channels", "dut"), bits[:4]))
        rest = bits[4:]
        tail: Dict[str, Any] = {"watts": None, "rs": None, "ext": None, "ceiling": None, "pad": None, "split": None,
                                "demo": rest[-1] == "demo"}
        if tail["demo"]:
            rest = rest[:-1]
        for tag, part in (("split", "split"), ("pad", "pad"), ("ceiling", "ceiling"), ("ext", "ext"), ("rs", "rs"), ("rated", "watts")):
            if len(rest) > 2 and rest[-1].startswith(tag + " "):   # written in the other order: taken off the end
                tail[part] = rest.pop()[len(tag) + 1:]
        if len(rest) < 2:
            return None
        parts.update(device="|".join(rest[:-1]), load=rest[-1], **tail)
        return parts

    @staticmethod
    def _dac_key_parts(key: str) -> Optional[Dict[str, Any]]:
        """The parts a DAC's hookup key names ("dac|route|device|family|output|in wiring[|player who][|to device][|ext dB dB][|fs volts][|demo]"), or None
        when it isn't one."""
        bits = key.split("|")
        if len(bits) < 5 or bits[0] != "dac":
            return None
        demo = bits[-1] == "demo"
        if demo:
            bits = bits[:-1]
        fs = bits.pop()[3:] if len(bits) > 5 and bits[-1].startswith("fs ") else None
        ext = bits.pop()[4:] if len(bits) > 5 and bits[-1].startswith("ext ") else None
        to = bits.pop()[3:] if len(bits) > 5 and bits[-1].startswith("to ") else None
        player = bits.pop()[7:] if len(bits) > 5 and bits[-1].startswith("player ") else None
        wiring = bits.pop()[3:] if len(bits) > 5 and bits[-1].startswith("in ") else None
        if len(bits) < 5:
            return None
        try:
            ext_t = tuple(float(x) for x in ext.split()) if ext else None
        except ValueError:
            ext_t = ext
        return {"route": bits[1], "device": "|".join(bits[2:-2]), "family": bits[-2], "output": bits[-1], "in": wiring,
                "player": player, "to": to, "ext": ext_t, "fs": fs, "demo": demo}

    @_either
    def _hookup_key_change_words(cls, was: str, now: str) -> str:
        """What differs between the hookup a key was read for and the one now needed, in words ("the attenuator after the
        outputs, from 20 dB to 40 dB"), or both keys as given when one can't be read as a key."""
        if was.startswith("dac|") or now.startswith("dac|"):
            da, db = cls._dac_key_parts(was), cls._dac_key_parts(now)
            if da is None or db is None:               # one a DAC's hookup, the other the analyzer's own
                if da is None and db is None:
                    return f"it was read as “{was[:120]}”; it is now “{now}”"
                return (f"{cls._DAC_PART_WORDS['route']}, from {da['route'] if da else 'Analyzer outputs'} to "
                        f"{db['route'] if db else 'Analyzer outputs'}")
            return cls._dac_moved_words(da, db)
        a, b = cls._hookup_key_parts(was), cls._hookup_key_parts(now)
        if a is None or b is None:
            return f"it was read as “{was[:120]}”; it is now “{now}”"

        def num(v: Any) -> Optional[float]:
            try:
                return float(v)
            except (TypeError, ValueError):
                return None

        def say(k: str, v: Any) -> str:
            if k == "channels":
                return {"LR": "both", "L": "left", "R": "right"}.get(v, str(v))
            if k == "dut":
                return {"none": "nothing (loopback)", "device": "a device", "jig": "the impedance jig"}.get(v, str(v))
            if k == "demo":
                return "on" if v else "off"
            if k == "device":
                return f"“{v}”" if v else "none"
            if k in ("out", "in"):
                return str(v)
            if k == "watts":
                return "not given" if v is None else f"{num(v):g} W" if num(v) is not None else str(v)
            if v is None:
                return "none"
            if k in ("load", "rs"):
                return (W.ohms(num(v)) if num(v) else "none") if num(v) is not None else str(v)
            if k == "ext":
                g = [num(x) for x in str(v).split()]
                if len(g) == 2 and None not in g:
                    return " and ".join(f"{x:+g} dB before IN {c}" if x else f"none before IN {c}" for c, x in zip("LR", g))
                return str(v)
            if k == "ceiling":
                return f"{num(v):+g} dBV" if num(v) is not None else str(v)
            if k == "split":
                return {"L": "the left output", "R": "the right output"}.get(str(v), str(v))
            return f"{num(v):g} dB" if num(v) is not None else str(v)

        moved = [f"{cls._HOOKUP_PART_WORDS[k]}, from {say(k, a[k])} to {say(k, b[k])}" for k in a if a[k] != b[k]]
        return "; ".join(moved) if moved else f"it was read as “{was[:120]}”; it is now “{now}”"

    _KEY_UNSENT = object()                             # an in-process caller that has just read the checks itself

    def confirm_hookup(self, checks: List[bool], by: Any = None, key: Any = _KEY_UNSENT) -> dict:
        """Record that the person at the bench confirmed the hookup's checks. `key`: the hookup's key as GET /hookup gave
        it with the checks that were read out (required over HTTP: 400 without one); a hookup that has changed since
        (another key) is refused 409 hookup_changed and nothing is recorded, so a confirmation is only ever of the checks
        the person was given."""
        with self.lock:
            who = self._by(by, "confirmed that the hookup is as described")
            if key is not self._KEY_UNSENT:
                if not isinstance(key, str) or not key:
                    raise ApiError(400, "bad_request", "key: the hookup's key as GET /hookup gave it with the checks read out, "
                                                       "so the confirmation is of those checks.")
                if key != self._hookup_key():
                    raise ApiError(409, "hookup_changed", "The hookup changed since its checks were read ("
                                   + self._hookup_key_change_words(key, self._hookup_key())
                                   + "): read GET /hookup's checks out again and confirm those.")
            info = self.hookup_info()
            if not isinstance(checks, list) or len(checks) != len(info["checks"]) or not all(c is True for c in checks):
                raise ApiError(400, "hookup_incomplete", f"Confirm all {len(info['checks'])} checks (a list of true values, in order).")
            missing = self._dac_device_missing(self.settings)
            if missing:                                # (a hookup that names no device can't be confirmed)
                raise ApiError(409, "dac_device_gone", missing)
            self.hookup = {"key": info["key"], "at": _now(), "by": who}
            src = self._dac_source_now(self.settings)
            if src is not None:                        # (the output's source the run is then held to)
                self.hookup["source"] = src
            if self.qa is not None and getattr(self.qa, "input_over", None) is not None:
                self.qa.input_over = None              # stopped for a block past the inputs' limit: the outputs may play again
            if ST.dac_digital(self.settings):
                p = self._dac_hookup_parts(self.settings)
                self._log("hookup", f"DAC hookup confirmed by {who}: {self._dac_device_name(self.settings)}, {p['family']}, "
                                    f"{p['output'].lower()} output, {p['route'].lower()}",
                          by=who, key=info["key"], checks=info["checks"])
                self._bump()
                return self.hookup_info()
            w = ST.wiring(self.settings["path"])
            sess = self.settings["session"]
            what = "nothing between (loopback)" if sess["dut"] == "none" else (sess["device"].strip() or "a device")
            if E.load_ohms(self.settings) > 0:
                what += f", {E.load_ohms(self.settings):g} ohm load"
            chans = {"LR": "both channels", "L": "left channel", "R": "right channel"}[w["channels"]]
            self._log("hookup", f"Hookup confirmed by {self.hookup['by']}: {w['out']} outputs, {w['in']} inputs, {chans}, {what}",
                             by=self.hookup["by"], key=info["key"], checks=info["checks"])
            self._bump()
            return self.hookup_info()

    WITHDRAWN = "the hookup was withdrawn"

    def revoke_hookup(self) -> dict:
        """Withdraw the hookup's confirmation: live mode and the tone between runs stop, and a job that is running or
        waiting is stopped at once, the outputs silenced first (it ends cancelled, saying the hookup was withdrawn; a run at
        every level tries no further round)."""
        with self.lock:
            self.hookup = None
            job = self.job if self.job is not None and self.job.state in ("running", "waiting") else None
            if job is not None:
                job.cancel_why = job.cancel_why or self.WITHDRAWN
                job.cancel.set()
                job.resume.set()                       # a job waiting at a prompt wakes, to end
                if self.qa is not None:
                    self.qa.disarm()                   # nothing more is allowed to play from here
                self._silence_job(job)                 # and a DAC feed it plays stops now
            relock = self._relocking
            if relock is not None:                     # the relock measurement's tone stops too
                relock.set()
                if self.qa is not None:
                    self.qa.disarm()
            self._stop_live_and_idle(self.WITHDRAWN)
            self._log("hookup", "Hookup confirmation withdrawn" + (f": job {job.id} stopped" if job is not None else "")
                      + ("; the relock measurement stopped" if relock is not None else ""))
            self._bump()
            return self.hookup_info()

    def _need_tone_ok(self, meas: str) -> None:
        past = self._plays_past_dac(meas, self.settings)
        if past:                                       # [design 12.3]: the DAC hookup leaves the analyzer's outputs unconnected
            raise ApiError(409, "dac_source_set", past)
        if E.needs_tone(meas, self.settings) and int(self.settings["analyzer"]["rate"]) == P.CAPTURE_RATE:
            raise ApiError(409, "capture_only", f"384 kHz is capture only: {ST.TITLES[meas]} plays a signal, so it can't run at this "
                                                "sample rate. Choose 192 kHz or lower, or turn its signal off if it has that choice.")
        if E.needs_tone(meas, self.settings):
            if self.hookup is None or self.hookup["key"] != self._hookup_key():
                raise ApiError(409, "hookup_not_confirmed", "Confirm the hookup before anything plays: GET /api/v1/hookup, then POST /api/v1/hookup/confirm.")
            if E.peak_level(meas, self.settings) > E.arm_dbv(meas, self.settings):
                raise ApiError(400, "above_ceiling", f"Above the {E.arm_dbv(meas, self.settings):+.1f} dBV ceiling at the device.")
            pad = E.pad_db(self.settings)
            if pad and meas == "zout" and self.settings["zout"].get("side") == "Input":
                raise ApiError(400, "pad_in_the_way", "The input's impedance is read through the series resistor from the analyzer's own outputs: "
                                                      "take the attenuator out and set External attenuation to 0 for this measurement.")
            # (the Maximum output search stops there by itself and says so: "what the outputs can give")
            if pad and meas != "maxout" and E.peak_level(meas, self.settings) > E.output_limit_dbv(self.settings) + 1e-9:
                raise ApiError(400, "above_output", f"Through the {pad:g} dB attenuator after the outputs the analyzer can give the device "
                                                    f"{E.output_limit_dbv(self.settings):+.1f} dBV at most; this asks {E.peak_level(meas, self.settings):+.1f} dBV. "
                                                    "Lower the level, or use a smaller attenuator.")
            problem = E.drive_problem(meas, self.settings)
            if problem:
                raise ApiError(400, "drive_unmet", problem)
            if meas == "zout":
                problem = E._zout.problem(self.settings)
                if problem:
                    raise ApiError(400, "zout_setup", problem)
            if meas == "imp":
                problem = E._imp.problem(self.settings)
                if problem:
                    raise ApiError(400, "imp_setup", problem)
            elif self.settings["session"]["dut"] == "jig":
                raise ApiError(409, "jig_connected", "The Project page says the impedance jig is connected: only Impedance "
                                                     "plays into it. Change Test configuration first.")
        if E.xcorr_chosen(meas, self.settings) and not E.needs_tone(meas, self.settings) and (
                self.hookup is None or self.hookup["key"] != self._hookup_key()):
            # cross-correlation rests on the splitter hookup: confirmed even where nothing plays (Noise & hum, listening)
            raise ApiError(409, "hookup_not_confirmed", "Cross-correlation reads one device channel split to both inputs: confirm "
                                                        "the hookup with its splitter first (GET /api/v1/hookup, then POST /api/v1/hookup/confirm).")

    # -- runs and jobs ----------------------------------------------------------------------------------------------------

    def _shows(self, show: Optional[bool]) -> bool:
        """Whether the window is to go to what starts running: as asked with the call, else as the preference has it
        (followRuns, on unless turned off). A window open on the app then shows whatever a script measures."""
        if show is None:
            return bool(self.store.prefs().get("followRuns", True))
        if not isinstance(show, bool):
            raise ApiError(400, "bad_request", "show is true or false: whether the window goes to the measurement.")
        return show

    def _show_page(self, m: str) -> None:
        """(the lock held) The window's page becomes this measurement's."""
        if self.view["page"] != m:
            self.view["page"] = m

    def run(self, meas: str, show: Optional[bool] = None) -> dict:
        return self._start_job("run", [meas], show)

    REPEATABLE = tuple(m for m in ST.MEASUREMENTS if m not in ("thd", "noise", "zout", "cmrr", "trend", "pop", "wf"))

    def repeat(self, meas: str, show: Optional[bool] = None) -> dict:
        """Run one measurement again and again until the job is cancelled (which ends it "done"): each pass replaces the
        results on show; the last is saved as a run."""
        if meas not in self.REPEATABLE:
            why = ("has Live for that" if meas in ("thd", "noise") else "waits for the person at the bench between passes" if meas in ("zout", "cmrr")
                   else "runs for a set time" if meas in ("trend", "pop", "wf") else "isn't a measurement")
            raise ApiError(400, "not_repeatable", f"{ST.TITLES.get(meas, meas)} {why}: Repeat is for " + ", ".join(self.REPEATABLE) + ".")
        return self._start_job("repeat", [meas], show)

    def _keep_repeat_pass(self, job: Job, m: str, last: tuple) -> None:
        """A Repeat's last full pass kept as a run and put on show (with the lock held): on its normal end and when a
        later pass fails or is cut off, so the window never holds a pass that is not a run."""
        snap, raw, results = last
        # a pass a cancel cut short (a sweep kept as far as it got) has no verdict
        verdict = None if raw.meta.get("cancelled") else _graded(m, results, snap["limits"], snap.get("moreLimits"))
        info = self.session.add_run(m, snap, raw, results, verdict, {"analyzer": raw.meta["analyzer"], "repeat": job.cycle})
        self.current[m] = info["id"]
        self._results[m] = E.ANALYSE[m](raw, self._analysis_settings(m, info["id"])) if self._analysis_differs(m, snap) else results
        job.run_ids.append(info["id"])
        job.results.append({"measurement": m, "runId": info["id"], "summary": results.get("summary"), "verdict": verdict,
                            "checks": results.get("checks", [])})
        self._log("run", f"{ST.TITLES[m]}, the last of {job.cycle} passes: {results.get('summary', '')}", run=info["id"],
                  verdict=None if verdict is None else verdict["pass"])
        self._log_retakes(job, m, results, info["id"])

    def _repeat_main(self, job: Job) -> None:
        qa, m = self.qa, job.measurements[0]
        last = None
        with self.lock:
            shown = self.current[m]                  # the run on show before: back on show if no pass is kept
        # the lock taken once more where the job's end is set and given back only after the ending below is done: until
        # then nothing else sees the job ended and takes the analyzer or the project (the program's own way)
        held_over = False
        try:
            while not job.cancel.is_set():
                with self.lock:
                    snap = copy.deepcopy(self.settings)
                    job.step = {"measurement": m, "index": 0, "of": 1, "k": 0, "n": 1, "message": f"Pass {job.cycle + 1}"}
                    self._new_series(job, m)
                    self._bump()

                def progress(k, n, msg):
                    with self.lock:
                        job.step = {"measurement": m, "index": 0, "of": 1, "k": int(k), "n": int(n), "message": f"Pass {job.cycle + 1}: {msg}"}
                        self._bump()
                if qa.clock_settling() > 0:
                    qa.wait_for_clock(lambda left: progress(0, 1, f"waiting {left:.0f} s for the analyzer's clock to settle"), cancelled=job.cancel.is_set)
                    if job.cancel.is_set():
                        break
                w = ST.wiring(snap["path"])
                qa.input_wiring = w["in"]
                E.set_bench(qa, snap)
                with self.lock:                          # the output range and the waits as this pass is recorded with
                    self._driver_from(qa, snap)
                with self.lock:                          # a setting changed between passes may need what a first run needs
                    past = self._plays_past_dac(m, snap)
                    if past:
                        raise E.MeasureError(past)
                    # the pass plays by its copy of the settings: the hookup confirmed must be the one that copy needs as
                    # well as the page's, and the outputs are armed under the same lock, so neither a page confirmed for
                    # other settings nor a withdrawal between the check and the arming lets it play (the program's own)
                    if E.needs_tone(m, snap) and not (self.hookup_holds(snap) and self.hookup_holds()):
                        raise E.MeasureError("The hookup changed or was withdrawn: confirm it and start Repeat again.")
                    if E.needs_tone(m, snap):
                        if E.peak_level(m, snap) > E.arm_dbv(m, snap):
                            raise E.MeasureError(f"Above the {E.arm_dbv(m, snap):+.1f} dBV ceiling at the device.")
                        if job.cancel.is_set():
                            break
                        qa.arm(E.arm_dbv(m, snap), output=w["out"], channels=self.hookup_outputs(snap))
                self._demo_jig(qa, snap)
                _reach_reset(qa)                       # what this pass's every block reaches (the parts checks read it)
                dac_done = None
                try:
                    ctx = E.Ctx(qa, snap, should_stop=job.cancel.is_set, progress=progress, point=lambda p: self._point(job, p))
                    if self._dac_run(m, snap):
                        with self.lock:                # a DAC measurement plays only while its DAC hookup holds [design 12.3]
                            if not self.hookup_holds(snap) or (self.hookup or {}).get("key") != job.hookup_key:
                                raise E.MeasureError("The DAC hookup changed or was withdrawn: confirm it and start Repeat again.")
                            # each pass by the device and format its copy names, as a first run is (a check counts for
                            # one device at one format, handover decision 13; [design 12.6])
                            why = self._dac_not_checked(m, snap)
                            if why:
                                raise E.MeasureError("The DAC has not been checked: " + why)
                        dac_done = self._dac_ctx(job, m, snap, qa, ctx)
                    raw = E.ACQUIRE[m](ctx)
                except E.Cancelled:
                    break
                except NotArmed:
                    if job.cancel.is_set() and not job.cancel_why:
                        break                          # Stop disarmed the outputs mid-pass: the pass before is the last
                    over = getattr(qa, "input_over", None)
                    if over is not None:               # a block past the inputs' limit stopped them: the pass before is the last
                        job.cancel_why = over["words"]
                        break
                    raise
                finally:
                    if dac_done is not None:
                        dac_done()
                    qa.disarm()
                    with self.lock:                    # a block past the inputs' limit: the hookup is asked again
                        self._input_limit_hit(qa, f"{ST.TITLES[m]}, Repeat", job)
                raw.meta["analyzer"] = self.analyzer_record(qa)
                _reach_keep(qa, raw)
                if job.dac_switched is not None and dac_done is not None:
                    raw.meta["captureSwitched"] = dict(job.dac_switched)   # [design 7.1]: switched for the Repeat, said with its run
                results = E.ANALYSE[m](raw, snap)
                with self.lock:
                    job.cycle += 1
                    last = (snap, raw, results)
                    self.current[m], self._results[m] = None, results       # on show, not yet a run
                    self._bump()
                if raw.meta.get("cancelled"):
                    break
                over = getattr(qa, "input_over", None)
                if over is not None:                   # this pass read past the inputs' limit: it is the last, kept
                    job.cancel_why = over["words"]
                    break
            with self.lock:
                # taken over before the end is set: a failure from here on never lets the lock go with the job ended
                self.lock.acquire()
                held_over = True
                if last is not None:                     # the last pass is kept
                    keep, last = last, None              # tried once: a failure here is not tried again below
                    self._keep_repeat_pass(job, m, keep)
                job.state = "cancelled" if job.cancel_why else "done"      # Stop ends a repeat as done; the hookup withdrawn doesn't
                if job.cancel_why:
                    self._log("job", f"Cancelled: {job.cancel_why}", job=job.id)
        except Exception as e:
            try:                                         # silent before it is said to have ended
                qa.disarm()
            except Exception:
                pass
            with self.lock:
                if not held_over:
                    self.lock.acquire()
                    held_over = True
                if last is not None:                     # a later pass failed or was cut off: the last full pass is kept
                    try:
                        self._keep_repeat_pass(job, m, last)
                    except Exception:
                        self._log("error", f"{ST.TITLES[m]}: the last full pass of the Repeat couldn't be kept", job=job.id,
                                  trace=traceback.format_exc(limit=6))
                if job.cancel.is_set() and job.cancel_why:   # stopped from outside mid-play (the hookup withdrawn)
                    job.state = "cancelled"
                    self._log("job", f"Cancelled: {job.cancel_why}", job=job.id)
                else:
                    job.state, job.error = "failed", str(e) or type(e).__name__
                    self.error = f"{ST.TITLES.get(m, 'The measurement')} failed: {job.error}"
                    if isinstance(e, Unplugged):
                        self._lost(qa)
                    self._log("error", self.error, job=job.id, trace=traceback.format_exc(limit=6))
        finally:
            try:
                with self.lock:
                    if not job.run_ids and self.current[m] is None and self._results[m] is not None:
                        # no pass kept: no result without a run stays on show; the run before is analysed again as now set
                        held = self.session is not None and any(r["id"] == shown for r in self.session.runs)
                        self.current[m], self._results[m] = (shown if held else None), None
                    if self.qa is qa and qa is not None and qa.connected:
                        try:
                            self._driver_from(qa)          # a change made while it ran reaches the driver now
                        except Exception as e:             # said, and the job still ends
                            self._log("error", f"The analyzer's settings couldn't be set as the page says: {e}", job=job.id)
                    job.finished = _now()
                    job.done.set()
                    self._bump()
            finally:
                if held_over:
                    self.lock.release()

    def run_sequence(self, measurements: Optional[List[str]] = None, show: Optional[bool] = None) -> dict:
        """Several measurements, one after the other, as one job: each as its page is set. (A recipe does the same with
        settings, loads and questions of its own for every step, and is kept.)"""
        ms = measurements
        if not isinstance(ms, list) or not ms or not all(isinstance(m, str) for m in ms):
            raise ApiError(400, "empty_sequence", 'measurements is the list to run, in order: {"measurements": ["noise", "thd", "fr"]}.')
        for m in ms:
            if m not in ST.MEASUREMENTS:
                raise ApiError(400, "bad_measurement", f"No measurement {m!r}: " + ", ".join(ST.MEASUREMENTS) + ".")
        bad = [m for m in ms if m not in ST.SEQUENCED]
        if bad:
            why = "stops for a load swap" if bad[0] == "zout" else "stops for a rewiring" if bad[0] == "cmrr" else "needs the impedance jig"
            raise ApiError(400, "not_in_sequence", f"{ST.TITLES.get(bad[0], bad[0])} {why}: run it on its own" + (", or as a step of a saved test sequence." if bad[0] != "imp" else "."))
        return self._start_job("sequence", ms, show)

    def _start_job(self, kind: str, ms: List[str], show: Optional[bool] = None) -> dict:
        shows = self._shows(show)
        with self.lock:
            for m in ms:
                if m in ST.DAC_ONLY:                   # a DAC's own measurement needs a digital source before anything else
                    self._need_dac_source(m)
                if m not in ST.MEASUREMENTS:
                    raise ApiError(400, "bad_measurement", f"No measurement {m!r}: " + ", ".join(ST.MEASUREMENTS) + ".")
            self._need_project("measure")
            self._need_qa()
            self._need_rate_in_force()
            self._need_idle_analyzer("start another")
            for k, m in enumerate(ms):
                self._need_dac_ok(m)
                why = self._dac_not_checked(m, self.settings, checked_here="dac" in ms[:k])
                if why:
                    raise ApiError(409, "dac_not_checked", "The DAC has not been checked: " + why)
                self._need_tone_ok(m)
                try:
                    E.nest_plan(m, self.settings)
                except E.MeasureError as e:
                    raise ApiError(400, "bad_nest", str(e)) from None
            self._dac_settle_hold()                    # a stream held for an earlier route is let go of first
            # [design 7.1]: DAC work captures at dac.capture, switched to through the settings (a reconnect at that
            # rate), then the device the settings name is opened and held for the session (refusals said now, before a
            # job starts)
            switched = self._dac_start(ms, self.settings)
            self._stop_live_and_idle(None)
            job = Job(self._next_job_id(), kind, ms)
            job.dac_switched = switched
            job.session = self.session
            job.show = shows
            if shows:
                self._show_page(ms[0])
            job.hookup_key = self._hookup_key() if self.hookup is not None else None
            self.job, self.jobs[job.id] = job, job
            self._clear_for_new_run(job.id)
            self._log("job", f"{'Batch' if kind == 'sequence' else 'Repeat' if kind == 'repeat' else 'Run'} started: " + ", ".join(ST.TITLES[m] for m in ms), job=job.id)
            job.thread = threading.Thread(target=self._repeat_main if kind == "repeat" else self._job_main, args=(job,), name="qa403-app-job", daemon=True)
            job.thread.start()
            self._bump()
            return job.public()

    # -- recipes ---------------------------------------------------------------------------------------------------------
    def _next_job_id(self) -> str:
        """A new job's id (the lock held): one on from any this launch or the open project has used, so a project never
        holds two jobs of one id (its recipe runs and log name them), and the project keeps the count (never lowered)."""
        if self.session is not None:
            self.job_count = max(self.job_count, self._jobs_used(self.session))
        self.job_count += 1
        if self.session is not None:
            self.session.data["jobCount"] = self.job_count
        return f"j{self.job_count:04d}"

    @staticmethod
    def _jobs_used(sess: Session) -> int:
        """The highest job number a project has used: its count, or for a project kept before it had one, the highest its
        recipe runs and log name."""
        n = 0
        try:
            n = int(sess.data.get("jobCount") or 0)
        except (TypeError, ValueError):
            pass
        for e in list(sess.data.get("recipeRuns") or []) + list(sess.data.get("log") or []):
            j = e.get("job") if isinstance(e, dict) else None
            if isinstance(j, str) and len(j) > 1 and j[0] == "j" and j[1:].isdigit():
                n = max(n, int(j[1:]))
        return n

    def _log_recipe_sync(self, rep: dict) -> None:
        """What the store did with the recipe folder at start-up, in the app's log: one line for each thing it did."""
        if rep.get("migratedTo"):
            moved = ", ".join(f"{a} as {b}.json" if a != b else f"{b}.json" for a, b in rep.get("migrated") or [])
            self._log("app", (f"Your sequences moved from recipes.json into the sequence folder: {moved}" if moved else
                              "recipes.json held no sequences of yours") + f"; the old file is kept as {rep['migratedTo']}")
        for old, new in rep.get("moved") or []:
            self._log("app", f"A sequence file of yours, {old}, had a built-in sequence's file name: it is now {new}")
        for rid in rep.get("rewritten") or []:
            self._log("app", f"The built-in sequence {rid}.json was written again: it differed from this version's")
        for rid in rep.get("removed") or []:
            self._log("app", f"The built-in sequence {rid}.json was taken out of the sequence folder: this version no longer has it")
        for text in rep.get("errors") or []:
            self._log("app", text)

    def _own_cached(self) -> tuple:
        """(the user's recipes checked, the unreadable files, the user's recipes as listed), worked out again only when
        the recipe folder changed. Not to be changed by the caller."""
        stamp = self.store.recipes_stamp()
        hit = self._own_cache
        if stamp is not None and hit is not None and hit[0] == stamp:
            return hit[1:]
        # the folder changed under a window (a file dropped in by hand): it is told below; only a change counts, so a
        # file that can't be looked at (a link to nothing) never wakes the window at every look
        changed = hit is not None and hit[0] != stamp
        own, bad = self.store.user_recipes()
        out: Dict[str, dict] = {}
        for rid, r in own.items():
            try:
                clean = RC.check(r)
                out[rid] = RC.stored(clean, {k: str(r[k])[:80] for k in ("from", "made", "changed") if isinstance(r.get(k), str)})
            except Exception as e:                # noqa: BLE001  (one file, whatever is wrong with it, is listed as unreadable)
                bad.append({"file": f"{rid}.json", "error": self._unreadable_words(e)})
        listed = []
        for rid, r in sorted(out.items(), key=lambda kv: (RC.fold(kv[1].get("name")), kv[0])):
            try:
                entry = RC.public(dict(r, id=rid, kind="user", file=f"{rid}.json"))
                json.dumps(entry, default=str, allow_nan=False)      # as the state sends it: one that can't be sent is left out alone
                listed.append(entry)
            except Exception as e:                # noqa: BLE001
                bad.append({"file": f"{rid}.json", "error": self._unreadable_words(e)})
                del out[rid]
        self._own_cache = (stamp, out, sorted(bad, key=lambda b: b["file"]), listed)
        if changed:
            with self.lock:                        # a long poll on the state wakes to the new listing, not at its timeout
                self._bump()
        return self._own_cache[1:]

    @staticmethod
    def _unreadable_words(e: Exception) -> str:
        """Why a file in the recipe folder can't be listed as a recipe, in words."""
        if isinstance(e, (RC.RecipeError, LV.LevelError)):
            return str(e)
        if isinstance(e, RecursionError):
            return NESTED_WORDS
        return f"it can't be read as a sequence ({type(e).__name__}: {e})"

    def _own_recipes(self) -> Tuple[Dict[str, dict], List[dict]]:
        """The user's recipes as kept ({id: the stored form, checked}), and the files in the recipe folder that can't be
        read as one ([{file, error}]; a recipe that fails the check among them, in the check's words)."""
        own, bad, _ = self._own_cached()
        return dict(own), [dict(b) for b in bad]

    def _recipe_ids(self) -> set:
        return set(canned.ids()) | set(self._own_recipes()[0])

    def _kind_ok(self, kind: Any, holds: Optional[str]) -> bool:
        """Whether "What it is" (session.kind) may be set to this: empty, a recipe's id present now, or what the project
        already holds (a recipe of the user's that isn't in the folder here is kept)."""
        return kind == "" or (holds is not None and kind == holds) or (isinstance(kind, str) and kind in self._recipe_ids())

    def limit_defaults(self, settings: Optional[dict] = None) -> dict:
        """The defaults of the project's own limits by its kind of device (the owner's decision of 11 December 2026):
        {kind, name, values {limits key: default}, differs {limits key: bool}, fromSequence [keys]}: the figure its Test
        sequence (`session.kind`) gives the first step of each measurement that carries one (RC.limit_defaults); the
        schema's own default for every other key, in Manual mode (`name` "Manual mode"), for a sequence not here or one
        with no figure. Noise & hum's belongs to a metric: graded by the level, the sequence's level figure, else the
        schema's −110 dBV; graded by the S/N, the sequence's S/N figure, else none (no `noise` in `values` or `differs`).
        `differs`: whether the limit in force differs from its default, exactly (the window shows it, never works it out).
        `settings`: whose (the settings in force where None). The schema's `default` stays the program's own. The
        sequence's figures are kept by what they depend on (its id, the sequence folder's stamp, the saved setups')."""
        s = settings if settings is not None else self.settings
        kind = str((s.get("session") or {}).get("kind") or "")
        grade = (s.get("noise") or {}).get("grade")
        values = {k: f.default for k, f in ST.SCHEMA["limits"].items() if k != "on"}
        name, given = "Manual mode", []
        if kind:
            name, table = self._sequence_limits(kind)
            for k, x in table.items():
                if k == "noise" and x["grade"] != grade:
                    continue                           # (a figure of the other metric, or of none known: not this one's)
                values[k] = x["value"]
                given.append(k)
        if grade != "Level" and "noise" not in given:
            values.pop("noise", None)                  # (graded by the S/N, and no S/N figure: no default to offer)
        lim = s.get("limits") or {}
        return {"kind": kind, "name": name, "values": values, "differs": {k: lim.get(k) != v for k, v in values.items()},
                "fromSequence": given}

    def _sequence_limits(self, kind: str) -> Tuple[str, Dict[str, dict]]:
        """(name, RC.limit_defaults) of sequence `kind`, kept while neither the sequence folder nor the saved setups
        change; (the id, {}) for a sequence not here."""
        try:
            pst = self.store.config_dir / "presets.json" if self.store.config_dir is not None else None
            st = pst.stat() if pst is not None and pst.exists() else None
            pre_stamp = (st.st_mtime_ns, st.st_size) if st is not None else json.dumps(self.store._mem.get("presets"), sort_keys=True, default=str)
        except (OSError, AttributeError):
            pre_stamp = None
        key = (kind, repr(self.store.recipes_stamp()), repr(pre_stamp))
        hit = getattr(self, "_seq_limits", None)
        if hit is not None and hit[0] == key:
            return hit[1]
        try:
            rec = self._stored_recipe(kind)
        except ApiError:                               # (a sequence of the user's not in the folder here: today's)
            rec = None
        got = (kind, {}) if rec is None else (str(rec.get("name") or kind), RC.limit_defaults(rec, self.store.presets()))
        self._seq_limits = (key, got)
        return got

    def _new_project_limits(self, was: dict, now: dict) -> Dict[str, Any]:
        """The change of settings a new project starts with (`now`, its settings; `was`, those in force as it is made):
        of the same Test sequence as the project it is made from, nothing (its limits, as 0.26.0 carried them); of
        another, its own kind's defaults, every limit ({"limits": ...}); where Noise & hum is judged by the S/N and the
        new sequence gives no S/N figure, it is judged by the level with the level's default ({"noise": {"grade":
        "Level"}} too). A template's or a setup's limits, applied after, win."""
        if (was.get("session") or {}).get("kind") == (now.get("session") or {}).get("kind"):
            return {}
        ld = self.limit_defaults(now)
        out: Dict[str, Any] = {}
        if (now.get("noise") or {}).get("grade") != "Level" and "noise" not in ld["values"]:
            # graded by the S/N, and the new sequence gives no S/N figure: Noise & hum is judged by the level, with the
            # level's default (its sequence's figure, else the program's), never the open project's S/N limit and metric
            # kept under another sequence (0.31.0)
            ld = self.limit_defaults(dict(now, noise=dict(now.get("noise") or {}, grade="Level")))
            out["noise"] = {"grade": "Level"}
        lim = {k: v for k, v in ld["values"].items() if (now.get("limits") or {}).get(k) != v}
        if lim:
            out["limits"] = lim
        return out

    def _check_kind(self, kind: Any, holds: Optional[str]) -> None:
        if not self._kind_ok(kind, holds):
            raise ApiError(400, "invalid_setting", f"session.kind: no sequence “{kind}”: one of the sequences' ids, or empty",
                           group="session", key="kind")

    def _recipe_listing(self) -> Tuple[List[dict], List[dict]]:
        """Every recipe on offer, as listed (the built-in ones in their order, the user's by name, then what is planned),
        and the recipe folder's files that can't be read."""
        with self.lock:
            _, bad, mine = self._own_cached()
            if self._canned_pub is None:
                self._canned_pub = [RC.public(r) for r in RC.canned_raw()]
            return copy.deepcopy(self._canned_pub + mine) + [RC.public(r) for r in RC.PLANNED], [dict(b) for b in bad]

    def recipes(self) -> List[dict]:
        """Every recipe on offer: the built-in ones, the user's own (files in the recipe folder, for every project), and
        what is planned (greyed out). Each bound at its default levels."""
        return self._recipe_listing()[0]

    def recipe_unreadable(self) -> List[dict]:
        """The files in the recipe folder that can't be read as recipes, and why: [{file, error}]."""
        with self.lock:
            return self._own_recipes()[1]

    def recipe_folder(self) -> Optional[str]:
        return str(self.store.recipe_dir) if self.store.recipe_dir is not None else None

    def _stored_recipe(self, rid: str) -> dict:
        """A recipe as written, with its id, kind and file: a built-in one as its file has it, or one of the user's."""
        rid = str(rid)
        for r in RC.canned_raw():
            if r["id"] == rid:
                return r
        for r in RC.PLANNED:
            if r["id"] == rid:
                return copy.deepcopy(r)
        with self.lock:
            own, _ = self._own_recipes()
        if rid not in own:
            raise ApiError(404, "no_recipe", f"No sequence {rid!r}.")
        return dict(copy.deepcopy(own[rid]), id=rid, kind="user", file=f"{rid}.json")

    def recipe(self, rid: str, raw: bool = False, levels: Optional[dict] = None) -> dict:
        """One recipe: bound at its default levels or at `levels` ({level: choice id, or a number}), for reading, with
        its steps' titles and the templates beside (RC.public); or `raw`, as its file has it (levels, tokens and
        placeholders as written) with its id, kind and file."""
        src = self._stored_recipe(rid)
        if raw:
            return dict({"format": canned.FORMAT, "version": canned.VERSION},
                        **{k: v for k, v in src.items() if k not in ("format", "version", "builtin")})
        try:
            return RC.public(src, levels)
        except LV.LevelError as e:
            raise ApiError(400, "bad_level", str(e)) from None

    def save_recipe(self, recipe: dict, rid: Optional[str] = None, if_exists: Optional[str] = None, distinct: bool = False) -> dict:
        """Keep a recipe of the user's own, as a file in the recipe folder: a new one (its id made from its name), or one
        of theirs replaced (`rid`: its id and file stay what they were, whatever its name becomes). A new one whose name
        is taken: `if_exists` "rename" (the default) takes the first free id (and with `distinct`, an import's, a name
        of its own too: "My amp (2)"); "refuse" answers 409 recipe_exists, saying what is in the way; "replace" writes
        over it. The built-in recipes, and their names (when refusing or replacing, and when an edit changes the name to
        one), are read-only: 409 builtin_recipe. A recipe with a value that doesn't fit its setting is refused (400
        bad_recipe, naming the first)."""
        mode = if_exists or "rename"
        if mode not in ("rename", "refuse", "replace"):
            raise ApiError(400, "bad_request", "ifExists is rename, refuse or replace")
        try:
            clean = RC.check(recipe)
            bad_value = RC.first_problem(clean)       # a value that doesn't fit its setting: the run would stop there
            if bad_value is not None:
                raise bad_value
        except RC.RecipeError as e:
            raise _bad_recipe(e) from None
        with self.lock:
            own, bad = self._own_recipes()
            builtin_ids = set(canned.ids()) | {r["id"] for r in RC.PLANNED}
            canned_names = {RC.fold(r["name"]): r["name"] for r in canned.load()}
            if rid is not None:
                if rid in builtin_ids:
                    raise ApiError(409, "builtin_recipe", "A built-in sequence can't be changed: copy it, and change the copy.")
                if rid not in own:
                    raise ApiError(404, "no_recipe", f"No sequence {rid!r}.")
                nm = RC.fold(clean["name"])
                if nm in canned_names and nm != RC.fold(own[rid].get("name")):
                    raise ApiError(409, "builtin_recipe", RC.builtin_name_message(canned_names[nm]))
            elif mode == "rename":
                names = {RC.fold(r.get("name")) for r in own.values()} | set(canned_names)
                if distinct and RC.fold(clean["name"]) in names:      # two recipes under one name can't be told apart
                    k = 2
                    while True:
                        tail = f" ({k})"
                        named = RC._cut(clean["name"], 80 - len(tail)) + tail
                        if RC.fold(named) not in names:
                            break
                        k += 1
                    clean["name"] = named
                rid = RC.slug(clean["name"], set(own) | builtin_ids | {Path(b["file"]).stem for b in bad})
            else:
                cl = RC.clash(clean["name"], own, bad)
                if cl is not None and cl["builtin"]:
                    raise ApiError(409, "builtin_recipe", RC.builtin_name_message(cl["name"]),
                                   **{k: cl[k] for k in ("id", "name", "file", "by")})
                if cl is not None and mode == "refuse":
                    extra = {k: cl[k] for k in ("id", "name", "file", "by", "error") if k in cl}
                    if cl["by"] == "name":
                        raise ApiError(409, "recipe_exists", f"A sequence of yours is already called “{cl['name']}” ({cl['file']}). Change the name, or overwrite it.", **extra)
                    if cl["by"] == "id":
                        raise ApiError(409, "recipe_exists", f"This name makes the file {cl['file']}, which holds your sequence “{cl['name']}”. Change the name, or overwrite it.", **extra)
                    raise ApiError(409, "recipe_exists", f"A file of that name, {cl['file']}, is in the sequence folder but couldn't be read: {cl.get('error')}. Change the name, or overwrite it.", **extra)
                rid = cl["id"] if cl is not None else RC.slug(clean["name"], set())
            prev = own.get(rid) or {}
            frm = recipe["from"][:80] if isinstance(recipe.get("from"), str) and recipe["from"] else prev.get("from")
            stored = RC.stored(clean, {"from": frm, "made": prev.get("made") or _now(), "changed": _now()})
            try:
                self.store.save_user_recipe(rid, stored, through=rid in own)     # (a link listed as theirs: written through)
            except OSError as e:                       # the recipe folder, or the folder of a linked recipe's file, can't take it
                where = Path(e.filename).parent if e.filename else self.recipe_folder()
                raise ApiError(400, "bad_path", f"Couldn't write the sequence in {where}: {self._os_words(e)}.") from None
            self._own_cache = None
            self._log("app", f"Saved the sequence “{clean['name']}” ({rid}.json)")
            self._bump()
            return RC.public(dict(stored, id=rid, kind="user", file=f"{rid}.json"))

    def copy_recipe(self, rid: str, name: Optional[str] = None) -> dict:
        """A copy of any recipe, as one of the user's own, to change: its levels, steps and words as written."""
        src = self.recipe(rid, raw=True)
        copy_ = {k: copy.deepcopy(src.get(k)) for k in ("about", "needs", "device", "session", "steps")}
        if src.get("before"):                          # what is to be set before it starts goes with the copy
            copy_["before"] = copy.deepcopy(src["before"])
        for k in ("levels", "every", "everyFormat"):   # its levels, running at every entry of one, or once for each format
            if src.get(k):
                copy_[k] = copy.deepcopy(src[k])
        copy_["name"] = str(name or "").strip() or src["name"] + ", copy"
        copy_["from"] = src["name"]
        return self.save_recipe(copy_, if_exists="rename")

    def delete_recipe(self, rid: str) -> dict:
        with self.lock:
            own, _ = self._own_recipes()
            if rid not in own:
                if rid in set(canned.ids()) | {r["id"] for r in RC.PLANNED}:
                    raise ApiError(409, "builtin_recipe", "A built-in sequence can't be deleted.")
                raise ApiError(404, "no_recipe", f"No sequence {rid!r}.")
            try:
                self.store.delete_user_recipe(rid)
                self._own_cache = None
            except KeyError:
                raise ApiError(404, "no_recipe", f"No sequence {rid!r}.") from None
            for field in ("recipeLevels", "recipeEvery"):   # the levels and the tick the open project kept for it go with it
                kept = self.session.data.get(field) if self.session is not None else None
                if isinstance(kept, dict) and rid in kept:
                    kept = {k: v for k, v in kept.items() if k != rid}
                    if kept:
                        self.session.data[field] = kept
                    else:
                        self.session.data.pop(field, None)
                    self.session.save()                # at once: a log line's save may wait
            self._log("app", f"Deleted the sequence “{own[rid].get('name')}” ({rid}.json)")
            self._bump()
            return {"deleted": rid}

    def check_recipe(self, recipe: Any, original: Any = None, editing: Optional[str] = None, levels: Optional[dict] = None) -> dict:
        """A recipe as the creator has it, checked without saving: the first thing the check refuses (`problem`), the
        values that don't fit their settings (`problems`), the id and file saving would take and what is in the way
        (`clash`), the change summary (against `original`: an id, read as written, or a recipe), each step's level and
        relative values in words with what they work out at now (`steps`), and its words at `levels` (`text`). Needs
        no project and no analyzer."""
        if not isinstance(recipe, dict):
            raise ApiError(400, "bad_request", "recipe is the sequence to check: {recipe: {...}, original?, editing?, levels?}")
        if editing is not None and not isinstance(editing, str):
            raise ApiError(400, "bad_request", "editing is the id of the sequence being edited, as text, or left out")
        out: dict = {"ok": False, "problem": None, "problems": [], "id": "", "file": "", "clash": None, "changes": None,
                     "steps": [], "picks": {}, "levelText": {}, "worked": {}}
        try:                                             # a NaN or a nesting too deep: the problem alone, nothing echoed back
            RC.sound(recipe)
        except RC.RecipeError as e:
            out["problem"] = {"step": e.step, "field": e.field, "message": str(e)}
            return out
        if isinstance(original, dict):
            try:
                RC.sound(original)
            except RC.RecipeError as e:
                raise ApiError(400, "bad_request", f"original: {e}") from None
        clean = None
        try:
            clean = RC.check(recipe)
        except RC.RecipeError as e:
            out["problem"] = {"step": e.step, "field": e.field, "message": str(e)}
        if clean is None and isinstance(recipe, dict) and isinstance(recipe.get("steps"), list):
            # (a draft that isn't sound is still compared and bound under today's keys: dac.readS read as dac.acquisitionS)
            recipe = dict(recipe, steps=[dict(st, settings=ST.renamed_keys(st["settings"])) if isinstance(st, dict) and isinstance(st.get("settings"), dict)
                                         else st for st in recipe["steps"]])
        work = clean if clean is not None else recipe
        try:
            out["problems"] = RC.problems(work)
        except Exception:                                # noqa: BLE001  (a draft of any shape: the problem says what is wrong)
            out["problems"] = []
        out["ok"] = out["problem"] is None and not out["problems"]
        name = str(recipe.get("name") or "").strip()
        with self.lock:
            own, bad = self._own_recipes()
            settings = copy.deepcopy(self.settings)
        if editing:
            out["id"] = str(editing)
        elif name:
            out["id"] = RC.slug(name, set())
        out["file"] = f"{out['id']}.json" if out["id"] else ""
        out["clash"] = RC.clash(name, own, bad, editing or None) if name else None
        orig = None
        if isinstance(original, str) and original:
            try:
                orig = self.recipe(original, raw=True)
            except ApiError:
                orig = None
        elif isinstance(original, dict):
            orig = original
        if orig is not None:
            try:
                orig = RC.check(orig)
            except (ValueError, ArithmeticError, TypeError):   # RecipeError, or an original of any shape: compared as sent
                pass
        try:
            out["changes"] = RC.changes(work, orig, self.store.presets())
        except Exception:                                # noqa: BLE001
            out["changes"] = None
        bound, unbound = None, ""
        try:
            try:
                bound = LV.apply(work, levels)
            except LV.LevelError:
                bound = LV.apply(work)
        except Exception as e:                           # noqa: BLE001  (a level the draft can't bind: the problem says why)
            bound, unbound = None, str(e)
        decl = (bound or {}).get("levels") or (work.get("levels") if isinstance(work.get("levels"), dict) else {})
        s = settings
        for i, st in enumerate(work.get("steps") or [] if isinstance(work.get("steps"), list) else []):
            entry: dict = {"tokens": {}, "preview": {}, "why": {}}
            st = st if isinstance(st, dict) else {}
            if st.get("load") is not None:
                try:
                    s = LV.with_load(s, float(st["load"]))     # the rating's words staying the Project page's
                except (TypeError, ValueError, OverflowError):
                    pass
            bst = ((bound or {}).get("steps") or [{}] * (i + 1))[i] if bound else {}
            for g, kv in (st.get("settings") or {}).items() if isinstance(st.get("settings"), dict) else ():
                for k, v in (kv or {}).items() if isinstance(kv, dict) else ():
                    if not isinstance(v, dict):
                        continue
                    unit = LV.setting_unit(g, k) if isinstance(g, str) and isinstance(k, str) else ""
                    try:                                 # in the unit it plays in
                        entry["tokens"].setdefault(g, {})[k] = RC.token_words(v, decl, unit)
                    except Exception:                    # noqa: BLE001  (a draft of any shape: the problem says what is wrong)
                        entry["tokens"].setdefault(g, {})[k] = "a value worked out when the step runs"
                    if bound is None and LV.tokens({"steps": [{"settings": {g: {k: v}}}]}):     # the levels aren't sound: that is why, not the token
                        entry["preview"].setdefault(g, {})[k] = None
                        entry["why"].setdefault(g, {})[k] = "the sequence's levels can't be worked out" + (f": {unbound}" if unbound else "")
                        continue
                    bv = ((bst.get("settings") or {}).get(g) or {}).get(k, v) if bst else v
                    try:
                        entry["preview"].setdefault(g, {})[k] = RC.resolve(bv, s, None, unit, RC.setting_label(g, k))
                    except Exception as e:               # noqa: BLE001
                        entry["preview"].setdefault(g, {})[k] = None
                        entry["why"].setdefault(g, {})[k] = str(e)
            out["steps"].append(entry)
        try:
            if decl:
                # as the card has them: the project's tick for the recipe saved under this id, else as the draft asks
                with self.lock:
                    tick = self._kept_every(out["id"], decl) if out.get("id") else None
                    every = tick if tick is not None else (work.get("every") or None)
                    seconds = self._second_loads(work.get("steps"), settings, recipe, decl, (bound or {}).get("picks"), every)
            out["worked"] = LV.worked(decl, settings, (bound or {}).get("picks"), LV.level_loads(work.get("steps"), each=True),
                                      seconds) if decl else {}
        except Exception:                                # noqa: BLE001  (a draft of any shape: the problem says what is wrong)
            out["worked"] = {}
        if bound is not None:
            out["picks"], out["levelText"] = bound.get("picks") or {}, bound.get("levelText") or {}
            out["text"] = {"about": bound.get("about") or "", "needs": bound.get("needs") or "", "before": bound.get("before") or "",
                           "steps": [{"name": (st or {}).get("name") or "", "ask": (st or {}).get("ask") or ""} for st in bound.get("steps") or []]}
        return out

    @staticmethod
    def _full_path(path: Any, code: str, what: str) -> Path:
        """A path given to the API, as a Path: text, not empty, and whole (from / or ~), since the app's own folder
        isn't the caller's; anything else is refused with `code`, saying what `what` is for."""
        if not isinstance(path, str) or not path.strip():
            raise ApiError(400, code, f"path is the full path of {what}, as text (from / or ~).")
        p = Path(path).expanduser()
        if not p.is_absolute():
            raise ApiError(400, code, f"path is the full path of {what}, from / or ~: {path} isn't one.")
        return p

    OS_WORDS = {errno.EACCES: "permission denied", errno.EPERM: "permission denied", errno.ENOENT: "there is no such folder",
                errno.ENOTDIR: "part of the path isn't a folder", errno.EISDIR: "it is a folder", errno.ENOSPC: "the disk is full",
                errno.EROFS: "the disk can only be read", errno.ELOOP: "a link on the way leads round in a circle",
                errno.ENAMETOOLONG: "the name is too long"}

    @classmethod
    def _os_words(cls, e: OSError) -> str:
        """What went wrong with a file, in words (no Errno)."""
        if e.errno in cls.OS_WORDS:
            return cls.OS_WORDS[e.errno]
        w = (e.strerror or str(e) or type(e).__name__).strip()
        return w[:1].lower() + w[1:]

    def import_recipe(self, path: str, if_exists: Optional[str] = None, save: bool = True) -> dict:
        """A recipe file read in (one exported, posted, or written by hand): checked, then kept as one of the user's
        (`if_exists` as save_recipe's, "refuse" by default), or with `save` false only read, for the creator."""
        mode = if_exists or "refuse"
        if mode not in ("rename", "refuse", "replace"):
            raise ApiError(400, "bad_request", "ifExists is refuse, replace or rename")
        p = self._full_path(path, "bad_file", "the sequence file to read")
        try:
            try:
                st = os.stat(p)                        # (following links)
            except FileNotFoundError:
                raise ValueError("there is no file there.") from None
            if not _stat.S_ISREG(st.st_mode):          # a folder, a device, a pipe: nothing to read a recipe from (and a pipe would wait)
                raise ValueError("it is a folder, not a file." if _stat.S_ISDIR(st.st_mode) else "it isn't a file.")
            if st.st_size > IMPORT_MAX:
                raise ValueError("it is over 1 MB: not a sequence file.")
            data = jsonin.loads(p.read_text(encoding="utf-8"))
        except RecursionError:
            raise ApiError(400, "bad_file", f"Couldn't read a sequence from {p}: {NESTED_WORDS}.") from None
        except jsonin.TwiceError as e:
            raise ApiError(400, "bad_file", f"Couldn't read a sequence from {p}: {e}.") from None
        except OSError as e:
            raise ApiError(400, "bad_file", f"Couldn't read a sequence from {p}: {self._os_words(e)}.") from None
        except (UnicodeDecodeError, ValueError) as e:
            raise ApiError(400, "bad_file", f"Couldn't read a sequence from {p}: {e}") from None
        if not isinstance(data, dict):
            raise ApiError(400, "bad_file", f"{p.name} isn't a sequence file: it holds no sequence.")
        if data.get("format", canned.FORMAT) != canned.FORMAT:
            raise ApiError(400, "bad_file", f"{p.name} isn't a sequence file (its format is {data.get('format')!r}).")
        v = data.get("version", canned.VERSION)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v > canned.VERSION:
            raise ApiError(400, "bad_file", f"{p.name} was written by a newer version of the app (sequence file version {v}): "
                                            f"this one reads version {canned.VERSION}.")
        for k in ("builtin", "order", "made", "changed"):
            data.pop(k, None)
        try:
            clean = RC.check(data)
        except RC.RecipeError as e:
            raise _bad_recipe(e, p.name) from None
        stored = RC.stored(clean, {"from": str(data["from"])[:80] if isinstance(data.get("from"), str) else None})
        if not save:
            with self.lock:
                own, bad = self._own_recipes()
            rid = RC.slug(clean["name"], set())
            return {"recipe": stored, "id": rid, "file": f"{rid}.json", "clash": RC.clash(clean["name"], own, bad)}
        try:
            return self.save_recipe(stored, if_exists=mode, distinct=True)
        except ApiError as e:
            if e.status == 409:
                e.extra["recipe"] = stored
            raise

    def export_recipe(self, rid: str, path: str) -> dict:
        """A recipe written out as a file of its own, to post or keep (a user's recipe file exactly; a built-in one
        without its marker and place in the list, saying which it came from)."""
        src = self.recipe(rid, raw=True)
        try:
            clean = RC.check(src)
        except RC.RecipeError as e:
            raise _bad_recipe(e) from None
        if src.get("kind") == "builtin":
            meta = {"from": src["name"]}
        else:
            meta = {k: src.get(k) for k in ("from", "made", "changed")}
        out = RC.stored(clean, meta)
        # a step's Generator file as a path on this computer stays here [design 12.2]: where the recipe is run, the step
        # plays the file chosen on the Generator page (a step on the app's defaults, or none chosen: the run stops,
        # asking for one to be picked)
        for st in out.get("steps") or []:
            g = (st.get("settings") or {}).get("gen")
            if isinstance(g, dict) and self._local_file(g.get("file")):
                del g["file"]
        data = canned.dumps(out).encode("utf-8")
        p = self._full_path(path, "bad_path", "the file to write")
        if p.name and not p.suffix and not p.is_dir():
            p = p.with_name(p.name + ".json")
        if p.is_dir():
            raise ApiError(400, "bad_path", f"{p} is a folder: name the file to write in it, for example {p / (str(rid) + '.json')}.")
        try:
            p.write_bytes(data)
        except OSError as e:
            raise ApiError(400, "bad_path", f"Couldn't write {p}: {self._os_words(e)}.") from None
        self._log("app", f"Exported the sequence “{src['name']}” to {p}")
        return {"path": str(p), "bytes": len(data)}

    def recipe_runs(self) -> List[dict]:
        """The open project's runs of recipes, oldest first: {id, recipe, name, started, finished, state, steps: [...]}."""
        with self.lock:
            return self._recipe_runs_listed(copy.deepcopy(self.session.data.get("recipeRuns") or [])) if self.session else []

    def _kept_flags_shown(self, rid: Any, flags: List[dict], runs: Any = None) -> List[dict]:
        """(the lock held) A run's kept flags (or a sequence step's warnings) as shown (engine.shown_flags), its record
        read once and the answer remembered for the open project while the run stays where it is (one moved to the
        Trash or restored meanwhile is read again: 0.31.0); as kept where the run is not here. `runs`: a sequence
        step's runs where it has several (engine.shown_checks_of_runs reads every one of them, not the last alone)."""
        sess = self.session
        seen = getattr(sess, "_flags_shown", None)
        if seen is None:
            seen = sess._flags_shown = {}
        ids = [r for r in runs if isinstance(r, str)] if isinstance(runs, list) and len(runs) > 1 else [rid]
        here = tuple(rid_here(sess, r) for r in ids)
        key = (tuple(ids), here, json.dumps(flags, sort_keys=True, default=str))
        if key not in seen:
            try:
                if not all(here):
                    raise KeyError(ids)                # (a run not here: as kept)
                recs = [sess.run_record(r) for r in ids]
                if len(recs) == 1:
                    # (the flags it kept past the first ones, where these are the record's own: a sequence step's
                    # warnings are its run's checks, not its flags)
                    more = recs[0].get("flagsMore") if flags == recs[0].get("flags") else None
                    seen[key] = E.shown_flags(flags, recs[0].get("results"), more)
                else:
                    seen[key] = E.shown_checks_of_runs(flags, [rec.get("results") for rec in recs])
            except (KeyError, OSError, ValueError, TypeError):
                seen[key] = list(flags)
        return list(seen[key])

    def _recipe_runs_listed(self, entries: Any) -> Any:
        """(the lock held; `entries` a copy) Sequence runs as they are listed: each step's kept warnings ({level, text})
        without those of a two-ranges check its runs' evidence now reads as quiet or confirmed (engine.shown_flags), read
        from the step's runs (every one of a step of several) where they are kept; a step whose run is not kept here
        keeps its warnings as stored."""
        sess = self.session
        if sess is None:
            return entries

        def walk(x):
            if isinstance(x, list):
                for v in x:
                    walk(v)
            elif isinstance(x, dict):
                ck, rid = x.get("checks"), x.get("runId")
                if isinstance(ck, list) and ck and isinstance(rid, str) and E.quiet_flagged(ck):
                    x["checks"] = self._kept_flags_shown(rid, ck, x.get("runs"))
                for v in x.values():
                    if isinstance(v, (list, dict)):
                        walk(v)
        walk(entries)
        return entries

    # -- the level each recipe runs at in this project (chosen on its card), kept in the project file ---------------------
    def _kept_levels(self, rid: str, decl: dict) -> Dict[str, Any]:
        """The levels the open project keeps for a recipe, those its levels still offer: {level: choice id or a number}.
        One it no longer offers (the recipe was changed since) is left out, so its default stands; so is a value of
        one's own kept in another unit than the level's "Your own" now takes (kept as {value, unit}: never read again in
        a new unit; a bare number, kept before the unit was, is read in the level's unit)."""
        kept = ((self.session.data.get("recipeLevels") or {}).get(rid) or {}) if self.session is not None else {}
        out: Dict[str, Any] = {}
        for n, v in kept.items() if isinstance(kept, dict) else ():
            if isinstance(v, dict):                    # a value of one's own, with the unit it was typed in
                if n not in decl or v.get("unit") != decl[n].get("custom"):
                    continue
                v = v.get("value")
            try:
                LV.picks(decl, {n: v})
            except LV.LevelError:
                continue
            out[n] = v
        return out

    def _kept_listed(self, recipes: List[dict]) -> Dict[str, dict]:
        """The open project's kept levels as the state carries them (recipeLevels): only for a recipe that is there
        (`recipes`, as listed), and only the levels and choices it still offers."""
        kept = self.session.data.get("recipeLevels") if self.session is not None else None
        decl = {r.get("id"): r.get("levels") or {} for r in recipes if r.get("kind") in ("builtin", "user")}
        out: Dict[str, dict] = {}
        for rid in kept if isinstance(kept, dict) else ():
            if rid in decl:
                k = self._kept_levels(rid, decl[rid])
                if k:
                    out[rid] = k
        return out

    def _worked_listed(self, recipes: List[dict]) -> Dict[str, dict]:
        """What each recipe's entries worked out from the project come to as it stands, in words (LV.worked), as the
        state carries them (recipeWorked): {id: {level: {choice id: "3.33 W" | "needs the load" | ...}}}, only for
        recipes that have such an entry (or an Output impedance step that follows a level: its second load), each at
        the picks the project keeps for it (a level held the same as another follows that one's pick). Worked out from
        the steps as written, as the level answer and the check have them: a listed step keeps only its tokens beside
        its settings, never its own second load and side (F2)."""
        out: Dict[str, dict] = {}
        written = self._written_steps()
        for r in recipes:
            decl = r.get("levels") or {}
            if r.get("kind") not in ("builtin", "user") or not decl:
                continue
            steps = written.get(r["id"], r.get("steps"))
            if not LV.second_loads(steps) and not any("rated" in c or "same" in c for p in decl.values() for c in (p.get("choices") or [])):
                continue
            try:                                       # one recipe's words never stop the state
                kept = self._kept_levels(r["id"], decl) if self.session is not None else {}
                tick = self._kept_every(r["id"], decl)
                every = tick if tick is not None else (r.get("every") or None)
                seconds = self._second_loads(steps, self.settings, (lambda rid=r["id"]: self._stored_recipe(rid)) if every else None,
                                             decl, kept, every)
                w = LV.worked(decl, self.settings, kept, LV.level_loads(steps, each=True), seconds)
            except Exception:                          # noqa: BLE001
                continue
            if w:
                out[r["id"]] = w
        return out

    def _second_loads(self, steps: Any, settings: dict, src: Any = None, decl: Optional[dict] = None,
                      kept: Optional[dict] = None, every: Any = None) -> dict:
        """LV.second_loads of a recipe's steps as written (the lock held), each Output impedance step's second load and
        side the ones it will actually set (final pass, L3): its own, else its saved setup's, else the page's as the
        steps before it leave it, walked as the check before a run walks them: in the recipe's order for a single run,
        and for a run at every level in turn (`every`: the level, as the card's tick is kept, else as the recipe asks) in
        the order its plan takes them (_plan_rounds, from the recipe `src`, or a function giving it, with its levels
        `decl` at the picks `kept`), where that can matter (two Output impedance steps or more, one of them leaving its
        second load or side to the page)."""
        seconds = LV.second_loads(steps)
        if not seconds:
            return seconds
        zs = [st for st in steps if isinstance(st, dict) and st.get("meas") == "zout"] if isinstance(steps, list) else []
        presets = (self.store.presets().get("zout") or {}) if any(st.get("preset") for st in zs) else {}
        order = None
        if every and src is not None and len(zs) > 1 and any(l2 is None or sd is None for x in seconds.values() for _, l2, sd in x):
            try:
                multi = LV.steppable(decl)
                level = every if every in multi else multi[0] if every is True and multi else None
                if level is not None:
                    clean = RC.check(src() if callable(src) else src)
                    passes = [LV.apply(clean, dict(kept or {}, **{level: ch["id"]})) for ch in decl[level]["choices"]]
                    order = [i for _, i in self._plan_rounds(passes, level)[1]]
            except Exception:                          # noqa: BLE001  (the words never stop: the recipe's order then)
                order = None
        return LV.second_loads(steps, page=settings.get("zout") or {}, presets=presets, order=order,
                               here=E.load_ohms({"session": settings.get("session") or {}}))

    def _written_steps(self) -> Dict[str, list]:
        """Each recipe's steps as written (levels, tokens and plain values as its file has them), by id (the lock held):
        the built-in ones' files (kept: they don't change while the app runs) and the user's own as checked."""
        if self._canned_steps is None:
            self._canned_steps = {r["id"]: r.get("steps") or [] for r in RC.canned_raw()}
        own = self._own_cached()[0]
        return dict(self._canned_steps, **{rid: r.get("steps") or [] for rid, r in own.items()})

    @staticmethod
    def _every_of(decl: dict, every: Any) -> Optional[str]:
        """The level a run at every level in turn goes through, from what was sent for it: a level's name, true (the
        recipe's first level), or false / null (once, at the pick). 400 bad_level for a level the recipe doesn't
        offer, one with a single entry, or true on a recipe without levels."""
        if every is None or every is False:
            return None
        if every is True:
            every = next(iter(decl), None)
        if not isinstance(every, str) or every not in decl:
            raise ApiError(400, "bad_level", f"every names a level the sequence offers: {', '.join(decl)}." if decl else
                           "every runs the sequence at each entry of a level in turn, and this sequence has no levels: leave every out.")
        if LV.is_switch(decl[every]):
            raise ApiError(400, "bad_level", f"“{decl[every]['label']}” is a switch, turning steps on or off: choose its entry; "
                                             "a run at each entry in turn goes through a level.")
        if len(decl[every].get("choices") or []) < 2:
            raise ApiError(400, "bad_level", f"every runs the sequence at each entry of “{decl[every]['label']}” in turn, and it offers one entry only.")
        return every

    def _kept_every(self, rid: str, decl: dict) -> Any:
        """Whether the open project runs this recipe at every level in turn, as its card's tick was last left: a level's
        name, False (once, at the pick), or None (nothing kept: as the recipe itself says). One the recipe no longer
        offers is left out."""
        kept = (self.session.data.get("recipeEvery") or {}) if self.session is not None else {}
        v = kept.get(rid) if isinstance(kept, dict) else None
        if v is False:
            return False
        if isinstance(v, str):
            try:
                return self._every_of(decl, v)
            except ApiError:
                return None
        return None

    def _level_answer(self, rid: str, decl: dict, kept: dict, src: Optional[dict] = None) -> dict:
        picks = LV.picks(decl, kept)
        out = {"id": rid, "levels": dict(kept), "picks": picks, "levelText": {n: LV.short(decl, n, v, picks) for n, v in picks.items()}}
        every = self._kept_every(rid, decl)
        own = (src or {}).get("every") or None
        out["every"] = (every or None) if every is not None else (own if own in decl else None)
        out["worked"] = LV.worked(decl, self.settings, kept, LV.level_loads((src or {}).get("steps"), each=True),
                                  self._second_loads((src or {}).get("steps"), self.settings, src, decl, kept, out["every"]))
        try:                                           # the preview's words never stop the answer
            out["series"] = self._series_preview(rid, src or {}, decl, kept)
        except Exception:                              # noqa: BLE001
            out["series"] = None
        return out

    def _series_preview(self, rid: str, src: dict, decl: dict, kept: dict) -> Optional[dict]:
        """What a run at every level in turn would make of a recipe as the project stands, before it is run (the lock
        held; round three, R6): {level, rounds, entries, order: [{entry, id}], skipped: [{entry, same, id, sameId}]},
        worked out as the run's own plan does (_same_level_rounds): the level it would go through (as the card's tick
        was left in this project, else the one the recipe asks for, else its first level with more than one entry), how
        many rounds it would run of how many entries, the entries of its rounds in the order they would run (from the
        lowest level to the highest), and which entries it would leave out as coming to the same level as one before ("2.83 V", the
        same as "1 W" into 8 Ω: their words, as the job's series.skipped has them, and their ids, for the card's
        pulldown), and which entries the project can't give yet, `unmet` [{entry, id}] (one that needs the load or the
        rated output, and the Project page gives none: a run at every level is refused until it does, 409 level_unmet;
        each counts as a round of its own meanwhile). The other levels at the picks the project keeps. None for a recipe
        with no level of more than one entry."""
        multi = LV.steppable(decl)
        if not multi:
            return None
        tick = self._kept_every(rid, decl)
        own = src.get("every")
        level = tick if isinstance(tick, str) and tick in multi else own if own in multi else multi[0]
        clean = RC.check(src)
        entries = [ch["id"] for ch in decl[level]["choices"]]
        passes = [LV.apply(clean, dict(kept, **{level: cid})) for cid in entries]
        keep, skipped, sigs, pairs = self._same_level_rounds(passes, level, self.settings)
        return {"level": level, "rounds": len(keep), "entries": len(entries),
                "order": [{"entry": (passes[k].get("levelText") or {}).get(level) or "", "id": entries[k]} for k in keep],
                "skipped": [dict(x, id=entries[k], sameId=entries[j]) for x, (k, j) in zip(skipped, pairs)],
                "unmet": [{"entry": (passes[k].get("levelText") or {}).get(level) or "", "id": entries[k]}
                          for k, sg in zip(keep, sigs) if _unresolved(sg)]}

    def _series_listed(self, recipes: List[dict]) -> Dict[str, dict]:
        """The series preview (_series_preview) of every recipe listed that has a level of more than one entry, as the
        state carries them (recipeSeries): {id: {level, rounds, entries, skipped, unmet}}. Worked out again only when
        what it is worked out from changed (the recipes listed and the user's recipe folder, the project's settings, the
        levels and ticks it keeps), since the state is built at every change and the window waits on it while a sweep
        runs."""
        try:
            key: Optional[str] = json.dumps([
                self._own_cache[0] if self._own_cache is not None else None,
                [(r.get("id"), r.get("kind")) for r in recipes], self.settings, self.session is not None,
                [(self.session.data.get(k) if self.session is not None else None) for k in ("recipeLevels", "recipeEvery")]],
                sort_keys=True, default=str)
        except Exception:                              # noqa: BLE001  (nothing to key on: worked out afresh)
            key = None
        hit = self._series_cache
        if key is not None and hit is not None and hit[0] == key:
            return copy.deepcopy(hit[1])
        out: Dict[str, dict] = {}
        built: Optional[Dict[str, dict]] = None
        own: Optional[Dict[str, dict]] = None
        for r in recipes:
            decl = r.get("levels") or {}
            if r.get("kind") not in ("builtin", "user") or not LV.steppable(decl):
                continue
            try:                                       # one recipe's preview never stops the state
                if r["kind"] == "builtin":
                    built = built if built is not None else {x["id"]: x for x in canned.load()}
                    src = built[r["id"]]
                else:
                    own = own if own is not None else self._own_recipes()[0]
                    src = own[r["id"]]
                kept = self._kept_levels(r["id"], decl) if self.session is not None else {}
                p = self._series_preview(r["id"], src, LV.check(src.get("levels") or {}), kept)
            except Exception:                          # noqa: BLE001
                continue
            if p:
                out[r["id"]] = p
        self._series_cache = (key, out) if key is not None else None
        return copy.deepcopy(out)

    def recipe_levels(self, rid: str) -> dict:
        """The levels a recipe runs at in the open project: those kept for it (chosen on its card; only the ones away
        from its default), every level's pick, and their words; and `every`, the level it runs through in turn as the
        card's tick was last left in this project (or as the recipe asks, nothing kept), null to run once. Without a
        project, or nothing kept: its defaults."""
        src = self._stored_recipe(rid)
        try:
            decl = LV.check(src.get("levels") or {})
        except LV.LevelError as e:
            raise ApiError(400, "bad_level", str(e)) from None
        with self.lock:
            return self._level_answer(str(rid), decl, self._kept_levels(str(rid), decl), src)

    _NOT_SENT = object()

    def set_recipe_levels(self, rid: str, levels: Any, every: Any = _NOT_SENT) -> dict:
        """Keep in the open project the levels a recipe is to run at, as chosen on its card ({level: choice id, or a
        number in the level's own unit}); a level not given is back at its default, so {} forgets them all. Only what
        differs from the default is kept, per recipe id, in the project file; a run that doesn't name a level runs at
        the one kept here. `every` (a level's name, true for the first, false or null for once): the card's tick "Run
        at every level in turn", kept the same way (only where it differs from what the recipe asks) until it is changed
        again; a run that doesn't say `every` runs as kept. With `every` sent, `levels` may be left out (kept as they are)."""
        sent_every = every is not self._NOT_SENT
        if not isinstance(levels, dict) and not (levels is None and sent_every):
            raise ApiError(400, "bad_request", "levels is an object: {level: choice id, or a number in the level's own unit}")
        rid = str(rid)
        src = self._stored_recipe(rid)
        try:
            decl = LV.check(src.get("levels") or {})
            picks = LV.picks(decl, levels) if levels is not None else None
        except LV.LevelError as e:
            raise ApiError(400, "bad_level", str(e)) from None
        tick = self._every_of(decl, every) if sent_every else None
        with self.lock:
            s = self._need_project("keep a sequence's level")
            if picks is None:
                keep = self._kept_levels(rid, decl)
                picks = LV.picks(decl, keep)
            else:
                keep = {n: v for n, v in picks.items() if v != decl[n]["default"]}
            filed = {n: v if isinstance(v, str) else {"value": v, "unit": decl[n]["custom"]} for n, v in keep.items()}   # a number with its unit
            changed = False
            all_kept = s.data.get("recipeLevels")
            all_kept = dict(all_kept) if isinstance(all_kept, dict) else {}
            if all_kept.get(rid, {}) != filed:
                if keep:
                    all_kept[rid] = filed
                else:
                    all_kept.pop(rid, None)
                if all_kept:
                    s.data["recipeLevels"] = all_kept
                else:
                    s.data.pop("recipeLevels", None)
                words = ", ".join(f"{decl[n]['label'][:1].lower() + decl[n]['label'][1:]} {LV.short(decl, n, v, picks)}" for n, v in picks.items())
                self._log("project", f"The sequence “{src.get('name') or rid}” runs at {words} in this project"
                                     + ("" if keep else " (its default)"), recipe=rid)
                changed = True
            if sent_every:
                own = src.get("every") if src.get("every") in decl else None
                ticks = dict(s.data.get("recipeEvery") or {}) if isinstance(s.data.get("recipeEvery"), dict) else {}
                want = (tick if tick is not None else False) if tick != own else None      # kept only where it differs from the recipe's own
                if ticks.get(rid) != want:
                    if want is None:
                        ticks.pop(rid, None)
                    else:
                        ticks[rid] = want
                    if ticks:
                        s.data["recipeEvery"] = ticks
                    else:
                        s.data.pop("recipeEvery", None)
                    self._log("project", f"The sequence “{src.get('name') or rid}” runs " + (
                        f"at each entry of “{decl[tick]['label']}” in turn" if tick else "once, at the entry chosen")
                              + " in this project" + (" (as it asks itself)" if want is None else ""), recipe=rid)
                    changed = True
            if changed:
                s.save()                               # in the file now, with its log line (a log line alone is written a little later)
                self._bump()
            return self._level_answer(rid, decl, keep, src)

    def _kept_every_listed(self, recipes: List[dict]) -> Dict[str, Any]:
        """The open project's kept ticks as the state carries them (recipeEvery): {id: a level's name, or false}, only for
        a recipe that is there and a level it still offers with more than one entry."""
        kept = self.session.data.get("recipeEvery") if self.session is not None else None
        decl = {r.get("id"): r.get("levels") or {} for r in recipes if r.get("kind") in ("builtin", "user")}
        out: Dict[str, Any] = {}
        for rid in kept if isinstance(kept, dict) else ():
            if rid in decl:
                v = self._kept_every(rid, decl[rid])
                if v is not None:
                    out[rid] = v
        return out

    def run_recipe(self, rid: str, show: Optional[bool] = None, levels: Optional[dict] = None, every: Any = None) -> dict:
        """Run a recipe as one job, at the levels chosen (`levels`: {level: choice id, or a number in its own unit});
        a level not named runs at the one the project keeps for this recipe (set_recipe_levels: chosen on its card),
        else at its default. It stops for each thing it has to ask (state waiting, see continue_job); every step's run
        is kept in the project, and the whole run under an id of its own (recipe_runs). A level the project can't give
        (it needs the load or the rated output, and the Project page gives none) is refused before anything plays.
        `every`: a level's name (or true for the recipe's first level): the recipe runs once at each entry of that
        level's choices in turn, as one job, each round kept as a recipe run of its own (see _plan_rounds); an entry that can't be worked
        out is refused before anything plays, like a level asked for."""
        if levels is not None and not isinstance(levels, dict):
            raise ApiError(400, "bad_request", "levels is an object: {level: choice id, or a number in the level's own unit}")
        raw = self.recipe(rid, raw=True)
        try:
            clean = dict(RC.check(raw), id=raw["id"], kind=raw.get("kind", "user"))
        except RC.RecipeError as e:
            raise _bad_recipe(e) from None
        asked = dict(levels) if isinstance(levels, dict) else {}       # what the call itself names
        kept: dict = {}
        if levels is None or isinstance(levels, dict):  # what the project keeps for it, under what was asked
            with self.lock:
                kept = self._kept_levels(clean["id"], clean.get("levels") or {})
            levels = dict(kept, **(levels or {})) if kept else levels
        decl = clean.get("levels") or {}
        if every is None:                              # not said: as the card's tick was left in this project, else as the recipe asks
            with self.lock:
                tick = self._kept_every(clean["id"], decl)
            every = tick if tick is not None else (clean.get("every") or None)
        if every is True and decl:
            every = next(iter(decl))
        stepped = ""
        if every is not None and every is not False:
            several = LV.steppable(decl)               # a level with one entry has nothing to step through, a switch nothing to play
            if several and (not isinstance(every, str) or every not in several):
                offered = ", ".join(f"{n} ({decl[n]['label']})" for n in several)
                one = (f" ({every} is a switch, turning steps on or off)" if isinstance(every, str) and LV.is_switch(decl.get(every))
                       else f" ({every} offers one)" if isinstance(every, str) and every in decl else "")
                raise ApiError(400, "bad_level", f"every names a level the sequence offers with more than one entry: {offered}{one}.")
            if not several:
                raise ApiError(400, "bad_level", "every runs the sequence at each entry of a level in turn, and this sequence has "
                                                 + ("no level that offers more than one entry" if decl else "no levels") + ": leave every out.")
            entries = [ch["id"] for ch in (decl[every].get("choices") or [])]
            if every in asked:                         # a pick sent for the level stepped through: checked, then every entry runs in its place
                try:
                    sent = LV.picks(decl, {every: asked[every]})[every]
                    usual = LV.picks(decl, {every: kept[every]} if every in kept else None)[every]
                    sent_all = LV.picks(decl, dict(levels or {}, **{every: sent}))
                except LV.LevelError as e:
                    raise ApiError(400, "bad_level", str(e)) from None
                if sent != usual:                      # said only when it isn't the pick the card shows (kept, or the default)
                    stepped = f" ({LV.short(decl, every, sent, sent_all)}, sent for it, gives way to every entry)"
        else:
            every, entries = None, [None]
        passes = []
        try:
            for cid in entries:
                passes.append(LV.apply(clean, dict(levels or {}, **({every: cid} if cid is not None else {}))))
        except LV.LevelError as e:
            raise ApiError(400, "bad_level", str(e)) from None
        formats = self._recipe_formats(clean)
        if formats:                                    # once for each format of the DAC page's list [design 12.5]
            if every is not None:
                raise ApiError(400, "bad_level", f"{clean['name']} runs once for each format of the DAC page's list, and "
                                                 f"a run at each entry of “{decl[every]['label']}” in turn was asked too: "
                                                 "a run goes through one or the other. Leave every out (or false), or "
                                                 "empty the DAC page's list of formats.")
            passes = [self._format_pass(passes[0], f) for f in formats]
            every = FORMAT_EVERY
        recipe = passes[0]
        shows = self._shows(show)
        with self.lock:
            self._need_project("run a sequence")
            self._need_qa()
            self._need_rate_in_force()
            self._need_idle_analyzer("start another")
            want = (recipe.get("session") or {}).get("dut")
            have = self.settings["session"]["dut"]
            if want and want != have:
                raise ApiError(409, "wrong_bench", f"{recipe['name']} is for " + ("cables only, with nothing between the outputs and the inputs"
                               if want == "none" else "a device") + ": the Project page says " + ("a device is connected."
                               if have == "device" else "the impedance jig is connected." if have == "jig" else "nothing is (a loopback).")
                               + " Change what's connected there first.")
            if any(st["meas"] not in ("noise", "pop") for st in recipe["steps"]) and (self.hookup is None or self.hookup["key"] != self._hookup_key()):
                if ST.dac_digital(self.settings):
                    raise ApiError(409, "dac_hookup_not_confirmed", "Confirm the DAC hookup before anything plays to the DAC: "
                                                                    "GET /api/v1/hookup, then POST /api/v1/hookup/confirm.")
                raise ApiError(409, "hookup_not_confirmed", "Confirm the hookup before anything plays: GET /api/v1/hookup, then POST /api/v1/hookup/confirm.")
            if int(self.settings["analyzer"]["rate"]) == P.CAPTURE_RATE:
                raise ApiError(409, "capture_only", "384 kHz is capture only: a sequence plays signals. Choose 192 kHz or lower.")
            entries = len(passes)
            passes, plan, steps_of, once_in, after, skipped, kept_first, refer = self._plan_rounds(passes, every)
            # every step of every round, against the project, before anything is asked: in the order the run takes them,
            # the page as the steps before leave it; what each plays kept, for the run to work it out again (N1)
            seen = copy.deepcopy(self.store.presets())
            expect: dict = {}
            dac_runs: list = []
            found = self._recipe_unfit(clean, passes, plan, self.settings, refer, once_in, presets=seen, expect=expect,
                                       dac_runs=dac_runs)
            if found is not None:
                e, r = found
                k = e.extra.get("step")
                if every and len(passes) > 1 and k in once_in:
                    # a step that doesn't follow the level runs once: where, not a round's entry, which it doesn't play
                    e.message += (f" (a step {'recorded' if k in refer else 'run'} once in a run at every level, "
                                  + ("after the rounds" if k in after else f"in round {once_in[k] + 1} of {len(passes)}") + ")")
                elif every == FORMAT_EVERY:
                    e.message += (f" (the format {(passes[r].get('levelText') or {}).get(every)!r}, round {r + 1} of "
                                  f"{len(passes)} of a run once for each format)")
                elif every:
                    e.message += (f" (the entry {(passes[r].get('levelText') or {}).get(every)!r} of a run at every level"
                                  + (f", round {r + 1} of {len(passes)}" if len(passes) > 1 else "") + ")")
                raise e
            recipe = passes[0]                         # the first round's: the lowest level (R3's second pass, (d))
            switched = self._recipe_dac_start(passes, plan, dac_runs)
            self._stop_live_and_idle(None)
            job = Job(self._next_job_id(), "recipe", [passes[r]["steps"][i]["meas"] for r, i in plan])
            job.dac_switched = switched
            job.session, job.pass_started = self.session, job.created
            job.recipe = recipe
            job.passes, job.every = (passes, every) if every is not None else (None, None)
            job.plan, job.round_steps, job.once_in, job.after, job.skipped = plan, steps_of, once_in, after, skipped
            job.refer = set(refer)
            # each step's own settings of the groups that hold a level token, as written: the run checks them against the
            # page as it stands when the step is set up (F1)
            job.level_tokens = {i: {g: dict(kv) for g, kv in (st.get("settings") or {}).items()
                                    if isinstance(kv, dict) and any(RC._holds_token(v) for v in kv.values())}
                                for i, st in enumerate(clean.get("steps") or [])}
            once = [k for k in once_in if k not in refer]
            job.series_note = self._skipped_words(job)
            job.show = shows
            job.hookup_key = self._hookup_key() if self.hookup is not None else None
            # the load on the bench as the hookup confirmed it: the job keeps its own record from here (L2)
            job.bench_load = float(self.settings["session"].get("load") or 0.0) if self.settings["session"]["dut"] == "device" else 0.0
            job.checked = (clean, copy.deepcopy(self.settings))     # what the check above worked from: again for another order
            job.limits_on0 = bool(self.settings["limits"]["on"])
            job.expect, job.expect_key, job.presets_seen = expect, tuple(plan), seen
            n = int(self.session.data.get("recipeRunCount", 0)) + 1
            self.session.data["recipeRunCount"] = n
            job.recipe_run = f"q{n:04d}"
            self.job, self.jobs[job.id] = job, job
            self._clear_for_new_run(job.id)
            self._log("job", f"Sequence started: {recipe['name']}, {len(recipe['steps'])} steps" + (
                      f", once for each format of the DAC page's list: {len(passes)} round{'s' if len(passes) != 1 else ''} "
                      f"({', '.join((p.get('levelText') or {}).get(every, '') for p in passes)})"
                      + (f" of its {entries} entries" if len(passes) < entries else "")
                      if every == FORMAT_EVERY else
                      f", at every level in turn ({decl[every]['label']}){stepped}: {len(passes)} round{'s' if len(passes) != 1 else ''}"
                      + (f" of its {entries} entries" if len(passes) < entries else "") + f", the first at {recipe['levelText'][every]}"
                      + (f"; steps that don't follow the level run once ({len(once)} of {len(recipe['steps'])})" if once and len(passes) > 1 else "")
                      + (f", {len([k for k in after if k in once])} of them after the last round" if any(k in once for k in after) and len(passes) > 1 else "")
                      + "".join(f"; step {k + 1}, {recipe['steps'][k]['name']}, is recorded once, "
                                + ("after the last round" if k in after else "in the first round")
                                + ", and each other round refers that recording to its own level" for k in sorted(refer))
                      + "".join(f". Step {k + 1}, {recipe['steps'][k]['name']}, stays in the first round, right after step {k}, "
                                "whose change to the bench its instruction may put back (in the sequence editor, “The instruction undoes "
                                "the step before” or “Once, after the last round” moves it after the rounds)" for k in kept_first)
                      + (f". {job.series_note}" if job.series_note else "") if every else ""),
                      job=job.id, recipe=recipe["id"])
            if recipe.get("before"):
                # what the person was to know or set before it began (the window's Run sheet shows it, confirmed once):
                # said here, never a stop now the run has begun (the owner, 26 November)
                self._log("job", f"Before it started: {recipe['before']}", job=job.id, recipe=recipe["id"])
            job.thread = threading.Thread(target=self._job_main, args=(job,), name="qa403-app-job", daemon=True)
            job.thread.start()
            self._bump()
            return job.public()

    def _recipe_formats(self, clean: dict) -> List[dict]:
        """The formats a recipe with everyFormat runs once for each of [design 12.5]: the DAC page's list (dac.formats,
        settings.dac_formats), only its PCM or its DSD entries where the recipe says "PCM" or "DSD", each with its words
        ("PCM 44.1 kHz 16-bit") under "words"; [] for a recipe without it, or a list empty of that kind (it runs once,
        as the page stands)."""
        kind = clean.get("everyFormat")
        if not kind:
            return []
        from . import dacsource as DS
        try:
            listed = ST.dac_formats(DS.dac_settings(self.settings).get("formats") or "")
        except ValueError as e:
            raise ApiError(400, "invalid_setting", f"dac.formats: {e}", group="dac", key="formats") from None
        out = []
        for f in listed:
            if kind is not True and f["fmt"] != str(kind).lower():
                continue
            d = ({"format": "DSD", "dsdRate": int(f["dsdRate"]), "transport": "DoP"} if f["fmt"] == "dsd"
                 else {"format": "PCM", "rate": int(f["rate"]), "bits": int(f["bits"])})
            out.append({"dac": {k: v for k, v in d.items() if k != "transport"}, "words": DS.format_words(d)})
        return out

    @staticmethod
    def _format_pass(bound: dict, fmt: dict) -> dict:
        """A recipe bound at its levels, made the round of one format (_recipe_formats): every step plays that format, its
        rate and word length (or DSD rate) in place of any the step sets itself, and the round's words ("PCM 48 kHz
        24-bit") stand where a run at every level has its entry's (levelText under FORMAT_EVERY)."""
        p = copy.deepcopy(bound)
        for st in p.get("steps") or []:
            sett = st.get("settings") if isinstance(st.get("settings"), dict) else {}
            own = sett.get("dac") if isinstance(sett.get("dac"), dict) else {}
            st["settings"] = dict(sett, dac=dict(own, **fmt["dac"]))
        p["levelText"] = dict(p.get("levelText") or {}, **{FORMAT_EVERY: fmt["words"]})
        return p

    def _recipe_dac_start(self, passes: List[dict], plan: List[Tuple[int, int]], dac_runs: list) -> Optional[dict]:
        """(the lock held) A recipe's DAC runs (`dac_runs`: (round, step, key, the step's settings as worked out), from
        _recipe_unfit), refused before anything plays as a Run of one would be: a DAC's own measurement needs a DAC as
        the source (400 dac_source_needed), each needs the DAC hookup its settings name confirmed, or, in a run whose
        other runs play on the confirmed one, that one apart from its format family alone, whose own the run asks for
        before that family's first round (409 dac_hookup_not_confirmed) and the DAC checked for its device and format,
        here or by a `dac` step earlier in the run at that same device and format (409 dac_not_checked); then [design 7.1]'s capture rate and the device held,
        as _start_job does (_dac_start). The switch made, or None."""
        if not dac_runs:
            return None
        self._dac_settle_hold()
        order = {ri: n for n, ri in enumerate(plan)}
        # the run's own DAC checks: where each comes and what it checks ([design 9.1]: L1 and L2 are the device's own at
        # its format), so a check at one format never counts for another (a run once for each format: each round's own)
        dac_at = [(order[(r, i)], self._dac_key(s)) for r, i, m, s in dac_runs if m == "dac"]
        both = self.hookup is not None and any(self.hookup["key"] == self.hookup_key_of(s) for *_, s in dac_runs)
        for r, i, m, s in dac_runs:
            where = f"Step {i + 1}, {passes[r]['steps'][i]['name']}"
            if m in ST.DAC_ONLY and not ST.dac_digital(s):
                from . import dacsource as DS
                msg = f"{where}: " + DS.SOURCE_NEEDED_WORDS.format(title=ST.TITLES.get(m, m))
                raise ApiError(400, "dac_source_needed", msg, step=i)
            # a run over both format families: the other family's hookup is asked for in the run, before that family's
            # first round [design 12.3, 12.5]; a run in the other family alone needs its own confirmed first
            if self.hookup is None or (self.hookup["key"] != self.hookup_key_of(s)
                                       and not (both and self._dac_family_apart(self.hookup["key"], s))):
                raise ApiError(409, "dac_hookup_not_confirmed", f"{where}: confirm the DAC hookup its settings name before "
                                                                "anything plays to the DAC: GET /api/v1/hookup, then POST "
                                                                "/api/v1/hookup/confirm.", step=i)
            ident = self._dac_key(s) if m != "dac" else None
            why = self._dac_not_checked(m, s, checked_here=any(k < order[(r, i)] and at == ident for k, at in dac_at))
            if why:
                msg = f"{where}: the DAC has not been checked: {why}"
                raise ApiError(409, "dac_not_checked", msg, step=i)
        # the device opened in the family the confirmed hookup covers: the other family's format is opened only after its
        # own hookup is confirmed, at its first round's stop, even where that round comes first [design 12.3, 12.5]
        first = next((x for x in dac_runs if self.hookup_key_of(x[3]) == self.hookup["key"]), dac_runs[0])
        return self._dac_start([first[2]], first[3])

    def _recipe_unfit(self, clean: dict, passes: List[dict], plan: List[Tuple[int, int]], settings: dict,
                      refer: Any = (), once_in: Optional[Dict[int, int]] = None, presets: Optional[dict] = None,
                      expect: Optional[dict] = None, dac_runs: Optional[list] = None) -> Optional[Tuple[ApiError, int]]:
        """Why a recipe, bound at its levels (`passes`: the recipe bound to each round's entry, one for a single run),
        can't run through as the project stands, found before anything is asked at the bench, with the round it was
        found in; or None. The steps are taken as the run takes them (`plan`: [(round, step)], _plan_rounds), the page
        carried from each to the next, within a round and from one round to the next, so a step that leaves a setting to
        the page finds it as the steps before it leave it, another round's included (a step that leaves its drive to
        the page after a step of the round before set another: never worked out at its own level and played at that
        one). Each step as it will be set up (_recipe_step_setup): its load connected or, with no load on the Project
        page, taken off (`noLoad`) (the rating's words staying the Project page's while a level from it is a power into
        that load, the load's power rating the parts list's for a load that changes, and the Project page's own for the load
        it named with one as the run began, the smaller where both give one), the app's defaults or its saved
        setup first, its settings worked out against the project, then the checks made before anything plays that need
        no analyzer. A step recorded once and referred to each other round's level (`refer`, recorded in round
        once_in[step]) plays nothing there: only its analysis settings follow. A value the project can't give (the
        load, the rated output, a gain no step before measures) is 409 level_unmet; a setting that doesn't fit as worked
        out (out of its range, a level above the ceiling or the inputs' limit, a saved setup that isn't there, a level
        token with no effect as the page then stands, naming the step that leaves it so) is 409 step_unfit. Each
        carries the step (from 0). `presets`: the saved setups to work from (the store's as they stand, when not given:
        a check made again during the run gives those the check before it read). `expect`: filled with what each step
        it gets to plays, {(round, step): {plays, by}} (_plays_as; by: the step that leaves each of those as it is, or
        connects the load, (round, step, its name), None for the page's own), for the run to work each out again (N1)."""
        s = copy.deepcopy(settings)
        gain_before = False
        conn: Optional[Tuple[int, int, str]] = None    # the step that connects the load as it stands, or takes it off
        csteps = clean.get("steps") or []
        once_in = once_in or {}
        series = len(passes) > 1
        bound: Dict[int, List[dict]] = {}
        # which step leaves each setting as it stands (one that changed it last): (group, key) -> (round, step, its name)
        left: Dict[Tuple[str, str], Tuple[int, int, str]] = {}
        # the settings a step set from the recipe's level (a level token), as long as no step has set them otherwise since:
        # (group, key) -> (round, step, its name)
        tok: Dict[Tuple[str, str], Tuple[int, int, str]] = {}
        rec_load: Dict[int, float] = {}                # a step recorded once: the load it is recorded into
        for r, i in plan:
            steps = bound.get(r)
            if steps is None:
                steps = passes[r].get("steps") or []
                if len(steps) != len(csteps) or any(a.get("meas") != b.get("meas") for a, b in zip(steps, csteps)):
                    steps = LV.apply(clean, passes[r].get("picks"))["steps"]    # a pass that doesn't carry every step: each, in order
                bound[r] = steps
            st, cst = steps[i], csteps[i]
            m, where = st["meas"], f"Step {i + 1}, {st['name']}"

            def unmet(why: Any, r: int = r) -> Tuple[ApiError, int]:      # what the project doesn't give
                return ApiError(409, "level_unmet", f"{where}: {why}", step=i), r

            def unfit(why: Any, r: int = r) -> Tuple[ApiError, int]:      # a setting that doesn't fit as worked out
                return ApiError(409, "step_unfit", f"{where}: {why}", step=i), r
            given = {g: {k: v for k, v in kv.items()
                         # worked out from the gain a step before measures: not known until it has
                         if not (gain_before and isinstance(v, dict) and isinstance(v.get("fromGain"), dict))}
                     for g, kv in (st.get("settings") or {}).items()}
            if i in refer and r != once_in.get(i):
                # recorded in another round and referred to this one's level: nothing plays, its analysis settings follow
                # worked out into the step's own load (the one it names, else the one it was recorded into), as the
                # run works it out (_refer_step), not the one the round connected last
                at = s
                if st.get("load") is not None:
                    at = LV.with_load(s, float(st["load"]))
                elif i in rec_load and abs(rec_load[i] - float(s["session"].get("load") or 0.0)) > 1e-9:
                    at = LV.with_load(s, rec_load[i])
                try:
                    if st.get("preset") and presets is None:
                        presets = self.store.presets()
                    kept = ((presets or {}).get(m) or {}).get(st["preset"]) if st.get("preset") else None
                    own = (RC.step_patch(dict(st, settings=given), at, None, set((kept or {}).get("settings") or {})).get(m) or {})
                    own = {k: v for k, v in own.items() if k in ST.SCHEMA[m] and ST.SCHEMA[m][k].kind == "analysis"}
                    s = self._vp(s, {m: own}) if own else s
                except (RC.RecipeError, ST.SettingsError):
                    pass                               # its recording's round worked it out
                continue
            was = s
            if st.get("load") is not None:
                if s["session"].get("dut") != "device":
                    return unfit(f"a load of {W.ohms(st['load'])} is for a device, and the Project page says none is connected.")
                swap = abs(float(st["load"]) - float(s["session"].get("load") or 0.0)) > 1e-9
                s = LV.with_load(s, st["load"])
                if swap:                               # as the step sets it: the rating is the new load's own (parts list, the
                    # Project page's for the load it named as the run began, or 0)
                    s["session"]["loadWatts"] = self._step_load_rating(float(st["load"]), settings.get("session"))
                    conn = (r, i, st["name"])
            elif st.get("noLoad") and float(s["session"].get("load") or 0.0) > 1e-9 and s["session"].get("dut") == "device":
                # no load on the Project page, and the round before left one on: this step measures into none
                s = dict(s, session=dict(s["session"], load=0.0, loadWatts=0.0))
                conn = (r, i, st["name"])
            if i in refer:                             # the round that records it: the load its recording is made into
                rec_load[i] = float(s["session"].get("load") or 0.0)
            preset_keys: Any = ()                      # what its saved setup sets
            try:
                if st.get("base") == "defaults":
                    s = self._vp(s, RC.defaults_patch(m))
                if st.get("preset"):
                    if presets is None:
                        presets = self.store.presets()
                    kept = (presets.get(m) or {}).get(st["preset"])
                    if kept is None:
                        return unfit(f"no preset “{st['preset']}” for {ST.TITLES[m]}.")
                    preset_keys = set(kept.get("settings") or {})
                    for k, v in (kept.get("settings") or {}).items():       # as apply_preset puts it: what no longer fits is left out
                        if k in ST.SCHEMA[m]:
                            try:
                                s = self._vp(s, {m: {k: v}})
                            except ST.Refused384 as e:  # 384 kHz where it is not offered: refused, saying which case
                                return unfit(e)
                            except ST.SettingsError:
                                pass
            except ST.SettingsError as e:
                return unfit(e)
            try:
                # within 0.1 dB of the ceiling: at it; a step's own level alone, flat, from the analyzer (RC.alone)
                patch = _held_to_ceiling(RC.step_patch(dict(st, settings=given), s, {"l1Dbfs": self._l1_of}, preset_keys))
            except RC.RecipeError as e:
                return unmet(e)
            if RC.takes_limit(st):
                patch = dict(patch, limits={m: st["limit"], "on": True})
            try:
                s = self._vp(s, patch)
            except ST.SettingsError as e:
                return unfit(e)
            for g, kv in (cst.get("settings") or {}).items():               # a level token that does nothing as the page then stands
                for k, v in kv.items() if isinstance(kv, dict) else ():
                    if RC._holds_token(v):
                        why = self._token_idle(g, k, kv, s, lambda key, g=g: self._left_words(left.get((g, key)), r, series))
                        if why:
                            return unfit(why)
            why = self._level_inherited(m, cst, st, s, was, preset_keys, tok, bound, r, i in once_in, once_in, series)
            if why:
                return unfit(why)
            own = cst.get("settings") or {}
            for g, kv in s.items():                    # what this step changed on the page, for a later step's words
                if isinstance(kv, dict) and g in ST.SCHEMA:
                    for k, v in kv.items():
                        if (was.get(g) or {}).get(k) != v:
                            left[(g, k)] = (r, i, st["name"])
                            if k not in (own.get(g) or {}):
                                tok.pop((g, k), None)      # set by its defaults, its saved setup or alone(): no longer the level's
            for g, kv in own.items():                  # what it sets itself: the recipe's level as it stands, or not
                for k, v in kv.items() if isinstance(kv, dict) else ():
                    if LV.is_token(v):
                        tok[(g, k)] = (r, i, st["name"])
                    else:
                        tok.pop((g, k), None)
            past = self._plays_past_dac(m, s)
            if past:                                   # [design 12.3]: a DAC as the source leaves the analyzer's outputs unconnected
                msg = f"{where}: {past}"
                return ApiError(409, "dac_source_set", msg, step=i), r
            if dac_runs is not None and self._dac_run(m, s):
                dac_runs.append((r, i, m, copy.deepcopy(s)))     # a DAC run: what starting it needs (run_recipe)
            if expect is not None:                     # what it plays, as worked out here: the run works it out again (N1)
                plays = self._plays_as(m, s)
                expect[(r, i)] = {"plays": plays, "by": {key: conn if key == "session.load" else left.get(tuple(key.split(".", 1)))
                                                         for key in plays}, "watts": self._watts_of(m, s)}
            if E.needs_tone(m, s):
                # its level, and each of a stepped frequency sweep's Nested sweep levels (tvf.nest), which it plays first:
                # each held to the same checks, so one the load or the ceiling can't take is found before anything plays
                # (the follow-up pass's check: a saved setup's extra 12 W was found only once its step came to run)
                try:
                    variants = E.nest_plan(m, s)
                except E.MeasureError as e:
                    return unfit(e)
                for label, vp in variants[-1:] + variants[:-1]:        # its own level first, as ever, then the others
                    try:
                        sv = self._vp(s, {m: vp}) if vp else s
                    except ST.SettingsError as e:
                        return unfit(e)
                    also = ""
                    if vp:
                        src = (", as the step sets them" if "nest" in ((cst.get("settings") or {}).get(m) or {}) else
                               f", as its preset “{st.get('preset')}” sets them" if "nest" in (preset_keys or ()) else
                               self._left_words(left.get((m, "nest")), r, series) or ", as the page stands")
                        also = f"{ST.SCHEMA[m]['nest'].label}{src}, {label}: "
                    if E.peak_level(m, sv) > E.arm_dbv(m, sv):
                        return unfit(f"{also}above the {E.arm_dbv(m, sv):+.1f} dBV ceiling at the device.")
                    pad = E.pad_db(sv)
                    if pad and m != "maxout" and E.peak_level(m, sv) > E.output_limit_dbv(sv) + 1e-9:
                        return unfit(f"{also}through the {pad:g} dB attenuator after the outputs the analyzer can give the device "
                                     f"{E.output_limit_dbv(sv):+.1f} dBV at most; this asks {E.peak_level(m, sv):+.1f} dBV.")
                    why = E._zout.problem(sv) if m == "zout" else E.drive_problem(m, sv)
                    if why:                            # watts with no load: what the project doesn't give
                        no_load = (sv.get(m) or {}).get("drive") == "Output watts" and E.load_ohms(sv) <= 0
                        return unmet(also + str(why).rstrip(".")) if no_load else unfit(also + str(why))     # said as the recipe's own are
                why = self._second_load_unfit(s) if m == "zout" else None
                if why:
                    return unfit(why)
                why = self._shaping_unfit(m, s, cst, st, preset_keys, left.get((m, "emph")), r, series,
                                          from_level=(m, "level") in tok, device=clean.get("device"))
                if why:
                    return unfit(why)
            if m == "thd":
                gain_before = True
        return None

    @staticmethod
    def _level_inherited(m: str, cst: dict, st: dict, s: dict, was: dict, preset_keys: Any,
                         tok: Dict[Tuple[str, str], Tuple[int, int, str]], bound: Dict[int, List[dict]], r: int,
                         once: bool, once_in: Dict[int, int], series: bool) -> Optional[str]:
        """Why a recipe's step that leaves a level setting in force to the page, where a step before it set it from the
        recipe's level (`tok`), would play that step's level and not one of its own, or None (round three's final pass:
        a level is never played as another step worked it out). As the up-front check has the page set up for the
        step (`s`; `was`, before it): a setting of its measurement a level can be bound to, in force as the step sets
        the rest, that neither the step nor its saved setup sets and its setup left as it was. In a run at every level,
        where the step that set it follows the level, a step that runs once would play one round's level as its own, and
        one that runs before it in a round the round before's; else the value as left must be the level as this step
        would work it out (a power into its own load: 2.83 V for 1 W into 8 Ω is 2 W into 4 Ω)."""
        own = ((cst.get("settings") or {}).get(m) or {})
        if st.get("base") == "defaults":
            return None
        for k, f in ST.SCHEMA[m].items():
            by = tok.get((m, k))
            if by is None or f.kind != "run" or not ST.level_side(m, k) or k in own or k in (preset_keys or ()):
                continue                               # (a level the analysis reads, as an S/N's reference, plays nothing)
            if (was.get(m) or {}).get(k) != s[m].get(k) or (f.relevant is not None and not f.relevant(s[m])):
                continue                               # its setup set it, or it does nothing as the step sets the rest
            r0, i0, name = by
            words = (f"{m}.{k} ({f.label}) is left to the page, where step {i0 + 1}, {name}, sets it from the sequence's level"
                     + (f" in round {r0 + 1}" if series and r0 != r else ""))
            if series and once and i0 not in once_in:
                return (f"{words}: this step doesn't follow the level and runs once, so it would play one round's level as "
                        "its own. Give it the sequence's level too (it then runs in every round), or a level of its own.")
            if series and r0 != r and i0 not in once_in:
                return (f"{words}: in round {r + 1} this step would play that round's level as its own. Give it the sequence's "
                        "level too, or a level of its own.")
            unit = LV.setting_unit(m, k)
            have = s[m][k]
            try:                                       # the level token of the step that set it, worked out for this one
                bv = (((bound.get(r0) or [])[i0].get("settings") or {}).get(m) or {}).get(k)
                want = _held_to_ceiling({m: {k: RC.resolve(bv, s, None, unit, f.label)}})[m][k]
            except (RC.RecipeError, IndexError, TypeError, ValueError, AttributeError):
                want = None
            if want is None or not _same_value(have, want, unit == "dBV"):
                def said(x: Any) -> str:
                    return LV.fmt(float(x), unit) if unit in LV.UNITS else f"{float(x):.3g} {unit}"
                into = E.load_ohms(s)
                return (f"{words} as it works it out for itself: here it would play {said(have)}"
                        + (f" into {W.ohms(into)}" if into > 0 else "") + ("" if want is None else f", where the level is {said(want)}")
                        + ". Give this step the sequence's level too, or a level of its own.")
        return None

    @staticmethod
    def _left_words(by: Optional[Tuple[int, int, str]], r: int, series: bool) -> Optional[str]:
        """Which earlier step of a recipe leaves a setting as it stands, in the words of a level token that has no effect
        there (`by`: (round, step, its name), or None for the page as it was; `r`: the round worked out): ", as step 2,
        Into 4 Ω, leaves it in round 1"."""
        if by is None:
            return None
        r0, i0, name = by
        return f", as step {i0 + 1}, {name}, leaves it" + (f" in round {r0 + 1}" if series and r0 != r else "")

    @staticmethod
    def _token_idle(g: str, k: str, given: dict, page: dict, left=None, now: bool = False) -> Optional[str]:
        """Why a step's level token on g.k (`given`: the step's own settings of g, as written) has no effect as the page
        `page` stands with the step set up, in words naming what is in force and, `left` (key -> words or None), the
        step that leaves it so; None when it has (F1: a step whose level token does nothing as the page stands would
        play another step's level, never its own). `now`: said of the page as it stands at the step, at run time."""
        said: List[bool] = []

        def by(key: str) -> Optional[str]:
            w = left(key) if left is not None else None
            if w:
                said.append(True)
            return w
        why = RC.no_effect(g, k, given, page=page.get(g), left=by)
        if not why:
            return None
        return (f"{g}.{k} ({ST.SCHEMA[g][k].label}) follows the sequence's level, but has no effect as the page stands "
                + ("now, so the step would play another level than its own" if now else "then") + f": {why}. "
                + ("Set it in this step." if said else "Set it in the sequence's step, or on the page."))

    def _second_load_unfit(self, s: dict) -> Optional[str]:
        """Output impedance's second pass plays the level the first set into the second load, so a level set at the
        output puts V² ÷ R2 into it: twice the power into half the load. Why that is more than Your loads rates the
        second load for (the parts list's rating of its ohms), or None: none listed, the input side, a second pass
        with no load, or a level the generator sets (the output isn't known before the gain is). Whatever the first
        pass runs into: a first pass with no load ("Allow a pass with no load", a line stage) at a level in volts puts
        that voltage across the second load all the same (the follow-up pass, N2); a level in watts is that power into
        the first load, refused before this with none. Into a larger second load V² ÷ R2 is the least it takes: the
        output's own impedance raises the voltage, up to R2 ÷ R1 times, which isn't known before the run, so that is
        not refused here; the second pass stops at the load's rating as it plays (zout.acquire, `_load2Watts`)."""
        if (s.get("zout") or {}).get("side") == "Input":
            return None
        try:
            d = E.drive_of("zout", s)
        except E.MeasureError:
            return None
        r1, r2 = E._zout.loads_of(s)
        if d is None or r2 <= 0 or (d["unit"] != "V" and r1 <= 0):
            return None
        v1 = float(d["target"]) if d["unit"] == "V" else math.sqrt(float(d["target"]) * r1)
        w2, rated = v1 * v1 / r2, self._rating_for(r2)
        if rated > 0 and w2 > rated * (1 + 1e-6):
            return (f"its second pass plays the level the first set into the {W.ohms(r2)} second load, {float(f'{w2:.3g}'):g} W, "
                    f"more than the {rated:g} W Saved loads rates it for.")
        return None

    SHAPED = ("fr", "tvf")                           # measurements whose generator can be shaped (Generator EQ)

    def _shaping_unfit(self, m: str, s: dict, cst: dict, st: dict, preset_keys: Any, by: Optional[Tuple[int, int, str]],
                       r: int, series: bool, from_level: bool = False, device: Optional[str] = None) -> Optional[str]:
        """Why a recipe's step with its generator shaped (fr.emph, tvf.emph other than None) can't play as set up (`s`),
        or None. The inverse RIAA curve plays up to about 20 dB above the level set at the top of the band, which only a
        phono stage's playback curve takes off again: refused where the level is set at the device's output (Set the
        level by: Output volts or Output watts; the follow-up pass, N3: 1 W into 8 Ω played as 92 W at 20 kHz into a
        power amplifier), unless the Project page says the device is a phono stage (What are you testing? names a recipe
        for one, built in or the person's own); and where the level is the recipe's at the generator (`from_level`: an
        input level, the step's own token or one an earlier step left), unless the device is a phono stage by the Project
        page or, where that names no kind of device, by the recipe itself (`device`: a phono recipe's cartridge levels,
        stated at 1 kHz as the curve has them), since into anything else the top of the band plays 20 dB above its words
        (the follow-up pass's check: 100 mV in played 45 W into an amplifier rated 12 W). A level typed at the generator,
        not the recipe's, is the level at 1 kHz, as the curve has it: not refused. Said with where the shaping comes
        from: the step's own settings, its saved setup (refused up front the same way), or the page as an earlier step
        (`by`: (round, step, its name)) or the person left it."""
        if m not in self.SHAPED:
            return None
        g = s.get(m) or {}
        f = ST.SCHEMA[m]["emph"]
        if g.get("emph", "None") == "None" or (f.relevant is not None and not f.relevant(g)):
            return None
        drive = g.get("drive", "Generator")
        fd = ST.SCHEMA[m]["drive"]
        at_gen = drive == "Generator" or (fd.relevant is not None and not fd.relevant(g))
        if at_gen and not from_level:
            return None
        kind, named = self._kind_device((s.get("session") or {}).get("kind"))
        if kind == "phono" or (at_gen and kind is None and device == "phono"):
            return None
        own = ((cst.get("settings") or {}).get(m) or {})
        if "emph" in own:
            src = ", as the step sets it"
        elif "emph" in (preset_keys or ()):
            src = f", as its preset “{st.get('preset')}” sets it"
        else:
            src = self._left_words(by, r, series) or ", as the page stands"
        label = ST.SCHEMA["session"]["kind"].label
        if not at_gen:
            return (f"Generator EQ is “{TM.choice_label(m, 'emph', g['emph'])}”{src}, while the level is set at the device's output (Level control "
                    f"is “{TM.choice_label(m, 'drive', drive)}”): the inverse RIAA curve plays up to about 20 dB above that level at the top of the band, "
                    "which only a phono stage's playback curve takes off again. Set Generator EQ to Flat in the step; "
                    f"for a phono stage, say so on the Project page ({label}).")
        told = (f"and the Project page says the device is not one ({label} “{named}”)" if kind is not None else
                f"and nothing says the device is one (the Project page's {label} names no kind of device, and the sequence "
                "isn't for a phono stage)")
        return (f"Generator EQ is “{TM.choice_label(m, 'emph', g['emph'])}”{src}, while the level is the sequence's, at the generator: the inverse "
                "RIAA curve plays up to about 20 dB above it at the top of the band, which only a phono stage's playback "
                f"curve takes off again, {told}. Set Generator EQ to Flat in the step; for a phono stage, say so on "
                f"the Project page ({label}).")

    def _kind_device(self, kind: Any) -> Tuple[Optional[str], str]:
        """The kind of device the Project page names (What are you testing?, session.kind: a recipe's id), with that
        recipe's name: the device of a built-in recipe (zout.device_of) or of one of the person's own (the follow-up
        pass: a phono stage of one's own named there is a phono stage too); (None, "") where it names none, or a recipe
        that says no device."""
        if not isinstance(kind, str) or not kind:
            return None, ""
        r = next((x for x in canned.load() if x["id"] == kind), None)
        if r is None:
            r = self._own_recipes()[0].get(kind) or {}
        dev = r.get("device")
        return (dev if isinstance(dev, str) and dev else None), str(r.get("name") or kind)

    BENCH_MEAS = ("zout", "cmrr")                    # measurements that stop to change the bench, and leave it changed

    def _round_signature(self, p: dict, s: dict) -> List[dict]:
        """A bound recipe's steps' settings worked out against the project `s` (the lock held), each at the load the
        recipe will have connected by then: what a round plays, step by step. Where a maximum output search starts
        (maxout.startLevel) isn't among them: the search finds the same maximum from any start, so a search whose start
        follows the level (a phono stage's, 6 dB under the cartridge level) doesn't follow it, and runs once, after the
        last round, as any search to the device's limits does."""
        load = E.load_ohms(s)
        out = []
        for st in p["steps"]:
            if st.get("load") is not None:
                load = float(st["load"])
            ss = LV.with_load(s, load) if load else s       # a power from the rating: that power into this load (review R1)
            # where a search starts doesn't change the maximum it finds: maxout.startLevel never makes it follow the level
            out.append({g: ({k: _resolved(v, ss) for k, v in kv.items() if not (g == "maxout" and k == "startLevel")}
                            if isinstance(kv, dict) else kv)
                        for g, kv in (st.get("settings") or {}).items()})
        return out

    def _same_level_rounds(self, passes: List[dict], every: str, s: dict) -> Tuple[List[int], List[dict], List[List[dict]], List[Tuple[int, int]]]:
        """Which of a run at every level's entries make a round of their own, and in what order (the lock held;
        `passes`: the recipe bound at each entry, in the entries' order): an entry whose every step plays what an entry
        before it plays, as the project `s` stands (2.83 V and 1 W into 8 Ω), is left out. (the entries kept, by index,
        in the order their rounds run: from the lowest level to the highest as the project works them out, entries that
        come to the same level in the entries' order (R3's second pass, (d): no clean round follows a round at rated
        power; _entry_volts); those left out, [{entry, same}], in words, in the entries' order; each kept entry's steps'
        settings, worked out (_round_signature), in the rounds' order; those left out by index, [(entry, the one it is
        the same as)]). An entry with a value that can't be worked out yet (it needs the load or the rated output) is
        never taken for another, and comes last: a run refuses it up front."""
        sigs = [self._round_signature(p, s) for p in passes]
        words = [(p.get("levelText") or {}).get(every) or "" for p in passes]
        keep: List[int] = []
        skipped: List[dict] = []
        pairs: List[Tuple[int, int]] = []
        for k in range(len(passes)):
            same = None if _unresolved(sigs[k]) else next(
                (j for j in keep if not _unresolved(sigs[j]) and all(_same_step(a, b) for a, b in zip(sigs[j], sigs[k]))), None)
            if same is None:
                keep.append(k)
            else:
                skipped.append({"entry": words[k], "same": words[same]})
                pairs.append((k, same))
        if len(keep) > 1 and every != FORMAT_EVERY:  # formats run in the order the DAC page lists them
            volts = self._entry_volts([passes[k] for k in keep], every, s, [sigs[k] for k in keep])
            volts = [None if _unresolved(sigs[k]) else v for k, v in zip(keep, volts)]      # can't be given yet: last
            keep = [keep[x] for x in _level_order(volts)]
        return keep, skipped, [sigs[k] for k in keep], pairs

    @staticmethod
    def _entry_volts(passes: List[dict], every: str, s: dict, sigs: List[List[dict]]) -> List[Any]:
        """Each pass's entry of the level stepped through, worked out on the project `s` as its round plays it, in volts
        (the lock held; `sigs`: each pass's _round_signature): at the device's output into the load the level's first
        step runs into (a power, or a level from the rating, as resolve() plays it into that load), at the generator for
        a level of the device's input; None where it can't be worked out (it needs the load or the rated output). The
        level's first step is the first whose settings differ between the passes. Where the steps that play the level
        run into more than one load, a power keeps its power into each and a voltage its voltage, so entries that mix the
        two can rise in another order at each load (2.83 V is 1 W into 8 Ω and 2 W into 4 Ω, beside 1.5 W into both):
        then each round's most power into any of those loads, given as the volts that put it into 1 Ω, and its power into
        all of them together where two rounds come to the same most (the final pass's runs check: the order of the first
        load alone played the 4 Ω steps past the rating before the round at rated power), so the round that works the
        device hardest runs last; where one order rises at every load it is that order."""
        n = len(passes[0]["steps"])
        first = next((i for i in range(n) if any(not _same_step(sigs[0][i], sg[i]) for sg in sigs[1:])), n - 1)
        load = E.load_ohms(s)
        for st in passes[0]["steps"][: first + 1]:
            if st.get("load") is not None:
                load = float(st["load"])
        # every load a step that plays the level runs into (one whose rounds differ only in how it is read plays nothing)
        loads: List[float] = []
        cur = E.load_ohms(s)
        for i, st in enumerate(passes[0]["steps"]):
            if st.get("load") is not None:
                cur = float(st["load"])
            if cur > 0 and any(not _same_step(_played(sigs[0][i]), _played(sg[i])) for sg in sigs[1:]):
                if all(abs(cur - x) > 1e-9 for x in loads):
                    loads.append(cur)
        token = {"level": "V", "param": every}

        def volts(p: dict, at: dict) -> Optional[float]:
            try:
                probe = LV.apply({"levels": p.get("levels") or {}, "steps": [{"meas": "thd", "settings": {"thd": {"outV": token}}}]},
                                 p.get("picks"))
                v = probe["steps"][0]["settings"]["thd"]["outV"]
                return float(LV.resolve(v, at) if LV.is_bound(v) else v)
            except (LV.LevelError, KeyError, TypeError, ValueError, ArithmeticError):
                return None
        if len(loads) > 1:
            # into more than one load, entries that mix powers and voltages rise in another order at each (2.83 V is
            # 1 W into 8 Ω, 2 W into 4 Ω): each round by the most power it puts into any of them, as the volts that put
            # that power into 1 Ω, then where two come to the same most, the power into all of them together (so where
            # one order rises at every load, it is that order)
            out: List[Any] = []
            for p in passes:
                vs = [volts(p, LV.with_load(s, x)) for x in loads]
                watts = [] if any(v is None for v in vs) else [v * v / x for v, x in zip(vs, loads)]
                out.append((math.sqrt(max(watts)), math.sqrt(sum(watts))) if watts else None)
            return out
        at = LV.with_load(s, load) if load else s      # as _round_signature works the step out
        return [volts(p, at) for p in passes]

    LIMIT_STOPS = ("tvl", "imd")                     # level sweeps that can be taken to a distortion stop or the inputs' limit

    def _to_the_limits(self, steps: List[dict], s: dict) -> List[bool]:
        """Which of a bound recipe's steps drive the device to its limits (the lock held; `s`: the project as it stands):
        every Maximum output search, and a level sweep (Stepped level sweep, or Intermodulation measured against level)
        that runs to a distortion stop (stopAt), or to the inputs' limit or the ceiling: its top an inputMax or a ceiling
        value, or set by the generator at the ceiling. Each step's settings are taken as it will find the page: the
        app's defaults or the page as earlier steps leave it, its saved setup, then its own."""
        page = copy.deepcopy(s)
        presets = None
        out: List[bool] = []
        for st in steps:
            m = st["meas"]
            if m not in self.LIMIT_STOPS:
                out.append(m == "maxout")
                continue
            g = dict(RC.defaults_patch(m)[m]) if st.get("base") == "defaults" else dict(page.get(m) or {})
            if st.get("preset"):
                if presets is None:
                    try:
                        presets = self.store.presets()
                    except Exception:                  # noqa: BLE001  (no saved setups to read: the step's own settings decide)
                        presets = {}
                g.update((((presets.get(m) or {}).get(st["preset"]) or {}).get("settings") or {}))
            own = (st.get("settings") or {}).get(m) or {}
            g.update(own)
            page[m] = dict(page.get(m) or {}, **{k: v for k, v in g.items() if not isinstance(v, dict)})
            if m == "imd" and g.get("mode") != "Sweep":
                out.append(False)
                continue
            drive = g.get("drive") or "Generator"
            top_key = {"Output volts": "toV", "Output watts": "toW"}.get(drive, "to")
            top = g.get(top_key)
            hard = g.get("stopAt") not in (None, "Off")
            hard = hard or (isinstance(top, dict) and ("inputMax" in top or bool(top.get("ceiling"))))
            if not hard and drive == "Generator":     # set by the generator: a top at the ceiling is the most it plays
                try:
                    tops = E.level_list(g, "dBV") if m == "tvl" and g.get("plan") == "Custom" else [top]
                    hard = max(float(x) for x in tops) >= ST.ceiling(page) - E.CEILING_TOL_DB
                except Exception:                      # noqa: BLE001  (a top that can't be read: not taken for one at the ceiling)
                    hard = False
            out.append(bool(hard))
        return out

    def _plan_rounds(self, passes: List[dict], every: Optional[str]):
        """How a recipe's steps run (the lock held): (rounds, plan [(round, step)], the steps of each round, once_in
        {step: the round it runs in}, after [the steps run once at the end, in the order they run], skipped [{entry,
        same}], kept [the steps kept in the first round with the step before, below], refer {the steps recorded once
        and referred to each round's level, below}). A single run: one round, every step in order.

        A run at every level in turn (decisions W-03, W-14; round three, R3 as revised and its second pass): an entry
        whose every step plays what an entry before it plays (2.83 V and 1 W into 8 Ω) is left out, said in `skipped`;
        the rounds run from the lowest level to the highest (_same_level_rounds). A step follows the level only where
        what it plays or records comes out different in some round: settings of the schema's analysis and view kinds
        don't count (_played). One whose settings differ only in those (a noise step's SNR against the round's level) is
        recorded once, where a step that runs once runs, and every other round keeps a run of that recording analysed
        with its own round's settings (`refer`; _refer_step): in its place in each round where the recording comes
        first, else right after the recording. A step whose settings come out the same in every round doesn't follow
        the level and runs once: in the first round, in the
        recipe's order; or once after the last round where it changes the bench (it measures into another load than the
        one the recipe's first step runs into, or on wiring whose hookup is another than that step's, or stops to swap one
        or to rewire: Output impedance, Common-mode rejection), so the swap or the rewiring is made once, or where it drives the device to its limits (_to_the_limits: a maximum
        output search, a level sweep to a distortion stop or to the inputs' limit or the ceiling), so no clean round
        follows a clipping run. One of those with an ask of its own (not marked askAfterPrevious) that comes right after
        a step with an ask run once in the first round stays there, right after it (`kept`): its ask may put back what
        that step changed on the bench ("connect the outputs again" after "short the inputs"), and the rounds must not
        run without it. After the last round they run on the load it left connected first, then each other load's, in
        the order the recipe first comes to each, the recipe's order within a load, so each load is connected once, but
        never across a step that asks something of the bench (_grouped_by_load: what it asks holds for the steps after
        it, "turn the volume down"). A
        step's own `series`, "first" or "last", places it in place of that rule. With one round left (every entry the
        same level) the recipe's order stands, but for a step whose `series` is "last". The other steps run in every
        round, in order. Every step then names the load it measures into (the one an earlier step of the recipe
        connected, or the Project page's), so a round that finds another on the bench asks for it first; with no load on
        the Project page, a step before any step of the recipe connects one measures into none (`noLoad`), so a round
        that finds one left connected from the round before asks for it to be taken off first. Where a step sets the
        wiring it needs (`path`), every step names the wiring it runs on (the settings of path any step sets: its own, or
        as the steps before it leave them, or the Project page's), so a round that finds other wiring stops to have it
        changed first. A round that stops at a
        failed step before a step it was to run once hands that step on (see _stopped_before)."""
        n = len(passes[0]["steps"])
        # a step its switch turns off (levels.apply marks it; every round shares the switch's pick) runs in no round
        off = {i for i, st in enumerate(passes[0]["steps"]) if st.get("off")}
        if every is None:
            on = [i for i in range(n) if i not in off]
            return passes, [(0, i) for i in on], {0: on}, {}, [], [], [], set()
        s = self.settings
        keep, skipped, sigs, _ = self._same_level_rounds(passes, every, s)
        passes = [passes[k] for k in keep]
        rounds = len(passes)
        follows = [any(not _same_step(_played(sigs[0][i]), _played(sg[i])) for sg in sigs[1:]) for i in range(n)]
        refer = {i for i in range(n) if not follows[i] and any(not _same_step(sigs[0][i], sg[i]) for sg in sigs[1:])}
        # the load the series starts on: the one the recipe's first step runs into (its own, else the Project page's)
        first = passes[0]["steps"][0].get("load") if n else None
        load0 = float(first) if first is not None else E.load_ohms(s)
        eff: List[Optional[float]] = []
        cur = load0 or None
        for st in passes[0]["steps"]:
            if st.get("load") is not None:
                cur = float(st["load"])
            eff.append(cur)
        # the wiring each step runs on, carried as the load is (its own path, else the one a step before it set, else the
        # Project page's), and the hookup it needs: a step on another hookup than the recipe's first step's changes the
        # bench (it stops to have it rewired)
        wired: List[dict] = []
        cur_p: dict = {}
        for st in passes[0]["steps"]:
            own = (st.get("settings") or {}).get("path")
            cur_p = dict(cur_p, **own) if isinstance(own, dict) else cur_p
            wired.append(cur_p)
        hooks = []
        for pp in wired:
            try:
                hooks.append(self.hookup_key_of(ST.validate_patch(s, {"path": pp})) if pp else self.hookup_key_of(s))
            except ST.SettingsError:
                hooks.append(None)                     # (the check before the run says why)
        changes = [abs((eff[i] or 0.0) - load0) > 1e-9 or passes[0]["steps"][i]["meas"] in self.BENCH_MEAS
                   or (hooks[i] != hooks[0]) for i in range(n)]
        hard = self._to_the_limits(passes[0]["steps"], s)
        steps = passes[0]["steps"]
        after: List[int] = []
        kept: List[int] = []
        for i in range(n):                             # a step that doesn't follow the level: once after the last round?
            if follows[i]:
                continue
            place = steps[i].get("series")
            if place in RC.SERIES_PLACES:
                if place == "last":
                    after.append(i)
            elif rounds > 1 and (changes[i] or hard[i]):
                # an ask of its own (not marked as undoing the step before) right after a step that asks something of
                # the bench and runs once in the first round may put back what that one changed: kept with it
                if (i > 0 and steps[i].get("ask") and not steps[i].get("askAfterPrevious") and steps[i - 1].get("ask")
                        and not follows[i - 1] and i - 1 not in after):
                    kept.append(i)
                else:
                    after.append(i)
        named = sorted({k for pp in wired for k in pp})                # the wiring any step sets
        for p in passes:                               # each step names its load: a round finding another on the bench asks for it
            for i, st in enumerate(p["steps"]):
                if eff[i]:
                    st["load"] = eff[i]
                elif rounds > 1:                       # no load on the Project page, none connected yet: into none
                    st["noLoad"] = True
                if named and rounds > 1:               # and its wiring: a round finding another stops to have it rewired
                    own = (st.get("settings") or {}).get("path")
                    st["settings"] = dict(st.get("settings") or {}, path=dict(
                        {k: wired[i].get(k, s["path"][k]) for k in named}, **(own if isinstance(own, dict) else {})))
        steps_of = {0: [i for i in range(n) if i not in after]}
        for r in range(1, rounds):                     # a step recorded once in the first round is referred to in each
            steps_of[r] = [i for i in range(n) if follows[i] or (i in refer and i not in after)]
        if len(after) > 1:
            # after the last round, the steps on the load it left connected first, then each other load's in turn: every
            # load in the order the recipe first comes to it (none, 0, for a step that measures into none), its steps in
            # the recipe's order, so each is connected once; never across a step that asks something of the bench
            last = steps_of[rounds - 1]
            end = (eff[last[-1]] or 0.0) if last else (load0 or 0.0)
            after = self._grouped_by_load(after, steps, lambda k: eff[k] or 0.0, end)
        steps_of[rounds - 1] = steps_of[rounds - 1] + after
        if off:
            steps_of = {r: [i for i in v if i not in off] for r, v in steps_of.items()}
            after = [i for i in after if i not in off]
            kept = [i for i in kept if i not in off]
            refer = {i for i in refer if i not in off}
        once_in = {i: 0 for i in range(n) if not follows[i] and i not in after and i not in off}
        once_in.update({i: rounds - 1 for i in after})
        plan = [(r, i) for r in range(rounds) for i in steps_of[r]]
        return passes, plan, steps_of, once_in, after, skipped, kept, (refer if rounds > 1 else set())

    @staticmethod
    def _asks_of_bench(st: dict) -> bool:
        """Whether a recipe's step asks something of the bench that holds for the steps after it: an instruction of its
        own ("Turn the volume down", "Short the inputs, with the volume where it will be used"), not one marked as undoing
        the step before (askAfterPrevious: shown right after that step, wherever the two run)."""
        return bool(st.get("ask")) and not st.get("askAfterPrevious")

    @classmethod
    def _grouped_by_load(cls, after: List[int], steps: List[dict], into: Any, start: float) -> List[int]:
        """The steps run once after the last round (`after`, in the recipe's order), grouped by the load each runs into
        (`into(k)`, 0 for none) so each is connected once: those on `start` (the load on as the rounds end) first, then
        each other load's in the order the recipe first comes to it, the recipe's order within a load; but no step moves
        across one that asks something of the bench (_asks_of_bench), which keeps its place among them with the steps
        after it up to the next such step, so what it asks holds for the steps the recipe put after it and for no other
        (the final pass's runs check: a headphone recipe copied into two loads ran one load's maximum output search after
        the other's "turn the volume down", which the recipe's own order puts back between them). A load may then be
        connected again after such a step."""
        out: List[int] = []
        seg: List[int] = []

        def flush(seg: List[int]) -> None:
            if not seg:
                return
            head = seg[:1] if cls._asks_of_bench(steps[seg[0]]) else []
            rest = seg[len(head):]
            rank: Dict[Any, int] = {}
            for x in [into(head[0]) if head else start] + [into(k) for k in rest]:      # (only the first can have no head)
                rank.setdefault(x, len(rank))
            out.extend(head + sorted(rest, key=lambda k: rank[into(k)]))
        for k in after:
            if cls._asks_of_bench(steps[k]):
                flush(seg)
                seg = []
            seg.append(k)
        flush(seg)
        return out

    @staticmethod
    def _skipped_words(job: Job) -> Optional[str]:
        """The entries a run at every level left out, in words, or None."""
        if not job.skipped:
            return None
        return " ".join(f"{x['entry']} was left out: on this project it comes to the same level as {x['same']}." for x in job.skipped)

    def _load_reach(self, job: Job, i: int, load: float) -> Tuple[str, List[Tuple[int, int]], Optional[int]]:
        """What the load a recipe's step connects must be rated for, in words after "rated for " (the lock held): the
        power of the steps that run into it, from this step until one connects another load or takes it off, in the order
        the run takes them (job.plan), since nothing is asked again while it stays (the final pass's runs check: a noise
        step with its inputs shorted connected the load that the steps after it drove to the device's limits, its stop
        asking for one rated for its own power): "the power this step reaches" where it is the only one, "the most power
        this step reaches (it drives the device to its limit)" where that one is a clipping search (the follow-up pass,
        N6); "the most power steps 12 to 18 reach (step 17, Power at 1 % distortion into 4 Ω, drives the device to its
        limit)", the first of them that does (_to_the_limits), and in a run at every level the rounds they run in. With
        the steps it names, (round, step), and the first of them that drives the device to its limit, or None."""
        plan = job.plan or [(0, k) for k in range(len(job.recipe["steps"]))]
        try:
            at = plan.index((job.pass_index, i))
        except ValueError:
            first = self._first_to_the_limits(job, [(job.pass_index, i)])
            return ("the power this step reaches" if first is None else "the most power this step reaches (it drives the device to "
                    "its limit)"), [(job.pass_index, i)], first
        on_it: List[Tuple[int, int]] = [(job.pass_index, i)]
        for r, k in plan[at + 1:]:
            if job.passes and r < len(job.passes):
                st = job.passes[r]["steps"][k]
            else:
                st = job.recipe["steps"][k]
            if k in job.refer and r != job.once_in.get(k):
                continue                               # a recording referred to this round's level: nothing plays
            if st.get("load") is not None and abs(float(st["load"]) - load) > 1e-9:
                break                                  # another load connected
            if st.get("load") is None and st.get("noLoad"):
                break                                  # taken off: measured into none
            on_it.append((r, k))
        steps = sorted(dict.fromkeys(k for _, k in on_it))
        rounds = sorted(dict.fromkeys(r for r, _ in on_it))
        first = self._first_to_the_limits(job, on_it)
        if len(on_it) == 1 and first is None:
            return "the power this step reaches", on_it, None
        who = "this step" if len(steps) == 1 else f"steps {_numbers([k + 1 for k in steps])}"
        out = f"the most power {who} reach{'es' if len(steps) == 1 else ''}"
        if len(rounds) > 1:
            out += f" in rounds {_numbers([r + 1 for r in rounds])}"
        if first is not None:
            out += (" (it drives the device to its limit)" if first == i and len(steps) == 1 else
                    f" (step {first + 1}, {job.recipe['steps'][first]['name']}, drives the device to its limit)")
        return out, on_it, first

    @staticmethod
    def _watts_of(m: str, s: dict) -> Optional[float]:
        """The most power a step of measurement `m` plays into the load it runs into, W, with the page set up for it
        (`s`): 0 for one that plays nothing (noise, switching transients); None where that isn't known before something
        plays (a level the generator sets, the output not known before the gain is; an outside source) or can't be
        worked out. A sweep's: its top. A stepped frequency sweep's: the most of its level and each of its Also at these
        levels (tvf.nest, in the drive's unit), which it plays as well (the follow-up pass: a load named for 1 W took a
        0.5 W sweep nested at 5 W unasked). Intermodulation's: what its signal plays (its level is the sine's with the
        same peak: a 1:1 pair puts half that power into the load)."""
        if m in ("noise", "pop"):
            return 0.0
        try:
            if not E.needs_tone(m, s):
                return None
            d = E.drive_of(m, s)
            if d is None:
                return None
            top = float(d["target"])
            if m == "tvf":                             # its extra levels, in the drive's unit (outW or outV)
                key = "out" + d["unit"]
                top = max([top] + [float(p[key]) for _, p in E.nest_plan(m, s) if key in p])
            share = E._imd.rms_ratio(s["imd"], int(s["analyzer"]["rate"])) ** 2 if m == "imd" else 1.0
        except (E.MeasureError, KeyError, TypeError, ValueError):
            return None
        if d["unit"] == "W":
            return top * share
        r = E.load_ohms(s)
        return top ** 2 / r * share if r > 0 else None

    def _named_load(self, job: Job, load: float, on_it: List[Tuple[int, int]], first: Optional[int],
                    was: Optional[dict] = None) -> dict:
        """Job.load_named for a load stop that named these steps (`on_it`, (round, step)) and the first of them that
        drives the device to its limit (`first`), joined to what an earlier stop for the same load named (`was`); the
        most power the named steps reach from what the check before the run worked out for each (N4), and whether any of
        them has a power not known before it plays (`unknown`: a level the generator sets), so the words of a stop asking
        for it again never compare with what wasn't known."""
        watts = [(job.expect[x] or {}).get("watts") for x in on_it if x in job.expect]
        known = [w for w in watts if w is not None]
        top, unknown = (max(known) if known else None), len(known) < len(watts)
        if was is not None and abs(float(was["load"]) - load) <= 1e-9:
            tops = [x for x in (top, was.get("top")) if x is not None]
            return {"load": load, "on_it": set(was["on_it"]) | set(on_it), "top": max(tops) if tops else None,
                    "hard": bool(was.get("hard")) or first is not None, "unknown": bool(was.get("unknown")) or unknown}
        return {"load": load, "on_it": set(on_it), "top": top, "hard": first is not None, "unknown": unknown}

    def _load_unnamed(self, job: Job, i: int, st: dict, page: dict, on: float) -> Optional[str]:
        """The words of a stop asking for the load on now (`on`, ohms) to be rated for the recipe's step `i` of the round
        now running too, or None (the lock held; the follow-up pass, N4 and N5): the stop that connected it named the
        steps the plan then ran into it, and the plan changed since (a step that was to take it off kept as couldn't run
        with nothing asked, the steps after the rounds regrouped from the load actually on), so this step, which it
        didn't name, runs into it as well. Asked where this step drives the device to its limit, or reaches more power
        than any step it named (or its power isn't known before it plays), unless one of those already drives the
        device to its limit: "The 4 Ω load on now will also take step 6, Maximum output, which drives the device to its
        limit: make sure it is rated for that, then Continue." `page`: the page set up for the step."""
        rec = job.load_named
        if rec is None or on <= 0 or abs(float(rec["load"]) - on) > 1e-9 or rec.get("hard"):
            return None
        pi = job.pass_index
        if (pi, i) in rec["on_it"]:
            return None
        hard = self._first_to_the_limits(job, [(pi, i)]) is not None
        watts = None if hard else self._watts_of(st["meas"], page)
        if not hard:
            if watts is not None and watts <= 0:
                return None                            # it plays nothing
            top = rec.get("top")
            if watts is not None and top is not None and watts <= top * 10 ** (SAME_LEVEL_DB / 10):
                return None                            # no more than the load was asked to take
        who = f"step {i + 1}, {st['name']}"
        if job.in_series():
            last = len(job.passes or []) - 1
            who += ", after the rounds" if i in job.after and pi == last else f", in round {pi + 1}"
        if hard:
            return f"The {W.ohms(on)} load on now will also take {who}, which drives the device to its limit: make sure it is rated for that, then Continue."
        reach, _, _ = self._load_reach(job, i, on)
        if watts is None:
            more = ", which the steps it was connected for didn't include"
        elif rec.get("top") is None:                   # none of theirs known before they played: nothing to compare with
            more = f", at {LV.fmt(watts, 'W')}, where the power of the steps it was connected for wasn't known before they played"
        else:
            more = (f", at {LV.fmt(watts, 'W')}, more than the steps it was connected for"
                    + (" whose power was known before they played" if rec.get("unknown") else ""))
        return f"The {W.ohms(on)} load on now will also take {who}{more}: make sure it is rated for {reach}, then Continue."

    def _first_to_the_limits(self, job: Job, on_it: List[Tuple[int, int]]) -> Optional[int]:
        """The first of these (round, step) of a recipe's job, in the order given, that drives the device to its limits
        (_to_the_limits, the lock held), or None: the words of a load stop name it, a lone step as well as several
        (the last checks: a lone clipping search's stop said only "rated for the power this step reaches")."""
        hard: Dict[int, List[bool]] = {}
        for r, k in on_it:
            if r not in hard:
                try:
                    hard[r] = self._to_the_limits((job.passes[r] if job.passes and r < len(job.passes) else job.recipe)["steps"], self.settings)
                except Exception:                      # noqa: BLE001  (the words never stop the run: no step named then)
                    hard[r] = []
            if k < len(hard[r]) and hard[r][k]:
                return k
        return None

    def _recipe_step_setup(self, job: Job, qa, i: int, st: dict) -> None:
        """Before a recipe's step runs: its load connected (the person's Continue is their word for it, and the Project
        page's load follows), whatever it asks asked and whatever is to be noted down typed, then its saved setup and its
        settings put on the project as if set on the measurement's page, and its limit. Anything that doesn't fit ends
        the recipe at this step, saying which and why.

        The step taken up after one whose own stop left the bench changed (Output impedance's second load, the inputs
        rewired for common mode), in the same run, round or group after the rounds or the next round, first has the bench
        put back as the hookup has it (final pass, L1: a level worked out for the first load never plays into the second),
        unless it connects a load of its own or measures into none: then its own stop names the load actually on (the
        job's own record, job.bench_load, never the Project page's when they differ: L2) as the one it replaces.

        A step whose settings set the wiring it needs (`path`) where the hookup that wiring needs is another than the one
        in force stops first, the outputs off, saying what changes and each check of the new hookup the old one didn't
        have (_rewire_words), its own instruction in the same stop; the person's Continue is their word that it is so, as
        for a load swap: the wiring is set, and the confirmed hookup carried over to it (never one that wasn't confirmed).

        A step whose ask undoes what the step before it changed on the bench (`askAfterPrevious`: "connect the analyzer
        again" after "short the inputs") has it shown right after that step, and nowhere else: by itself, when it is the
        step taken up next; otherwise (a run at every level that runs the step before elsewhere than right before it) the
        ask is shown first thing before whatever step is taken up next, so nothing runs on the bench as that step left it,
        and the step itself runs without it, the log saying so. The same step taken up again (the next round's) leaves
        the bench as it asks, so nothing is put back between. What the run should say of how the step was set up goes in
        job.step_meta: the levels held to the ceiling, and a top the analyzer's inputs set (round three, R11 and R12).

        In a run at every level (R3's second pass): the recipe's first step's ask is its setup (_setup_ask: not where the
        second step's ask undoes it, a bench change asked wherever the first step runs), shown once, in the first round:
        where the first step runs, or, where it runs later (after the last round), before the first step the series
        runs, (b); with no load on the Project page, a step that measures into none (`noLoad`) finding a load left
        connected from the round before asks for it to be taken off, (e); and in a round after the first, before
        anything is asked for a step (a bench left changed by the round before put back, an ask owed by the step before,
        a load connected or taken off, its own ask or note), the step is worked out with the gain measured so far
        (_wont_run): one that can't run is kept as couldn't run, with the reason, and nothing is asked for it; an owed
        ask and a bench to put back wait for the next step that can run; a note, the only thing to ask for the step,
        waits until the step has found its level (job.note_due, asked through Ctx.ready), so a step whose level the
        device can't reach asks nothing, (c)."""
        m, where = st["meas"], f"Step {i + 1}, {st['name']}"
        owed, job.step_meta, job.note_due, job.set_edits = job.owed, {}, None, None
        job.limit_unfit = False
        out = ST.wiring(self.settings["path"])["out"]
        carried = owed is not None and i not in (owed["step"], owed["after"])
        with self.lock:
            now = float(self.settings["session"].get("load") or 0.0)
            device = self.settings["session"]["dut"] == "device"
        # the load actually on, by the job's own record (L2): the page's, but while Output impedance's second load is on
        on = now if job.bench_load is None else float(job.bench_load)
        swap = st["load"] is not None and abs(st["load"] - now) > 1e-9
        off = st["load"] is None and bool(st.get("noLoad")) and now > 1e-9 and device
        ask = st["ask"] or ""
        unpaired = bool(ask and st.get("askAfterPrevious") and not (owed is not None and owed["step"] == i))
        setup = self._setup_ask(job)
        setup_again = bool(ask and not unpaired and i == 0 and setup is not None and job.setup_shown)
        if unpaired or setup_again:
            ask = ""
        # the recipe's setup where its first step isn't the first the series runs (it runs after the last round): shown
        # before whichever step is, and the first step runs later without it, (b)
        early = setup is not None and not job.setup_shown and i != 0
        # a note, the only thing to ask for the step in a round after the first, waits until the step has found its
        # level (its probe, and the level set: Ctx.ready), so nothing is asked for a step that can't reach it, (c)
        # the wiring the step sets (its path), where the hookup it needs is another than the one in force: it stops first
        rewire = self._rewire_patch(job, st)
        hold = bool(job.in_series() and job.pass_index > 0 and st["note"] and not ask and job.restore_due is None
                    and not (carried or swap or off or early or rewire))
        # the step as its setup will leave the page: the page as the steps before it left it (and anything changed by
        # hand since), its saved setup as it stands now, then its own settings
        page, bad = self._step_page(job, st)
        if bad:                                        # (a saved setup taken out, a setting that no longer fits)
            with self.lock:
                gone = bool(st.get("preset")) and st["preset"] in ((job.presets_seen or {}).get(m) or {}) \
                    and st["preset"] not in (self.store.presets().get(m) or {})
            raise E.MeasureError(f"{where}: {bad.rstrip('.')}" + (": it was taken out while the sequence ran" if gone else "")
                                 + ". Nothing was asked for it, and nothing played.")
        if job.level_tokens.get(i):
            # a level token with no effect as the page will stand for the step (a drive an earlier step left, this round's
            # or the round before's): it would play that step's level, never its own, so it doesn't run, and nothing is
            # asked for it (F1; the run checks again once its settings are set, below)
            why = self._tokens_idle(job, i, page)
            if why:
                raise E.MeasureError(f"{where}: {why} Nothing was asked for it, and nothing played.")
        with self.lock:
            # worked out again as the check before the run worked it out: one that would play otherwise (a page or a saved
            # setup changed while the recipe ran) doesn't run, and nothing is asked for it (N1; again once it is set up)
            why = self._plays_otherwise(job, i, st, page)
        if why:
            raise E.MeasureError(f"{where}: {why} Nothing was asked for it, and nothing played.")
        with self.lock:
            # the load on as the steps before left it (the first put back, where a step left it changed), connected by a
            # stop that didn't name this step: asked for again where this step plays more or drives the device to its
            # limit (N4)
            back = job.restore_due if (job.restore_due or {}).get("kind") == "load" else None
            again = None if (swap or off) else self._load_unnamed(job, i, st, page, float(back.get("load") or 0.0) if back else on)
        if (job.in_series() and job.pass_index > 0
                and (job.restore_due is not None or carried or swap or off or ask or st["note"] or early or again or rewire)):
            why = self._wont_run(job, i, st)
            if why:                                    # nothing asked for a step that can't run (the owed ask waits)
                raise E.MeasureError(f"{where}: {why.rstrip('.')}. Nothing was asked for it, and nothing played.")
        if early:
            job.setup_shown = True
            with self.lock:
                self._log("job", f"Step 1's instruction (“{self._flat(setup)}”) is the sequence's setup: it is shown before step {i + 1}, "
                                 f"{st['name']}, the first step the series runs, and step 1 runs later without it.", job=job.id)
            first_st = (job.recipe["steps"] or [None])[0]
            parts = self._ask_parts(setup, None, first_st["meas"] if first_st else m, first_st,
                                    self._step_page(job, first_st)[0] if first_st else None)
            # step 1's own words and drawing; what is read next, and how long it takes, the step run next's
            nxt = self._bench_prompt("", [], meas=m, step=self._step_page(job, st)[0])
            parts["reads"] = nxt.get("reads")
            if nxt.get("next"):
                parts["next"] = nxt["next"]
            else:
                parts.pop("next", None)
            self._ask(job, qa, out, self._ask_text(setup, parts), {"measurement": m, "step": "prompt", "note": None,
                                                                   "recipeStep": i, "setup": True, **parts}, None)
        if job.restore_due is not None:
            # the step before, in this round, the round before or after the rounds, left the bench changed (Output
            # impedance's second load, the inputs rewired for common mode): put back before this step plays (L1). A load
            # put back for a step that connects its own, or measures into none, would come straight off again: its own
            # stop, below, names the load actually on as the one it replaces
            back, job.restore_due = job.restore_due, None
            if back["kind"] == "load" and (swap or off):
                with self.lock:
                    self._log("job", f"“{back['text']}” wasn't asked: {where}, " + (f"connects the {W.ohms(st['load'])} load in its place"
                                     if swap else "measures into none, and its stop takes it off") + ".", job=job.id)
            else:
                said = self._bench_prompt(back.get("head") or "put the bench back as the hookup has it",
                                          back.get("steps") or [back["text"]], meas=m,
                                          drawing=self.hookup_drawing_of(self.settings, {"load": float(back.get("load") or 0.0)})
                                          if back["kind"] == "load" else self._marked(self.hookup_drawing_of(self.settings)),
                                          done=back.get("done"))
                self._pause(job, qa, out, self._spoken(said) if back.get("steps") else back["text"],
                            {"measurement": m, "step": "restore", "restore": back["kind"], "recipeStep": i,
                             **({"load": back.get("load")} if back["kind"] == "load" else {}), **said},
                            rearm=False)
                if back["kind"] == "load":
                    job.bench_load, job.bench_by = float(back.get("load") or 0.0), None
                    on = job.bench_load
                    if job.load_named is not None and abs(float(job.load_named["load"]) - on) > 1e-9:
                        job.load_named = None          # put back to one no stop named
        if again:
            # the load on now will take this step too, which the stop that connected it didn't name (N4)
            said = self._bench_prompt(f"check the {W.ohms(on)} load's rating", [again.replace(", then Continue.", ".")], meas=m,
                                      done="Done: rating checked")
            self._pause(job, qa, out, again, {"measurement": m, "step": "load", "load": on, "again": True, "recipeStep": i, **said}, rearm=False)
            with self.lock:
                _, more, first = self._load_reach(job, i, on)
                job.load_named = self._named_load(job, on, more, first, job.load_named)
                self._log("job", f"{where}: the {W.ohms(on)} load on now runs it too, which the stop that connected it didn't "
                                 "name: asked for again.", job=job.id)
        if carried:
            # the step taken up before changed the bench, and the one whose ask puts it back doesn't come next: asked now
            gone = "couldn't run" if (job.pass_index, owed["step"]) in job.couldnt else "doesn't run next"
            with self.lock:
                self._log("job", f"Step {owed['step'] + 1}'s instruction (“{self._flat(owed['ask'])}”) is shown before step {i + 1}, {st['name']}: "
                                 f"it undoes what step {owed['after'] + 1} changed on the bench, and step {owed['step'] + 1} {gone}.",
                          job=job.id)
            job.answer, job.owed = None, None        # shown (a cancel at it ends the run with nothing more owed)
            parts = self._ask_parts(owed["ask"], None, m, job.recipe["steps"][owed["step"]],
                                    prev=job.recipe["steps"][owed["after"]],
                                    prev_page=self._step_page(job, job.recipe["steps"][owed["after"]])[0])
            self._pause(job, qa, out, self._ask_text(owed["ask"], parts), {"measurement": m, "step": "prompt", "note": None,
                                                                           "recipeStep": i, "undoes": owed["after"], **parts},
                        rearm=False)
            owed = None
        ask_shown = False
        if rewire:
            rewire = self._rewire_patch(job, st)       # as the page stands now, after the stops before
        if rewire:
            # the step sets the wiring it needs: the outputs off, what changes said, and its own instruction with it;
            # Continue is the person's word that it is wired so (as for a load swap), and the wiring is set only then
            with self.lock:
                was_s = copy.deepcopy(self.settings)
                now_s = ST.validate_patch(was_s, rewire)
            # one stop, as ever: the step's own instruction first, then the wiring it changes. The drawing is the bench
            # as this Continue leaves it: the step's own settings on the new wiring (a Noise & hum step whose input is
            # shorted or terminated: that input, the outputs off it)
            step_s = self._step_page(job, st)[0]
            try:
                step_s = ST.validate_patch(step_s, rewire)
            except ST.SettingsError:
                step_s = now_s
            g = step_s.get("noise") or {}
            quiet = {"noise": {"input": g["input"], "ohms": g.get("inputOhms")}} \
                if m == "noise" and g.get("input") in ("Shorted", "Terminated") else None
            if i == 0 and ask:
                job.setup_shown = True
            old = self.hookup_lines_of(was_s)
            changed = self._hookup_changed_words(was_s, now_s)
            # the bench before this Continue: the inputs shorted where the step before left them so
            drawn_from = None
            prev_st = job.recipe["steps"][i - 1] if i > 0 else None
            if ask and st.get("askAfterPrevious") and prev_st is not None and prev_st.get("meas") == "noise":
                pg = self._step_page(job, prev_st)[0].get("noise") or {}
                if pg.get("input") in ("Shorted", "Terminated"):
                    drawn_from = {"noise": {"input": pg["input"], "ohms": pg.get("inputOhms")}}
            lines = [x.strip() for x in str(ask or "").split("\n") if x.strip()]
            head_own = lines[0][:-1].strip() if len(lines) > 1 and lines[0].endswith(":") else None
            if head_own:
                lines = lines[1:]
            new_lines = [x for x in self.hookup_lines_of(now_s) if x not in old]
            if lines:
                steps_all = lines + [f"Change the wiring for this step: {changed}."] + new_lines
                head = head_own or "what the sequence asks, then the wiring for this step"
            else:
                steps_all, head = new_lines, f"change the wiring for this step: {changed}"
            done = ("Done: rewired, inputs " + ("shorted" if quiet["noise"]["input"] == "Shorted" else "terminated")
                    if quiet else "Done: rewired")
            said = self._bench_prompt(head, steps_all, meas=m, settings=step_s, step=step_s,
                                      drawing=self._drawing_moved(was_s, step_s if quiet else now_s, quiet, was_bench=drawn_from),
                                      done=done)
            if lines and head_own:
                said["ownHead"] = True
            text = self._spoken(said)
            self._pause(job, qa, out, text, {"measurement": m, "step": "wiring", "recipeStep": i, **said}, rearm=False)
            ask_shown = bool(ask)
            with self.lock:
                held = self.hookup is not None and self.hookup["key"] == self._hookup_key()
                try:
                    with self._set_by(job, i, st):
                        self.patch_settings(rewire)
                except ApiError as e:
                    raise E.MeasureError(f"{where}: {e}") from None
                out = ST.wiring(self.settings["path"])["out"]
                by = getattr(job, "continued_by", "the window")
                changed = self._hookup_changed_words(was_s, self.settings)
                if held:
                    # Continue was the person's word that it is wired so: the hookup they confirmed, with that changed
                    self.hookup = {"key": self._hookup_key(), "at": _now(), "by": f"{by} (the wiring changed for step {i + 1}, "
                                                                                  f"in {job.recipe['name']})"}
                    job.hookup_key = self.hookup["key"]
                    self._log("hookup", f"Wiring changed during {job.recipe['name']}, for step {i + 1} ({changed}): confirmed by "
                                        f"Continue ({by})", job=job.id)
                else:                                  # nothing confirmed to carry over: none is made up
                    self._log("job", f"Wiring changed during {job.recipe['name']}, for step {i + 1} ({changed}), with no "
                                     "hookup confirmed.", job=job.id)
                self._save_settings()
        if off:
            # no load on the Project page, and the round before left one connected: this step measures into none (the one
            # actually on taken off: Output impedance's second load, where it left that, L2)
            said = self._bench_prompt(f"take the {W.ohms(on)} load off",
                                      [f"Take the {W.ohms(on)} load off each measured output.",
                                       "Leave the analyzer's inputs across the outputs, as the hookup has them."],
                                      meas=m, drawing=self.hookup_drawing_of(self.settings, {"load": 0.0}),
                                      done="Done: load taken off")
            self._pause(job, qa, out, self._spoken(said),
                        {"measurement": m, "step": "restore", "restore": "load", "load": 0.0, "recipeStep": i, **said}, rearm=False)
            job.bench_load, job.bench_by, job.load_named = 0.0, None, None
            with self.lock:
                # Continue carries a confirmation across this one change only: one that still holds for the page as it
                # stands, never one that lapsed at the stop (the attenuator changed meanwhile) or was never given
                # (docs/api.md: a confirmation lapses when the hookup changes) (the program's own way)
                held = self.hookup is not None and self.hookup["key"] == self._hookup_key()
                try:
                    # the rating stays into whatever load it was into (said, so it isn't worked out again from this change)
                    rl = self.settings["session"].get("ratedLoad", 0.0)
                    self._keep_load_rating(job)            # the rating of the load it takes off, as the page has it now
                    with self._set_by(job, i, st):
                        self.patch_settings({"session": {"load": 0.0, "loadWatts": 0.0, "ratedLoad": rl}})
                except ApiError as e:
                    raise E.MeasureError(f"{where}: {e}") from None
                by = getattr(job, "continued_by", "the window")
                if held:
                    self.hookup = {"key": self._hookup_key(), "at": _now(), "by": f"{by} (the {W.ohms(on)} load taken off, in {job.recipe['name']})"}
                    job.hookup_key = self.hookup["key"]
                    self._log("hookup", f"Load taken off during {job.recipe['name']}, for step {i + 1}, which measures into none as the "
                                        f"Project page names none: confirmed by Continue ({by})", job=job.id)
                else:                                  # nothing confirmed to carry over: none is made up
                    self._log("job", f"Load taken off during {job.recipe['name']}, for step {i + 1}, with no hookup confirmed.",
                              job=job.id)
                self._save_settings()
                stage = getattr(self, "_demo_stage", None)
                if stage is not None and self.settings["analyzer"]["demo"]:        # demo mode: the simulation takes its own off
                    if getattr(job, "demo_restore", None) is None:
                        job.demo_restore = (stage, now or None)
                    stage.load_ohm = None
        if swap:
            if self.settings["session"]["dut"] != "device":
                raise E.MeasureError(f"{where}: a load of {W.ohms(st['load'])} is for a device, and the Project page says none is connected.")
            # the load it goes in place of: the one actually on (L2), Output impedance's second load where that step left it
            # on; none connected, nothing to take off. That second load, of the value this step wants, may have been chosen
            # for that step's lower power only: asked for all the same, and said
            if on > 1e-9 and abs(on - st["load"]) <= 1e-9:
                instead = (f": the {W.ohms(on)} one " + ("put on for Output impedance" if job.bench_by == "zout" else "on now")
                           + " can stay if it is rated for that")
            else:
                instead = f", in place of the {W.ohms(on)} one" if on > 1e-9 else ""
            with self.lock:
                reach, named, first = self._load_reach(job, i, float(st["load"]))
            said = self._bench_prompt(f"connect the {W.ohms(st['load'])} load",
                                      [f"Connect the {W.ohms(st['load'])} load across each measured output{instead}.",
                                       "Keep the analyzer's inputs across the outputs."],
                                      meas=m, drawing=self.hookup_drawing_of(self.settings, {"load": float(st["load"])}),
                                      caution=[f"The load must be rated for {reach}."], done="Done: load connected")
            self._pause(job, qa, out, self._spoken(said),
                        {"measurement": m, "step": "load", "load": st["load"], "recipeStep": i, **said}, rearm=False)
            job.bench_load, job.bench_by = float(st["load"]), None
            with self.lock:                            # what it named: a step the plan later runs into it besides is asked for (N4)
                job.load_named = self._named_load(job, float(st["load"]), named, first)
            with self.lock:
                # as for a load taken off: only a confirmation that still holds is carried across the change
                held = self.hookup is not None and self.hookup["key"] == self._hookup_key()
                try:
                    # the rating is the load's own: the parts list's for this one, the Project page's for the load it named
                    # with one as the run began (the smaller where both give one), or not given (never the last load's)
                    # and the device's rating reads as the Project page states it, into the load it named (LV.with_load):
                    # a level taken from a rating in watts is that power into the load connected now; with none named,
                    # into none (-1): this load never stands in for it
                    rl = LV.with_load(self.settings, st["load"])["session"].get("ratedLoad", 0.0)
                    self._keep_load_rating(job)            # the rating of the load it takes off, as the page has it now
                    with self._set_by(job, i, st):
                        start = job.checked[1]["session"] if job.checked else None     # the page as the run began
                        self.patch_settings({"session": {"load": st["load"], "loadWatts": self._step_load_rating(st["load"], start, job.load_ratings), "ratedLoad": rl}})
                except ApiError as e:
                    raise E.MeasureError(f"{where}: {e}") from None
                by = getattr(job, "continued_by", "the window")
                if held:
                    # Continue was the person's word that the load is on: the hookup they confirmed, with that one line changed
                    self.hookup = {"key": self._hookup_key(), "at": _now(), "by": f"{by} (the {W.ohms(st['load'])} load connected, in {job.recipe['name']})"}
                    job.hookup_key = self.hookup["key"]
                    self._log("hookup", f"Load changed to {W.ohms(st['load'])} during {job.recipe['name']}: confirmed by Continue ({by})", job=job.id)
                else:                                  # nothing confirmed to carry over: none is made up
                    self._log("job", f"Load changed to {W.ohms(st['load'])} during {job.recipe['name']}, with no hookup confirmed.",
                              job=job.id)
                self._save_settings()
                stage = getattr(self, "_demo_stage", None)
                if stage is not None and self.settings["analyzer"]["demo"]:        # demo mode: the simulation swaps its own
                    if getattr(job, "demo_restore", None) is None:
                        job.demo_restore = (stage, now or None)
                    stage.load_ohm = st["load"]
        if unpaired:
            before = i - 1
            if before in job.refer and job.in_series() and job.pass_index != job.once_in.get(before):
                why = (f"step {i} wasn't recorded again in this round (round {job.once_in.get(before, 0) + 1}'s recording is "
                       "referred to this round's level)")
            else:
                why = "that step didn't run just before it"
            with self.lock:
                self._log("job", f"{where}: its instruction (“{self._flat(st['ask'])}”) wasn't shown: it undoes what step {i} changed on the bench, "
                                 f"and {why}.", job=job.id)
        if setup_again:
            with self.lock:
                self._log("job", f"{where}: its instruction (“{self._flat(st['ask'])}”) is the sequence's setup, shown in the first round only.", job=job.id)
        if ((ask and not ask_shown) or st["note"]) and not hold:
            if i == 0 and ask:
                job.setup_shown = True
            steps_all = job.recipe["steps"]
            prev_st = steps_all[i - 1] if i > 0 else None
            parts = self._ask_parts("" if ask_shown else ask, st["note"] or None, m, st,
                                    self._step_page(job, st)[0] if ask and not ask_shown else None, prev_st,
                                    prev_page=self._step_page(job, prev_st)[0] if prev_st is not None and ask and not ask_shown else None)
            text = "" if ask_shown else self._ask_text(ask, parts)  # (shown with the wiring it changes)
            if st["note"]:
                text = (text + " " if text else "") + self._note_words(st["note"])
            self._ask(job, qa, out, text, {"measurement": m, "step": "prompt", "note": st["note"] or None, "recipeStep": i,
                                   "noteRequired": bool(st.get("noteRequired")), **parts}, st["note"])
        # what this step's ask changed on the bench, where the recipe's next step's ask puts it back: owed from now on
        # (not where its own ask wasn't shown: the recipe's setup again, or an undo of a step that didn't run just before)
        steps = job.recipe["steps"]
        nxt = steps[i + 1] if i + 1 < len(steps) else None
        job.owed = ({"step": i + 1, "after": i, "ask": nxt["ask"]}
                    if nxt is not None and nxt.get("askAfterPrevious") and nxt.get("ask") and not (st["ask"] and not ask) else None)
        # [design 12.3, 12.5]: a DAC's hookup key holds the format family, so the first step of a round in the other
        # family (a run once for each format of a list with PCM and DSD entries) stops first, nothing of that family
        # played, with that family's checks; Continue is the person's word that they hold, as for a wiring change, and
        # the confirmed hookup is carried over to that family once its settings are set (never one that wasn't confirmed)
        family = None
        need, _ = self._step_page(job, st)
        with self.lock:
            hk = (self.hookup or {}).get("key")
            if hk is not None and hk == self._hookup_key() and self._dac_family_apart(hk, need):
                family = (self.hookup_key_of(need), self._dac_hookup_parts(need)["family"])
                lines = self._dac_hookup_lines(need)
        if family is not None:
            said = self._bench_prompt(f"check the DAC hookup in {family[1]}: nothing plays until it is confirmed", lines,
                                      meas=m, drawing=self.hookup_drawing_of(need), settings=need,
                                      done=f"Done: checked in {family[1]}")
            self._pause(job, qa, out, f"The next step plays in {family[1]}, and the DAC hookup in {family[1]} is not "
                                      f"confirmed: check it at the bench before anything plays. " + " ".join(lines)
                        + " Then Continue.",
                        {"measurement": m, "step": "hookup", "dac": True, "checks": lines, "recipeStep": i, **said}, rearm=False)
        with self.lock:
            try:
                with self._set_by(job, i, st):         # the page says the recipe set them, and Undo doesn't step back through them
                    # the project's noise limit means what the page graded by when it was set: a level (dBV) or an S/N
                    # floor (dB), as the project keeps it (_noise_limit_as), across runs and a grade switched since
                    self._noise_limit_as(save=True)
                    reset = RC.defaults_patch(m) if st.get("base") == "defaults" else {}
                    if st["preset"]:
                        if reset:                      # the defaults first, then the saved setup, then the step's own
                            self.patch_settings(reset)
                            reset = {}
                        self.apply_preset(m, st["preset"])
                    # a level the generator plays within 0.1 dB above the ceiling plays at it (decision W-07), and the run
                    # says so (R12); a top the analyzer's inputs set, below what the recipe would allow, is said too (R11)
                    held: List[dict] = []
                    tops = self._input_tops(st, self.settings)
                    # a step that sets its own level plays it alone, flat, from the analyzer (RC.alone), but for what its
                    # saved setup sets
                    keep = ((self.store.presets().get(m) or {}).get(st["preset"]) or {}).get("settings") or {} if st["preset"] else {}
                    patch = _held_to_ceiling(RC.step_patch(st, self.settings, self._step_prior(job), set(keep)), held)
                    if reset:                          # the defaults under the step's own settings, as one change
                        patch = dict(patch, **{m: dict(reset[m], **patch.get(m, {}))})
                    if RC.takes_limit(st):
                        patch = dict(patch, limits={m: st["limit"], "on": True})
                    if patch:
                        self.patch_settings(patch)
                        self._save_settings()
                    if family is not None and self.hookup is None and self._hookup_key() == family[0]:
                        by = getattr(job, "continued_by", "the window")
                        self.hookup = {"key": family[0], "at": _now(),
                                       "by": f"{by} (the DAC hookup in {family[1]}, for step {i + 1}, in {job.recipe['name']})"}
                        job.hookup_key = family[0]
                        self._log("hookup", f"DAC hookup in {family[1]} during {job.recipe['name']}, for step {i + 1}: "
                                            f"confirmed by Continue ({by})", job=job.id)
                    # set by this step (its own limit, or its saved setup's, the value changed): set as the step grades
                    level = self._noise_limit_as(retag=m == "noise" and RC.takes_limit(st), save=True)
                    # a step that grades by the other quantity and sets no limit of its own has none, never one read as
                    # the other quantity (whatever grade a step before, in this run or an earlier one, left the page at)
                    job.limit_unfit = (m == "noise" and st["limit"] is None
                                       and level != (self.settings["noise"].get("grade") == "Level"))
                    job.set_edits = set()              # set up: what is changed by hand from here is said as such (N1)
                    why = self._set_up_otherwise(job, i, st)
                    if why:                            # changed while it waited at its own stops: never other than checked
                        raise E.MeasureError(f"{where}: {why} Nothing played for it.")
                    if held:
                        job.step_meta["heldToCeiling"] = held
                    top = next((t for t in tops if ST.SCHEMA[t["group"]][t["key"]].relevant is None
                                or ST.SCHEMA[t["group"]][t["key"]].relevant(self.settings[t["group"]])), None)
                    if top:                            # only the one the step plays by (toW while the drive is in watts)
                        job.step_meta["inputTop"] = top
                self._need_tone_ok(m)
            except (ApiError, RC.RecipeError) as e:
                if isinstance(e, ApiError) and e.code == "hookup_not_confirmed":   # the API's wording names routes: this is read in the window
                    raise _HookupLost(f"{where}: the hookup isn't confirmed (it was withdrawn, or the wiring or what's connected "
                                      "changed), so nothing more was played. Confirm the hookup, then run the sequence again.") from None
                raise E.MeasureError(f"{where}: {e}") from None
            self._bump()
            later = hold and E.finds_its_level(m, self.settings)
        if hold:
            info = {"measurement": m, "step": "prompt", "note": st["note"], "recipeStep": i,
                    "noteRequired": bool(st.get("noteRequired")), **self._ask_parts("", st["note"], m, st)}
            if later:                                  # asked by the measurement once its level is found (Ctx.ready)
                job.note_due = {"text": self._note_words(st["note"]), "info": info, "note": st["note"]}
            else:                                      # no level of its own to find first: asked now, as ever (the run
                # checks the page again after it, as it takes its copy: _set_up_otherwise)
                self._ask(job, qa, out, self._note_words(st["note"]), info, st["note"])

    def _set_up_otherwise(self, job: Job, i: int, st: dict) -> Optional[str]:
        """Why the recipe's step `i` of the round now running, its settings set, would play otherwise than the check
        before the run worked it out, as the page stands now (the lock held), or None: a level token with no effect there
        (F1), or anything it plays changed (_plays_otherwise, N1). Asked once its settings are set, and again under the
        lock the run takes its copy of the page in, after every stop asked for the step (its note, in a round after the
        first, comes after its settings are set) and with no change through the API able to land between (the follow-up
        pass, N1)."""
        return self._tokens_idle(job, i, self.settings) or self._plays_otherwise(job, i, st, self.settings)

    def _rewire_patch(self, job: Job, st: dict) -> Optional[dict]:
        """The wiring a recipe's step sets (its settings' path, worked out against the page as it stands) where the
        hookup it needs is another than the one the page needs now, or None: none set, the same hookup, or a path that
        doesn't fit (the step's own setup says why)."""
        own = (st.get("settings") or {}).get("path")
        # a step that turns cross-correlation on or off sets the wiring it needs too: the splitter in or out
        mg = (st.get("settings") or {}).get(st.get("meas")) if st.get("meas") in ("thd", "noise") else None
        xc = {k: mg[k] for k in ("avg", "avgType") if isinstance(mg, dict) and k in mg}
        if (not isinstance(own, dict) or not own) and not xc:
            return None
        with self.lock:
            try:
                pp = (RC.step_patch({"meas": st["meas"], "settings": {"path": own}}, self.settings, self._recipe_prior(job)).get("path")
                      if isinstance(own, dict) and own else None)
                patch = dict({"path": pp} if pp else {}, **({st["meas"]: xc} if xc else {}))
                now = ST.validate_patch(self.settings, patch) if patch else None
            except (RC.RecipeError, ST.SettingsError):
                return None
            return patch if now is not None and self.hookup_key_of(now) != self._hookup_key() else None

    @_either
    def _rewire_words(cls, was: dict, now: dict) -> str:
        """What the stop before a recipe's step that sets the wiring it needs says: what changes between the hookups the
        page needs as it stands (`was`) and as the step sets it (`now`), then each check of the new hookup the old one
        doesn't have (hookup_lines_of): "Change the wiring for this step: the channels, from both to left. OUT L+ and OUT
        L- go to the device's balanced input (…)." The stop adds the step's own instruction and "Then Continue."."""
        old = cls.hookup_lines_of(was)
        return " ".join([f"Change the wiring for this step: {cls._hookup_changed_words(was, now)}."]
                        + [x for x in cls.hookup_lines_of(now) if x not in old])

    def _bench_prompt(self, head: str, steps: List[str], meas: Optional[str] = None, reads: Optional[str] = None,
                      drawing: Optional[Dict[str, Any]] = None, share: Optional[float] = None,
                      seconds: Optional[float] = None, settings: Optional[dict] = None,
                      caution: Optional[List[str]] = None, notes: Optional[List[str]] = None,
                      done: Optional[str] = None, step: Optional[dict] = None) -> Dict[str, Any]:
        """What a prompt shows besides its words (text, kept for the API, the command line and the log): a head line,
        what must be known before anything is done (caution: a rating, a warning, why it is asked again), the things to
        do in order, one to a line (steps), what else its words said (notes), what is read next (reads) and about how
        long (next: the measurement and its share of the run, for the window's own estimate, or seconds where they are
        known; never for a DAC run, whose estimate the window doesn't make; with `step`, the settings the window
        estimates it from: a recipe step's own, which the page doesn't hold yet), the drawing of the bench to reach, and its
        Continue named for what was done (done: "Done: load swapped")."""
        out: Dict[str, Any] = {"head": head, "steps": [x for x in steps if x]}
        if caution:
            out["caution"] = [x for x in caution if x]
        if notes:
            out["notes"] = [x for x in notes if x]
        if done:
            out["continueLabel"] = done
        if reads is None and meas:
            reads = ST.TITLES.get(meas, meas)
        if reads:
            out["reads"] = reads
        if seconds is not None:
            out["next"] = {"seconds": float(seconds)}
        elif meas and not self._dac_run(meas, settings or self.settings):
            out["next"] = {"meas": meas, "share": float(share or 1.0)}
            if step is not None and isinstance(step.get(meas), dict):
                # the settings of the step about to run (a recipe's, not yet on the page), for the window's estimate
                out["next"]["settings"] = {meas: copy.deepcopy(step[meas]), "path": copy.deepcopy(step["path"]),
                                           "analyzer": {"settle": (step.get("analyzer") or {}).get("settle")}}
        if drawing:
            out["drawing"] = drawing
        return out

    @_either
    def _drawing_moved(cls, was: dict, now: dict, bench: Optional[Dict[str, Any]] = None,
                       was_bench: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """The hookup the settings `now` need, drawn (with `bench`: the change the stop asks for), with what differs
        from the bench as it is before the stop (`was`'s hookup, with `was_bench`: the leads at the inputs crossed)
        marked changed: a lead that wasn't there (or not with that mark), a box whose words moved."""
        old, new = cls.hookup_drawing_of(was, was_bench), cls.hookup_drawing_of(now, bench)
        before = {(x["from"], x["to"], x["mark"]) for x in old["leads"]}
        for x in new["leads"]:
            if (x["from"], x["to"], x["mark"]) not in before:
                x["changed"] = True
        subs = {b["id"]: (b["title"], b["sub"]) for b in old["blocks"]}
        for b in new["blocks"]:
            if b["id"] in subs and subs[b["id"]] != (b["title"], b["sub"]):
                b["changed"] = True
        return new

    SWAP_DONE = {"swap": "Done: cables swapped", "swapBack": "Done: cables put back"}

    def _ask_text(self, ask: str, parts: Dict[str, Any]) -> str:
        """An instruction's words in one line: as written, or, where its steps are made from the drawing's pins (a
        swap), the banner's own words in its order (the recipe's words, then the steps)."""
        parts.pop("made", None)
        return self._spoken(parts)

    def _ask_parts(self, ask: str, note: Optional[str], m: str, st: Optional[dict], page: Optional[dict] = None,
                   prev: Optional[dict] = None, prev_page: Optional[dict] = None) -> Dict[str, Any]:
        """A recipe's instruction as a prompt shows it: its lines as the steps (a first line ending in a colon is the
        head), the reading to type last, and the bench it asks for, drawn where the program knows it: a step's bench
        ("swap": the leads at the analyzer's inputs crossed left for right; "swapBack": put back), whose steps are then
        made from the drawing's own pins and the instruction's words kept beside them; an instruction before a Noise &
        hum step whose input is shorted or terminated (`page`: the settings the step runs with), drawn as that reading
        has it; and one that undoes such a step (`prev`, the step before, and `prev_page`, the settings it ran with: an
        input it took from the page as much as one of its own), the hookup again. A stop with no instruction (a reading
        to note alone) draws nothing. Where the steps are made from the pins, the instruction's own words come first,
        above them, in their order (`made` is then true)."""
        lines = [x.strip() for x in str(ask or "").split("\n") if x.strip()]
        head = None
        if len(lines) > 1 and lines[0].endswith(":"):
            head, lines = lines[0][:-1].strip(), lines[1:]
        bench = (st or {}).get("bench") if lines else None
        drawing, caution, done, made = None, None, None, False
        s = page or self.settings
        if bench in ("swap", "swapBack"):
            straight, crossed = self.hookup_drawing_of(s), self.hookup_drawing_of(s, {"swap": True})
            before, after = (straight, crossed) if bench == "swap" else (crossed, straight)
            moved = HD.moves(before, after, "the")
            if moved:                                  # the steps from the pins themselves; the words kept above them
                caution, lines, made = lines, moved, True
            for x in after["leads"]:
                x["changed"] = x["to"].startswith("IN ")
            drawing, done = after, self.SWAP_DONE[bench]
            head = head or ("swap the cables at the analyzer's inputs, left for right" if bench == "swap"
                            else "put the cables back at the analyzer's inputs")
        elif lines and m == "noise" and ((s.get("noise") or {}).get("input") in ("Shorted", "Terminated")):
            drawing = self.hookup_drawings_of(s).get("noise")
            done = "Done: inputs " + ("shorted" if s["noise"]["input"] == "Shorted" else "terminated")
        elif lines and (st or {}).get("askAfterPrevious") and prev and prev.get("meas") == "noise" and \
                (((prev_page or prev.get("settings") or {}).get("noise") or {}).get("input") in ("Shorted", "Terminated")):
            drawing = self.hookup_drawing_of(s)
            for x in drawing["leads"]:
                x["changed"] = x["from"].startswith("OUT ")
            done = "Done: connected again"
        if note:
            lines.append(f"Type {note[0].lower() + note[1:]} to keep with the run.")
        own_head = head is not None
        if head is None:
            head = "a reading to note for this step" if note and len(lines) == 1 else "what the sequence asks at the bench"
        out = self._bench_prompt(head, lines, meas=m, drawing=drawing, caution=caution, done=done, settings=page, step=page)
        if made:
            out["made"] = True
        if own_head:
            out["ownHead"] = True                      # (said as written, its colon kept, in the one-line words)
        return out

    @staticmethod
    def _marked(drawing: Dict[str, Any]) -> Dict[str, Any]:
        """A drawing with the leads from the analyzer's outputs marked changed: what the series resistors and the
        common-mode link sat on, put back as the hookup has them (the leads to the inputs were never moved)."""
        for x in drawing.get("leads") or []:
            x["changed"] = x["from"].startswith("OUT ")
        return drawing

    # the heads a stop has where the recipe gave no heading of its own
    HEADS_IN_PLACE = ("what the sequence asks at the bench", "a reading to note for this step",
                      "what the sequence asks, then the wiring for this step")

    @staticmethod
    def _spoken(said: Dict[str, Any]) -> str:
        """A stop's banner flattened once into its one line (the API's `text`, the command line's and the log's): its
        head (the recipe's heading, where it gave one), what to know first, each thing to do, what else it says, what
        is done once Continue is pressed or the choices it offers, and what it reads next; each part once, in the
        banner's order."""
        def sentence(x: str) -> str:
            x = str(x).strip()
            return x if x.endswith((".", ":", "?", "!")) else x + "."
        head = str(said.get("head") or "").strip()
        # (a head that only stands in for a heading the recipe didn't give says nothing the steps don't)
        if head and head not in Controller.HEADS_IN_PLACE:      # (the recipe's own heading as it wrote it, with its colon)
            bits = [(head + ":") if said.get("ownHead") else sentence(head[:1].upper() + head[1:])]
        else:
            bits = []
        bits += [sentence(x) for x in list(said.get("caution") or []) + list(said.get("steps") or [])
                 + list(said.get("notes") or []) if x]
        if said.get("after"):
            bits.append(f"Once you press {said.get('continueLabel') or 'Continue'}:")
            bits += [sentence(x) for x in said["after"]]
        elif said.get("choices"):
            bits.append("Then choose: " + " or ".join(str(c["label"]) for c in said["choices"]) + ".")
        if said.get("reads"):
            bits.append("Then it reads: " + sentence(said["reads"]))
        return " ".join(bits)

    @staticmethod
    def _flat(text: str) -> str:
        """A recipe's instruction as one line (the API's, the command line's and the log's words)."""
        return " ".join(x.strip() for x in str(text or "").split("\n") if x.strip())

    @staticmethod
    def _note_words(note: str) -> str:
        """The words asking for a step's note ("Type mains volts to keep with the run, then Continue.")."""
        return f"Type {note[0].lower() + note[1:]} to keep with the run, then Continue."

    def _ask(self, job: Job, qa, out: str, text: str, info: dict, note: Optional[str], rearm: bool = False) -> None:
        """A recipe step's prompt: wait for the person at the bench, keeping what they typed for the step's `note`."""
        job.answer = None
        self._pause(job, qa, out, text, info, rearm=rearm)
        if note and job.answer:
            with self.lock:
                job.answers[note] = job.answer

    @staticmethod
    def _setup_ask(job: Job) -> Optional[str]:
        """A run at every level's setup instruction (R3's second pass, (b)): the recipe's first step's ask (connect the stage
        as it will be used, let it warm up), shown once, in the first round. Not where the second step's ask undoes it
        (askAfterPrevious): that ask is a change to the bench, put back right after, so it is asked wherever the first
        step runs. None outside a series, or where the first step asks nothing."""
        steps = job.recipe["steps"] if job.in_series() else []
        first = (steps[0].get("ask") or "") if steps else ""
        if not first or (len(steps) > 1 and steps[1].get("askAfterPrevious") and steps[1].get("ask")):
            return None
        return first

    @staticmethod
    def _input_tops(st: dict, s: dict) -> List[dict]:
        """A step's levels worked out from {"inputMax": true, ...} where the analyzer's inputs set them, below any cap the
        recipe gives (its `rated`), as the project `s` stands: [{group, key, label, unit, value, volts, watts, loadOhms,
        extDb, sweep, peakV}] (watts None with no load; sweep: a sweep's top), for the run to say what capped it (round
        three, R11). One the recipe's cap or the setting's own most set, or that can't be worked out (the step's own setup
        says why), isn't among them."""
        out: List[dict] = []
        for g, kv in (st.get("settings") or {}).items():
            for k, v in kv.items() if isinstance(kv, dict) else ():
                if not (isinstance(v, dict) and "inputMax" in v):
                    continue
                unit = LV.setting_unit(g, k)
                try:
                    x, by = RC.input_max_set(v, s, unit, RC.setting_label(g, k))
                except RC.RecipeError:
                    continue
                if by != "input" or unit not in ("V", "W"):
                    continue
                load = E.load_ohms(s)
                volts = math.sqrt(x * load) if unit == "W" else x
                watts = x if unit == "W" else (x * x / load if load > 0 else None)
                out.append({"group": g, "key": k, "label": RC.setting_label(g, k), "unit": unit, "value": x, "volts": volts,
                            "watts": watts, "loadOhms": load or None, "extDb": max(E.ext_db(s)), "sweep": k in ("toV", "toW"),
                            "peakV": E.INPUT_PEAK_LIMIT_V})
        return out

    @contextlib.contextmanager
    def _set_by(self, job: Job, i: int, st: dict):
        """While a recipe's step sets the settings (the lock held): patch_settings marks what it sets as the recipe's."""
        self._set_seq += 1
        self._setting_for = {"recipe": job.recipe["id"], "name": job.recipe["name"], "step": i + 1, "stepName": st["name"],
                             "job": job.id, "seq": self._set_seq}
        try:
            yield
        finally:
            self._setting_for = None

    def _dac_plan_now(self, s: dict) -> Dict[str, Any]:
        """{meas: dacsource.plan_summary} for the converter runs whose plan the window shows, under settings s, kept while
        the settings it reads stay the same (the state is asked for often; the plan only changes with them)."""
        from . import dacsource as DS
        key = json.dumps([s.get(g) for g in ("dac",) + DS.PLANNED], sort_keys=True, default=str)
        hit = getattr(self, "_dac_plan_kept", None)
        if hit is None or hit[0] != key:
            out = {}
            for m in DS.PLANNED:
                try:
                    out[m] = DS.plan_summary(m, s)
                except Exception as e:                 # noqa: BLE001  (settings it can't plan from: said, never a broken state)
                    out[m] = {"refused": str(e)}
            hit = self._dac_plan_kept = (key, out)
        return copy.deepcopy(hit[1])

    def _l1_of(self, s: dict) -> Optional[float]:
        """L1 (dBFS) from the project's last DAC check for the device and format of settings s, or None: none made, or L1
        only a bound [design 9.1]. A level re L1 then stands on 0 dBFS, as the DAC's runs take it (recipes.from_l1)."""
        with self.lock:
            levels = self._dac_levels(s)
        return (levels or {}).get("l1Dbfs")

    def _step_prior(self, job: Job, upto: Optional[int] = None) -> dict:
        """_recipe_prior, and L1 for a level re L1 (recipes.from_l1): the project's last DAC check for the device and
        format the step plays, looked up as the step is worked out (a DAC check earlier in the run counts)."""
        return dict(self._recipe_prior(job, upto), l1Dbfs=self._l1_of)

    def _recipe_prior(self, job: Job, upto: Optional[int] = None) -> dict:
        """What the job's earlier steps measured, for a later step's settings (recipes.resolve): the device's gain at the
        last Level & distortion step (gainDb: dB, the mean of the channels played; gainTopDb: the channel with more,
        which a level set at the output is reached by). In a run at every level, the last one of any round: a Level &
        distortion step that doesn't follow the level runs in the first round only. `upto`: as round `upto` had it (its
        own last one, else one of a round before it), for a step referred to that round's level after the rounds. A last
        one whose input clipped gives none (gainClipped: True): a clipped tone reads less than the device gave, so its
        gain is only a lower bound, and a level worked out from it would come out louder than meant."""
        out: dict = {}
        rows = job.results if upto is None else [r for r in job.results if int(r.get("pass", 0)) <= upto]
        for r in reversed(rows):
            if r.get("measurement") == "thd" and r.get("runId"):
                try:
                    res = self.run_record(r["runId"])["results"]
                    if res.get("overloaded") is True:
                        out["gainClipped"] = True
                        break
                    played = E.graded_channels("thd", res)     # an input the generator didn't play into reads no gain
                    gains = [ch["gain"] for c, ch in (res.get("channels") or {}).items() if c in played and ch and ch.get("gain") is not None]
                    if gains:
                        out["gainDb"] = sum(gains) / len(gains)
                        out["gainTopDb"] = max(gains)
                except Exception:
                    pass
                break
        return out

    def _refer_step(self, job: Job, pi: int, i: int, rstep: dict, upto: Optional[int] = None) -> Optional[dict]:
        """A step recorded once in a run at every level and referred to each round's level (job.refer; R3's second pass,
        (a)): for round `pi`, other than the one that recorded it, a run of that same recording (each of its runs, for a
        nested sweep) analysed with this round's own analysis settings, worked out as the step's own setup would work
        them out (with the gain measured so far, `upto` as _recipe_prior takes it): the noise's SNR against this round's
        level. Nothing is asked and nothing plays. Its record says so (recipe.referred {round, run}, and a check: "The
        noise recorded in round 1 (run r0003), referred to this round's level"), and the page's analysis settings follow
        it, as a step's settings would. Returns the verdict of its last run (None: not graded, or nothing to refer:
        the recording was never made, and the round reads the step as run once); of a nested sweep, the verdict of a run
        that failed where one did."""
        m = rstep["meas"]
        recs = job.recorded.get(i)
        if not recs:
            with self.lock:
                job.unreferred.add((pi, i))
            return None
        r0 = int(recs[0]["round"])
        level = (job.passes[pi].get("levelText") or {}).get(job.every, "")
        where = f"Step {i + 1}, {rstep['name']}"
        with self.lock:
            # worked out into the step's own load, as its setup works it out (_recipe_step_setup): the load it names, else
            # the one its recording was made into, not the one the round connected last (a level in watts is a voltage
            # only into a load)
            base = self.settings
            if rstep.get("load") is not None:
                base = LV.with_load(self.settings, float(rstep["load"]))
            else:
                try:
                    rload = float(((self.session.run_record(recs[0]["run"]).get("settings") or {}).get("session") or {}).get("load") or 0.0)
                except KeyError:
                    rload = None                       # taken out of the project: said below
                if rload is not None and abs(rload - float(self.settings["session"].get("load") or 0.0)) > 1e-9:
                    base = LV.with_load(self.settings, rload)
            try:
                # as the step's own setup works it out: what its saved setup sets stays the saved setup's (the grade a
                # noise step's own limit grades by among them, as in the round that recorded it)
                keep = ((self.store.presets().get(m) or {}).get(rstep["preset"]) or {}).get("settings") or {} if rstep.get("preset") else {}
                patch = RC.step_patch(rstep, base, self._step_prior(job, upto), set(keep))
            except RC.RecipeError as e:
                raise E.MeasureError(f"{where}: {e}") from None
        own = {k: v for k, v in (patch.get(m) or {}).items() if k in ST.SCHEMA[m] and ST.SCHEMA[m][k].kind in ("analysis", "view")}
        worst: Optional[dict] = None
        for rec in recs:
            with self.lock:
                try:
                    record = self.session.run_record(rec["run"])
                    raw = self.session.raw(rec["run"])
                except KeyError:                       # taken out of the project (to the trash) since it was recorded
                    raise E.MeasureError(f"{where}: the recording made in round {r0 + 1} ({rec['run']}) is no longer in the "
                                         "project, so there is nothing to refer to this round's level.") from None
                try:                                   # the recording's settings, with this round's own analysis settings
                    snap = self._vp(copy.deepcopy(record["settings"]), {m: own}) if own else copy.deepcopy(record["settings"])
                except ST.SettingsError as e:
                    raise E.MeasureError(f"{where}: {e}") from None
                page = {k: snap[m][k] for k, f in ST.SCHEMA[m].items() if f.kind == "analysis" and self.settings[m].get(k) != snap[m].get(k)}
                if page:                               # the page says what the run on show was analysed with
                    with self._set_by(job, i, rstep):
                        self.patch_settings({m: page})
                    self._save_settings()
            ref = {"round": r0, "run": rec["run"]}
            twin = E.Raw(raw.meas, raw.fs, raw.arrays, dict(raw.meta, referred=dict(ref, meas=m)))
            results = E.ANALYSE[m](twin, snap)
            # a step marked marginal false is graded pass or fail only, in the rounds it is referred to too
            verdict = LM.grade(m, results, snap["limits"], snap.get("moreLimits"), marginal=rstep.get("marginal") is not False)
            if verdict is not None and (worst is None or worst["pass"] or not verdict["pass"]):
                worst = verdict                        # the last, unless an earlier level failed
            with self.lock:
                extra: Dict[str, Any] = {"analyzer": record.get("analyzer") or raw.meta.get("analyzer")}
                if rec.get("nest"):
                    extra["nest"] = dict(rec["nest"])
                extra["recipe"] = {"id": job.recipe["id"], "name": job.recipe["name"], "run": job.recipe_run, "step": i,
                                   "stepName": rstep["name"], "pass": pi, "level": level, "referred": dict(ref)}
                if rstep.get("marginal") is False:     # its grade is pass or fail only, wherever it is regraded
                    extra["recipe"]["marginal"] = False
                if pi != job.pass_index:              # referred to an earlier round after the rounds: that round's run
                    extra["recipe"]["run"] = next((e["id"] for e in job.entries if (e.get("series") or {}).get("index") == pi), job.recipe_run)
                if job.passes[pi].get("levels"):
                    extra["recipe"]["levels"] = dict(job.passes[pi].get("levelText") or {})
                if job.answers and pi == job.pass_index:
                    extra["answers"] = dict(job.answers)
                if E.load_ohms(snap):
                    extra["load"] = E.load_ohms(snap)
                info = self.session.add_run(m, snap, twin, results, verdict, extra)
                self.current[m] = info["id"]
                self._results[m] = E.ANALYSE[m](twin, self._analysis_settings(m, info["id"])) if self._analysis_differs(m, snap) else results
                job.run_ids.append(info["id"])
                label = (rec.get("nest") or {}).get("label")
                job.results.append({"measurement": m, "runId": info["id"],
                                    "summary": (label + ": " if label else "") + (results.get("summary") or ""),
                                    "verdict": verdict, "checks": results.get("checks", []), "step": i, "name": rstep["name"],
                                    "load": E.load_ohms(snap) or None, "answers": dict(job.answers) if pi == job.pass_index else {},
                                    "graded": rstep["limit"] is not False, "pass": pi, "level": level, "referred": dict(ref),
                                    **({"limitsOff": True} if rstep["limit"] is None and not (snap.get("limits") or {}).get("on") else {})})
                self._log("run", f"{ST.TITLES[m]}: {results.get('summary', '')}", run=info["id"],
                          verdict=None if verdict is None else verdict["pass"])
                self._log("job", f"Round {pi + 1} of {len(job.passes)}, at {level}: {where}: "
                                 + ("the noise recorded" if m == "noise" else "the recording made")
                                 + f" in round {r0 + 1} ({rec['run']}), referred to this round's level; nothing was asked or played.",
                          job=job.id)
                self._bump()
        return worst

    @staticmethod
    def _ungraded_why(m: str, results: Optional[dict], limits: Optional[dict], more: Optional[dict]) -> Optional[str]:
        """Why a run that was to be graded (limits on, and a limit of its own, a rule or a curve for this measurement)
        could not be: the analyzer's input clipped (Level & distortion, Noise & hum: engine.verdict and
        limits.grade_rules grade nothing of a clipped run) or no signal was found. None where it could be graded, or
        nothing was to grade it. A recipe step that stops on a fail stops on this too: a run that clipped the input or
        came back with no signal is no ground for playing the steps after it."""
        lim, more = limits or {}, more or {}
        if not lim.get("on") or not isinstance(results, dict):
            return None
        if lim.get(m) is None and not any(r.get("meas") == m for r in more.get("rules") or []) and not (more.get("curves") or {}).get(m):
            return None
        if m in ("thd", "noise") and results.get("overloaded") is True:
            return "the analyzer's input clipped"
        if results.get("noSignal"):
            return "no signal was found"
        return None

    def _stop_round(self, job: Job, pi: int, i: int, rstep: dict, why: Optional[str] = None) -> None:
        """A step failed its limit and the recipe says to stop there (the lock held): the rest of its round is skipped;
        a step run once that fails would fail in every round, so every round stops there (one referred to each round's
        level has a verdict of each round's own). `why` (_ungraded_why): the step couldn't be graded, and stops for
        that; its recording is the same for every round, so every round stops there, referred or not."""
        if why:
            job.note = (f"Stopped after step {i + 1}, {rstep['name']}: {why}, so it couldn't be graded, and the sequence says "
                        f"to stop at a step that fails.")
        else:
            job.note = f"Stopped after step {i + 1}, {rstep['name']}: it failed its limit, and the sequence says to stop there."
        job.stopped_passes.add(pi)                     # kept as stopped, the last round and a single run too
        job.stopped_at[pi] = i
        if job.in_series() and i in job.once_in and (why or i not in job.refer) and job.stop_once is None:
            job.stop_once = i                          # it doesn't follow the level: it would fail in every round, so every round stops there
            job.stop_why = why
        self._log("job", job.note, job=job.id)

    GAIN_HZ_OCTAVES = 1.0 / 12.0                     # a gain read this close in frequency is the one a step's probe will read

    @classmethod
    def _gain_so_far(cls, job: Job, load: float, hz: float) -> Optional[float]:
        """The device's gain as the job read it last into `load` ohms (0: none) at `hz` (within GAIN_HZ_OCTAVES), as a step's
        own probe there will read it (R3's second pass, (c)): the latest of the job's readings (job.gains: a probe's, the
        channel with more, whether or not the level it was read for could be reached; a Level & distortion step's own,
        where it set no level at the output), dB; None where the job has read none there (a gain into another load, or
        at another frequency, through coupling capacitors or an output transformer, isn't taken for it)."""
        if not hz or hz <= 0:
            return None
        for g in reversed(job.gains):
            if abs(g["load"] - float(load or 0.0)) < 1e-9 and abs(math.log2(g["hz"] / float(hz))) <= cls.GAIN_HZ_OCTAVES + 1e-12:
                return g["gain"]
        return None

    @staticmethod
    def _gain_read(m: str, raw: E.Raw, results: dict) -> Optional[dict]:
        """The gain a run read, for _gain_so_far: {hz, gain} (the frequency it was read at; dB, the channel with more), from
        its probe where its level was set at the device's output, else from a Level & distortion run's own reading at its
        tone; None where it read none. A run whose input clipped reads no gain of its own (a clipped tone reads less than
        the device gave: a lower bound, which would make a later level louder than meant); its probe, read on a range that
        didn't clip, still does."""
        d = results.get("drive") or raw.meta.get("drive")
        if isinstance(d, dict) and isinstance(d.get("gainDb"), dict) and d.get("probeHz"):
            gains = [float(g) for g in d["gainDb"].values() if g is not None]
            if gains:
                return {"hz": float(d["probeHz"]), "gain": max(gains)}
        if m == "thd" and raw.meta.get("tone") and raw.meta.get("f") and results.get("overloaded") is not True:
            played = E.graded_channels("thd", results)
            gains = [float(ch["gain"]) for c, ch in (results.get("channels") or {}).items() if c in played and ch and ch.get("gain") is not None]
            if gains:
                return {"hz": float(raw.meta["f"]), "gain": max(gains)}
        return None

    def _step_page(self, job: Job, st: dict) -> Tuple[dict, Optional[str]]:
        """The page as a recipe's step's setup will leave it, from the page as it stands (the lock not held): its load
        connected, or taken off, its saved setup or the app's defaults, then its settings, worked out with the gain
        measured so far. (the settings, None), or (the page so far, why the step can't be set up so)."""
        m = st["meas"]
        with self.lock:
            s = copy.deepcopy(self.settings)
            prior = self._step_prior(job)
            now = float(s["session"].get("load") or 0.0)
            if st["load"] is not None and abs(st["load"] - now) > 1e-9:
                s = LV.with_load(s, st["load"])
                s["session"]["loadWatts"] = self._step_load_rating(float(st["load"]), job.checked[1]["session"] if job.checked else None,
                                                                   job.load_ratings)
            elif st["load"] is None and st.get("noLoad") and now > 0:
                s["session"]["load"], s["session"]["loadWatts"] = 0.0, 0.0
            try:
                if st.get("base") == "defaults":
                    s = self._vp(s, RC.defaults_patch(m))
                keep: Any = ()
                if st.get("preset"):
                    kept = (self.store.presets().get(m) or {}).get(st["preset"])
                    if kept is None:
                        return s, f"no preset “{st['preset']}” for {ST.TITLES[m]}."
                    keep = set(kept.get("settings") or {})
                    for k, v in (kept.get("settings") or {}).items():   # as apply_preset puts it: what no longer fits is left out
                        if k in ST.SCHEMA[m]:
                            try:
                                s = self._vp(s, {m: {k: v}})
                            except ST.Refused384 as e:  # 384 kHz where it is not offered: refused, saying which case
                                return s, str(e)
                            except ST.SettingsError:
                                pass
                patch = _held_to_ceiling(RC.step_patch(st, s, prior, keep))
                if RC.takes_limit(st):
                    patch = dict(patch, limits={m: st["limit"], "on": True})
                s = self._vp(s, patch)
            except (ST.SettingsError, RC.RecipeError) as e:
                return s, str(e)
        return s, None

    def _tokens_idle(self, job: Job, i: int, page: dict) -> Optional[str]:
        """Why a recipe's step's level tokens (job.level_tokens) don't all take effect as the page `page` stands with the
        step set up, naming the step of this job that left what is in force (the settings' marks), or None (F1: it would
        play another step's level, never its own)."""
        def left(g: str, key: str) -> Optional[str]:
            with self.lock:
                by = self.recipe_set.get((g, key))
            if not by or by.get("job") != job.id or by.get("step") == i + 1:      # the page's own, or this step's (its saved setup)
                return None
            return f", as step {by['step']}, {by['stepName']}, left it"
        for g, kv in (job.level_tokens.get(i) or {}).items():
            for k, v in kv.items():
                if RC._holds_token(v):
                    why = self._token_idle(g, k, kv, page, lambda key, g=g: left(g, key), now=True)
                    if why:
                        return why
        return None

    @staticmethod
    def _plays_as(m: str, s: dict) -> Dict[str, Any]:
        """What a step of measurement `m` plays with the page set up for it (`s`): {"session.load": the load it plays
        into, ohms, 0 for none; "group.key": each of PLAYS_KEYS in force} (the follow-up pass, N1): the level and where
        it goes, the drive, extra levels (a stepped frequency sweep's Nested sweep levels, a level sweep's own list),
        the generator's shaping, Output impedance's side and second load."""
        out: Dict[str, Any] = {"session.load": E.load_ohms(s)}
        g = s.get(m) or {}
        fields = ST.SCHEMA.get(m) or {}
        for k in PLAYS_KEYS:
            f = fields.get(k)
            if f is None or f.kind != "run" or k not in g:
                continue
            if (k == "list" and m != "tvl") or (k == "nest" and m != "tvf"):
                continue                               # frequencies there, not levels
            if m == "zout" and k in ("load2", "openOk") and g.get("side") == "Input":
                continue                               # no second load on the input side
            if f.relevant is not None and not f.relevant(g):
                continue
            out[f"{m}.{k}"] = g[k]
        return out

    @staticmethod
    def _gain_keys(cst: dict, m: str) -> set:
        """The settings of a recipe's step (as written, `cst`) of its measurement worked out from the gain a step before
        it measures (fromGain, at any depth): not known before that step has run, so never compared with the check's."""
        def holds(v: Any) -> bool:
            if isinstance(v, dict):
                # (a level re L1 too: a DAC check earlier in the run finds the L1 it stands on)
                return "fromGain" in v or "fromL1" in v or any(holds(x) for x in v.values())
            if isinstance(v, list):
                return any(holds(x) for x in v)
            return False
        own = ((cst.get("settings") or {}).get(m) or {}) if isinstance(cst, dict) else {}
        return {k for k, v in own.items() if holds(v)} if isinstance(own, dict) else set()

    def _expected(self, job: Job, i: int) -> Optional[dict]:
        """What the check before the run worked out for the recipe's step `i` of the round now running (the lock held):
        {plays, by} (see Job.expect), or None where it worked out none. Worked out again, the same way, for the order the
        run now takes where that has changed (the steps after the last round regrouped, a step run once moved into the
        next round, a round stopped at a failed step, whose skipped steps leave nothing on the page), from what that
        check started from: the page as it stood then and the saved setups as it read them (job.checked,
        job.presets_seen), so a change made since, by hand or to a saved setup, is never taken into it."""
        plan = job.plan or [(0, k) for k in range(len(job.recipe["steps"]))]
        try:
            at = plan.index((job.pass_index, i))
        except ValueError:
            return job.expect.get((job.pass_index, i))
        if job.checked is None:
            return job.expect.get((job.pass_index, i))
        n = len(job.recipe["steps"])
        walk = tuple(x for g, x in enumerate(plan) if x not in job.moved_unfit
                     and not (g < at and x[0] in job.stopped_passes and x[1] > job.stopped_at.get(x[0], n)))
        if walk != job.expect_key:
            fresh: dict = {}
            try:
                self._recipe_unfit(job.checked[0], job.passes or [job.recipe], list(walk), job.checked[1], job.refer,
                                   job.once_in, presets=job.presets_seen, expect=fresh)
            except Exception:                          # noqa: BLE001  (what it worked out before stands, then)
                fresh = {}
            job.expect.update(fresh)
            job.expect_key = walk
        return job.expect.get((job.pass_index, i))

    def _plays_otherwise(self, job: Job, i: int, st: dict, page: dict) -> Optional[str]:
        """Why the recipe's step `i` of the round now running would play otherwise than the check before the run worked
        it out, with the page `page` set up for it (the page as the steps before it left it, with whatever was changed by
        hand since, and its saved setup as it stands now), or None (the lock held; the follow-up pass, N1): a level, the
        load, the drive, extra levels, the generator's shaping, a second load (_plays_as). Said with what changed and
        where (_otherwise_words). A setting worked out from the gain a step before measured is left out (the check
        couldn't know it)."""
        want = self._expected(job, i)
        if want is None:
            return None
        m = st["meas"]
        csteps = (job.checked[0].get("steps") or []) if job.checked else []
        cst = csteps[i] if i < len(csteps) else st
        skip = {f"{m}.{k}" for k in self._gain_keys(cst, m)}
        have = self._plays_as(m, page)
        order = {f"{m}.{k}": n for n, k in enumerate(PLAYS_KEYS)}
        for key in sorted(set(want["plays"]) | set(have), key=lambda x: -1 if x == "session.load" else order.get(x, len(order))):
            if key in skip:
                continue
            a, b = want["plays"].get(key, _ABSENT), have.get(key, _ABSENT)
            if a is _ABSENT and b is _ABSENT:
                continue
            if a is not _ABSENT and b is not _ABSENT:
                g, _, k = key.partition(".")
                if _same_value(a, b, LV.setting_unit(g, k) == "dBV"):
                    continue
            return self._otherwise_words(job, i, st, cst, key, a, b, (want.get("by") or {}).get(key))
        return None

    def _otherwise_words(self, job: Job, i: int, st: dict, cst: dict, key: str, then: Any, now: Any,
                         by: Optional[Tuple[int, int, str]]) -> str:
        """What _plays_otherwise found, in words (the lock held): what the step would play and what the check before the
        run worked out, then where the change came from: the page changed by hand after the step had set it up (job.
        set_edits: at its note, asked after that, or through the API before the run took its copy), the step's own setting
        worked out against the Project page as it stands now, its saved setup changed while the recipe ran, the page
        changed by hand while the recipe ran, or the steps run so far leaving the page otherwise than the check had them
        (a step that was to set it couldn't run)."""
        g, _, k = key.partition(".")
        load = key == "session.load"
        series = job.in_series()

        def said(v: Any) -> str:
            if load:
                return "no load" if float(v) <= 0 else f"the {W.ohms(float(v))} load"
            if isinstance(v, bool):
                return "on" if v else "off"
            if isinstance(v, (int, float)):
                unit = LV.setting_unit(g, k) or ST.SCHEMA[g][k].unit
                if unit in LV.UNITS:
                    return LV.fmt(float(v), unit)
                return W.ohms(float(v)) if unit == "Ω" else f"{float(v):.3g} {unit}".strip()
            return f"“{v}”" if v != "" else "empty"
        if load:
            what = f"It would play into {said(now)} here, where the check before the run worked out {said(then)}"
        else:
            head = f"{key} ({ST.SCHEMA[g][k].label})"
            if now is _ABSENT:
                what = f"{head} is not in force here, where the check before the run worked out {said(then)}"
            elif then is _ABSENT:
                what = f"{head} is {said(now)} here, where the check before the run had it not in force"
            else:
                what = f"{head} is {said(now)} here, where the check before the run worked out {said(then)}"
        title = ST.TITLES.get(g, g)
        own = ((cst.get("settings") or {}).get(g) or {}) if isinstance(cst, dict) else {}
        preset = st.get("preset") if g == st["meas"] else None
        was = (((job.presets_seen or {}).get(g) or {}).get(preset) or {}).get("settings") or {} if preset else {}
        is_ = ((self.store.presets().get(g) or {}).get(preset) or {}).get("settings") or {} if preset else {}
        if not load and job.set_edits is not None and (g, k) in job.set_edits:
            cause = f"it was changed on the {title} page while the sequence ran, after the step had set the page up"
        elif not load and isinstance(own, dict) and k in own:
            cause = "the step's own setting, worked out against the Project page as it stands now"
        elif not load and preset and (k in was or k in is_) and was.get(k, _ABSENT) != is_.get(k, _ABSENT):
            cause = f"the preset “{preset}” for {title} was changed while the sequence ran"
        elif (g, k) in job.page_edits:
            cause = f"it was changed on the {'Project' if g == 'session' else title} page while the sequence ran"
        else:
            mark = None if load else self.recipe_set.get((g, k))
            if mark and mark.get("job") == job.id and mark.get("step") != i + 1:
                cause = f"step {mark['step']}, {mark['stepName']}, left it so"
            elif by is not None:
                r0, i0, name = by
                cause = (f"the check had step {i0 + 1}, {name}, " + ("connect it" if load else "leave it so")
                         + (f" in round {r0 + 1}" if series and r0 != job.pass_index else ""))
                if (r0, i0) in job.couldnt:
                    cause += ", and that step couldn't run"
                elif r0 in job.stopped_passes and i0 > job.stopped_at.get(r0, i0):
                    cause += f", and round {r0 + 1} stopped before it"
            else:
                cause = "the page no longer stands as the run found it"
        return f"{what}: {cause}."

    def _wont_run(self, job: Job, i: int, st: dict) -> Optional[str]:
        """Why a recipe's step can't run as the bench will be for it (its load connected, or taken off), found before
        anything is asked for it in a round after the first (R3's second pass, (c): no bench change for nothing), else
        None: its settings as its setup will put them (worked out with the gain measured so far), the checks made before
        anything plays (the ceiling, the attenuator, the inputs' limit), and a level at the device's output worked out
        from the gain the job read last into that load at the frequency the step's own probe reads it (_gain_so_far), as
        that probe would find it (a sweep: its first step; a wave set in output volts: its peak to peak at the device),
        against the ceiling. With no gain read there yet, only the checks."""
        m = st["meas"]
        s, why = self._step_page(job, st)
        if why:
            return why
        if not E.needs_tone(m, s):
            return None
        if E.peak_level(m, s) > E.arm_dbv(m, s):
            return f"above the {E.arm_dbv(m, s):+.1f} dBV ceiling at the device."
        pad = E.pad_db(s)
        if pad and m != "maxout" and E.peak_level(m, s) > E.output_limit_dbv(s) + 1e-9:
            return (f"through the {pad:g} dB attenuator after the outputs the analyzer can give the device "
                    f"{E.output_limit_dbv(s):+.1f} dBV at most; this asks {E.peak_level(m, s):+.1f} dBV.")
        why = E._zout.problem(s) if m == "zout" else E.drive_problem(m, s)
        if why:
            return str(why)
        if m == "wave" and E.finds_its_level(m, s):   # a wave set in output volts: its own checks, with the gain at its frequency
            with self.lock:
                gain = self._gain_so_far(job, E.load_ohms(s), E.probe_hz(m, s))
            return E._wave.level_problem(s, gain)
        try:
            d = E.drive_of(m, s)
        except E.MeasureError as e:
            return str(e)
        if d is None:
            return None
        with self.lock:
            gain = self._gain_so_far(job, E.load_ohms(s), E.probe_hz(m, s))
        if gain is None:                               # none read into this load at this frequency: asked as ever
            return None
        swept = m == "tvl" or (m == "imd" and (s.get("imd") or {}).get("mode") == "Sweep")
        want = float(d["fromDbv"] if swept else d["targetDbv"])
        gen, top = want - float(gain), E.drive_ceiling(d)
        if E.at_ceiling(gen, top) is not None:
            return None
        what = E.out_text(d["from"], d["by"], d["loadOhms"] or 0.0) if swept else d["text"]
        return (f"{what} ({want:+.2f} dBV) takes {gen:+.2f} dBV at the device, as the gain measured so far reads "
                f"{float(gain):+.2f} dB: above the {top:+.1f} dBV ceiling.")

    def _round_state(self, job: Job, pi: int) -> str:
        """How a round (a single run: round 0) that reached its end ended: stopped at a failed step as the recipe says,
        failed when not one of its steps could run, else done (a step that couldn't run is said in its note)."""
        if pi in job.stopped_passes:
            return "stopped"
        ran = any(r.get("pass", 0) == pi for r in job.results)
        if not ran and any(p == pi for p, _ in job.couldnt):
            return "failed"
        return "done"

    def _couldnt_words(self, job: Job, pi: int) -> Optional[str]:
        """The steps of a round that couldn't run, counted and each with its reason: "1 of 9 steps couldn't run: Step 4,
        Distortion across the band: …", or None."""
        bad = sorted((i, why) for (p, i), why in job.couldnt.items() if p == pi)
        if not bad:
            return None
        rec = job.passes[pi] if job.in_series() else job.recipe
        of = len(job.round_steps.get(pi) or rec["steps"])
        return (f"{len(bad)} of {of} step{'s' if of != 1 else ''} couldn't run: "
                + "; ".join(f"Step {i + 1}, {rec['steps'][i]['name']}: {why}" for i, why in bad))

    def _round_note(self, job: Job, pi: int) -> Optional[str]:
        """A round's own note (a single run's): where it stopped as the recipe says, and the steps that couldn't run."""
        parts = [x for x in (job.note, self._couldnt_words(job, pi)) if x]
        return " ".join(parts) or None

    def _end_notes(self, job: Job) -> None:
        """A recipe job that reached its end (the lock held): its note, and its state where not one step could run. A
        single run keeps its own note (the steps that couldn't run); a run at every level gets a note of its own, the
        series', counting the rounds that went on past steps that couldn't run and those that couldn't run through, with
        each one's reasons, and saying which entries were left out (_series_words), and fails when not one round could
        run (each round's own reason stays on its kept run)."""
        if not job.in_series():
            job.final_note = self._round_note(job, 0)
            if self._round_state(job, 0) == "failed":
                job.state, job.error = "failed", job.final_note
                self.error = f"{job.recipe['name']} failed: {job.error}"      # the banner, as a run that failed has
            return
        n = len(job.passes)
        job.series_note = self._series_words(job)
        if all(self._round_state(job, r) == "failed" for r in range(n)):
            job.state, job.error = "failed", job.series_note
            self.error = f"{job.recipe['name']} failed: {job.error}"

    def _series_words(self, job: Job) -> Optional[str]:
        """A series' own note: the rounds that went on past steps that couldn't run, then those that couldn't run through
        (not one step could), counted as the Recipes card counts them, each with its steps that couldn't run, and the
        entries left out; None where there is nothing to say."""
        n = len(job.passes)
        bad = [r for r in range(n) if any(p == r for p, _ in job.couldnt)]
        whole = [r for r in bad if self._round_state(job, r) == "failed"]
        parts = []
        for rounds, what in (([r for r in bad if r not in whole], "went on past steps that couldn't run"), (whole, "couldn't run through")):
            if rounds:
                parts.append(f"{len(rounds)} of {n} round{'s' if n != 1 else ''} {what}: " + "; ".join(
                    f"Round {r + 1} of {n}, at {(job.passes[r].get('levelText') or {}).get(job.every, '')}: {self._couldnt_words(job, r)}"
                    for r in rounds))
        if job.skipped:
            parts.append(self._skipped_words(job))
        return " ".join(parts) or None

    def _bench_left(self, info: dict, snap: dict) -> Optional[dict]:
        """What a measurement's stop leaves changed on the bench once the step ends, and how to put it back, or None:
        Output impedance's second load (`load`: the one put back, 0 for none), the series resistors of the input's
        impedance, the inputs rewired for common mode."""
        if info.get("measurement") == "zout" and info.get("to") is not None and info.get("step") is None:
            r1 = float(info.get("from") or 0.0)
            r2 = float(info["to"])
            if r1 <= 0 and r2 <= 0:
                return None
            if r1 <= 0:                                # no first load: the analyzer's inputs alone, as the hookup has it
                return {"kind": "load", "load": 0.0,
                        "text": f"Take the {W.ohms(r2)} load off each measured output, as the hookup has it, then Continue.",
                        "done": "Done: load taken off", "head": f"take the {W.ohms(r2)} load off",
                        "steps": [f"Take the {W.ohms(r2)} load off each measured output, as the hookup has it."]}
            instead = f" in place of the {W.ohms(r2)} load" if r2 > 0 else ""
            return {"kind": "load", "load": r1, "text": f"Put the {W.ohms(r1)} load back on each measured output{instead}, as the hookup "
                                                        "has it, then Continue.",
                    "done": "Done: load put back", "head": f"put the {W.ohms(r1)} load back",
                    "steps": [f"Put the {W.ohms(r1)} load back on each measured output{instead}, as the hookup has it."]}
        if info.get("measurement") == "zout" and info.get("step") == "series":
            return {"kind": "series", "text": "Take the series resistors out, so the analyzer's outputs drive the device's input "
                                              "directly again, as the hookup has it, then Continue.",
                    "done": "Done: resistors out", "head": "take the series resistors out",
                    "steps": ["Take the series resistors out.",
                              "The analyzer's outputs drive the device's input directly again, as the hookup has it."]}
        if info.get("measurement") == "cmrr":
            return {"kind": "cmrr", "text": "Put the inputs back as the hookup has them (the common-mode link and any imbalance "
                                            "resistor out), then Continue.",
                    "done": "Done: inputs put back", "head": "put the inputs back as the hookup has them",
                    "steps": ["Take the common-mode link out.", "Take any imbalance resistor out.",
                              "Put the inputs back as the hookup has them."]}
        return None

    def _group_after(self, job: Job, plan: List[Tuple[int, int]], at: int) -> None:
        """As the rounds of a run at every level end (the lock held; plan[at:]: the steps run once after the last round,
        grouped by load from the one the plan expected the rounds to end on, _plan_rounds): grouped from the load actually
        on (L2), the job's own record (job.bench_load), so no load is connected twice: a round's steps that couldn't run
        leave another load on than the plan expected. That load's steps first, in the order planned, then the others as
        planned, those before the first step that asks something of the bench only (none moves across it:
        _grouped_by_load). Output impedance's second load, left on by the last step of the rounds, counts as the load it is put
        back to, unless a step after the rounds runs into it. The check made before the run started is made again for
        that order (job.checked): where it would refuse it (a step that leaves a setting to the page would find it as a
        round left it, not as the step planned before it), the steps run as planned, and the log says why."""
        tail = plan[at:]
        if len(tail) < 2 or any(r != tail[0][0] or k not in job.after for r, k in tail):
            return
        steps = job.passes[tail[0][0]]["steps"]

        def into(k: int) -> float:                     # none (a step that measures into none, `noLoad`): 0
            return float(steps[k].get("load") or 0.0)
        on = float(job.bench_load if job.bench_load is not None else (self.settings["session"].get("load") or 0.0))
        back = job.restore_due or job.bench_off
        if back is not None and back.get("kind") == "load" and not any(abs(into(k) - on) <= 1e-9 for _, k in tail):
            on = float(back.get("load") or 0.0)
        # only those before the first step that asks something of the bench: none moves across it (_grouped_by_load)
        b = next((n for n, (_, k) in enumerate(tail) if self._asks_of_bench(steps[k])), len(tail))
        free = tail[:b]
        first = [x for x in free if abs(into(x[1]) - on) <= 1e-9]
        if not first or abs(into(tail[0][1]) - on) <= 1e-9:
            return                                     # as planned
        order = first + [x for x in free if x not in first] + tail[b:]
        if job.checked is not None:
            # the check before anything played, made again for this order (a step that leaves a setting to the page
            # finds it as the steps before it now leave it): where it would refuse it, the steps run as planned
            found = self._recipe_unfit(job.checked[0], job.passes, plan[:at] + order, job.checked[1], job.refer, job.once_in,
                                       presets=job.presets_seen)
            if found is not None:
                self._log("job", f"After the last round, the steps run once run as planned, though the load on as the rounds "
                                 f"ended is {'none' if on <= 0 else W.ohms(on)}: in another order {found[0].message}", job=job.id)
                return
        plan[at:] = order
        job.round_steps[tail[0][0]] = [k for r, k in plan if r == tail[0][0]]
        job.after = [k for _, k in plan[at:]]
        self._log("job", f"After the last round, the steps run once start with those into {'no load' if on <= 0 else W.ohms(on)}, "
                         "the load on as the rounds ended, so no load is connected twice: "
                         + ", ".join(f"step {k + 1}" for _, k in plan[at:]) + ".", job=job.id)

    def _stopped_before(self, job: Job, plan: List[Tuple[int, int]], at: int, pi: int, i: int) -> bool:
        """Whether a recipe's step is skipped because its round stopped at a failed step, as the recipe says (the lock
        held; `at`: the plan's place after the step). A single run, or a step that follows the level: skipped with the
        rest of its round. In a run at every level (decisions W-03, W-14) a step that doesn't follow the level runs once,
        in the first round that gets to it: planned in a round that stopped before it, it moves on to the next round, in
        the recipe's order; one that changes the bench, at the end of the last round, still runs there if any round got
        to its place in the recipe. A step that doesn't follow the level, failed, with the recipe saying stop, would fail
        in every round: every round stops there, and the steps after it that run once run in none."""
        j = job.stop_once
        if j is not None and i > j and pi not in job.stopped_passes:
            job.stopped_passes.add(pi)
            job.stopped_at[pi] = j
            if job.stop_why:
                job.note = (f"Stopped at step {j + 1}, {job.recipe['steps'][j]['name']}, which runs once in the series: "
                            f"{job.stop_why} in round {job.once_in.get(j, 0) + 1}, so it couldn't be graded, and the sequence "
                            f"says to stop at a step that fails.")
            else:
                job.note = (f"Stopped at step {j + 1}, {job.recipe['steps'][j]['name']}, which runs once in the series: it failed its "
                            f"limit in round {job.once_in.get(j, 0) + 1}, and the sequence says to stop there.")
            self._log("job", job.note, job=job.id)
        if pi not in job.stopped_passes:
            return False
        if not job.in_series() or job.once_in.get(i) != pi or (j is not None and i > j):
            return True
        name = f"Step {i + 1}, {job.recipe['steps'][i]['name']}"
        if i in job.after:
            n = len(job.recipe["steps"])
            if not any(job.stopped_at.get(r, n) > i for r in range(len(job.passes))):
                return True                            # no round got to it: it runs in none
            line = f"{name}, which runs once at the end of the series, still ran: an earlier round got to it."
            job.note = " ".join(x for x in (job.note, line) if x)
            self._log("job", line, job=job.id)
            return False
        nxt = next((k for k in range(at, len(plan)) if plan[k][0] > pi), None)
        if nxt is not None and i in job.refer:
            # recorded once and referred to each round's level: the next round, which was to refer to it in its place,
            # records it there instead
            r = plan[nxt][0]
            job.once_in[i] = r
            self._log("job", f"{name}, which is recorded once in the series, is recorded in round {r + 1}: round {pi + 1} stopped before it.", job=job.id)
            return True
        if nxt is not None:                            # into the next round, before what it runs at the end
            r = plan[nxt][0]
            pos = next((k for k in range(nxt, len(plan)) if plan[k][0] != r or plan[k][1] > i or plan[k][1] in job.after), len(plan))
            plan.insert(pos, (r, i))
            job.once_in[i] = r
            job.round_steps[r] = [k for rr, k in plan if rr == r]
            why = self._moved_unfit(job, plan, at, pos)
            if why:
                # the check before the run worked it out where it was planned, after the steps before it there; in this
                # round it would find the page as this round's steps leave it: kept as couldn't run, nothing asked or played
                job.moved_unfit[(r, i)] = (f"round {pi + 1} stopped before it, and in round {r + 1} it no longer fits as the check "
                                           f"before the run worked it out: {why}")
                self._log("job", f"{name}, which runs once in the series, was to run in round {r + 1}, as round {pi + 1} stopped "
                                 f"before it, and doesn't run there: {why}", job=job.id)
            else:
                self._log("job", f"{name}, which runs once in the series, runs in round {r + 1}: round {pi + 1} stopped before it.", job=job.id)
        return True

    def _moved_unfit(self, job: Job, plan: List[Tuple[int, int]], at: int, pos: int) -> Optional[str]:
        """Why a step run once, moved into the next round at plan[pos] because its round stopped before it
        (_stopped_before; `at`: the plan's place after the step where it was planned), no longer fits as the check before
        the run worked it out, or None (the lock held): the check made again for the order the run now takes (as
        _group_after makes it), the steps a stopped round skipped left out, since they leave nothing on the page. Only a
        refusal the move brings is counted: one the order without it gives as well isn't this step's to answer for. A
        step that leaves its level to the page planned after a step run once that set one of its own would otherwise
        play the level a step of the next round set from that round's entry, above the one the check said (the final
        pass's levels check: 4 W into 8 Ω played where the check said 1 V)."""
        if job.checked is None:
            return None
        n = len(job.recipe["steps"])

        def ran(g: int) -> bool:                       # skipped where planned: a stopped round's steps after its stop
            r, k = plan[g]
            return not (g < at and r in job.stopped_passes and k > job.stopped_at.get(r, n))
        walk = [plan[g] for g in range(len(plan)) if ran(g) and plan[g] not in job.moved_unfit]
        try:
            found = self._recipe_unfit(job.checked[0], job.passes, walk, job.checked[1], job.refer, job.once_in,
                                       presets=job.presets_seen)
            if found is None:
                return None
            without = [x for x in walk if x != plan[pos]]
            if self._recipe_unfit(job.checked[0], job.passes, without, job.checked[1], job.refer, job.once_in,
                                  presets=job.presets_seen) is not None:
                return None                            # not the move's doing
        except Exception:                              # noqa: BLE001  (not to be vouched for: it doesn't run)
            return "the check made before the run couldn't be made again for this order."
        e, r = found
        k = e.extra.get("step")
        lead = f"Step {k + 1}, {job.passes[r]['steps'][k]['name']}: " if isinstance(k, int) and job.passes else ""
        if k == plan[pos][1] and lead and e.message.startswith(lead):
            return e.message[len(lead):]               # the step itself: said once, by the caller
        return e.message

    def _settle_once(self, job: Job) -> None:
        """At the end of a run at every level (the lock held): a step kept as run once (state once) in a round's run names
        the round that ran it, or kept it as couldn't run; where none did (a round stopped before it with none after, or
        the series was cancelled first) it reads not run."""
        if not job.in_series():
            return
        where: Dict[int, int] = {}
        for r in job.results:
            if r.get("step") is not None:
                where.setdefault(int(r["step"]), int(r.get("pass", 0)))
        for (p, i) in sorted(job.couldnt):
            where.setdefault(i, p)
        changed = filled = False
        for k, entry in enumerate(job.entries):
            pi = (entry.get("series") or {}).get("index")
            fill = []
            for i, st in enumerate(entry.get("steps") or []):
                if i not in job.refer or st.get("runId") or st.get("state") not in ("once", "not run"):
                    continue
                # recorded after the last round and referred to this round's level then: its run is this round's
                # (graded as _keep_recipe_run grades the other rounds' steps: marginal, warnings and every run kept)
                rows = [x for x in job.results if x.get("step") == i and x.get("pass", 0) == pi and x.get("referred")]
                if rows:
                    row = rows[-1]
                    out = self._step_outcome(rows)
                    st.update({"runId": row["runId"], "summary": out["summary"], "pass": out["pass"],
                               "load": row.get("load"), "state": "done", "referred": dict(row["referred"])})
                    for key in ("marginal", "runs", "checks", "ungraded"):
                        if out.get(key):
                            st[key] = out[key]
                    st.pop("round", None)
                    fill.append(i)
            if fill:
                steps = entry["steps"]
                entry["passed"] = sum(1 for x in steps if x["pass"] is True)
                entry["failed"] = sum(1 for x in steps if x["pass"] is False)
                entry["marginal"] = sum(1 for x in steps if x["pass"] is True and x.get("marginal"))
                # the round now has those steps too: what its note counts, and how it ended (a round none of whose own
                # steps could run ran these: done, its note still saying what couldn't)
                before = self._couldnt_words(job, pi)
                planned = job.round_steps.setdefault(pi, [])
                planned.extend(i for i in fill if i not in planned)
                after = self._couldnt_words(job, pi)
                if before and after and before != after and entry.get("note"):
                    entry["note"] = entry["note"].replace(before, after)
                if entry["state"] == "failed":
                    entry["state"] = self._round_state(job, pi)
                if k < len(job.kept) and job.kept[k]["id"] == entry["id"]:
                    job.kept[k].update(state=entry["state"], passed=entry["passed"], failed=entry["failed"], of=len(planned),
                                       run=sum(1 for x in steps if x["state"] in ("done", "cancelled")))
                changed = filled = True
            for i, st in enumerate(entry.get("steps") or []):
                if st.get("state") != "once" or st.get("round") == where.get(i, -1):
                    continue
                if i in where:
                    st["round"] = where[i]
                else:
                    st["state"] = "not run"
                    st.pop("round", None)
                changed = True
        if filled and job.series_note is not None:    # the series' note counts each round's steps as they now stand
            job.series_note = self._series_words(job)
        if changed:
            (job.session or self.session).save()

    def _keep_recipe_run(self, job: Job, finished: Optional[str] = None, state: Optional[str] = None) -> None:
        """A recipe's run, kept in the project (the lock held): which recipe, when, how it ended, and each step's outcome.
        A run at every level keeps each round as a run of its own (finished, state: the round's, before the job's end).
        A step reads done (it ran, cancelled when a cancel cut its sweep short), failed (it couldn't run: `why` says
        why), once (a step that doesn't follow the level: it runs once in the series, in the round `round`; at the
        series' end, the round that ran it, or not run where none did: _settle_once) or not run."""
        steps = []
        pi = job.pass_index
        mine = job.pass_rows()
        planned = job.round_steps.get(pi) if job.in_series() else None
        for i, st in enumerate(job.recipe["steps"]):
            rows = [r for r in mine if r.get("step") == i]
            r = rows[-1] if rows else None
            # a step that ran at more than one level (a nested sweep, Nested sweep levels) is graded on all of them: it
            # fails if any of its runs failed, and its result names each level's (_step_outcome)
            out = self._step_outcome(rows)
            step = {"name": st["name"], "meas": st["meas"], "runId": (r or {}).get("runId"), "summary": out["summary"],
                    "pass": out["pass"], "graded": st["limit"] is not False, "load": (r or {}).get("load")}
            for k in ("marginal", "runs", "checks", "ungraded"):
                if out.get(k):
                    step[k] = out[k]
            if r is not None and r.get("limitsOff"):     # not graded: the project's limits were off as the run started or as it ran
                step["limitsOff"] = True
            if r is not None:
                step["state"] = "cancelled" if r.get("cancelled") else "done"
                if r.get("referred"):                  # the recording of another round, referred to this round's level
                    step["referred"] = dict(r["referred"])
            elif (pi, i) in job.couldnt:
                step["state"], step["why"] = "failed", job.couldnt[(pi, i)]
            elif (planned is not None and i not in planned and i in job.once_in) or (pi, i) in job.unreferred:
                step["state"], step["round"] = "once", job.once_in[i]
            else:
                step["state"] = "not run"
                if st.get("off"):                      # its switch was off (a level's entry turned it off): never planned
                    step["off"] = True
            if planned is not None and i in job.after:  # it runs once, after the last round (R3): the window says so
                step["after"] = True
            steps.append(step)
        state = state or job.state
        note = self._round_note(job, pi)
        if state == "cancelled" and job.cancel_why:
            note = " ".join(x for x in (note, f"Cancelled: {job.cancel_why}.") if x)
        elif state == "failed" and job.error and job.error not in (job.series_note, job.final_note):
            note = " ".join(x for x in (note, job.error) if x)      # ended by something other than a step that couldn't run
        entry = {"id": job.recipe_run, "recipe": job.recipe["id"], "name": job.recipe["name"], "job": job.id, "started": job.pass_started or job.created,
                 "finished": finished or job.finished, "state": state, "note": note, "answers": dict(job.answers), "steps": steps,
                 "passed": sum(1 for s in steps if s["pass"] is True), "failed": sum(1 for s in steps if s["pass"] is False),
                 "marginal": sum(1 for s in steps if s["pass"] is True and s.get("marginal"))}
        if job.recipe.get("levels"):                   # only a recipe that offers levels: which were chosen, and their words
            entry["levels"] = dict(job.recipe.get("levelText") or {})
            entry["picks"] = copy.deepcopy(job.recipe.get("picks") or {})
        if job.every == FORMAT_EVERY:                  # a round of a run once for each format: which format, in words
            entry["format"] = (job.recipe.get("levelText") or {}).get(FORMAT_EVERY, "")
        if job.in_series():
            entry["series"] = {"level": job.every, "index": pi, "of": len(job.passes)}
            if job.skipped:
                entry["series"]["skipped"] = [dict(x) for x in job.skipped]
        sess = job.session or self.session
        sess.add_recipe_run(entry)                     # the newest 200, a series never split (docs/api.md says so)
        job.entries.append(entry)
        sess.save()
        job.kept.append({"id": entry["id"], "state": entry["state"], "passed": entry["passed"], "failed": entry["failed"],
                         "run": sum(1 for x in steps if x["state"] in ("done", "cancelled")), "of": len(planned) if planned is not None else sum(1 for x in steps if not x.get("off")),
                         "level": (entry.get("format", "") if job.every == FORMAT_EVERY
                                   else (entry.get("levels") or {}).get(job.every, "") if job.every else "")})

    @staticmethod
    def _step_outcome(rows: List[dict]) -> dict:
        """A recipe step's outcome from its runs' rows (one, or one for each level of a nested sweep): {pass: false if any
        run failed its limit, true if every graded run passed, None with no verdict; marginal: true where it passed and a
        run passed inside its margin; summary: its run's, or each level's in turn, "; " between; runs: every run id where
        there is more than one; checks: its runs' warnings ({level: warn or bad, text}, each once)}."""
        # only a verdict in force counts (graded with limits on: LM.in_force); one graded with limits off is no verdict here
        vs = [r["verdict"] for r in rows if LM.in_force(r.get("verdict"))]
        ok = None if not vs else all(bool(v.get("pass")) for v in vs)
        summary = "; ".join(r["summary"] for r in rows if r.get("summary")) if len(rows) > 1 else (rows[0].get("summary") if rows else None)
        checks: List[dict] = []
        for r in rows:
            for c in r.get("checks") or []:
                if isinstance(c, dict) and c.get("level") in ("warn", "bad") and c.get("text"):
                    item = {"level": c["level"], "text": str(c["text"])}
                    if item not in checks:
                        checks.append(item)
        # a pass that covers some channels only (IMD, Crosstalk: one whose range straddles the limit isn't graded): the
        # channels not graded, with the words, so the step's card says it wasn't graded there (it carries on: a bound
        # that settles nothing is no sign of danger, unlike a clipped input)
        ungraded: Dict[str, str] = {}
        if ok is True:
            for v in vs:
                for c, why in (v.get("unsure") or {}).items():
                    ungraded.setdefault(c, str(why))
        return {"pass": ok, "marginal": ok is True and any(v.get("marginal") for v in vs), "summary": summary or None,
                "runs": [r.get("runId") for r in rows] if len(rows) > 1 else None, "checks": checks,
                "ungraded": ungraded or None}

    @staticmethod
    def _step_reason(e: Exception, i: int, name: str) -> str:
        """Why a recipe's step couldn't run, without the "Step N, name: " its setup may already have put in front."""
        text = str(e) or type(e).__name__
        lead = f"Step {i + 1}, {name}: "
        return text[len(lead):] if text.startswith(lead) else text

    def _recipe_end_line(self, job: Job) -> str:
        """The log's closing line for a recipe run, or for a run at every level in turn: how it ended, what it counted,
        and the recipe runs it was kept as."""
        k = job.kept
        if not k:
            return f"Sequence {job.state}: {job.recipe['name']}, nothing kept"

        def tidy(note: str) -> str:                    # each step's reason ends with its own stop: never ".; "
            return note.replace(".; ", "; ")
        if not job.in_series():
            x = k[-1]
            return (f"Sequence {x['state']}: {job.recipe['name']}, {x['run']} of {x['of']} steps run, {x['passed']} passed, "
                    f"{x['failed']} failed; kept as {x['id']}" + (f". {tidy(job.final_note)}" if job.final_note and job.couldnt else ""))
        # a round that went on past steps that couldn't run never reads a plain done (round three, R5)
        rounds = "; ".join(f"{x['id']} at {x['level']}, {x['state']}" + (f", {x['run']} of {x['of']} ran" if x["state"] == "done" and x["run"] < x["of"] else "")
                           for x in k)
        line = (f"Sequence {job.state}: {job.recipe['name']} at every level in turn, {len(k)} of {len(job.passes)} round"
                f"{'s' if len(job.passes) != 1 else ''} kept ({rounds}); {sum(x['passed'] for x in k)} steps passed, {sum(x['failed'] for x in k)} failed")
        return line + (f". {tidy(job.series_note)}" if job.series_note else "")

    # -- the analyzer's own readings, as a baseline ------------------------------------------------------------------------
    def _keep_baseline(self, job: Job, qa) -> None:
        """After "Check the analyzer" ran through (the lock held): its readings kept as this analyzer's baseline for the
        sample rate and wiring it ran at, if its noise and distortion passed (a loopback with a fault is no baseline)."""
        rows = {r["measurement"]: r for r in job.pass_rows()}
        if "noise" not in rows or "thd" not in rows:
            return
        steps = {m: self.run_record(r["runId"])["results"] for m, r in rows.items()}
        self._keep_baseline_of(steps, {m: bool((r.get("verdict") or {}).get("pass")) for m, r in rows.items()}, qa,
                               ST.wiring(self.settings["path"])["in"], job,
                               runs={m: r["runId"] for m, r in rows.items()},
                               runs_at={m: self.run_record(r["runId"]).get("createdUtc") for m, r in rows.items()})

    def _keep_baseline_of(self, steps: Dict[str, dict], passed: Dict[str, bool], qa, wiring: str, job: Job,
                          runs: Optional[dict] = None, runs_at: Optional[dict] = None) -> Optional[dict]:
        """(the lock held) The analyzer's baseline from its readings ({measurement: results}: "Check the analyzer"'s
        steps, from its kept runs or read inside the characterisation), each step's pass (passed), kept for the sample
        rate in force and `wiring`. What was kept, in short {wiring, rate, flags}, or None when it couldn't be made."""
        base = BL.collect(steps)
        if base is None:
            self._log("job", "No baseline could be kept: its noise or distortion reading is missing.", job=job.id)
            return None
        # a failed mark no longer loses the baseline (everything that compares with the analyzer's own needs one): it
        # is kept, flagged with what failed (its step's limit, or a mark against the published figures: a step whose
        # limit was read otherwise, or loosened, mustn't keep a noisy loopback unflagged), and the marks go with it
        base["marks"] = BL.marks(steps)
        marked = {"noise": ("noise ",), "thd": ("THD ", "THD+N ")}
        failed = [m for m in ("noise", "thd") if not passed.get(m)
                  or any(not mk["pass"] for mk in base["marks"] if mk["what"].startswith(marked[m]))]
        base["flags"] = failed
        if failed:
            self._log("job", "Baseline kept, flagged: the analyzer's {} failed its limit or its mark, so this may not be what a healthy analyzer on "
                             "good cables reads. Readings set against it will say so.".format(" and ".join({"noise": "noise", "thd": "distortion"}[m] for m in failed)),
                      job=job.id)
        rec = self.analyzer_record(qa)
        base.update({"serial": rec.get("serial") or "", "firmware": rec.get("firmware"), "rate": rec.get("rate"), "wiring": wiring,
                     "demo": bool(rec.get("demo")), "at": _now(), "project": self.session.name if self.session and runs else None,
                     "projectPath": str(self.session.path) if self.session and runs else None, "recipeRun": job.recipe_run,
                     "runs": dict(runs or {}),
                     # when each was made: the runs themselves, wherever their project is copied (run numbers repeat)
                     "runsAt": dict(runs_at or {})})
        allb = self.store.baselines()
        # the sample-rate settling wait timed at this rate and wiring (measure_relock) is carried over, never lost when
        # the entry is written anew (the one change to what is stored in 0.35.0)
        old = (allb.get(base["serial"]) or {}).get(BL.key(base["rate"], wiring)) or {}
        for k in ("relock", "relockReadings", "relockAt"):
            if k in old and k not in base:
                base[k] = old[k]
        allb.setdefault(base["serial"], {})[BL.key(base["rate"], wiring)] = base
        self.store.save_baselines(allb)
        self._baselines = allb
        self._apply_unit(qa)
        f0 = base["floors"].get("0") or {}
        self._log("job", "Baseline kept for this analyzer at {:g} kHz, {}: noise {} dBV on the 0 dBV range, THD+N {} dB at 0 dBV.".format(
            base["rate"] / 1000, wiring, " / ".join(f"{(f0.get(c) or {}).get('flat')}" for c in "LR"),
            " / ".join(f"{(base['thd'].get(c) or {}).get('thdn')}" for c in "LR")), job=job.id)
        return {"wiring": wiring, "rate": base["rate"], "flags": [{"noise": "noise", "thd": "distortion"}[m] for m in failed]}

    RELOCK_POLL_S = 1.0            # the relock is timed by a THD+N reading about this often ...
    RELOCK_STEADY_N = 5            # ... steady once this many in a row lie within RELOCK_STEADY_DB of each other
    RELOCK_STEADY_DB = 1.0
    RELOCK_MAX_S = 120.0           # and given up after this long (the wait then stays at its minimum, flagged)

    def measure_relock(self, by: Optional[str] = None) -> dict:
        """Time this unit's clock relock at the sample rate in use (D1): the rate is changed away and back (the driver's
        wait skipped), then a 1 kHz tone at -10 dBV is read every second or so until THD+N has held steady for
        RELOCK_STEADY_N readings; the time to the first of those is the relock. Kept with the analyzer's baseline for
        this rate (a stub where none is kept yet), and the driver's wait follows it on "Measured" (half again over,
        never under 45 s). The loopback, hookup confirmed (a tone plays); not in demo mode. A minute or two: the lock is
        held only to start and to keep the figure, so the rest of the app answers meanwhile; other uses of the analyzer
        are refused (busy), and Outputs off or withdrawing the hookup stops it (409 relock_stopped, nothing kept)."""
        with self.lock:
            self._need_idle_analyzer("measure the relock")
            a = self.settings["analyzer"]
            if a["demo"]:
                raise ApiError(409, "demo", "The simulated analyzer has no clock to relock: nothing to measure.")
            self._need_analyzer_source("Measuring the relock")
            if not self.hookup_info()["confirmed"]:
                raise ApiError(409, "hookup_not_confirmed", "Confirm the hookup first: measuring the relock plays a tone.")
            rate0 = int(a["rate"])
            other = 96000 if rate0 != 96000 else 48000
            self._stop_live_and_idle(None)             # a measurement: live stops and a view held from it goes, as for a run
            wiring = ST.wiring(self.settings["path"])["in"]
            chans = self.hookup_outputs(self.settings)               # only the outputs the hookup confirmed names play
            self._log("analyzer", f"Measuring the relock at {rate0 // 1000} kHz: the rate changed to {other // 1000} kHz and back, then THD+N read until steady.")
            self.connect(rate=other)
            self.connect(rate=rate0)
            qa = self.qa
            qa.relock_s = 0.0                              # the readings are what time it
            if not self.hookup_info()["confirmed"]:
                raise ApiError(409, "hookup_not_confirmed", "The hookup confirmation didn't survive the rate change: confirm it and try again.")
            self._bench_bare(qa)                           # the loopback: -10 dBV played as asked, read as heard
            qa.arm(-10.0, output=ST.wiring(self.settings["path"])["out"], channels=chans)     # the tone: -10 dBV, as the hookup allows
            stop = self._relocking = threading.Event()     # the analyzer busy; Outputs off and the hookup withdrawn set it
            self._bump()
        t0 = time.monotonic()                              # the readings without the lock: the rest of the app answers meanwhile
        reads: List[dict] = []
        steady_from = None
        try:
            qa.set_input_range(0)
            while time.monotonic() - t0 < self.RELOCK_MAX_S and not stop.is_set():
                with self.lock:                            # a hookup no longer confirmed (a path setting changed) ends it too
                    if not self.hookup_info()["confirmed"]:
                        stop.set()
                        break
                try:
                    rec = qa.record(32768, tone_hz=1000.0, tone_dbv=-10.0, channels=chans)
                except Exception:
                    if stop.is_set():                      # disarmed by Outputs off as it began: stopped, not failed
                        break
                    raise
                if stop.is_set():
                    break
                r = M.analyse_tone((rec.left if "L" in chans else rec.right).astype(float), qa.sample_rate, rec.tone_hz or 1000.0, 20.0, 20000.0)
                v = float(r.thdn_db) if r.thdn_db is not None and math.isfinite(r.thdn_db) else None
                reads.append({"t": round(time.monotonic() - t0, 2), "thdn": None if v is None else round(v, 2)})
                last = [x["thdn"] for x in reads[-self.RELOCK_STEADY_N:] if x["thdn"] is not None]
                if len(last) == self.RELOCK_STEADY_N and max(last) - min(last) < self.RELOCK_STEADY_DB:
                    steady_from = reads[-self.RELOCK_STEADY_N]["t"]
                    break
                left = self.RELOCK_POLL_S - (time.monotonic() - t0 - reads[-1]["t"])
                if left > 0:
                    stop.wait(left)
        finally:
            with self.lock:
                self._relocking = None
                qa.disarm()                                # nothing left playing, whatever ended it
                if self.qa is qa and qa.connected:         # the output range and the waits as the settings now say (a
                    self._driver_from(qa)                  # change meanwhile included), until the figure below is in
                else:
                    self._apply_unit(qa)
                self._bump()
        with self.lock:
            if stop.is_set():
                raise ApiError(409, "relock_stopped", f"The relock measurement was stopped (the outputs turned off, or the hookup "
                                                      f"withdrawn) after {len(reads)} reading{'s' if len(reads) != 1 else ''}: "
                                                      "nothing was kept. The wait after a rate change is as it was.")
            serial = qa.info.serial if qa.info else ""
            allb = self.store.baselines()
            mine = allb.setdefault(serial or "", {})
            k = BL.key(rate0, wiring)
            entry = mine.get(k) or {"relockOnly": True, "serial": serial, "firmware": qa.firmware, "rate": rate0, "wiring": wiring,
                                    "demo": False, "at": _now()}
            entry["relock"] = steady_from
            entry["relockReadings"] = reads
            entry["relockAt"] = _now()
            mine[k] = entry
            self.store.save_baselines(allb)
            self._baselines = allb
            self._apply_unit(qa)
            if steady_from is None:
                self._log("analyzer", f"The relock at {rate0 // 1000} kHz didn't settle within {self.RELOCK_MAX_S:g} s: the wait stays at its minimum. "
                                      "Try again, or set the wait by hand.")
            else:
                self._log("analyzer", f"Relock at {rate0 // 1000} kHz: THD+N steady {steady_from:.0f} s after the rate change; the wait after a rate change "
                                      f"is now {qa.relock_s:.0f} s on Measured.")
            self._bump()
            return {"rate": rate0, "relockS": steady_from, "steady": steady_from is not None, "readings": reads, "waitS": qa.relock_s, "by": by}

    def _bench_bare(self, qa) -> None:
        """(the lock held) Tell the driver nothing sits around the analyzer, no attenuator after its outputs and no gain
        before its inputs, for a probe whose level and reading are the analyzer's own (measuring the path, timing the
        relock): not whatever a run last set (E.set_bench), which would play the probe louder by that pad and divide its
        reading by that gain. The next run sets its own. A simulated analyzer keeps the attenuator the page names, as a
        bench with it fitted would."""
        qa.pad_db, qa.ext_db = 0.0, (0.0, 0.0)
        fake = getattr(qa, "transport", None)
        if hasattr(fake, "pad_db") and hasattr(fake, "dut_gain"):
            fake.pad_db = E.pad_db(self.settings)

    PATH_PROBE_HZ = 1000.0
    PATH_PROBE_DBV = -20.0

    def measure_path(self, what: str, by: Optional[str] = None) -> dict:
        """Measure the attenuator after the outputs ("pad") or the gain before the inputs ("divider") instead of typing
        it (E4): with that part alone in the loop (the device out), a 1 kHz tone at PATH_PROBE_DBV plays on the outputs
        Generator channels names (those the hookup confirmed wires, and no other) and each of those channels' input
        level against the generator is its gain. The figure goes into the path settings (pad: the mean of the channels
        played, as attenuation; divider: Probe / preamp gain (L) and/or IN R, one each for the channels played, the other left
        as typed) and is kept with the project (session pathMeasured) with the time, the channels and the readings. The
        hookup must be confirmed with the part in the loop."""
        if what not in ("pad", "divider"):
            raise ApiError(400, "bad_part", "what is 'pad' (the attenuator after the outputs) or 'divider' (the gain before the inputs).")
        with self.lock:
            self._need_idle_analyzer("measure the path")
            self._need_analyzer_source("Measuring the path")
            if not self.hookup_info()["confirmed"]:
                raise ApiError(409, "hookup_not_confirmed", "Confirm the hookup first, with the attenuator or divider alone in the loop and the device out.")
            qa = self._need_qa()                       # 409 not_connected with none, as a run says
            self._stop_live_and_idle(None)             # live and the tone between runs stop first, as for a run
            w = dict(ST.wiring(self.settings["path"]), channels=self.hookup_outputs(self.settings))    # the outputs the hookup names
            self._bench_bare(qa)                       # the part is what is measured: the probe plays as asked, read as heard
            qa.arm(self.PATH_PROBE_DBV, output=w["out"], channels=w["channels"])
            try:
                qa.set_input_range(6)
                rec = qa.record(32768, tone_hz=self.PATH_PROBE_HZ, tone_dbv=self.PATH_PROBE_DBV, channels=w["channels"])
            finally:
                qa.disarm()
            gains = {}
            for c, x in (("L", rec.left), ("R", rec.right)):
                if c not in w["channels"]:             # its output silent: nothing to read there
                    continue
                r = M.analyse_tone(x.astype(float), qa.sample_rate, rec.tone_hz or self.PATH_PROBE_HZ, 20.0, 20000.0)
                if r.fundamental_dbv is None or not math.isfinite(r.fundamental_dbv):
                    raise ApiError(409, "no_tone", f"No tone came back on IN {c}: is the loop closed through the {what}?")
                gains[c] = r.fundamental_dbv - self.PATH_PROBE_DBV
            if w["out"] == "balanced" and w["in"] == "unbalanced":
                gains = {c: g + 6.0206 for c, g in gains.items()}          # one leg of a balanced output: the wiring's own 6 dB isn't the part's
            patch: dict
            if what == "pad":
                pad = -sum(gains.values()) / len(gains)
                if pad < -0.5:
                    raise ApiError(409, "not_a_pad", f"The loop reads {-pad:+.2f} dB of gain, not attenuation: is the attenuator in it?")
                patch = {"path": {"pad": round(max(0.0, pad), 3)}}
            else:
                patch = {"path": {"ext" + c: round(g, 3) for c, g in gains.items()}}
            self.patch_settings(patch)
            rec_out = {"what": what, "at": _now(), "channels": w["channels"], "gainsDb": {c: round(g, 3) for c, g in gains.items()},
                       "probeDbv": self.PATH_PROBE_DBV, "hz": self.PATH_PROBE_HZ, "applied": patch["path"], "by": by}
            if self.session is not None:
                self.session.data.setdefault("pathMeasured", {})[what] = rec_out
                self.session.save()
            self._log("hookup", f"The {what} measured" + ("" if len(gains) == 2 else f", the {'left' if 'L' in gains else 'right'} channel only")
                      + ": " + ", ".join(f"IN {c} {g:+.3f} dB" for c, g in gains.items()) + f"; set {patch['path']}.")
            self._bump()
            return rec_out

    def _apply_unit(self, qa=None, s: Optional[dict] = None) -> None:
        """The unit's own figures (from every baseline kept for its serial) onto the driver: its waits after a range
        change and a rate change where the settings say "Measured" (cautious until measured), and the figures the
        measurements read (qa.unit). By the settings `s` (a run's own), else those in force."""
        qa = qa or self.qa
        if qa is None:
            return
        s = s or self.settings
        if getattr(self, "_baselines", None) is None:
            self._baselines = self.store.baselines()
        serial = qa.info.serial if qa.info else ""
        wiring = ST.wiring(s["path"])["in"]
        unit = BL.unit_of(self._baselines.get(serial or "") or {}, qa.sample_rate, wiring)
        qa.unit = unit
        a = s["analyzer"]
        qa.settle_s = BL.settle_wait(a.get("settle", "Measured"), unit)
        if not a.get("demo") and getattr(self, "_relocking", None) is None:
            # while the relock is measured its readings time the clock, so no wait is put back on the driver (a settings
            # change meanwhile takes effect when it ends)
            qa.relock_s = BL.relock_wait(a.get("relock", "Measured"), unit)

    def _driver_from(self, qa, s: Optional[dict] = None) -> None:
        """The Analyzer page's run settings onto the driver (the lock held): the output range pinned or Auto, and the
        waits after a range and a rate change. By the settings a run is recorded with: between runs those in force, during
        a run its own snapshot (`s`)."""
        s = s or self.settings
        a = s["analyzer"]
        qa.output_pin = None if a.get("outRange", "Auto") == "Auto" else int(a["outRange"])
        self._apply_unit(qa, s)

    def _acquiring(self) -> bool:
        """A measurement holds the analyzer (a job running or waiting at a stop, or the relock being measured): it plays
        by its own settings, and the driver follows the page's when it ends."""
        return (self.job is not None and self.job.state in ("running", "waiting")) or self._relocking is not None

    def _need_rate_in_force(self) -> None:
        """Nothing plays or records at a rate other than the one the settings name (the lock held, the analyzer connected)."""
        qa, want = self.qa, int(self.settings["analyzer"]["rate"])
        if qa is not None and qa.sample_rate != want:
            raise ApiError(409, "rate_mismatch", f"The analyzer runs at {qa.sample_rate / 1000:g} kHz but the Analyzer page says "
                                                 f"{want / 1000:g} kHz: connect again before anything plays or records.")
        # the net under every other rule: nothing takes the analyzer at 384 kHz where that rate is not offered for this
        # unit (the 384 kHz check's own job is started at the rate in force, which this also covers): put back to 192 kHz
        if (qa is not None and qa.connected and int(qa.sample_rate) == P.CAPTURE_RATE and self._c384_job() is None
                and not self._capture_384()):
            st = self.capture_384_state()
            self.settings = self._no_384(self.settings, allowed=False)
            try:
                self._rate_in_job(types.SimpleNamespace(qa=qa), 192000, capture384="Off", force=True)
                self._save_settings()
            except Exception as e:                     # noqa: BLE001
                self._log("error", f"The analyzer couldn't be put back at 192 kHz: {e or type(e).__name__}")
            self._log("analyzer", f"At 384 kHz where it is not offered ({st['words']}): put back at 192 kHz.")
            self._bump()
            raise ApiError(409, "not_available", "The 384 kHz sample rate is greyed out: " + ST.refused_384_rest(st["words"]),
                           group="analyzer", key="capture384", case=st["case"])

    def _baseline_of(self, serial: str, rate, wiring: str) -> Optional[dict]:
        if getattr(self, "_baselines", None) is None:
            self._baselines = self.store.baselines()
        return (self._baselines.get(serial or "") or {}).get(BL.key(rate or 0, wiring))

    def baseline(self) -> dict:
        """The connected analyzer's baseline at the sample rate and wiring in use (None: none kept), and the others kept
        for it."""
        with self.lock:
            if getattr(self, "_baselines", None) is None:
                self._baselines = self.store.baselines()
            serial = self.qa.info.serial if self.qa is not None and self.qa.info else ""
            rate = self.qa.sample_rate if self.qa is not None else self.settings["analyzer"]["rate"]
            wiring = ST.wiring(self.settings["path"])["in"]
            mine = self._baselines.get(serial or "") or {}
            return {"baseline": copy.deepcopy(mine.get(BL.key(rate, wiring))), "serial": serial, "rate": rate, "wiring": wiring,
                    "kept": [BL.summary(b) for b in mine.values()]}

    def forget_baseline(self) -> dict:
        """Forget the connected analyzer's baseline at the sample rate and wiring in use."""
        with self.lock:
            now = self.baseline()
            if now["baseline"] is None:
                raise ApiError(404, "no_baseline", "No baseline is kept for this analyzer at this sample rate and wiring.")
            allb = self.store.baselines()
            (allb.get(now["serial"]) or {}).pop(BL.key(now["rate"], now["wiring"]), None)
            self.store.save_baselines(allb)
            self._baselines = allb
            self._apply_unit(self.qa)
            self._log("job", f"Baseline forgotten ({now['rate'] / 1000:g} kHz, {now['wiring']})")
            self._bump()
            return {"forgotten": True}

    def _own(self, m: str, rid: Optional[str], res: dict) -> Optional[dict]:
        """How the result on show stands against the baseline of the analyzer that measured it (the lock held)."""
        if m not in ("thd", "noise", "xtalk") or not rid:
            return None
        # run numbers start again at r0001 in each project: who measured a run is kept by the project and the run
        where = str(self.session.path) if self.session else ""
        who = self._own_who.get((where, rid)) if hasattr(self, "_own_who") else None
        if who is None:
            if not hasattr(self, "_own_who"):
                self._own_who = {}
            try:
                rec = self.run_record(rid)
                a = rec.get("analyzer") or {}
                p = rec["settings"].get("path") or {}
                who = (a.get("serial") or "", a.get("rate") or res.get("fs"), ST.wiring(rec["settings"]["path"])["in"],
                       (rec["settings"].get("session") or {}).get("dut"), (float(p.get("extL") or 0.0), float(p.get("extR") or 0.0)),
                       rec.get("createdUtc"))
            except Exception:
                who = ("", None, "", None, (0.0, 0.0), None)
            if len(self._own_who) > 400:
                self._own_who.clear()
            self._own_who[(where, rid)] = who
        base = self._baseline_of(who[0], who[1], who[2])
        if base is None:
            return None
        if rid in (base.get("runs") or {}).values():      # the baseline's own runs are it, not above it: those runs only
            at = base.get("runsAt") or {}
            if at:                                         # known by when they were made (a Save as copy carries them)
                home = any(r == rid and at.get(k) and at.get(k) == who[5] for k, r in base["runs"].items())
            elif base.get("projectPath") is not None:     # the same folder by any spelling ("..", a link): not the string
                home = base["projectPath"] == where
                if not home and where:
                    try:
                        home = os.path.samefile(base["projectPath"], where)
                    except OSError:                        # its folder is gone: the spellings, resolved, decide
                        home = os.path.realpath(base["projectPath"]) == os.path.realpath(where)
            else:                                          # a baseline kept before its project's folder was kept with it
                home = base.get("project") == (self.session.name if self.session else None)
            if home:
                return None
        return BL.against(m, res, base, who[4] if len(who) > 4 else (0.0, 0.0))

    def _job_main(self, job: Job) -> None:
        qa = self.qa
        # the lock taken once more where the job's end is set and given back only after the ending below is done (the
        # outputs disarmed, the hookup withdrawn where the bench was changed, the recipe run kept): until then nothing
        # else sees the job ended and takes the analyzer or the project (the program's own way)
        held_over = False
        try:
            with self.lock:
                units = list(job.measurements)
                plan = [(0, i) for i in range(len(units))]
                if job.kind == "recipe":               # a recipe's steps: each sets the project up for itself first
                    # a run at every level: the rounds' steps one after the other, each round the recipe bound to its entry
                    # (a step that doesn't follow the level runs in one round only: see _plan_rounds)
                    passes = job.passes or [job.recipe]
                    plan = job.plan or [(0, i) for i in range(len(job.recipe["steps"]))]
            g = 0
            while g < len(plan):                       # (a step that a stopped round hands on is put into the plan as it goes)
                pi, i = plan[g]
                if job.kind == "recipe" and job.in_series() and not job.after_grouped and i in job.after and pi == len(job.passes) - 1:
                    # the rounds have ended: the steps run once after them start on the load actually on (L2)
                    job.after_grouped = True
                    with self.lock:
                        self._group_after(job, plan, g)
                    pi, i = plan[g]
                g += 1
                m = passes[pi]["steps"][i]["meas"] if job.kind == "recipe" else units[i]
                if job.kind == "recipe" and pi != job.pass_index:
                    # the round before ended: kept as a recipe run of its own, then the next entry's recipe takes its place;
                    # the job's results keep every round's rows, each saying its round. This comes before a cancel is
                    # looked at: a cancel that lands just after a round's last step leaves that round kept as it ended,
                    # and the cancel ends the next one before anything of it runs.
                    with self.lock:
                        self._keep_recipe_run(job, finished=_now(), state=self._round_state(job, job.pass_index))
                        job.note = None
                        job.answers = {}
                        job.pass_index = pi
                        job.pass_started = _now()
                        job.recipe = job.passes[pi]
                        sess = job.session or self.session
                        n = int(sess.data.get("recipeRunCount", 0)) + 1
                        sess.data["recipeRunCount"] = n
                        job.recipe_run = f"q{n:04d}"
                        self._log("job", f"Round {pi + 1} of {len(job.passes)}: {job.recipe['name']} at {job.recipe['levelText'].get(job.every, '')}", job=job.id, recipe=job.recipe["id"])
                        self._bump()
                if job.cancel.is_set():
                    raise E.Cancelled("cancelled")
                if job.kind == "recipe" and job.bench_off is not None:
                    # the step before changed the bench and left it so (Output impedance's second load, the inputs rewired
                    # for common mode): put back before the next step plays, in this round, the next or after the rounds,
                    # at the first step that can run (_recipe_step_setup; final pass, L1)
                    job.restore_due, job.bench_off = job.bench_off, None
                if job.kind == "recipe":
                    with self.lock:
                        skip = self._stopped_before(job, plan, g, pi, i)
                    if skip:
                        continue                       # this round stopped at a failed step, as the recipe says: on to the next
                rstep = None
                try:
                    rstep = job.recipe["steps"][i] if job.kind == "recipe" else None
                    # a run at every level: each row and step run says its round (`pass`) and the entry it ran at
                    series = ({"pass": pi, "level": (job.recipe.get("levelText") or {}).get(job.every, "")}
                              if rstep is not None and job.in_series() else {})
                    of = len(job.recipe["steps"]) if job.kind == "recipe" else len(units)
                    with self.lock:
                        job.step = {"measurement": m, "index": i, "of": of, "k": 0, "n": 1, "message": "Starting"}
                        self._new_series(job, m)
                        if job.show:
                            self._show_page(m)             # each measurement of a sequence or a recipe, as its turn comes
                        self._bump()
                    if rstep is not None and i in job.refer and pi != job.once_in.get(i):
                        # recorded once, in another round: that recording referred to this round's level (R3's second pass, (a))
                        verdict = self._refer_step(job, pi, i, rstep)
                        if rstep["onFail"] == "stop" and LM.in_force(verdict) and not verdict["pass"]:
                            with self.lock:
                                self._stop_round(job, pi, i, rstep)
                        continue
                    if rstep is not None and (pi, i) in job.moved_unfit:
                        raise E.MeasureError(f"Step {i + 1}, {rstep['name']}: {job.moved_unfit[(pi, i)].rstrip('.')}. "
                                             "Nothing was asked for it, and nothing played.")
                    if rstep is not None:
                        self._recipe_step_setup(job, qa, i, rstep)
                    with self.lock:
                        if rstep is not None:
                            # the page as it is copied for the step, after every stop asked for it (its note, in a round
                            # after the first, comes once it is set up), with nothing able to change it in between: one
                            # that would now play otherwise than the check before the run worked out doesn't (N1)
                            why = self._set_up_otherwise(job, i, rstep)
                            if why:
                                raise E.MeasureError(f"Step {i + 1}, {rstep['name']}: {why} Nothing played for it.")
                        snap = copy.deepcopy(self.settings)
                        if rstep is not None and rstep["limit"] is False:
                            snap["limits"][m] = None       # this step isn't graded (a sweep taken up to clipping)
                            snap.pop("moreLimits", None)
                        elif rstep is not None and job.limit_unfit and job.limits_on0:
                            snap["limits"][m] = None       # the project's limit is the other quantity: no limit of its own
                        elif rstep is not None and rstep["limit"] is None and not job.limits_on0:
                            snap["limits"][m] = None       # the project's limits weren't shown when the run started: not graded
                            snap.pop("moreLimits", None)
                            snap["limits"]["on"] = False   # and its run is kept as graded with them off, as it was

                    def progress(k, n, msg, m=m, i=i, of=of):
                        with self.lock:
                            job.step = {"measurement": m, "index": i, "of": of, "k": int(k), "n": int(n),
                                        "message": getattr(job, "nest", "") + msg}
                            self._bump()

                    if qa.clock_settling() > 0:
                        qa.wait_for_clock(lambda left: progress(0, 1, f"Waiting {left:.0f} s for the analyzer's clock to "
                                                                      "settle after the sample-rate change"),
                                          cancelled=job.cancel.is_set)
                        if job.cancel.is_set():
                            raise E.Cancelled("cancelled")
                    # A nested sweep: the same measurement once per listed value (levels for the frequency sweep, frequencies
                    # for the level sweep), the value in the settings last, the earlier runs overlaid on its graph.
                    variants = E.nest_plan(m, snap)
                    base, nested = snap, []
                    failed_any = False                     # a level of a nested sweep failed its limit: the step failed
                    ungraded = None                        # or was to be graded and couldn't be (the input clipped, no signal)
                    for vi, (vlabel, patch) in enumerate(variants):
                        if job.cancel.is_set():
                            raise E.Cancelled("cancelled")
                        snap = self._vp(base, {m: patch}) if patch else base
                        job.nest = f"{vlabel}, {vi + 1} of {len(variants)}: " if len(variants) > 1 else ""
                        if vi:
                            with self.lock:
                                self._new_series(job, m)       # each value of a nested sweep is a curve of its own
                        w = ST.wiring(snap["path"])
                        past = self._plays_past_dac(m, snap)
                        if past:                       # [design 12.3]: the analyzer's outputs are unconnected in DAC work
                            raise _HookupLost(past + " Nothing played for it.")
                        if self._dac_run(m, snap):
                            with self.lock:            # [design 12.6]: the DAC checked, for this device and format, before it plays
                                why = self._dac_not_checked(m, snap)
                            if why:
                                raise E.MeasureError("The DAC has not been checked: " + why)
                        if self._dac_run(m, snap):
                            with self.lock:            # a DAC measurement plays only on the DAC hookup it started with [design 12.3]
                                same = job.kind == "recipe" or (self.hookup or {}).get("key") == job.hookup_key
                                if not (self.hookup_holds(snap) and self.hookup_holds() and same):
                                    raise _HookupLost("The DAC hookup was withdrawn or changed (the route, the device, the "
                                                      "format or the output) before this measurement started, so nothing "
                                                      "played. Confirm the DAC hookup and run it again.")
                        qa.input_wiring = w["in"]
                        E.set_bench(qa, snap)
                        with self.lock:                # the output range and the waits as this run is recorded with
                            self._driver_from(qa, snap)
                            if E.needs_tone(m, snap):
                                # each measurement of a sequence, as it starts: the hookup it plays by (the one confirmed
                                # when the job started; a recipe's step has its own, _recipe_step_setup), checked and armed
                                # under the lock a withdrawal takes, after a last look for a stop: a withdrawal that has
                                # returned leaves nothing armed (the program's own)
                                if job.cancel.is_set():
                                    raise E.Cancelled("cancelled")
                                same = job.kind == "recipe" or self.hookup is None or self.hookup["key"] == job.hookup_key
                                if not (self.hookup_holds(snap) and self.hookup_holds() and same):
                                    raise _HookupLost("The hookup was withdrawn or changed (the wiring, what's connected, the "
                                                      "load or its rating, the attenuator after the outputs, the gain before "
                                                      "the inputs or the ceiling) "
                                                      "before this measurement started, so it didn't play. Confirm the hookup "
                                                      "and run it again.")
                                qa.arm(E.arm_dbv(m, snap), output=w["out"], channels=self.hookup_outputs(snap))

                        def pause(text, info, w=w, snap=snap, m=m):
                            job.answer = None
                            if "head" in info and "steps" in info:
                                # the bench as the stop asks for it, drawn (bench: the change from the hookup), and the
                                # measurement's own share of the run still to come
                                extra = self._bench_prompt(info["head"], info["steps"], meas=m, reads=info.get("reads"),
                                                           drawing=self.hookup_drawing_of(snap, info["bench"]) if "bench" in info else None,
                                                           share=info.get("share"), seconds=info.get("seconds"), settings=snap,
                                                           caution=info.get("caution"), notes=info.get("notes"),
                                                           done=info.get("continueLabel"))
                                info = dict(info, **extra)
                            if job.kind == "recipe":       # what the stop leaves changed on the bench, for the next step to put back
                                job.bench_off = self._bench_left(info, snap) or job.bench_off
                            self._pause(job, qa, w["out"], text, info)
                            if job.kind == "recipe" and info.get("measurement") == "zout" and info.get("to") is not None and info.get("step") is None:
                                job.bench_load, job.bench_by = float(info["to"] or 0.0), "zout"     # its second load on now (L2)
                            # what was typed with the Continue, where the prompt asked for something; the choice made,
                            # where it offered choices (E.Choice: never mistaken for a typed word)
                            return E.Choice(job.choice) if job.choice is not None else job.answer
                        def ready(w=w):
                            # the step's level is found: its note, held back until then, is asked now (the outputs
                            # silent meanwhile, and allowed again for the measurement to go on at that level)
                            due, job.note_due = job.note_due, None
                            if due is not None:
                                self._ask(job, qa, w["out"], due["text"], due["info"], due["note"], rearm=True)
                        demo_fake = getattr(qa, "transport", None) if snap["analyzer"]["demo"] else None
                        self._demo_jig(qa, snap)
                        if m == "pop" and hasattr(demo_fake, "thumps"):
                            # demo mode: nobody throws a switch, so the simulation thumps by itself a second and a half in
                            demo_fake.thumps = [(int(1.5 * qa.sample_rate), 0.35, 0.02)]
                        acq = snap
                        if m == "zout" and snap["zout"].get("side") != "Input" and float(snap["zout"].get("load2") or 0) > 0:
                            # the second load's rating in Your loads, for the second pass to stop at (0: none listed);
                            # given to the measurement alone, never kept with the run's settings
                            acq = dict(snap, _load2Watts=self._rating_for(float(snap["zout"]["load2"])))
                        _reach_reset(qa)               # what the run's every block reaches (the parts checks read it)
                        ctx = E.Ctx(qa, acq, should_stop=job.cancel.is_set, progress=progress, pause=pause,
                                    point=lambda p: self._point(job, p),
                                    ready=ready if job.note_due is not None else None)
                        dac_done = self._dac_ctx(job, m, snap, qa, ctx) if self._dac_run(m, snap) else None
                        try:
                            raw = E.ACQUIRE[m](ctx)
                        except Exception as e:
                            if m == "dac":
                                # [design 12.6]: a fresh DAC check that could not be made stands against its key: the
                                # steps after it never pass on an older check for the same DAC and format
                                with self.lock:
                                    self._dac_check_failed[self._dac_key(snap)] = (_now(), str(e) or type(e).__name__)
                            raise
                        finally:
                            if dac_done is not None:
                                dac_done()
                            qa.disarm()
                            if m == "pop" and hasattr(demo_fake, "thumps"):
                                demo_fake.thumps = []
                            with self.lock:            # a block past the inputs' limit: the hookup is asked again
                                self._input_limit_hit(qa, ST.TITLES[m], job)
                        if job.cancel.is_set() and not raw.meta.get("cancelled"):
                            # stopped while its one block played out (Frequency response, Square & triangle): cancelled,
                            # as every other measurement is, not kept as a whole run (a sweep cut short is kept: below)
                            raise E.Cancelled("cancelled")
                        if job.note_due is not None:
                            # the measurement never said its level was found: the note it held is asked before the run is
                            # kept, so its answer goes with it (the outputs stay off: it has recorded what it plays)
                            due, job.note_due = job.note_due, None
                            self._ask(job, qa, w["out"], due["text"], due["info"], due["note"])
                        raw.meta["analyzer"] = self.analyzer_record(qa)
                        _reach_keep(qa, raw)
                        if job.dac_switched is not None and dac_done is not None:
                            raw.meta["captureSwitched"] = dict(job.dac_switched)   # [design 7.1]: switched for the run, said with it
                        if rstep is not None and job.step_meta:
                            # what the step's setup did that the run says (a level held to the ceiling, a top the inputs
                            # set): kept with the recording, so the run says it however often it is analysed again
                            raw.meta.update(copy.deepcopy(job.step_meta))
                        results = E.ANALYSE[m](raw, snap)
                        cut = bool(raw.meta.get("cancelled"))
                        # a sweep cancelled part-way is kept as it got, with no verdict: it never counts as passed
                        # a step marked marginal false is graded pass or fail only
                        verdict = None if cut else LM.grade(m, results, snap["limits"], snap.get("moreLimits"),
                                                            marginal=rstep is None or rstep.get("marginal") is not False)
                        # a failed verdict in force (graded with limits on) only: a stop is at a step that failed its limit
                        failed_any = failed_any or (LM.in_force(verdict) and not verdict["pass"])
                        if not cut and verdict is None:
                            ungraded = ungraded or self._ungraded_why(m, results, snap["limits"], snap.get("moreLimits"))
                        with self.lock:
                            extra = {"analyzer": raw.meta["analyzer"]}
                            if job.kind == "sequence":
                                extra["sequence"] = job.id
                            if len(variants) > 1:
                                extra["nest"] = {"label": vlabel, "index": vi, "of": len(variants)}
                            if rstep is not None:
                                extra["recipe"] = {"id": job.recipe["id"], "name": job.recipe["name"], "run": job.recipe_run, "step": i,
                                                   "stepName": rstep["name"]}
                                if rstep.get("marginal") is False:     # its grade is pass or fail only, wherever it is regraded
                                    extra["recipe"]["marginal"] = False
                                if job.recipe.get("levels"):
                                    extra["recipe"]["levels"] = dict(job.recipe.get("levelText") or {})
                                if series:             # a run at every level: which round, at which entry
                                    extra["recipe"].update(series)
                                if job.answers:
                                    extra["answers"] = dict(job.answers)
                                if E.load_ohms(snap):  # the load the step had connected (the run's title in a report says it)
                                    extra["load"] = E.load_ohms(snap)
                            info = self.session.add_run(m, snap, raw, results, verdict, extra)
                            if m == "dac":
                                self._dac_check_failed.pop(self._dac_key(snap), None)
                            if len(variants) > 1:
                                nested.append(info["id"])
                                self.overlays[m] = nested[:-1][-4:]
                            self.current[m] = info["id"]
                            self._results[m] = E.ANALYSE[m](raw, self._analysis_settings(m, info["id"])) if self._analysis_differs(m, snap) else results
                            job.run_ids.append(info["id"])
                            if _clipped(results):
                                self._alert("clipped", f"{ST.TITLES[m]}, run {info['id']}")
                            job.results.append({"measurement": m, "runId": info["id"],
                                                "summary": (vlabel + ": " if len(variants) > 1 else "") + (results.get("summary") or ""),
                                                "verdict": verdict, "checks": results.get("checks", []), "load": None,
                                                **({"cancelled": True} if cut else {}),
                                                **({"step": i, "name": rstep["name"], "load": E.load_ohms(snap) or None,
                                                    "answers": dict(job.answers), "graded": rstep["limit"] is not False,
                                                    **({"limitsOff": True} if rstep["limit"] is None and not (snap.get("limits") or {}).get("on") else {}),
                                                    **series} if rstep is not None else {})})
                            self._log("run", f"{ST.TITLES[m]}: {results.get('summary', '')}", run=info["id"],
                                             verdict=None if verdict is None else verdict["pass"])
                            self._log_retakes(job, m, results, info["id"])
                            read = self._gain_read(m, raw, results) if rstep is not None else None
                            if read is not None:       # the gain it read, for a later round's steps (_gain_so_far)
                                job.gains.append(dict(read, load=float(E.load_ohms(snap) or 0.0)))
                            if rstep is not None and i in job.refer and pi == job.once_in.get(i):
                                # the recording every other round refers to its own level
                                job.recorded.setdefault(i, []).append({"run": info["id"], "round": pi, "nest": extra.get("nest")})
                            self._bump()
                        if cut:                                  # a sweep cancelled part-way: its steps are kept, the job ends
                            raise E.Cancelled("cancelled")
                    if rstep is not None and i in job.refer and i in job.after and pi == job.once_in.get(i):
                        # recorded after the last round: each round that got to its place refers it to its own level now,
                        # as that round had it (its run is put into that round's kept run at the end: _settle_once)
                        for r in range(len(job.passes)):
                            if r != pi and job.stopped_at.get(r, len(job.recipe["steps"])) > i and not (job.stop_once is not None and i > job.stop_once):
                                self._refer_step(job, r, i, job.passes[r]["steps"][i], upto=r)
                    if rstep is not None and rstep["onFail"] == "stop" and (failed_any or ungraded):
                        with self.lock:
                            self._stop_round(job, pi, i, rstep, why=None if failed_any else ungraded)
                        continue                           # the rest of this round is skipped; the next round still runs
                except E.MeasureError as e:
                    # A recipe's step that can't run (a level the ceiling doesn't allow, a target out of reach, a setting that
                    # doesn't fit) is kept as couldn't run, with its reason naming the step once, and the rest of the run goes
                    # on, in a single run as in a round (decision W-07). The hookup lapsing ends the job: nothing more may play.
                    if rstep is None or job.cancel.is_set() or isinstance(e, _HookupLost):
                        raise
                    why = self._step_reason(e, i, rstep["name"])
                    if job.note_due is not None:       # its note waited for the level, which it never reached
                        job.note_due = None
                        why = why.rstrip() + " Nothing was asked for it."
                    pr = getattr(e, "probe", None)
                    with self.lock:
                        if pr and pr.get("gainDb"):    # a gain read, though the level it was read for couldn't be reached
                            job.gains.append({"load": float(pr.get("loadOhms") or 0.0), "hz": float(pr["probeHz"]),
                                              "gain": max(float(g) for g in pr["gainDb"].values())})
                        job.couldnt[(pi, i)] = why
                        gone = (getattr(e, "details", None) or {}).get("leftOut")
                        if gone:
                            job.left_out.append({"measurement": rstep.get("meas"), "step": i, "leftOut": gone})
                        where = (f"Round {pi + 1} of {len(job.passes)}, at {job.recipe['levelText'].get(job.every, '')}: "
                                 if job.in_series() else "")
                        self._log("error", f"{where}Step {i + 1}, {rstep['name']}, couldn't run: {why}", job=job.id)
                        self._bump()
                    try:
                        qa.disarm()
                    except Exception:
                        pass
                    continue
            with self.lock:
                # taken over before the end is set: a failure from here on never lets the lock go with the job ended
                self.lock.acquire()
                held_over = True
                job.state = "done"
                if job.kind == "recipe":
                    self._end_notes(job)
        except E.Cancelled:
            with self.lock:
                if not held_over:
                    self.lock.acquire()
                    held_over = True
                job.state = "cancelled"
                why = getattr(job, "cancel_why", None)
                self._log("job", f"Cancelled: {why}" if why else "Cancelled", job=job.id)
        except Exception as e:                           # anything: the outputs are already silent and disarmed
            try:                                         # (and once more, before it is said to have ended)
                qa.disarm()
            except Exception:
                pass
            with self.lock:
                if not held_over:
                    self.lock.acquire()
                    held_over = True
                if job.cancel.is_set():                  # stopped from outside mid-play (the hookup withdrawn): cancelled, not failed
                    job.state = "cancelled"
                    why = getattr(job, "cancel_why", None)
                    self._log("job", f"Cancelled: {why}" if why else "Cancelled", job=job.id)
                else:
                    job.state, job.error = "failed", str(e) or type(e).__name__
                    gone = (getattr(e, "details", None) or {}).get("leftOut")
                    if gone:
                        job.left_out.append({"measurement": job.step.get("measurement"), "leftOut": gone})
                    self.error = f"{ST.TITLES.get(job.step.get('measurement') or '', 'The measurement')} failed: {job.error}"
                    if isinstance(e, Unplugged):
                        self._lost(qa)
                    self._log("error", self.error, job=job.id, trace=traceback.format_exc(limit=6))
        finally:
            try:
                with self.lock:
                    job.finished = _now()
                    job.prompt = None
                    try:
                        if job.kind == "recipe" and (job.session or self.session) is not None:
                            self._keep_recipe_run(job, state=self._round_state(job, job.pass_index) if job.state == "done" else None)
                            self._settle_once(job)
                            if job.owed is not None:           # the last step taken changed the bench, and nothing ran after it to put it back
                                self._log("job", f"Step {job.owed['step'] + 1}'s instruction (“{job.owed['ask']}”) wasn't shown: the run "
                                                 f"ended after step {job.owed['after'] + 1}, which changed the bench, so it stays as that "
                                                 "step left it.", job=job.id)
                            if job.restore_due is not None:    # a step left the bench changed, and no step after it could run
                                self._log("job", f"“{job.restore_due['text']}” wasn't asked: no step after the one that changed the "
                                                 "bench could run, so it stays as that step left it.", job=job.id)
                            self._log("job", self._recipe_end_line(job), job=job.id, recipe=job.recipe["id"])
                            if job.recipe["id"] == "analyzer" and job.state == "done":
                                try:
                                    self._keep_baseline(job, qa)
                                except Exception as e:           # a baseline not kept is no reason to lose the run's ending
                                    self._log("error", f"The baseline wasn't kept: {e}", job=job.id)
                    except Exception as e:
                        # the run not kept is said, and the ending goes on: the hookup withdrawn where the bench was
                        # changed, the job ended (the program's own way)
                        if job.state == "done":
                            job.state, job.error = "failed", f"The sequence run couldn't be kept: {e}"
                            self.error = f"{job.recipe['name']} failed: {job.error}"
                        self._log("error", f"The sequence run couldn't be kept: {e}", job=job.id, trace=traceback.format_exc(limit=6))
                    restore = getattr(job, "demo_restore", None)
                    if restore is not None:                # demo mode: the first load back on the simulated stage
                        restore[0].load_ohm = restore[1]
                    if getattr(job, "demo_cm", None) is not None:
                        job.demo_cm.cm_wired = False
                    if getattr(job, "demo_in", None) is not None:
                        job.demo_in.dut_in = None
                    if job.asked and self.hookup is not None:
                        # The person changed the bench mid-run (a load swap): the confirmed hookup no longer holds.
                        self.hookup = None
                        self._log("hookup", self._withdrawn_words(job), job=job.id)
                    if self.qa is qa and qa is not None and qa.connected:
                        try:
                            self._driver_from(qa)          # a change made while it ran reaches the driver now
                        except Exception as e:             # said, and the job still ends
                            self._log("error", f"The analyzer's settings couldn't be set as the page says: {e}", job=job.id)
                    job.done.set()
                    if job.state == "done" and self.settings["analyzer"]["idle"] == "Keep playing" and not job.asked:
                        self._start_idle(job)
                    self._bump()
            finally:
                if held_over:
                    self.lock.release()

    def _withdrawn_words(self, job: Job) -> str:
        """The log's words for the hookup withdrawn at the end of a job that stopped for the person at the bench, for
        what it stopped for (the owner, 26 November: a DAC run has no load to swap): the inputs rewired (Common-mode
        rejection), the bench changed (a sequence or a recipe), resistors in series (input impedance), the load swapped
        (output impedance), a test file to play (a DAC run), a setting changed by hand (Readings over time by hand), or
        else the prompt's own words."""
        ms = job.measurements or []
        last = getattr(job, "last_prompt", None) or {}
        again = "then confirm the hookup again."
        if "cmrr" in ms:
            return f"Hookup withdrawn: the input was rewired during the run. Put it back as it was, {again}"
        if job.kind in ("sequence", "recipe"):
            return f"Hookup withdrawn: the run stopped for the bench to be changed. See that it is as the Project page says, {again}"
        if job.asked_step == "series":
            return f"Hookup withdrawn: resistors were put in series with the generator during the run. Take them out, {again}"
        if "zout" in ms and job.asked_step is None:
            return f"Hookup withdrawn: the load was swapped during the run. Put the first load back, {again}"
        if str(job.hookup_key or "").startswith("dac|") or last.get("number") is not None:
            what = (f"file {int(last['number'])}, {last.get('name') or 'a test file'}, to be played" if last.get("number")
                    is not None else "the person at the bench")
            return ("Hookup withdrawn: the DAC run stopped for " + what + ". Nothing at the bench was to be changed, but "
                    "the DAC hookup is confirmed again after any stop: see that it is as the Project page says, " + again)
        if job.asked_step == "hand":
            what = str(last.get("note") or "the setting").strip()
            return (f"Hookup withdrawn: the run stopped for {what[0].lower() + what[1:]} to be set by hand at each "
                    f"reading. See that the bench is as the Project page says, {again}")
        said = str(last.get("text") or "").strip()
        return ("Hookup withdrawn: the run stopped for the person at the bench" + (f" (“{said}”)" if said else "")
                + f". See that the bench is as the Project page says, {again}")

    @staticmethod
    def _when_words(at: Optional[str]) -> Optional[str]:
        """A time the program keeps (local, ISO 8601) in the window's words: "28 Nov 2026, 17:05"; None for none."""
        if not at:
            return None
        try:
            t = _dt.datetime.fromisoformat(str(at).replace("Z", "+00:00"))
        except ValueError:
            return str(at)
        if t.tzinfo is not None:
            t = t.astimezone().replace(tzinfo=None)
        return f"{t.day} {t.strftime('%b %Y, %H:%M')}"

    def _pause(self, job: Job, qa, out_wiring: str, text: str, info: dict, rearm: bool = True) -> None:
        """Silence the outputs and wait for the person at the bench (POST /jobs/{id}/continue), or a cancel. `rearm`:
        the outputs are allowed again afterwards (a pause inside a measurement; between measurements each arms itself)."""
        # outputs that were off before the prompt stay off after it (a run that only listens, a DAC run [design 12.3]):
        # only an analyzer that was armed is armed again, to the same ceiling (the program's own)
        armed_to = qa.ceiling_dbv
        armed_on = getattr(qa, "armed_channels", "LR")          # and the outputs it was armed for, the same again after
        qa.disarm()
        if info.get("steps") is not None:          # a stop shown as steps: its words are its banner's, flattened once
            text = self._spoken(info)
            info = {k: v for k, v in info.items() if k != "ownHead"}
        with self.lock:
            job.prompt_n += 1
            job.state, job.prompt, job.asked = "waiting", self._prompt_of(text, info, job.prompt_n), True
            job.last_prompt = job.prompt               # what it last stopped for, for the words when the hookup goes
            job.answer, job.choice = None, None
            job.asked_step = info.get("step")
            job.resume.clear()
            # the file a person is asked to play: the live prompt's and this computer's own log's, nowhere shared
            self._log("job", "Waiting: " + text, job=job.id, local={"file": info["file"]} if info.get("file") else None)
            self._bump()
        while not job.resume.wait(0.1):
            if job.cancel.is_set():
                raise E.Cancelled("cancelled at the prompt")
        if job.cancel.is_set():
            raise E.Cancelled("cancelled at the prompt")
        with self.lock:
            job.state, job.prompt = "running", None
            self._bump()
            # a DAC run plays too (to the DAC, on its own hookup [design 12.3]): its hookup is held to the same rule
            # an analyzer armed before the prompt played, whatever the page's settings now say the measurement does
            rearm = rearm and armed_to is not None
            plays = (rearm or any(E.needs_tone(m, self.settings) or self._dac_run(m) for m in job.measurements)
                     or str(job.hookup_key or "").startswith("dac|"))
            if plays and (self.hookup is None or self.hookup["key"] != job.hookup_key or self._hookup_key() != job.hookup_key):
                # Withdrawn, or the wiring or what's connected changed while it waited: nothing more plays.
                raise _HookupLost("The hookup was withdrawn or changed while the measurement waited: nothing more "
                                  "was played. Confirm the hookup and run it again.")
            if rearm:                                  # under the lock a withdrawal takes, as the check above
                if job.cancel.is_set():
                    raise E.Cancelled("cancelled at the prompt")
                qa.arm(armed_to, output=out_wiring, channels=armed_on)

    @staticmethod
    def _prompt_of(text: str, info: dict, n: int) -> dict:
        """A prompt as a job shows it: its words, its number and what it carries (info), with what a Continue must bring
        (needs): "choice" where it offers choices ({id, label}, buttons named for what they do), "answer" where something
        is to be typed (its `note` names what), "choice or answer" for both, None where only Done is asked. A plain
        Continue is never taken as an answer (the owner, 25 November): continue_job refuses one."""
        p = dict(info, text=text, n=n)
        said = " ".join(str(x) for x in list(info.get("caution") or []) + list(info.get("steps") or [])
                        + list(info.get("notes") or []) + list(info.get("after") or []))
        pins = sorted(set(re.findall(r"\b(?:IN|OUT) [LR](?:[+\u2212-]|±)?(?![\w])", said)), key=len, reverse=True)
        if pins:
            p["emphasis"] = pins
        choices = [{"id": str(c["id"]), "label": str(c["label"])} for c in (info.get("choices") or [])]
        if choices:
            p["choices"] = choices
        else:
            p.pop("choices", None)
        needs = info.get("needs")
        if needs is None:
            # a note is optional unless its step says it is required (noteRequired): the rule is about answers that
            # decide something
            needs = "choice" if choices else "answer" if info.get("note") and info.get("noteRequired") else None
        p["needs"] = needs
        return p

    @staticmethod
    def _answer_needed(jid: str, asked: dict, answer: Optional[str], choice: Any) -> None:
        """(the lock held) 400 answer_needed where a Continue doesn't bring what the prompt needs (_prompt_of), saying
        what is; 400 bad_request for a choice a prompt without choices is sent."""
        needs = asked.get("needs")
        choices = asked.get("choices") or []
        ids = [c["id"] for c in choices]
        if choice is not None and not isinstance(choice, str):
            raise ApiError(400, "bad_request", "choice: the id of one of the prompt's choices, as text.")
        if answer is not None and not isinstance(answer, str):
            raise ApiError(400, "bad_request", "answer: what was typed, as text.")
        if choice is not None and not choices:
            raise ApiError(400, "bad_request", f"Job {jid}'s prompt offers no choices: Continue once it is done "
                                               "(prompt, with no choice).")
        offered = "; ".join(f"{c['id']} ({c['label']})" for c in choices)
        typed = str(answer or "").strip()
        what = str(asked.get("note") or "the answer it asks for")
        if needs == "choice" and choice not in ids:
            raise ApiError(400, "answer_needed", f"Job {jid}'s prompt needs a choice, and a plain Continue isn't taken as "
                                                 f"one: send choice as one of {offered}. Nothing was carried on.")
        if needs == "answer" and not typed:
            raise ApiError(400, "answer_needed", f"Job {jid}'s prompt needs {what} typed (answer), and a Continue with "
                                                 "nothing typed isn't taken as one. Nothing was carried on.")
        if needs == "choice or answer" and not typed and choice not in ids:
            raise ApiError(400, "answer_needed", f"Job {jid}'s prompt needs {what} typed (answer), or a choice: "
                                                 f"{offered}. A plain Continue isn't taken as either. Nothing was carried on.")
        if choice is not None and choice not in ids:
            raise ApiError(400, "answer_needed", f"Job {jid}'s prompt offers no choice {choice!r}: send one of {offered}. "
                                                 "Nothing was carried on.")

    def continue_job(self, jid: str, by: Any = None, answer: Optional[str] = None, prompt: Any = None,
                     choice: Optional[str] = None) -> dict:
        """The person at the bench did what the waiting job asked (only they can say so). by: who said so, and how; without
        a usable one (see _by) the Continue is recorded as the project's operator, else this computer's user, never
        refused (round three, R2: the hookup's confirmation still needs one). answer: what they typed, where the prompt
        asked for something to note down (a recipe step's `note`, a reading taken by hand). prompt: the number of the
        prompt answered (prompt.n, as it was read): a Continue for a prompt no longer up (a second Continue for the stop
        before) carries nothing on and leaves the new prompt standing (409 prompt_changed). Over HTTP it is required;
        None here answers the one up. choice: the id of the choice made, where the prompt offers choices. A Continue
        without what the prompt needs (its `needs`) is refused, 400 answer_needed, and the prompt stays up."""
        if prompt is not None and (isinstance(prompt, bool) or not isinstance(prompt, int)):
            raise ApiError(400, "bad_request", "prompt: the number of the prompt answered (prompt.n of the job), a whole number.")
        with self.lock:
            job = self.jobs.get(jid)
            if job is None:
                raise ApiError(404, "no_such_job", f"No job {jid}.")
            if job.state != "waiting":
                raise ApiError(409, "not_waiting", f"Job {jid} isn't waiting for anything (it is {job.state}).")
            up = (job.prompt or {}).get("n")
            if prompt is not None and prompt != up:
                asks = f"“{(job.prompt or {}).get('text', '')}”"
                if isinstance(up, int) and 1 <= prompt < up:
                    # the Continue was meant for another stop (one already answered): nobody has read this one yet
                    raise ApiError(409, "prompt_changed", f"Job {jid}'s prompt changed since it was read: prompt {prompt} "
                                                          f"was answered already, and it now asks (prompt {up}): {asks} "
                                                          "Nothing was carried on.")
                # a number this job never showed: nothing changed, the Continue names none of its prompts
                raise ApiError(409, "prompt_changed", f"Job {jid} has shown no prompt {prompt}: the one up is prompt {up}, "
                                                      f"which asks: {asks} Nothing was carried on.")
            try:
                self._answer_needed(jid, job.prompt or {}, answer, choice)
            except ApiError as e:                      # a refusal is said in the log, so it stays reachable
                self._log("job", f"Refused a Continue ({e.code}): {e.message}", job=job.id)
                raise
            who, how = self._continued_by(by)
            job.answer = None if answer is None else str(answer).strip()[:200]
            job.choice = choice
            if choice is not None:
                job.answer = None                      # a choice made: what was typed beside it isn't the answer
            job.continued_by = who
            chose = next((c["label"] for c in (job.prompt or {}).get("choices") or [] if c["id"] == choice), None)
            self._log("job", f"Continued by {who}" + (f" ({how})" if how else "") + ": " + (job.prompt or {}).get("text", "")
                             + (f" Noted: {job.answer}" if job.answer else "") + (f" Chosen: {chose}" if chose else ""),
                      job=job.id, by=who)
            stage = getattr(self, "_demo_stage", None)
            fake = getattr(self.qa, "transport", None)
            asked = job.prompt or {}
            # what the simulation does for the person is done only at the measurement's own stop that asks for it (a
            # recipe stops for other things too: a load, a question, a step's instruction)
            swap = asked.get("measurement") == "zout" and asked.get("step") is None and asked.get("to") is not None
            if (self.settings["analyzer"]["demo"] and "zout" in (job.measurements or []) and asked.get("step") == "series"
                    and hasattr(fake, "dut_in")):
                # demo mode, the input's impedance: nobody can put a resistor in, so the simulation gains an input of 47 k
                # with 220 pF across it, fed through the resistor
                from qa403.dut import InputStage
                legs = 2.0 if ST.wiring(self.settings["path"])["out"] == "balanced" else 1.0
                fake.dut_in = InputStage(47e3, 220e-12, source_ohm=100.0 * legs)
                fake.dut_in.series_ohm = float(self.settings["zout"]["rs"]) * legs
                job.demo_in = fake
            elif stage is not None and self.settings["analyzer"]["demo"] and swap:
                # demo mode: nobody can swap a simulated load, so the simulation does it, to the step's second load; the
                # load it started on goes back at the end (a recipe's earlier load change may have noted it already)
                load2 = float(asked["to"])
                if getattr(job, "demo_restore", None) is None:
                    job.demo_restore = (stage, float(self.settings["session"].get("load") or 0) or None)
                stage.load_ohm = load2 if load2 > 0 else None
            if (self.settings["analyzer"]["demo"] and asked.get("measurement") == "cmrr" and asked.get("step") == "common mode"
                    and hasattr(fake, "cm_wired")):
                fake.cm_wired = True                 # demo mode: the simulation rewires its own input for common mode
                job.demo_cm = fake
            if self.settings["analyzer"]["demo"] and asked.get("step") == "restore":
                # demo mode: the bench put back as the hookup has it before the next round (see _bench_left), or the load
                # a round left connected taken off (prompt.load 0: a step that measures into none)
                if stage is not None and getattr(job, "demo_restore", None) is not None:
                    back = asked.get("load") if asked.get("load") is not None else self.settings["session"].get("load")
                    stage.load_ohm = float(back or 0) or None
                if getattr(job, "demo_in", None) is not None:
                    job.demo_in.dut_in = None
                if getattr(job, "demo_cm", None) is not None:
                    job.demo_cm.cm_wired = False
            job.state, job.prompt = "running", None      # at once: a wait on the job that follows doesn't see the old stop
            self._bump()
            job.resume.set()
            return job.public()

    def _analysis_differs(self, m: str, snap: dict) -> bool:
        return self._analysis_changed(m, snap, self.settings)

    @staticmethod
    def _new_series(job: Job, m: str) -> None:
        """A new curve begins (under the lock): the points so far are the last one's."""
        job.points, job.points_of, job.x_unit = [], m, None
        job.series += 1

    def _point(self, job: Job, p: dict) -> None:
        """A point of the sweep that is running, as it is measured."""
        with self.lock:
            if job.x_unit is None:
                job.x_unit = p.get("unit")
            job.points.append({k: v for k, v in p.items() if k != "unit"})
            self._bump()

    def job_points(self, jid: str, after: int = 0, series: Optional[int] = None) -> dict:
        """The points of the sweep a job is running, as far as it has got: what a graph draws while the run goes on.
        {job, state, measurement, series, xUnit, count, after, points}: points from index `after` on. series counts the
        curves the job has begun (each measurement of a sequence or a recipe, each pass of a repeat, each value of a
        nested sweep): when it has moved on, start again from 0. Asking with the series you have gets after 0 whenever
        it is no longer that one. The readings are the quick ones the sweep takes as it goes (readings: thdn, thd,
        gain, phase, level, xtalk, imd, by input); the run's results, when it ends, are the ones to keep."""
        with self.lock:
            job = self.jobs.get(jid)
            if job is None:
                raise ApiError(404, "no_such_job", f"No job {jid}.")
            try:
                after = max(0, int(after))
            except (TypeError, ValueError):
                raise ApiError(400, "bad_request", "after is a count of points already held: 0 or more.") from None
            if series is not None and series != job.series:
                after = 0
            after = min(after, len(job.points))
            return {"job": job.id, "state": job.state, "measurement": job.points_of, "series": job.series, "xUnit": job.x_unit,
                    "count": len(job.points), "after": after, "points": copy.deepcopy(job.points[after:]),
                    "readings": {k: {"label": v[0], "unit": v[1]} for k, v in E.POINT_READINGS.items()}}

    def job_info(self, jid: str) -> dict:
        with self.lock:
            job = self.jobs.get(jid)
            if job is None:
                raise ApiError(404, "no_such_job", f"No job {jid}.")
            return job.public()

    def wait_job(self, jid: str, timeout: float) -> dict:
        with self.lock:
            job = self.jobs.get(jid)
            if job is None:
                raise ApiError(404, "no_such_job", f"No job {jid}.")
        # until it ends, or stops to wait for the person at the bench (only they can carry it on: see continue_job)
        deadline = time.monotonic() + max(0.0, min(timeout, 600.0))
        while not job.done.wait(0.05):
            if (job.state == "waiting" and not job.cancel.is_set()) or time.monotonic() >= deadline:
                break
        return self.job_info(jid)

    def cancel_job(self, jid: str) -> dict:
        with self.lock:
            job = self.jobs.get(jid)
            if job is None:
                raise ApiError(404, "no_such_job", f"No job {jid}.")
            job.cancel.set()
            self._silence_job(job)
            return job.public()

    def _silence_job(self, job: Job) -> None:
        """(the lock held) A Stop of the job that is playing: the outputs disarmed at once, as withdrawing the hookup does.
        A stream it plays fades out now rather than at the end of its block, and nothing more it asks plays (a record
        refused as not armed, which the job takes as the Stop it is). One block already playing plays out."""
        if job is self.job and job.state in ("running", "waiting") and self.qa is not None:
            try:
                self.qa.disarm()
            except Exception:
                pass
        # a DAC measurement plays on the held stream, not from the analyzer's outputs [design 12.3, 12.6]: its feed is
        # stopped here too, under the lock the runner starts a feed under (ctx.play_gate), so none plays on after this
        st = job.dac_stream if job.state in ("running", "waiting") else None
        if st is not None:
            try:
                st.stop()
            except Exception:                          # noqa: BLE001  a stream already closed under it: nothing plays
                pass
        # the test files the program plays [design 4.3]: the play is stopped now, and nothing more plays in this job
        pl = getattr(job, "dac_player", None) if job.state in ("running", "waiting") else None
        if pl is not None:
            try:
                pl.halt()
            except Exception:                          # noqa: BLE001  a player already gone: nothing plays
                pass

    # -- DAC work [design 12.3, 12.4, 12.6, 4.1]: the hookup's refusals, the held stream and its restore, the DAC's
    # jobs and methods -------------------------------------------------------------------------------------------------
    DAC_GUARD = True                    # [design 4.1]: a guard process per open stream puts the device back if this process dies
    DAC_DEVICES, DAC_FILES, DAC_CACHE = "devices", "files", "cache"   # the folders of DAC work, under <config>/dac

    @staticmethod
    def char_arm_dbv() -> float:
        """[design 7.6]: the characterisation's loudest tone, what it would arm the outputs to with nothing else in
        the way: the generator's top range less the driver's output margin and the characterisation's own spare (+16.5
        dBV, unbalanced). What it arms them to is char_armed_dbv: never above the project's ceiling."""
        from qa403.analyzer import OUTPUT_MARGIN_DB
        from . import characterise as CH
        return float(P.OUTPUT_RANGES_DBV[-1] - OUTPUT_MARGIN_DB - CH.GEN_TOP_SPARE_DB)

    @classmethod
    def char_armed_dbv(cls, s: dict) -> float:
        """What the characterisation arms the outputs to under settings s: the lower of its loudest tone (char_arm_dbv)
        and the project's ceiling (settings.ceiling: 0 dBV unless the project raises it, and a raised ceiling is part of
        the hookup confirmed), as every run is held to it. A step whose tone would pass it is left out, saying so."""
        return float(min(cls.char_arm_dbv(), ST.ceiling(s)))

    def _dac_run(self, m: str, s: Optional[dict] = None) -> bool:
        """Whether measurement m plays to a DAC under settings s (those in force by default): a DAC's own measurement, or
        one that takes a digital source with one set [design 12.4]."""
        s = self.settings if s is None else s
        return m in ST.DAC_ONLY or (m in ST.DAC_CAPABLE and ST.dac_digital(s))

    def _need_analyzer_source(self, what: str) -> None:
        """(the lock held) 409 dac_source_set for something that plays from the analyzer's own outputs while a DAC is
        the source: the DAC hookup leaves those outputs unconnected [design 12.3]."""
        if ST.dac_digital(self.settings):
            raise ApiError(409, "dac_source_set", f"{what} plays from the analyzer's outputs, which the DAC hookup leaves "
                                                  "unconnected: choose Generator under Signal source, "
                                                  "and confirm that hookup, first.")

    def _plays_past_dac(self, m: str, s: dict) -> Optional[str]:
        """Why measurement m can't run under settings s that name a DAC as the source, or None: it plays from the
        analyzer's own outputs, which the DAC hookup leaves unconnected [design 12.3], so neither hookup covers it."""
        if ST.dac_digital(s) and m in PR.ANALOGUE_ONLY:
            from . import present_analog as PA            # (the page's own line: not read on a DAC project, and where instead)
            return "Not read on a DAC project. " + PA.ELSEWHERE[m]
        if ST.dac_digital(s) and m in PR.ANALOG2:
            from . import present_analog2 as A2           # (three of these five: the page's own line, as the four's)
            if m in A2.ELSEWHERE:
                return "Not read on a DAC project. " + A2.ELSEWHERE[m]
        if ST.dac_digital(s) and E.needs_tone(m, s) and not self._dac_run(m, s):
            return (f"{ST.TITLES.get(m, m)} plays from the analyzer's outputs, which the DAC hookup leaves unconnected: "
                    "choose Generator under Signal source, and confirm that hookup, to run it.")
        return None

    def _dac_ident(self, s: dict) -> Tuple[str, str]:
        """What a DAC check is for ([design 9.1]: L1 and L2 are the device's own at its format): the device and the
        format words."""
        from . import dacsource as DS
        return self._dac_device_id(s), DS.format_words(DS.dac_settings(s))

    def _dac_key(self, s: dict) -> Tuple[str, str, str]:
        """The key a DAC check counts under (a check counts for one device at one format, handover decision 13):
        _dac_ident's device and format words, and what else tells one DAC's hookup from another's: the simulated
        analyzer or the real one (a demo check never stands for the bench, nor the reverse), the output used
        (dac.output: L2 is that output's own), and on the test-file route in demo the simulated DAC that plays the
        files (dac.device, as _dac_ctx picks it; the route's own device id names no DAC). The program's own key."""
        from . import dacsource as DS
        d = DS.dac_settings(s)
        demo = bool((s.get("analyzer") or {}).get("demo"))
        rig = ("demo" if demo else "bench") + "|" + str(d.get("output") or "Unbalanced")
        to = self._dac_files_device(s)
        if d.get("source") == "Test files" and demo:
            from dac.sim.presets import DEMO_DACS
            want = str(d.get("device") or "")
            rig += "|" + next((dev.id for dev, _ in DEMO_DACS if dev.id == want), DEMO_DACS[0][0].id)
        player = self._dac_player_of(s)
        if player:
            # [design 4.3]: who played the files: a check made with the other player is not this one's (another
            # destination, another chain), and one kept before it was a setting was the person's
            rig += f"|player {player}"
        if to:
            # (since 0.30.0) the device this computer played the files to itself, with sole use: a check made with
            # macOS's player, or to another device, is not this one's
            rig += f"|to {to}"
        return self._dac_ident(s) + (rig,)

    def _dac_not_checked(self, m: str, s: dict, checked_here: bool = False) -> Optional[str]:
        """(the lock held) [design 12.6]'s "the DAC has not been checked": why DAC measurement m can't play under
        settings s, or None. The `dac` check itself always may; another needs a `dac` run in the project for the device
        and format in force, or (checked_here) the `dac` check run earlier in the same job."""
        if m == "dac" or not self._dac_run(m, s):
            return None
        dev, fmt = self._dac_ident(s)
        dev = self._dac_device_name(s) or dev            # (said by its name, never its id)
        failed = getattr(self, "_dac_check_failed", {}).get(self._dac_key(s))
        last = self._dac_last(s)
        if failed is not None and (last is None or str(last[1] or "") <= failed[0]):
            # the latest check for this DAC and format could not be made: an older one doesn't stand for it
            when = self._when_words(failed[0])
            return (f"the latest DAC check for “{dev}” at {fmt}" + (f", tried {when}," if when else "")
                    + f" could not be made ({failed[1].rstrip('.')}), so its maximum input level "
                    f"and the path aren't known as they are now. Put right what it found, then run the DAC "
                    f"check again.")
        if checked_here:
            return None
        made = self._dac_checked_otherwise(s) if last is None else None
        if made:
            return (f"this project's DAC check for “{dev}” at {fmt} was made {made}, so its maximum input level and the path aren't "
                    f"known for the DAC as set up now. Run the DAC check again as it is set up (POST /api/v1/dac/check), or "
                    f"put it before {ST.TITLES.get(m, m)} in the same job.")
        if last is None:
            return (f"this project has no DAC check (the dac measurement) for “{dev}” at {fmt}, so its maximum input level and "
                    f"the path aren't known. Run the DAC check first (POST /api/v1/dac/check), or put it before "
                    f"{ST.TITLES.get(m, m)} in the same job.")
        bad = self._dac_failed_paths(last[2])
        if bad:
            # [design 6]: only "failed" stops a measurement, and a measurement that depends on the check stops with it.
            # Which check, and when, so the words can't read as a new finding (the owner, 26 November)
            when = self._when_words(last[1])
            return (f"the last DAC check for “{dev}” at {fmt}, run {last[0]}" + (f" of {when}" if when else "")
                    + f", failed its path {'checks' if len(bad) > 1 else 'check'} ({', '.join(bad)}), so a measurement "
                    "through that path would be of the path. Put right what it found, then run the DAC check again.")
        return None

    @staticmethod
    def _dac_failed_paths(res: dict) -> List[str]:
        """The path checks a `dac` run's results say "failed", by name, but for those of word length: a word length
        the check found is carried into later runs as the DAC's input word length, and they dither at it and say so
        [AES17 3.7, 5.1.3, 6.7.3 b; design errata E8]. The program's own reading of [design 6]'s "only failed stops a
        measurement" for the checks a device check makes."""
        out = []
        for c in ((res or {}).get("dac") or {}).get("paths") or []:
            if isinstance(c, dict) and c.get("word") == "failed" and not str(c.get("name", "")).startswith(
                    DAC_WORD_LENGTH_CHECKS):
                out.append(str(c.get("name")))
        return out

    def _dac_start(self, ms: List[str], s: dict) -> Optional[dict]:
        """(the lock held, nothing running) What starting a job with DAC runs does before it begins, whatever starts it
        (Run, Repeat, a sequence, a recipe): [design 7.1]'s switch to dac.capture through the settings, then the device
        s names opened and held [design 4.1]. A refusal from the device puts the capture rate back, so nothing is left
        changed. The switch made ({fromHz, toHz}), or None."""
        if not any(self._dac_run(m, s) for m in ms):
            return None
        was = dict(self.settings["analyzer"])
        switched = self._dac_capture_rate(s)
        try:
            self._dac_hold(dict(s, analyzer=dict(self.settings["analyzer"])))
        except ApiError:
            if switched is not None:
                self.patch_settings({"analyzer": {k: was[k] for k in ("rate", "capture384") if k in was}}, record=False)
                self._log("analyzer", f"Analyzer sample rate put back to {was['rate'] / 1000:g} kHz: the DAC run was refused.")
            raise
        return switched

    def _dac_settle_hold(self, why: str = "the signal no longer comes from that audio device") -> None:
        """(the lock held) The held stream let go of once the settings no longer play to it (another route, or the
        analyzer outputs again, or demo mode switched): in demo the held DAC is the simulated analyzer's source, so
        analogue runs would read it. Never under a job that is playing on it: then at its end, or the next start."""
        held = self._dac_held
        if held is None:
            return
        s = self.settings
        from . import dacsource as DS
        if (DS.dac_settings(s).get("source") == "Audio device" and held.get("demo") == bool(s["analyzer"].get("demo"))
                and held["key"][0] == self._dac_device_id(s)):
            return                                     # (another device chosen: the held one goes back at once)
        job = self.job
        if job is not None and job.state in ("running", "waiting") and job.dac_stream is held["stream"]:
            return
        self._dac_let_go(why)

    def _need_dac_source(self, m: str) -> None:
        """(the lock held) 400 dac_source_needed: a DAC's own measurement with the analyzer's outputs as the source."""
        if not ST.dac_digital(self.settings):
            from . import dacsource as DS
            raise ApiError(400, "dac_source_needed", DS.SOURCE_NEEDED_WORDS.format(title=ST.TITLES.get(m, m)))

    def _need_dac_ok(self, m: str) -> None:
        """(the lock held) A DAC measurement plays only with a digital source (400 dac_source_needed) and the DAC's
        hookup confirmed (409 dac_hookup_not_confirmed) [design 12.3, 12.6]."""
        if m in ST.DAC_ONLY:
            self._need_dac_source(m)
        if self._dac_run(m):
            self._audio_refresh()                      # (the player, the device and its extra check as attached now)
        if self._dac_run(m) and not self.hookup_holds():
            raise ApiError(409, "dac_hookup_not_confirmed", "Confirm the DAC hookup before anything plays to the DAC: "
                                                            "GET /api/v1/hookup, then POST /api/v1/hookup/confirm.")

    @staticmethod
    def _dac_error(e: Exception) -> ApiError:
        """A refusal from the sink or app.dacsource as the API answers it: its code (409, or 400 for a source or a format
        asked wrongly) and words, with the condition that failed where there is one."""
        from dac.errors import NotBuilt
        code = "dac_not_built" if isinstance(e, NotBuilt) else (getattr(e, "code", None) or "dac_refused")
        details = getattr(e, "details", None) or {}
        cond = details.get("condition") or (getattr(getattr(e, "refused", None), "code", None) if code == "dac_path_not_exact" else None)
        extra = {"condition": cond} if cond else {}
        return ApiError(400 if code in ("dac_source_needed", "dac_format_not_offered") else 409, code,
                        getattr(e, "words", None) or str(e), **extra)

    def _dac_folder(self) -> Path:
        """Where DAC work keeps its devices' state and restore records, its test files and its DSD cache: <config>/dac,
        or a folder of this session's own (removed at quitting) when the store keeps nothing on disk."""
        if self.store.config_dir is not None:
            return self.store.config_dir / "dac"
        if self._dac_tmp is None:
            import tempfile
            self._dac_tmp = Path(tempfile.mkdtemp(prefix="timbrescope-dac-"))
        return self._dac_tmp

    def _dac_dir(self, sub: str) -> Path:
        p = self._dac_folder() / sub
        p.mkdir(parents=True, exist_ok=True)
        return p

    # The computer's devices by id as last listed: (name, transport, drives something that plays aloud), so the
    # hookup's checks (worded from the settings alone) name the device by its name and connection, never its id
    _AUDIO_NAMES: Dict[str, Tuple[str, str, bool]] = {}
    # whether the controller last made has the computer's audio layer (asked for by name): without one the test files
    # are played by macOS's own player, so no device is named in the hookup's checks or key (_dac_files_device)
    _AUDIO_ON = False

    def _audio_applier(self) -> Optional[str]:
        """The restore records' applier of the controller's own audio layer ("coreaudio:", "fakehal:<file>"), or
        None without one."""
        name = getattr(self, "audio_layer", None)
        if not name:
            return None
        return f"fakehal:{name[len('fake:'):]}" if str(name).startswith("fake:") else f"{name}:"

    def _dac_source_now(self, s: dict) -> Optional[str]:
        """(the lock held) The data source of the device a real route plays to, as listed now ("" for none said), or
        None where no device of this computer's is played to."""
        d = s.get("dac") or {}
        to = self._dac_files_device(s) if d.get("source") == "Test files" else (
            str(d.get("device") or "") if d.get("source") == "Audio device" and not s["analyzer"].get("demo") else "")
        if not to or not getattr(self, "audio_layer", None):
            return None
        return next((str(x.get("source") or "") for x in self._audio_list() if x.get("id") == to), None)

    def _dac_expect_source(self) -> Optional[str]:
        """(the lock held) The output's source the confirmed hookup holds the run to, or None."""
        return (self.hookup or {}).get("source")

    def _dac_device_missing(self, s: dict) -> Optional[str]:
        """(the lock held) On a real route that plays to a device of this computer's (the audio-device route, and test
        files this computer plays itself, where it has its audio layer): why no device can be played to, in plain
        words (the layer failed; none chosen; the one chosen is not attached), or None. The demo chooses for itself."""
        if s["analyzer"].get("demo") or not ST.dac_digital(s):
            return None
        d = s.get("dac") or {}
        route_device = d.get("source") == "Audio device"
        files_itself = (d.get("source") == "Test files" and str(d.get("player") or "I play them") == "This computer"
                        and bool(getattr(self, "audio_layer", None)))
        if not (route_device or files_itself):
            return None
        failed = self._audio_failed()
        if failed:
            return failed
        if not getattr(self, "audio_layer", None):
            return None                                # (no layer on purpose: the audio-device route says not built)
        dev = str(d.get("device") or "").strip()
        if not dev:
            return CHOOSE_DEVICE_WORDS
        if dev not in self._dac_attached(False):
            return NOT_ATTACHED_WORDS
        return None

    # The computer's audio layer, asked for by name when the controller is made (audio_layer): "coreaudio" (macOS's
    # Core Audio, as the app starts it on a Mac), "fake:<state file>" (the fake, for pictures and tests), or None (no
    # audio devices: the suite, a self-test, another system). Nothing loads the real layer unless it is named here.
    AUDIO_LIST_S = 1.0                  # the devices' list is read from the layer at most this often (the program's choice)

    def _audio_hal(self) -> Any:
        """The audio layer the controller was made with, made on first use; None when there is none (or it could not
        be loaded: its reason kept in _audio_why)."""
        name = getattr(self, "audio_layer", None)
        if not name:
            return None
        hal = getattr(self, "_audio_hal_obj", None)
        if hal is None:
            try:
                from dac.sink.hal import layer
                hal = (layer("fake", state_file=name[len("fake:"):]) if str(name).startswith("fake:")
                       else layer(str(name)))
            except Exception as e:                     # noqa: BLE001  asked for and failed: said, never a fallback
                self._audio_why = str(e)
                return None
            self._audio_hal_obj = hal
        return hal

    def _audio_failed(self) -> Optional[str]:
        """Why the computer's audio layer, asked for, can't be used (it failed to load, or a listing of its devices
        failed), in plain words; None when it is in use or was never asked for. A layer asked for and failed is never
        taken for "no layer": a run by this computer is then refused, never played by macOS's own player."""
        if not getattr(self, "audio_layer", None):
            return None
        if self._audio_hal() is None:
            return AUDIO_FAILED_WORDS.format(why=getattr(self, "_audio_why", "") or "it could not be loaded")
        why = getattr(self, "_audio_list_why", None)
        return AUDIO_FAILED_WORDS.format(why=why) if why else None

    def _audio_list(self, fresh: bool = False) -> List[dict]:
        """The computer's audio output devices as the window lists them (dac.sink.device.describe), read from the layer
        at most once every AUDIO_LIST_S; [] with no layer, or when it can't be read."""
        hal = self._audio_hal()
        if hal is None:
            return []
        import time as _time
        got = getattr(self, "_audio_list_cache", None)
        if got is not None and not fresh and _time.monotonic() - got[0] < self.AUDIO_LIST_S:
            return got[1]
        try:
            from dac.sink.device import describe
            out = describe(hal)
            self._audio_list_why = None
        except Exception as e:                         # noqa: BLE001  a list that can't be read: said (_audio_failed)
            out = []
            self._audio_list_why = f"its devices could not be listed ({e})"
        self._audio_list_cache = (_time.monotonic(), out)
        # (the devices' names and kinds, for the hookup's checks, which are worded from the settings alone)
        self._AUDIO_NAMES.update({d["id"]: (str(d.get("name") or ""), str(d.get("transport") or ""),
                                             bool(d.get("drives"))) for d in out})
        return out

    def _audio_name(self, uid: Any) -> str:
        """A device of the computer's by its name as the system gives it (never its identifier, which can carry a
        serial), or "the device chosen"."""
        return next((str(x.get("name")) for x in self._audio_list() if x.get("id") == uid and x.get("name")),
                    "the device chosen")

    def _dac_attached(self, demo: bool) -> List[str]:
        """The audio devices attached, by id: the simulated DACs in demo mode; otherwise the computer's audio output
        devices, where the program has its audio layer (none without one)."""
        if not demo:
            return [d["id"] for d in self._audio_list()]
        from dac.sim.presets import DEMO_DACS
        return [dev.id for dev, _ in DEMO_DACS]

    def _dac_devices(self, demo: bool) -> List[dict]:
        if not demo:
            return list(self._audio_list())
        from dac.sim.presets import DEMO_DACS
        return [dev.to_json() for dev, _ in DEMO_DACS]

    def _dac_restore_at_start(self, demo: bool) -> None:
        """[design 4.1]: restore records an earlier session left (it ended without giving its device back) are applied
        now where the device is attached and its writer gone, and the person told in the log and the alerts; the rest
        are kept, to be applied when the device is next seen, or dismissed (dac_dismiss)."""
        if self.store.config_dir is None:
            return
        folder = self.store.config_dir / "dac" / self.DAC_DEVICES
        if not folder.is_dir():
            return
        try:
            from dac.sink import restore as RS
            now, later = RS.pending(folder, self._dac_attached(demo))
        except Exception as e:                         # noqa: BLE001  a folder that can't be read is said, never fatal
            self._log("dac", f"The DAC restore records couldn't be read: {e}")
            return
        own = self._audio_applier()
        for p, rec in now:
            if RS.held_here(p):                        # this very process's own session's record: not one left behind
                continue
            if rec.applier_kind in ("coreaudio", "fakehal") and rec.applier != own:
                continue                               # (a record of another layer is never applied through this one)
            name = rec.device_name or rec.device_id
            try:
                ok = RS.apply_file(p)
            except RS.OutsideFolder as e:              # it names a file outside the DAC folder: refused, kept, said
                self._log("dac", f"{name}'s settings from an earlier session were not put back: {e}",
                          device=rec.device_id)
                continue
            except Exception:                          # noqa: BLE001  an applier that fails: the record is kept
                ok = False
            if ok:
                self._log("dac", f"{name}'s settings were put back as an earlier session found them: that session ended "
                                 "without giving the device back, so its rate, format, volume and mute are as they were "
                                 "before it.", device=rec.device_id)
                self._alert("dacRestored", name)
            else:
                self._log("dac", f"{name}'s settings from an earlier session couldn't be put back: the record is kept, "
                                 "to be tried again at the next start, or dismissed.", device=rec.device_id)
                if rec.applier_kind in ("coreaudio", "fakehal"):
                    from dac.sink import device as DVS
                    left = list(DVS.LAST.get(rec.device_id, ([], []))[0])
                    if left:
                        DVS.notice("dacNotPutBack", DVS.not_put_back_words(name, left))
        self._dac_notices()
        for _, rec in later:
            self._log("dac", f"{rec.device_name or rec.device_id}'s settings from an earlier session are kept to be put "
                             "back when the device is next attached (or dismissed).", device=rec.device_id)

    def _dac_pending(self) -> List[dict]:
        """The restore records waiting [design 4.1], each with why: not this session's own open stream."""
        if self.store.config_dir is None and self._dac_tmp is None:
            return []
        folder = self._dac_folder() / self.DAC_DEVICES
        if not folder.is_dir():
            return []
        try:
            from dac.sink import restore as RS
            attached = set(self._dac_attached(bool(self.settings["analyzer"].get("demo"))))
            out = []
            for p, rec in RS.read_records(folder):
                if RS.held_here(p):
                    continue
                why = ("another session holds the device" if RS.writer_running(p) else
                       "the device is not attached" if rec.device_id not in attached else "waiting to be put back")
                out.append({"deviceId": rec.device_id, "deviceName": rec.device_name, "made": rec.made, "why": why})
            return out
        except Exception:                              # noqa: BLE001  never a reason for GET /state to fail
            return []

    def dac_dismiss(self, device: Optional[str] = None) -> dict:
        """Dismiss the restore records kept for a device not attached ([design 4.1]: the person may), or all of them:
        nothing is put back for them. One another running session holds is never dismissed."""
        from dac.sink import restore as RS
        with self.lock:
            folder = self._dac_folder() / self.DAC_DEVICES
            gone = []
            for p, rec in RS.read_records(folder) if folder.is_dir() else []:
                if RS.held_here(p) or RS.writer_running(p) or (device is not None and rec.device_id != device):
                    continue
                if RS.remove(p):
                    gone.append(rec.device_id)
                    self._log("dac", f"{rec.device_name or rec.device_id}'s settings from an earlier session were "
                                     "dismissed: they won't be put back.", device=rec.device_id)
            self._bump()
            return {"dismissed": gone, "dac": self.dac_info()}

    def _dac_hold(self, s: dict):
        """(the lock held) The stream the session holds on the audio device the settings name ([design 4.1, 6.1]: sole
        use taken, the volume at unity, its settings as found in a restore record, a guard watching), opened on first
        use through app.dacsource and kept until Release, quitting, or another device or format. None for the test-file
        route. A refusal is the API's error (dac_device_busy, dac_device_gone, dac_path_not_exact with its condition,
        ...)."""
        from . import dacsource as DS
        from dac.errors import Refused
        d = DS.dac_settings(s)
        if d.get("source") != "Audio device":
            return None
        missing = self._dac_device_missing(s)
        if missing:
            raise ApiError(409, "dac_device_gone", missing)
        qa = self._need_qa()
        want = (self._dac_device_id(s), DS.format_words(d))
        held = self._dac_held
        if held is not None:
            # the same analyzer object (a demo stream's DAC is attached to it), device and format: the one held
            if held["qa"] is qa and held["key"] == want and not getattr(held["stream"], "closed", False):
                # [design 4.2] steps 8 and 9: still as opened (sole use, rate, format, volume), or refused before anything
                # plays on it, and given back
                refused = DS.live_refusal(held["stream"])
                if refused is None:
                    return held["stream"]
                self._dac_let_go("it no longer read back as it was opened")
                raise self._dac_error(refused)
            self._dac_let_go("the analyzer was connected again" if held["qa"] is not qa else
                             "another device or format was chosen")
        try:
            sink = DS.sink_from_settings(s, qa, self._dac_dir(self.DAC_DEVICES), guard=self.DAC_GUARD,
                                         layer=self._audio_hal(), expect_source=self._dac_expect_source())
            import types
            _, stream = DS.sink_for(types.SimpleNamespace(settings=s, qa=qa, sink=sink))
        except (DS.Refusal, Refused) as e:
            self._dac_notices()                        # (a failed open says what it could not put back)
            raise self._dac_error(e) from None
        self._dac_held = {"stream": stream, "sink": sink, "qa": qa, "key": want, "since": _now(), "format": DS.format_words(d),
                          "demo": bool(s["analyzer"].get("demo"))}
        dev = getattr(stream, "device", None)
        self._log("dac", f"{getattr(dev, 'name', want[0])} is held for this session ({DS.format_words(d)}): sole use "
                         "taken and its volume at 0 dB; its settings as found are put back on Release or at quitting.",
                  device=getattr(dev, "id", want[0]))
        return stream

    def _dac_let_go(self, why: str) -> Optional[dict]:
        """(the lock held) Stop and close the held stream, which puts the device's settings back as found and removes
        its restore record [design 4.1]. What was let go of, or None when nothing was held."""
        held, self._dac_held = self._dac_held, None
        if held is None:
            return None
        st = held["stream"]
        dev = getattr(st, "device", None)
        name, did = getattr(dev, "name", "The DAC"), getattr(dev, "id", None)
        try:
            st.stop()
            st.close()
        except Exception as e:                         # noqa: BLE001  said, and the record stays for the next start
            self._log("dac", f"{name} couldn't be given back cleanly ({why}): {e}. Its restore record is kept.", device=did)
            return {"device": did, "name": name, "restored": False}
        ok = getattr(st, "restored_ok", None)
        self._log("dac", f"{name} given back ({why}): " + ("its settings are as they were found." if ok is not False else
                                                           "its settings couldn't be put back; the restore record is "
                                                           "kept, and the guard keeps trying."), device=did)
        self._dac_said_back(st)
        return {"device": did, "name": name, "restored": ok}

    def _dac_said_back(self, st: Any) -> None:
        """(the lock held) What a stream (or the program's player) given back left, said at once in the log and the
        window: each setting that could not be put back with what to do by hand (alert dacNotPutBack), each left as
        someone changed it since, the computer's default or alert-sound output moved (alert dacOutputMoved), a buffer
        the callback may still have held (kept, not freed)."""
        st = getattr(st, "closed_stream", None) if hasattr(st, "played_to") else st
        if st is None:
            return
        dev = getattr(st, "device", None)
        name, did = getattr(dev, "name", "The DAC"), getattr(dev, "id", None)
        for w in getattr(st, "left_alone", None) or []:
            self._log("dac", f"{name}: {w}.", device=did)
        for w in getattr(st, "notes", None) or []:
            self._log("dac", w, device=did)
        self._dac_notices()

    def _dac_notices(self) -> None:
        """(the lock held) What the device sink has to say, as alerts, the same for a failed open, a close and a
        recovery at the start: what could not be put back (dacNotPutBack) and the sound output moved
        (dacOutputMoved), each in the log too."""
        if "dac.sink.device" not in sys.modules:
            return
        from dac.sink.device import drain_notices
        for kind, words in drain_notices():
            self._log("dac", words)
            self._alert(kind, words)

    def _dac_capture_rate(self, s: Optional[dict] = None) -> Optional[dict]:
        """(the lock held, nothing running) [design 7.1]: switch the analyzer to the capture rate DAC work names
        (dac.capture of settings s, those in force by default) through the settings, as a change of rate on the Analyzer
        page would (a reconnect at that rate). {fromHz, toHz} when it switched, else None."""
        from . import dacsource as DS
        want = int(DS.dac_settings(self.settings if s is None else s).get("capture") or 192000)
        qa = self._need_qa()
        have = int(qa.sample_rate)
        if have == want:
            return None
        patch: Dict[str, Any] = {"rate": want}
        if want == P.CAPTURE_RATE:
            patch["capture384"] = "On"
        self.patch_settings({"analyzer": patch}, record=False)
        self._log("analyzer", f"Analyzer sample rate switched from {have / 1000:g} kHz to {want / 1000:g} kHz for DAC work "
                              "(the capture rate a DAC run needs).")
        return {"fromHz": have, "toHz": want}

    def _dac_run_read(self, sess: Session, rid: str) -> Optional[tuple]:
        """(the lock held) A `dac` run as read once: (when it was made, its results, (device id, format words, the rest
        of _dac_ident's key) it checked: the device and format its result names, else those of the settings it was
        made with; the rest from those settings, None where the record keeps none, so that it matches nothing)."""
        if self._dac_last_cache is None or self._dac_last_cache[0] != str(sess.path):
            self._dac_last_cache = (str(sess.path), {})
        cache = self._dac_last_cache[1]
        if rid not in cache:
            try:
                rec = sess.run_record(rid)
                res = rec.get("results") or {}
                dd = res.get("dac") or {}
                dev = (dd.get("device") or {}).get("id") if isinstance(dd.get("device"), dict) else None
                fmt = dd.get("format") if isinstance(dd.get("format"), str) else None
                s = rec.get("settings") or {}
                rig = None
                if isinstance(s.get("dac"), dict) and isinstance(s.get("analyzer"), dict):
                    d_id, d_fmt, rig = self._dac_key(s)
                    dev, fmt = dev or d_id, fmt or d_fmt
                cache[rid] = (rec.get("created"), res, (dev, fmt, rig))
            except Exception:                          # noqa: BLE001  a run that can't be read gives no levels
                cache[rid] = None
        return cache[rid]

    def _dac_last(self, s: Optional[dict] = None) -> Optional[Tuple[str, Optional[str], dict]]:
        """(the lock held) The open project's last `dac` run for the device and format of settings s (those in force by
        default): (its id, when it was made, its results), or None. Another DAC's check, or this one's at another
        format, is not this one's ([design 9.1]: L1 and L2 are the device's own; [design 0, rule 1]), nor one made on the
        other analyzer, output or simulated player (_dac_key)."""
        sess = self.session
        if sess is None:
            return None
        s = self.settings if s is None else s
        want = self._dac_key(s)
        for r in reversed(sess.runs):
            if r.get("meas") != "dac":
                continue
            got = self._dac_run_read(sess, r["id"])
            if got is not None and got[2] == want:
                return r["id"], got[0], got[1]
        return None

    def _dac_checked_otherwise(self, s: Optional[dict] = None) -> Optional[str]:
        """(the lock held) Where the project holds no check under _dac_key for settings s but its last check for the same
        device and format was made otherwise: how, in words ("on the unbalanced output", "in demo mode", "with another
        simulated DAC playing the files (“...”)"), for [design 12.6]'s refusal naming its cause; else None."""
        sess = self.session
        if sess is None:
            return None
        s = self.settings if s is None else s
        want = self._dac_key(s)
        for r in reversed(sess.runs):
            if r.get("meas") != "dac":
                continue
            got = self._dac_run_read(sess, r["id"])
            if got is None or got[2][:2] != want[:2] or not isinstance(got[2][2], str):
                continue
            was, now = got[2][2].split("|"), want[2].split("|")
            said = []
            pw = next((x[7:] for x in was if x.startswith("player ")), None)
            pn = next((x[7:] for x in now if x.startswith("player ")), None)
            tw = next((x[3:] for x in was if x.startswith("to ")), None)
            tn = next((x[3:] for x in now if x.startswith("to ")), None)
            was = [x for x in was if not x.startswith(("player ", "to "))]
            now = [x for x in now if not x.startswith(("player ", "to "))]
            if pw != pn and pw:
                said.append("with the files played by you" if pw == "I play them" else
                            "with the files played by this computer")
            elif tw != tn:
                said.append("with the files played to another device" if tw else
                            "with the files played by macOS's own player")
            if was[0] != now[0]:
                said.append("in demo mode" if was[0] == "demo" else "on the analyzer, not in demo mode")
            if was[1:2] != now[1:2]:
                said.append(f"on the {was[1].lower()} output" if len(was) > 1 else "on another output")
            if was[2:] != now[2:] and was[0] == now[0] == "demo":
                from dac.sim.presets import DEMO_DACS
                name = next((dev.name for dev, _ in DEMO_DACS if was[2:] and dev.id == was[2]), None)
                said.append("with another simulated DAC playing the files" + (f" (“{name}”)" if name else ""))
            return ", and ".join(said) or None
        return None

    def _dac_levels(self, s: Optional[dict] = None) -> Optional[dict]:
        """(the lock held) L1 and L2 from the last `dac` run's record for the device and format of settings s
        (aes17.max_levels; [AES17 6.2.1, 6.2.6; design 9.1]): {l1Dbfs, l2V, l2VByChannel, l2BasisRange, gainDbVfs,
        gainDbVfsByChannel, bitsInUse}, a None inside meaning not known; None when no `dac` run was made for them. The
        gain the check measured gives every later run's full scale in volts, as the window's (GET /state's gainDbVfs,
        read from the same result's channels when the record has none), so a DAC compressing at L1 under full scale
        reads the same in both."""
        last = self._dac_last(s)
        if last is None:
            return None
        res = last[2].get("dac") or {}
        rec = res.get("record") or {}
        chans = last[2].get("channels") or {}
        by = rec.get("gainDbVfsByChannel") if isinstance(rec.get("gainDbVfsByChannel"), dict) else None
        if not by:
            by = {c: (chans.get(c) or {}).get("gainDbVfs") for c in ("L", "R")}
            by = {c: v for c, v in by.items() if isinstance(v, (int, float)) and math.isfinite(v)} or None
        gain = rec.get("gainDbVfs")
        if gain is None and by:
            gain = by.get("L", by.get("R"))
        return {"l1Dbfs": rec.get("l1Dbfs"), "l2V": rec.get("l2V"), "l2VByChannel": rec.get("l2VByChannel"),
                # [design 7.2 item 7]: the range whose basis each L2 is kept on (aes17.max_levels), so a later run puts
                # it on its own tone's range by the steps between the two, never twice
                "l2BasisRange": rec.get("l2BasisRange"),
                "gainDbVfs": gain, "gainDbVfsByChannel": by, "bitsInUse": self._dac_bits_in_use(res),
                # [design 4.3]: the lead-in the check's plays needed (the program playing the test files): the next
                # run's plays start with it
                "leadIn": (rec.get("plays") or {}).get("leadIn") if isinstance(rec.get("plays"), dict) else None}

    @staticmethod
    def _dac_bits_in_use(res: dict) -> Optional[int]:
        """[AES17 6.7.3 b]'s bits in use, as the `dac` run's toggle check (path.toggle) found them: its figures'
        bitsInUse in the run's path checks; None when the check wasn't run or found none (carried into later runs'
        context, as L1 and L2 are, for the procedures that judge against the input word length
        [AES17 3.7, 5.1.3; design errata E8]). Only a word length the check found is carried: "confirmed" (every bit to
        the stream's in use) or "failed" (the toggles stop in use there). With "cannot tell" or "not shown" the figure
        is only a lower bound (the bits shown before the noise or the last toggle played), and later runs dithering at
        it would dither too coarsely [AES17 5.1.3, 3.7], so None: they fall back as when no check was run. Each channel's
        count stands with its own word (the check's figures "channels"): the check fails on one channel while the
        other's count is a lower bound, so a word length is carried only where every channel's is found. This holds
        too for a "cannot tell" whose every toggle is seen by the standard's criterion (bitsByCriterionFound) and whose
        only doubt is that a shorter word's dither explains the later toggles: the width the noise proves is a lower
        bound, never the input word length a run dithers at [AES17 3.7, 5.1.3, 6.7.3 b; design errata E8]."""
        def whole(n: Any) -> bool:
            return isinstance(n, (int, float)) and not isinstance(n, bool) and math.isfinite(n)
        for c in res.get("paths") or []:
            if isinstance(c, dict) and c.get("name") == TOGGLE_CHECK:
                figs = c.get("figures") or {}
                per = figs.get("channels")
                if c.get("word") not in TOGGLE_WORD_FOUND:
                    return None
                # [design 6.2]: nor where the check did not find it, or a channel's later toggles are what a shorter
                # word's dither explains (a run stored before the check said so may still call that count "failed")
                if figs.get("bitsInUseFound") is False or (isinstance(per, dict) and any(
                        isinstance(v, dict) and v.get("ditheredFrom") is not None for v in per.values())):
                    return None
                if isinstance(per, dict) and per:
                    # both channels of the stereo stream, each with its own count found: one channel's alone is not
                    # the path's word length
                    ns = [per.get(c).get("bitsInUse") if isinstance(per.get(c), dict)
                          and per[c].get("word") in TOGGLE_WORD_FOUND else None for c in ("L", "R")]
                    return int(min(ns)) if all(whole(n) for n in ns) else None
                n = figs.get("bitsInUse")
                if whole(n):
                    return int(n)
        return None

    def _dac_highest_sacd(self, s: dict) -> Optional[Tuple[float, str]]:
        """(the lock held) [design 9.2]: the highest usable level in dB SA-CD for the device and format of settings s,
        from the open project's latest run whose record carries one: (the level, that run's id), or None.
        [design 10.3 S2] plays above 0 dB SA-CD only in the DSD level sweep (tvl), never in the check, so the check
        alone never gives it."""
        sess = self.session
        if sess is None:
            return None
        want = self._dac_key(s)
        for r in reversed(sess.runs):
            if r.get("meas") == "dac":
                continue
            got = self._dac_run_read(sess, r["id"])
            if got is None or got[2] != want:
                continue
            v = ((got[1].get("dac") or {}).get("record") or {}).get("l1DbSacd")
            if isinstance(v, (int, float)) and math.isfinite(v):
                return float(v), r["id"]
        return None

    def _dac_dsd_rates(self, s: dict) -> Optional[dict]:
        """(the lock held) [design 10.3 S10]: what the open project's earlier DSD runs for the device of settings s read
        at each DSD rate (the dsdRateFigures each run's record keeps), merged with the latest first
        (dac.meas.dsd.merge_rates); None when there are none. Only DSD measurements' runs are read, each once
        (_dac_run_read)."""
        sess = self.session
        if sess is None:
            return None
        from . import dacanalyse as DA
        from dac.meas import dsd as DSDM
        dsd_meas = {k.split("/")[0] for k in DA.PROCEDURES if k.endswith("/dsd")}
        dev, _, rig = self._dac_key(s)
        figs = []
        for r in sess.runs:
            if r.get("meas") not in dsd_meas:
                continue
            got = self._dac_run_read(sess, r["id"])
            if got is None or (got[2][0], got[2][2]) != (dev, rig):
                continue
            rec = ((got[1].get("dac") or {}).get("record") or {})
            if isinstance(rec.get("dsdRateFigures"), dict):
                figs.append(_dsd_rate_readings(rec["dsdRateFigures"], (got[1].get("dac") or {}).get("results")))
        return DSDM.merge_rates(figs) or None

    def _char_for_dac(self, rate: int, wiring: str) -> Tuple[Optional[dict], Optional[str]]:
        """(the lock held) The connected unit's characterisation for a DAC run at that rate and wiring, and why none
        when none (CH.for_dac): only a record that stands current for the firmware the unit runs now (or current with
        points left out, said as skipped) is handed to it; one out of date is treated as none, its figures "not
        judged" against it. The serial is only ever a key in the baselines."""
        from . import characterise as CH
        qa = self.qa
        try:
            fig = CH.kept(self.store, int(rate), wiring, unit=qa.info.serial if qa is not None and qa.info else "")
        except Exception:                              # noqa: BLE001  none readable: the run says so
            return None, "The analyzer's characterisation couldn't be read: DAC figures are not judged against it."
        return CH.for_dac(fig, wiring, firmware=self._unit_firmware(qa))

    @staticmethod
    def _unit_firmware(qa) -> Any:
        """The connected unit's firmware as standing() takes it: CH.FIRMWARE_UNREAD when it can't be read, never
        assumed equal to a record's."""
        from . import characterise as CH
        fw = getattr(qa, "firmware", None) if qa is not None else None
        return CH.FIRMWARE_UNREAD if fw is None else fw

    def _dac_ctx(self, job: Job, m: str, snap: dict, qa, ctx) -> Callable[[], None]:
        """Give a DAC measurement's context what app.dacsource reads: the held stream as ctx.sink
        (the audio-device route), the folders of DAC work, the unit's characterisation at this rate and wiring, and L1
        and L2 from the last `dac` run. In demo mode the test-file route's prompts are answered by the simulated player
        standing in for the person. Returns what to do once the measurement has played."""
        from . import characterise as CH
        from . import dacsource as DS
        d = DS.dac_settings(snap)
        undo: List[Callable[[], None]] = []
        with self.lock:
            ctx.dac_state_dir = self._dac_dir(self.DAC_DEVICES)
            ctx.dac_files_dir = self._dac_dir(self.DAC_FILES)
            ctx.dac_cache_dir = self._dac_dir(self.DAC_CACHE)
            # [design 4.3]: the sets written for a player the test-file route takes its files from where one holds the
            # whole run (app.dacsource._exported_set): the last written, then the project's default for this format
            ctx.dac_export_dirs = [getattr(self, "_dac_exported", None)] + (
                [self.session.path / "recordings" / f"DAC test files, {DS.format_words(d)}"] if self.session is not None else [])
            # the lock the hookup is withdrawn (and a job stopped) under: the runner's last check of the stop and the
            # DAC feed's start are taken under it, so no feed starts after a withdrawal has returned
            ctx.play_gate = self.lock
            ctx.dac_levels = self._dac_levels(snap)
            ctx.dac_dsd_rates = self._dac_dsd_rates(snap) if d.get("format") == "DSD" else None
            ctx.characterisation, ctx.characterisation_why = self._char_for_dac(int(qa.sample_rate),
                                                                                ST.wiring(snap["path"])["in"])
            ctx.sink = None
            if d.get("source") == "Audio device":
                try:
                    stream = self._dac_hold(snap)
                except ApiError as e:
                    raise DS.Refusal(e.code, e.message, **e.extra) from None
                ctx.sink = stream
                job.dac_stream = stream
        player = None
        if d.get("source") == "Test files":
            # [design 4.3]: the program plays the files itself (dac.player "This computer"): this computer's player,
            # or in demo the simulated one through the demo's DAC; nobody is asked
            sim = None
            if snap["analyzer"].get("demo"):
                from dac.sim.presets import DEMO_DACS
                want = str(d.get("device") or "")
                sim = next((mk for dev, mk in DEMO_DACS if dev.id == want), DEMO_DACS[0][1])()
            with self.lock:
                stuck = self._dac_stuck_player
                if stuck is not None and not stuck.stuck():
                    self._dac_stuck_player = stuck = None
            if stuck is not None:
                # [design 4.3]: a player that could not be stopped may still be playing: none other starts beside it
                raise DS.Refusal(DS.CODE_BUSY, DS.PLAYER_STUCK_WORDS)
            # on a real analyzer, with the computer's audio layer: the program's own player, to the device chosen
            # with sole use of it (its restore record and guard as for the audio-device route)
            dsink = None
            with self.lock:
                missing = self._dac_device_missing(snap) if sim is None else None
            if missing:
                raise DS.Refusal(DS.CODE_GONE, missing)
            if sim is None and self._audio_hal() is not None and DS.dac_settings(snap).get("player", DS.PLAYERS[0]) == DS.PLAYERS[0]:
                from dac.sink.device import DeviceSink
                with self.lock:
                    want_src = self._dac_expect_source()
                dsink = DeviceSink(self._audio_hal(), self._dac_dir(self.DAC_DEVICES), guard=self.DAC_GUARD,
                                   expect_source=want_src)
            player = DS.file_player(snap, qa, sim_dac=sim, **({"sink": dsink} if dsink is not None else {}))
            # [design 4.3]: every failed play's timings go to the log, and its record (at most a few to a run) into
            # the project's diagnostics, so one failed play can be looked at afterwards

            def dac_log(text: str) -> None:
                with self.lock:
                    self._log("dac", text, job=job.id)
            ctx.dac_log = dac_log
            if self.session is not None:
                ctx.dac_diag_root = self.session.path
                ctx.dac_diag_dir = self.session.path / "diagnostics" / "test-file plays"
            if player is not None:
                ctx.dac_player = player
                with self.lock:
                    job.dac_player = player
                    self._log("job", ("Demo: the simulated player plays each part as it comes up."
                                      if sim is not None else
                                      f"This computer plays each part to {self._audio_name(DS.dac_settings(snap).get('device'))} "
                                      "itself, with sole use of it, as it comes up." if dsink is not None else
                                      "This computer plays each part to its sound output as it comes up."), job=job.id)

                def let_go(p=player):
                    p.close()
                    with self.lock:
                        job.dac_player = None
                        self._dac_said_back(p)
                        if hasattr(p, "stuck") and p.stuck():
                            # its process could not be confirmed to have ended: held here, and no other player
                            # starts until it has
                            self._dac_stuck_player = p
                            self._log("dac", DS.PLAYER_STUCK_WORDS, job=job.id)
                    if hasattr(p, "detach"):
                        p.detach()
                undo.append(let_go)
        if player is None and d.get("source") == "Test files" and snap["analyzer"].get("demo"):
            play = DS.demo_player(ctx.dac_files_dir, sim, qa=qa)
            asked = ctx.pause

            def pause(text, info):
                if isinstance(info, dict) and info.get("number") is not None:
                    with self.lock:
                        self._log("job", f"Demo: the simulated player plays file {int(info['number'])} ({text}).", job=job.id)
                    play(int(info["number"]), Path(info["file"]).parent if info.get("file") else None)
                    return None
                return asked(text, info) if asked is not None else None
            ctx.pause = pause
            fake = getattr(qa, "transport", None)

            def detach():
                if getattr(fake, "source", None) is sim:
                    fake.source = None
            undo.append(detach)

        def done() -> None:
            for f in undo:
                f()
            job._playback()                            # the playback as it ended stays in the job's progress
            with self.lock:
                job.dac_stream = None
                self._dac_settle_hold()                # the route changed while it played: the device given back now
        return done

    def audio_devices(self) -> dict:
        """The computer's audio output devices and what each offers [design 12.6]: the simulated DACs in demo mode; on a
        real analyzer the computer's devices through its audio layer (dac.sink.device.describe), or none, with why,
        where the program has none."""
        with self.lock:
            demo = bool(self.settings["analyzer"].get("demo"))
            out = {"devices": self._dac_devices(demo), "source": (self.settings.get("dac") or {}).get("source"),
                   "demo": demo}
            if not demo and self._audio_failed():
                out["words"] = self._audio_failed()
            elif not demo and self._audio_hal() is None:
                from . import dacsource as DS
                out["words"] = DS.NOT_BUILT_WORDS
            elif not demo:
                out["default"] = next((x["id"] for x in out["devices"] if x.get("default")), None)
            return out

    def dac_info(self) -> dict:
        """The DAC as set up (GET /dac, and GET /state's `dac`) [design 12.6, 12.7]: where the signal comes from, the
        devices, the one named, the held stream and its read-back, the last `dac` run's path checks, L1, L2, gain, clock
        and DSD offset, the restore records waiting, the measurements in which the analyzer plays nothing (`silent`: the
        one list the window reads, from engine.needs_tone under the settings in force) and the run's sentence."""
        with self.lock:
            self._dac_notices()                        # (what the device sink has to say, said at once)
            s = self.settings
            d = s.get("dac") or {}
            demo = bool(s["analyzer"].get("demo"))
            digital = ST.dac_digital(s)
            devices = self._dac_devices(demo)
            dev_id = self._dac_device_id(s) if digital else str(d.get("device") or "")
            device = next((x for x in devices if x.get("id") == dev_id), None)
            if device is None and d.get("source") == "Test files":
                from dac.sink.files import DEVICE_ID, DEVICE_NAME
                device = {"id": DEVICE_ID, "name": DEVICE_NAME, "transport": "file"}
            held = self._dac_held
            stream = held["stream"] if held is not None and not getattr(held["stream"], "closed", False) else None
            rb = None
            if stream is not None:
                try:
                    rb = stream.readback().to_json()
                except Exception:                      # noqa: BLE001  a read-back refused: none shown
                    rb = None
            last = self._dac_last()
            res = last[2] if last else {}
            dd = res.get("dac") or {}
            rec = dd.get("record") or {}
            clock = dd.get("clock") or {}
            chans = res.get("channels") or {}
            gain = {c: (chans.get(c) or {}).get("gainDbVfs") for c in ("L", "R")}
            out = {"source": d.get("source"), "route": d.get("source") if digital else None, "demo": demo,
                   "devices": devices, "device": device, "open": stream is not None,
                   "heldSince": held["since"] if stream is not None else None,
                   "heldDevice": getattr(getattr(stream, "device", None), "id", None) if stream is not None else None,
                   "readback": rb, "soleUse": bool((rb or {}).get("soleUse")),
                   "checks": list(dd.get("paths") or []), "checkedAt": last[1] if last else None,
                   "runId": last[0] if last else None,
                   "l1Dbfs": dd.get("l1Dbfs", rec.get("l1Dbfs")), "l2V": dd.get("l2V", rec.get("l2V")),
                   # why L1 or L2 has no figure, as the check recorded it (app.dacanalyse._levels_dashed) [design 8.4, 7.3]
                   "l1Why": rec.get("l1Why"), "l2Why": rec.get("l2Why"),
                   "gainDbVfs": gain["L"] if gain["L"] is not None else gain["R"], "gainDbVfsByChannel": gain,
                   "compressionFs": next((x for x in ((chans.get(c) or {}).get("compressionFs") for c in ("L", "R"))
                                          if x is not None), None),
                   "ppm": clock.get("ppm"), "driftPpmPerS": clock.get("driftPpmPerS"),
                   "dsdOffsetDb": rec.get("dsdOffsetDb", dd.get("dsdOffsetDb")),
                   "sacdV": dd.get("sacdV", rec.get("sacdV")), "l1DbSacd": dd.get("l1DbSacd", rec.get("l1DbSacd")),
                   "profiles": self._dac_profiles(d.get("dsdRate")),
                   "restorePending": self._dac_pending(),
                   "silent": [m for m in ST.MEASUREMENTS if not E.needs_tone(m, s)],
                   "sentence": dd.get("sentence")}
            # [design 12.6]: the format selected, from the settings, whether or not a stream is held or a check made
            from . import dacsource as DS
            ds = DS.dac_settings(s)
            dsd = ds.get("format") == "DSD"
            out["format"] = {"family": "DSD" if dsd else "PCM", "rate": int(ds["dsdRate"] if dsd else ds["rate"]),
                             "bits": None if dsd else int(ds["bits"]), "words": DS.format_words(ds)}
            # (0.31.0) what the next converter run of each page with a plan to show will play, by the planner itself
            # (dacsource.plan_summary): the window's hints give its count, or its refusal in its own words, before Run
            out["plan"] = self._dac_plan_now(s) if digital else {}
            # (since 0.30.0) how this computer plays test files: "simulated" (demo), "device" (the program itself, to
            # the device chosen, with sole use of it: where it has the computer's audio layer) or "system" (macOS's
            # own player, where it has none); the window shows the device chooser for "device"
            failed = None if demo else self._audio_failed()
            out["computerPlays"] = ("simulated" if demo else "failed" if failed else
                                    "device" if self._audio_hal() is not None else "system")
            if failed:
                out["audioWords"] = failed
            out["l1DbSacdRunId"] = last[0] if last and out["l1DbSacd"] is not None else None
            if out["l1DbSacd"] is None and digital and str(d.get("format") or "").upper() == "DSD":
                hi = self._dac_highest_sacd(s)         # [design 9.2]: the level sweep's S2, as the check plays no higher
                if hi is not None:
                    out["l1DbSacd"], out["l1DbSacdRunId"] = hi
            if digital and last is None:              # [design 9.1]: another DAC's or format's L1 and L2 are never this one's
                did, fmt = self._dac_ident(s)
                did = self._dac_device_name(s) or did    # (said by its name, never its id)
                made = self._dac_checked_otherwise(s)
                out["checkedWords"] = (f"Not checked as set up now: this project's DAC check for “{did}” at {fmt} was made "
                                       f"{made}, so the path and the maximum input level are not known here. Run the DAC check again."
                                       if made else
                                       f"Not checked: no DAC check in this project for “{did}” at {fmt}, so the path and the maximum "
                                       "input level are not known. Run the DAC check.")
            if not demo and d.get("source") == "Audio device" and self._audio_failed():
                out["words"] = self._audio_failed()
            elif not demo and d.get("source") == "Audio device" and self._audio_hal() is None:
                from . import dacsource as DS
                out["words"] = DS.NOT_BUILT_WORDS
            # the Frequency response page of a converter project names where a DAC's response is read, with the latest
            # frequency sweep's [design f, choice 13]
            out["response"] = self._dac_sweep_response() if digital else None
            return out

    def _dac_sweep_response(self) -> Optional[dict]:
        """The project's latest frequency sweep of a DAC (the lock held): its run, format and its response's largest
        departure as that page's card gives it (app.present, from the run's stored results: nothing of its recording is
        read), {runId, created, format, name, per: {channel: {text, unit, where, why}}}; None where it has none."""
        sess = self.session
        if sess is None:
            return None
        for info in reversed(sess.runs):
            if info.get("meas") != "tvf":
                continue
            key = (str(getattr(sess, "path", "")), info["id"])
            if key in self._sweep_said:
                if self._sweep_said[key] is None:
                    continue
                return self._sweep_said[key]
            try:
                rec = sess.run_record(info["id"])
            except (KeyError, OSError, ValueError):
                continue
            res = rec.get("results") or {}
            said = None
            if E.is_generic(res):
                pr = PR.present("tvf", {"results": res, "verdict": rec.get("verdict"), "runId": info["id"],
                                        "created": rec.get("created"), "appVersion": rec.get("appVersion")}) or {}
                f = next((x for x in pr.get("figures") or [] if x.get("id") == "responseDeparture"), None)
                said = {"runId": info["id"], "created": info.get("created"), "format": (res.get("dac") or {}).get("format"),
                        "name": f.get("name") if f else None,
                        "per": {c: {k: (x or {}).get(k) for k in ("text", "unit", "where", "why")} for c, x in ((f or {}).get("per") or {}).items()}}
            if len(self._sweep_said) > 64:
                self._sweep_said.clear()
            self._sweep_said[key] = said
            if said is not None:
                return said
        return None

    @staticmethod
    def _dac_profiles(rate) -> list:
        """Each DSD modulator profile's own figures at the DSD rate set ([design 12.2, 5.5]: shown beside the choice),
        from dac.dsd.profiles: {choice, name, highestDbSacd, snrDb (signal to noise in 20 kHz at 0 dB SA-CD)}; [] for a
        rate with none."""
        from dac.dsd import profiles as PR
        from . import dacsource as DS
        out = []
        for choice, name in DS.PROFILE_NAMES.items():
            try:
                p = PR.profile(name, int(rate))
            except (TypeError, ValueError):
                continue
            ok = lambda x: x if math.isfinite(x) else None     # noqa: E731  an unmeasured profile's figure: null
            out.append({"choice": choice, "name": name, "highestDbSacd": ok(p.highest_db_sacd), "snrDb": ok(p.snr_db)})
        return out

    def dac_check(self, show: Optional[bool] = None) -> dict:
        """Run the path verification and the guided check [design 6, 12.3, 12.6]: the `dac` measurement, as a job."""
        return self._start_job("run", ["dac"], show)

    def dac_release(self) -> dict:
        """Give the held device back [design 12.6, 4.1]: the stream stopped and closed, its rate, format, volume, mute
        and sole use put back as found, its restore record removed and the guard told."""
        with self.lock:
            self._need_idle_analyzer("release the DAC")
            let = self._dac_let_go("released")
            self._bump()
            return {"released": let is not None, "device": (let or {}).get("device"),
                    "restored": (let or {}).get("restored"), "dac": self.dac_info()}

    def dac_testfiles(self, path: Optional[str] = None, measurements: Optional[List[str]] = None) -> dict:
        """Write the test files of the measurements asked [design 4.3] (default the `dac` measurement's), each part
        numbered with its audible header, and their manifest, into `path` or a folder in the project's recordings folder
        named by the format. Answers the manifest (its JSON) with the folder."""
        from . import dacsource as DS
        from dac.errors import Refused
        from dac.sink.files import IN_THE_WAY as FILES_IN_THE_WAY, write_set
        ms = ["dac"] if measurements is None else measurements
        if not isinstance(ms, list) or not ms or not all(isinstance(m, str) for m in ms):
            raise ApiError(400, "bad_request", "measurements is the list of DAC measurements whose test files to write: "
                                               '{"measurements": ["dac", "thd"]}.')
        allowed = tuple(ST.DAC_ONLY) + tuple(ST.DAC_CAPABLE)
        bad = [m for m in ms if m not in allowed]
        if bad:
            raise ApiError(400, "bad_measurement", f"No DAC measurement {bad[0]!r}: " + ", ".join(allowed) + ".")
        with self.lock:
            s = copy.deepcopy(self.settings)
            d = DS.dac_settings(s)
            if path is not None and not (isinstance(path, str) and not path.strip()):
                # a whole path, as every other path the API takes: a relative one would land in the app's own folder
                folder = self._full_path(path.strip() if isinstance(path, str) else path, "bad_path",
                                         "the folder to write the test files into")
            else:
                sess = self._need_project("write test files")
                folder = sess.path / "recordings" / f"DAC test files, {DS.format_words(d)}"
            levels = self._dac_levels(s) or {}
            cache = self._dac_dir(self.DAC_CACHE)
        # the parts as a run plays them (acquire's rule): dithered at the DAC's input word length in force
        # [AES17 5.1.3; design errata E8], stated or carried from the last check's toggle, so a file played from an
        # outside player is the part the run reads
        in_bits, _how = DS.input_word_length(s, levels)
        kw: Dict[str, Any] = {"l1_dbfs": levels.get("l1Dbfs")}
        if in_bits is not None and "input_bits" in inspect.signature(DS.plans).parameters:
            kw["input_bits"] = in_bits          # (a stand-in for plans, as tests make, may take l1_dbfs alone)
        plans, seen = [], {}
        for m in ms:
            try:
                ps = DS.plans(m, s, **kw)
            except (E.MeasureError, ValueError, Refused) as e:
                raise ApiError(400, "bad_plan", f"{ST.TITLES.get(m, m)}: {getattr(e, 'words', None) or e}") from None
            for p in ps:                               # a part two measurements share is written once
                k = seen.get(p.name)
                if k is None:
                    seen[p.name] = len(plans)
                    plans.append(p)
                elif plans[k].spec == p.spec:
                    # [design 4.3]: long enough for the longest reading any of them takes from one play of it: the
                    # longer reading, three captures where either takes them, timed by pilots where either is
                    q = plans[k]
                    plans[k] = dataclasses.replace(q, seconds=max(q.seconds, p.seconds),
                                                   ranges="two" if "two" in (q.ranges, p.ranges) else q.ranges,
                                                   pilots=bool(q.pilots or p.pilots))
        try:
            # written for the wait for the input to settle the run that plays them will keep (DS.files_settle_s)
            man = write_set(folder, plans, DS.files_fmt(d), cache_dir=cache, settle_s=DS.files_settle_s(d),
                            relay_s=DS.relay_s(getattr(self, "qa", None)), weak_pilots=DS.files_weak_pilots(d),
                            capture_hz=int(d.get("capture") or 192000))
        except OSError as e:
            raise ApiError(400, "bad_path", f"Couldn't write the test files into {folder}: {e}") from None
        except Refused as e:
            if e.code == FILES_IN_THE_WAY:
                # a file of the caller's own in the folder (a manifest.json, or a file under a name the set would
                # take): never deleted nor written over, and nothing written
                raise ApiError(409, "files_in_the_way", "The test files weren't written: "
                                                        f"{getattr(e, 'words', None) or e}") from None
            raise ApiError(400, "bad_signal", f"The test files couldn't be made: {getattr(e, 'words', None) or e}") from None
        except ValueError as e:
            raise ApiError(400, "bad_signal", f"The test files couldn't be made: {getattr(e, 'words', None) or e}") from None
        with self.lock:
            self._dac_exported = folder               # (the test-file route takes its files from it, _dac_ctx)
            self._log("project", f"DAC test files written to {folder}: {len(man.files)} files, {DS.format_words(d)}, "
                                 f"for {', '.join(ST.TITLES.get(m, m) for m in ms)}")
        out = man.to_json()
        out.update(folder=str(folder), measurements=list(ms), format=DS.format_words(d))
        return out

    def dac_signal(self, spec: Any) -> dict:
        """The signal a description makes, read as sent [design 5.1, 12.6] (no hardware): its description, period,
        lines, the four level figures, notes, rounding and digest, with its THD+N, noise and strongest own lines
        (dac.assent.report)."""
        from dac import assent
        from dac.errors import Refused
        if not isinstance(spec, dict):
            raise ApiError(400, "bad_request", 'spec is a signal description: {"kind": "sine", "rate": 48000, "bits": 24, '
                                               '"level": -1}.')
        try:
            return assent.report(spec)
        except KeyError as e:                          # a KeyError's own text is the key in quotes: say it in words
            raise ApiError(400, "bad_signal", f"That signal can't be made: the description has no {e.args[0] if e.args else 'field it needs'} "
                                              '(a sine needs at least kind, rate and bits: {"kind": "sine", "rate": 48000, '
                                              '"bits": 24}).') from None
        except (ValueError, TypeError, Refused) as e:
            raise ApiError(400, "bad_signal", f"That signal can't be made: {getattr(e, 'words', None) or e}") from None

    # -- characterising the analyzer for DAC work [design 7.6] ---------------------------------------------------------
    BASELINE_WIRINGS = ("unbalanced", "balanced")

    # The levels the characterisation's sheet offers to play up to, chosen by the person for this run (the owner's
    # design): 0 dBV unless another is chosen. With no project open it is capped only by the
    # analyzer's own limit (char_arm_dbv); inside an open project its ceiling still holds, and a level above it is greyed
    # and refused. The program never changes a ceiling.
    CHAR_LEVELS = ((0.0, "The lower ranges only: the points whose tone would pass 0 dBV (the clip points, the harmonics "
                         "nearest the tops of the +6 dBV range and up) are left out, each said."),
                   (10.0, "The +6 dBV range in full (its harmonics and clip point), and the +12 dBV range's points up to "
                          "+10 dBV: its clip point, above that, is not read."),
                   (16.5, "Everything: every point the generator can play."))
    CHAR_PREPARE_WAIT_S = 15.0         # how long prepare waits for what was playing to stop before it says it couldn't

    @staticmethod
    def char_level_words(level: float) -> str:
        """A level as the sheet says it: "0 dBV", "+10.0 dBV"."""
        return "0 dBV" if abs(float(level)) < 1e-9 else f"{float(level):+.1f} dBV"

    def _char_settings(self) -> dict:
        """(the lock held) The settings a characterisation reads: the open project's; with none open, the program's
        defaults with the connected analyzer's own (rate, waits, demo), never what the project last closed left (its
        source, its ceiling, its wiring, its output range: Auto)."""
        if self.session is not None:
            return self.settings
        s = copy.deepcopy(ST.defaults())
        s["analyzer"] = copy.deepcopy(self.settings["analyzer"])
        s["analyzer"]["outRange"] = ST.defaults()["analyzer"]["outRange"]     # Auto: a pin is the project's own
        return s

    def _char_ceiling(self) -> float:
        """(the lock held) The most a characterisation may play: the open project's ceiling, else the analyzer's own
        limit (char_arm_dbv)."""
        return float(ST.ceiling(self.settings)) if self.session is not None else self.char_arm_dbv()

    def _char_unit(self) -> Tuple[bool, str]:
        """(the lock held) The analyzer connected, as a characterisation owns it: (demo, its serial; "" when it can't
        be read)."""
        qa = self.qa
        serial = (qa.info.serial if qa is not None and qa.connected and qa.info else "") or ""
        return bool(self.settings["analyzer"].get("demo")), str(serial)

    def _char_conn(self) -> str:
        """(the lock held) The analyzer the characterisation's confirmation stands for: demo or real, and which unit (a
        digest of its serial, never the serial). Ticks read with one connected don't stand for another; one whose
        serial can't be read is never characterised (characterise refuses it), so two such never share a key."""
        import hashlib
        demo, serial = self._char_unit()
        return ("demo" if demo else "unit") + "-" + (hashlib.sha1(serial.encode("utf-8")).hexdigest()[:10] if serial
                                                     else "unknown")

    def _char_hookup(self, level: float = 0.0) -> dict:
        """(the lock held) The characterisation's own hookup at the level chosen on its sheet, confirmed there when it
        starts: {key, checks, lead}. The key names the level exactly and the analyzer connected (_char_conn), so ticks
        read for one level or one analyzer confirm nothing for another. Above 0 dBV it says the level in volts, as the
        hookup check does, and that no shorting cap or terminator may be on an output."""
        level = float(level)
        words = self.char_level_words(level)
        if level > 1e-9:
            rms = 10 ** (level / 20.0)
            words += f" ({rms:.2f} V RMS, {rms * math.sqrt(2):.2f} V peak at the outputs)"
        checks = ["Nothing but the analyzer: no device, attenuator or divider is connected to its outputs or inputs. "
                  "Each step says which loopback cables and shorting caps to fit, and when.",
                  f"It plays tones up to {words} from the analyzer's own outputs into its own inputs, the level chosen "
                  "on this sheet."]
        if level > 1e-9:
            checks.append("No shorting cap or terminator is ever on an output (OUT L+, OUT L−, OUT R+, OUT R−): the "
                          "shorting caps go on the inputs only, and come off them as each step says.")
        return {"key": f"char|{level:+.2f}|{self._char_conn()}", "checks": checks,
                "lead": f"Confirm {'all' if len(checks) > 2 else 'both'} before Start: the steps rewire the bench, each "
                        "saying how, in order."}

    def _char_holds(self, job: "Job", arming: bool = True) -> None:
        """(the lock held) Raise _HookupLost unless what the characterisation was confirmed on still stands, checked
        at every prompt and before every arming (the rate's reconnection's too): the same analyzer (the one that owns
        the job) at the same level, the signal not from a DAC now, and the open project's ceiling still at or above
        the level."""
        if self._char_unit() != job.char_unit or self._char_hookup(job.char_level)["key"] != job.hookup_key:
            raise _HookupLost("The analyzer connected is not the one the characterisation's sheet was confirmed "
                              "for: nothing more was played. Confirm the sheet again and start it again.")
        why = self._char_unsafe(job) if arming else None      # (a silent step may read whatever the source)
        if why:
            raise _HookupLost(why)

    def _char_unsafe(self, job: "Job", s: Optional[dict] = None) -> Optional[str]:
        """(the lock held) Why a running characterisation may no longer play under settings s (those in force by
        default), or None: the signal now comes from a DAC, or the open project's ceiling is now under its level."""
        s = s if s is not None else self.settings
        if not getattr(job, "char_plays", True):      # nothing of it plays (the shorted inputs, the polarity)
            return None
        if self.session is not None and ST.dac_digital(s):
            return (f"The Signal source is now a DAC ({TM.choice_label('dac', 'source', s['dac']['source'])}): the analyzer's outputs are not to "
                    "play, so the characterisation stopped, nothing more played.")
        if self.session is not None and float(ST.ceiling(s)) + 1e-9 < float(job.char_level or 0.0):
            return (f"The project's ceiling is now {self.char_level_words(ST.ceiling(s))}, under the "
                    f"{self.char_level_words(job.char_level)} the characterisation plays to: it stopped, nothing more "
                    "played.")
        return None

    def _char_level_of(self, job: "Job", s: Optional[dict] = None) -> float:
        """What the characterisation arms the outputs to: the level chosen on its sheet, never above the analyzer's own
        limit."""
        return float(min(job.char_level or 0.0, self.char_arm_dbv()))

    def _still_sounding(self, readers: List[Any]) -> bool:
        """Whether anything a stopped live session or tone may still be playing: its reader thread still running, or a
        block still in flight on the analyzer."""
        if any(r is not None and r.is_alive() for r in readers):
            return True
        qa = self.qa
        return bool(qa is not None and qa.connected and getattr(qa, "playing", False))

    def characterise_prepare(self) -> dict:
        """Before the characterisation's sheet asks the person to disconnect anything (POST
        /analyzer/characterise/prepare): the outputs are disarmed and the page's hookup withdrawn at once, live mode and
        the tone kept between runs stop, and it answers only once nothing plays (a live probe's long record included),
        or 409 still_playing after CHAR_PREPARE_WAIT_S (the sheet is then not opened). Cancelling the sheet leaves
        nothing confirmed that wasn't. The sheet's figures, as GET /analyzer/characterisation gives them."""
        with self.lock:
            self._need_idle_analyzer("open the characterisation's sheet")
            was = self._output_on()
            if self.qa is not None and self.qa.connected:
                self.qa.disarm()                       # first: a tone being handed over stops at its next chunk
            had = self.hookup is not None
            self.hookup = None
            readers = [getattr(self.live, "reader", None)] if self.live is not None else []
            self._stop_live_and_idle(None)
            if was or had:
                self._log("hookup", ("Outputs silenced" if was else "Nothing was playing")
                          + (" and the hookup withdrawn" if had else "")
                          + " before the sheet asks for the analyzer to be rewired for its characterisation.")
            self._bump()
        end = time.monotonic() + self.CHAR_PREPARE_WAIT_S
        while self._still_sounding(readers):
            if time.monotonic() > end:
                with self.lock:
                    self._log("hookup", "The characterisation's sheet wasn't opened: what was playing could not be "
                                        f"confirmed stopped within {self.CHAR_PREPARE_WAIT_S:g} s.")
                raise ApiError(409, "still_playing", "What was playing could not be confirmed stopped within "
                                                     f"{self.CHAR_PREPARE_WAIT_S:g} s, so the sheet that asks for the "
                                                     "analyzer to be rewired is not opened. Turn the outputs off, wait, "
                                                     "and try again.")
            time.sleep(0.02)
        return self.characterisation()

    def characterise(self, by: Any = None, steps: Optional[List[str]] = None, baseline: Optional[str] = None,
                     confirm: Optional[dict] = None, level: Any = None) -> dict:
        """Characterise the analyzer [design 7.6, 7.5] as a job: app.characterise.run, its prompts through the job's
        waiting state (Continue, and a choice for the polarity), the capture rate changed inside the job for the noise
        of each rate, the figures kept beside the unit's baselines. It plays from the analyzer's own outputs in
        loopback. `by`: who started it, for the log. `steps`: the step keys to run (default every step marked default:
        all but the rate wait). `baseline`: "unbalanced" or "balanced" to keep the analyzer's baseline for analogue
        readings in the same job ("Check the analyzer"'s readings). `confirm` {key, checks}, always needed: the
        characterisation's own hookup at `level` (0, 10 or 16.5 dBV, 0 left out) as GET
        /analyzer/characterisation's sheet.levels gives it, bound to the analyzer connected and the level. In order:
        a part that plays while the signal comes from a DAC is refused (409 dac_source_set), then a request without
        confirm (400 confirm_needed), a level the sheet doesn't offer (400), one above the open project's ceiling (409
        level_above_ceiling), an analyzer whose serial can't be read (409 unit_unknown), checks not for this hookup (409
        hookup_changed) or not all true (400 hookup_incomplete). Starting withdraws the page's hookup."""
        from . import characterise as CH
        with self.lock:
            who = self._continued_by(by)[0] if by is not None else None
            try:
                keys = CH._selected(steps)
            except (ValueError, TypeError, AttributeError) as e:
                raise ApiError(400, "bad_request", str(e)) from None
            if baseline is not None and baseline not in self.BASELINE_WIRINGS:
                raise ApiError(400, "bad_request", "baseline: unbalanced or balanced (the wiring the baseline is kept "
                                                   "for), or left out.")
            self._need_qa()
            self._need_rate_in_force()
            self._need_idle_analyzer("characterise the analyzer")
            cs = self._char_settings()
            plays = any(k in CH.TONE_PROMPTS for k in keys) or baseline is not None
            if plays and ST.dac_digital(cs):
                # the analyzer's outputs never play while the signal is to come from a DAC: refused first, whatever else
                # the request says
                raise ApiError(409, "dac_source_set", "The Signal source is "
                               f"{TM.choice_label('dac', 'source', cs['dac']['source'])}: the analyzer's outputs are not to play. The "
                               "characterisation's loopback, swap and sample-rate settling time, and the baseline, play "
                               "from them: choose Generator under Signal source first, or tick "
                               "only the shorted inputs and the polarity.")
            if confirm is None:
                raise ApiError(400, "confirm_needed", "A characterisation starts only on its own sheet's confirmation: "
                                                      "GET /api/v1/analyzer/characterisation, read sheet.levels' entry for "
                                                      "the level to play to (its hookup's checks) out to the person at "
                                                      "the bench, then send confirm: {key, checks: [true, ...]} with level.")
            offered = [lv for lv, _ in self.CHAR_LEVELS]
            if level is None:
                level = offered[0]
            if isinstance(level, bool) or not isinstance(level, (int, float)) or float(level) not in offered:
                raise ApiError(400, "bad_request", "level: one of " + ", ".join(f"{x:g}" for x in offered)
                                                   + " (dBV: what the run may play up to, chosen on its sheet).")
            level = float(level)
            if level > self._char_ceiling() + 1e-9:
                raise ApiError(409, "level_above_ceiling", f"{self.char_level_words(level)} is above the open project's "
                                                     f"ceiling, {self.char_level_words(self._char_ceiling())}: choose a "
                                                     "lower level, close the project, or raise its ceiling on its Project "
                                                     "page.")
            if not self._char_unit()[1]:
                raise ApiError(409, "unit_unknown", "The analyzer's serial can't be read, so what it reads can't be kept "
                                                    "as its own: connect it again, then characterise it.")
            hk = self._char_hookup(level)
            if not isinstance(confirm, dict):
                raise ApiError(400, "bad_request", "confirm: {key, checks} of the characterisation's own hookup, as "
                                                   "GET /api/v1/analyzer/characterisation gives it.")
            if confirm.get("key") != hk["key"]:
                raise ApiError(409, "hookup_changed", "The characterisation's hookup is not the one these checks were "
                                                      "read for (the level chosen, or the analyzer connected): read "
                                                      "GET /api/v1/analyzer/characterisation's sheet again and confirm "
                                                      "those checks.")
            ticks = confirm.get("checks")
            if not isinstance(ticks, list) or len(ticks) != len(hk["checks"]) or not all(c is True for c in ticks):
                raise ApiError(400, "hookup_incomplete", f"Confirm all {len(hk['checks'])} checks of the "
                                                         "characterisation's hookup (a list of true values, in order).")
            if not keys and baseline is None:
                raise ApiError(400, "nothing_ticked", "Nothing to measure: tick a step of the characterisation (steps) "
                                                      "or the baseline (baseline).")
            self._stop_live_and_idle(None)
            if self.hookup is not None:                # the bench is about to be rewired: the page's hookup goes
                self.hookup = None
                self._log("hookup", "Hookup withdrawn: the analyzer's characterisation rewires the bench.")
            if self._dac_held is not None:             # a DAC held for the session is let go of: the analyzer is the bench now
                self._dac_let_go("the analyzer is being characterised")
            job = Job(self._next_job_id(), "characterise", [])
            job.session = self.session
            job.own_hookup = True
            job.hookup_key = hk["key"]
            job.char_baseline = baseline
            # what it was started with, taken under the lock it was checked under: a change made after never reaches
            # what it plays; the unit that owns it
            job.char_settings = copy.deepcopy(cs)
            job.char_level = level
            job.char_unit = self._char_unit()
            job.char_plays = plays
            self.job, self.jobs[job.id] = job, job
            self.char_job = job
            self._clear_for_new_run(job.id)
            armed = self._char_level_of(job)
            more = ("" if armed >= self.char_arm_dbv() else
                    " Points whose tone would pass it are left out, each saying so: a level of "
                    f"{self.char_level_words(self.char_arm_dbv())} chosen on the sheet lets every step play.")
            self._log("job", "Characterisation started: " + (", ".join(keys) or "no step of its own")
                      + (f", and the baseline ({baseline})" if baseline else "") + (f" (by {who})" if who else "")
                      + f", its own hookup confirmed on its sheet. It plays tones up to {self.char_level_words(armed)}, "
                        "the level chosen on its sheet, from the analyzer's outputs into its own inputs (loopback): "
                        "nothing else may be connected." + more, job=job.id)
            job.thread = threading.Thread(target=self._characterise_main, args=(job, keys), name="qa403-app-job", daemon=True)
            job.thread.start()
            self._bump()
            return job.public()

    # the simulated bench as the person leaves it at each step's prompt (demo mode): inputs shorted, looped back, swapped
    _CHAR_DEMO_WIRING = {"shorted": {"IN L": None, "IN R": None}, "loopback": {"IN L": "OUT L", "IN R": "OUT R"},
                         "rate-wait": {"IN L": "OUT L", "IN R": "OUT R"}, "swap": {"IN L": "OUT R", "IN R": "OUT L"},
                         "polarity": {"IN L": None, "IN R": None}, "baseline": {"IN L": "OUT L", "IN R": "OUT R"},
                         "baseline-balanced": {"IN L": "OUT L±", "IN R": "OUT R±"}}

    def _rate_in_job(self, ctx, rate: int, capture384: Optional[str] = None, force: bool = False) -> None:
        """ctx.set_rate for the characterisation [design 7.6] and the 384 kHz check: the analyzer at another capture
        rate inside the job, the driver made again at that rate (the simulated analyzer kept, wiring, source and all, in
        demo mode), armed as it was. 384 kHz only where it is offered, or inside the 384 kHz check's own job, which reads
        it (capture only: nothing plays there). `capture384`: the setting as it is to stand after (the check puts back
        what it found). `force`: the settings taken as they stand, unchecked (the way back from the check, which a
        setting changed meanwhile must not block). Opened at 384 kHz, the analyzer must be the same unit, by its serial
        and its firmware, as the one it replaces (the owner's decision of 16 December 2026)."""
        from . import characterise as CH
        with self.lock:
            old = self.qa
            if old is None or not old.connected:
                raise ValueError("the analyzer isn't connected")
            live_job = self.job is not None and self.job.state in ("running", "waiting") and not self.job.cancel.is_set()
            own = live_job and self.job.kind == "check384"
            allow = own or self._capture_384()
            if int(rate) == int(old.sample_rate) and capture384 in (None, self.settings["analyzer"].get("capture384")):
                return
            if int(rate) == P.CAPTURE_RATE and not allow:
                raise ValueError(self._refused_384())
            patch: Dict[str, Any] = {"rate": int(rate)}
            if int(rate) == CH.CAPTURE_384_RATE:
                patch["capture384"] = "On"
            elif capture384 is not None:
                patch["capture384"] = capture384
            if force:
                new_s = copy.deepcopy(self.settings)
                new_s["analyzer"].update(patch)
            else:
                new_s = ST.validate_patch(self.settings, {"analyzer": patch}, capture_384=allow)
            serial0, fw0 = ((old.info.serial if old.info else "") or ""), getattr(old, "firmware", None)
            armed = (old.ceiling_dbv, old.output_wiring, getattr(old, "armed_channels", "LR")) if old.armed else None
            # a block past the inputs' limit on the driver let go: said now (alert, log, hookup withdrawn), and its stop
            # kept on the new one, so the change of rate neither loses it nor lets the outputs play again
            over = getattr(old, "input_over", None)
            check = own                                # (the words: the 384 kHz check's, else the characterisation's)
            job = self.job
            self._input_limit_hit(old, "The 384 kHz check" if check else "Characterising the analyzer", self.job)
            fake = old.transport if isinstance(getattr(old, "transport", None), FakeAnalyzer) else None
            settle, relock, wiring, pin = old.settle_s, old.relock_s, getattr(old, "input_wiring", None), old.output_pin
            a = new_s["analyzer"]
            try:
                old.close()
            except Exception:                          # noqa: BLE001
                pass
            cap = allow and a.get("capture384") == "On"
            if fake is not None:
                qa = QA403(fake, sample_rate=int(rate), settle_s=settle, relock_s=relock, keepalive_s=P.KEEPALIVE_S, capture_384=cap)
            else:
                qa = QA403(sample_rate=int(rate), settle_s=settle, relock_s=relock, keepalive_s=P.KEEPALIVE_S, capture_384=cap)
            qa.output_pin = pin
            qa.on_lost = self._keepalive_lost(qa)
            job = self.job
            owned = (job is not None and job.kind in ("characterise", "check384") and job.state in ("running", "waiting")
                     and not job.cancel.is_set())
            to384 = int(rate) == P.CAPTURE_RATE
            try:
                # the unit that owns the job, checked before anything is written to the one opened; at 384 kHz always
                # the unit it replaces, by its serial, and then its firmware
                qa.connect(expect_serial=job.char_unit[1] if owned else (serial0 if to384 else None))
                if to384 and str(getattr(qa, "firmware", None)) != str(fw0):
                    try:
                        qa.close()
                    except Exception:                  # noqa: BLE001
                        pass
                    raise OtherUnit("its firmware is not the one it had")
            except OtherUnit:
                why = ("The analyzer opened again after the change of rate is another analyzer, or one whose "
                       "identity or firmware can't be read as before: "
                       + (("the 384 kHz check" if check else "the characterisation") + " stopped, nothing more played or "
                          "was read." if owned else "it was not opened at 384 kHz."))
                self._log("analyzer", why, job=job.id if job is not None else None)
                if owned:
                    job.cancel_why = job.cancel_why or why
                    job.cancel.set()
                    raise E.Cancelled(why) from None
                raise ValueError(why) from None
            qa.on_capture = self._on_capture
            if wiring is not None:
                qa.input_wiring = wiring
            if over is not None:
                qa.input_over = over
            # the program follows the driver it now has, whatever happens next: the driver in use, the job's and the
            # settings' rate agree
            self.qa = qa
            self.settings = new_s
            self._apply_unit(qa)
            qa.settle_s = settle                       # the run keeps the waits it started with
            ctx.qa = qa
            self._log("analyzer", ("The 384 kHz check" if check else "Characterisation") + f": capture rate {int(rate) / 1000:g} kHz")
            self._bump()
            if armed is not None:
                # armed again only on a confirmation that still stands, at the level the job was started with
                try:
                    if job is not None and job.kind == "characterise":
                        self._char_holds(job)
                        if job.cancel.is_set():
                            raise E.Cancelled("cancelled")
                        qa.arm(min(armed[0], self._char_level_of(job)), output=armed[1], channels=armed[2])
                    else:
                        qa.arm(armed[0], output=armed[1], channels=armed[2])
                except _HookupLost as e:
                    job.cancel_why = job.cancel_why or str(e)
                    job.cancel.set()
                    raise E.Cancelled(str(e)) from None

    # -- 384 kHz capture's own check (app.check384; the owner, 15 December 2026) -----------------------------------------
    def check_384_info(self) -> dict:
        """GET /analyzer/check384: whether 384 kHz capture is offered for the analyzer connected and why (the case, its
        few words, its (i)), and each part of the analyzer's own check as kept (its state, when, with which firmware,
        one row per figure with its limit and verdict), the tolerances and what the check does not measure. The serial
        is never in it."""
        from . import check384 as CK
        with self.lock:
            st = self.capture_384_state()
            qa = self.qa
            connected = bool(qa is not None and qa.connected)
            serial = ((qa.info.serial if qa.info else "") or "") if connected else ""
            if getattr(self, "_baselines", None) is None:
                self._baselines = self.store.baselines()
            key = self._c384_key((bool(self.settings["analyzer"].get("demo")), serial))
            parts = CK.kept_in(self._baselines or {}, key) if connected and serial else None
            fw = self._unit_firmware(qa) if connected else None
            out = CK.view(parts, st, fw)
            out["connected"] = connected
            out["running"] = (self.job.public() if self.job is not None and self.job.kind == "check384" else None)
            return out

    def check_384_csv(self) -> str:
        """The check's results as CSV (GET /analyzer/check384.csv): one row per figure, then what was not measured."""
        from . import check384 as CK
        return CK.csv_text(self.check_384_info())

    def check_384_export(self, path: Any) -> dict:
        """The check's results as a CSV file (POST /analyzer/check384/export, the window's Export CSV…): {path, bytes}."""
        data = self.check_384_csv().encode("utf-8")
        p = self._full_path(path, "bad_path", "the file to write")
        if p.name and not p.suffix and not p.is_dir():
            p = p.with_name(p.name + ".csv")
        if p.is_dir():
            raise ApiError(400, "bad_path", f"{p} is a folder: name the file to write in it, for example {p / '384 kHz check.csv'}.")
        try:
            p.write_bytes(data)
        except OSError as e:
            raise ApiError(400, "bad_path", f"Couldn't write {p}: {self._os_words(e)}.") from None
        self._log("app", f"Exported the 384 kHz check to {p}")
        return {"path": str(p), "bytes": len(data)}

    def check_384(self, part: Any, by: Optional[str] = None) -> dict:
        """Run one part of the analyzer's own 384 kHz check as a job (202), its prompt first (what to connect):
        "quiet", nothing playing (the inputs shorted; no project needed), or "dac", with a DAC this computer plays to
        (the DAC's own routes; a project, a digital source, the DAC hookup confirmed and the DAC checked, as for any DAC
        test). The analyzer never plays: at 192 kHz nothing is armed, at 384 kHz the driver sends zeros. Each part kept,
        passed or failed, beside the unit's characterisation, with the firmware it runs. In order: a part that isn't
        one 400 bad_request; no analyzer 409 not_connected; a rate not in force 409 rate_mismatch; a job running 409
        busy; a serial that can't be read 409 unit_unknown; then for "dac": 400 dac_source_needed, 409 no_project,
        409 dac_hookup_not_confirmed, 409 dac_not_checked."""
        from . import check384 as CK
        from . import dacsource as DS
        with self.lock:
            who = self._continued_by(by)[0] if by is not None else None
            if part not in CK.PARTS:
                raise ApiError(400, "bad_request", "part: quiet (nothing playing, the inputs shorted) or dac (with a DAC "
                                                   "this computer plays to).")
            self._need_qa()
            self._need_rate_in_force()
            self._need_idle_analyzer("run the 384 kHz check")
            if not self._char_unit()[1]:
                raise ApiError(409, "unit_unknown", "The analyzer's serial can't be read, so its 384 kHz check can't be "
                                                    "kept as its own: connect it again, then run the check.")
            if part == "dac":
                if not ST.dac_digital(self.settings):
                    raise ApiError(400, "dac_source_needed", DS.SOURCE_NEEDED_WORDS.format(title=DS.CHECK384_TITLE))
                self._need_project("run the 384 kHz check with a DAC")
                self._audio_refresh()
                if not self.hookup_holds():
                    raise ApiError(409, "dac_hookup_not_confirmed", "Confirm the DAC hookup before anything plays to the "
                                                                    "DAC: GET /api/v1/hookup, then POST /api/v1/hookup/confirm.")
                # as for any DAC test other than the DAC check itself: the DAC checked first, for its maximum level
                why = self._dac_not_checked("nmod", self.settings)
                if why:                                # (its own words, never another measurement's)
                    why = why.replace(f", or put it before {ST.TITLES.get('nmod', 'nmod')} in the same job", "")
                    raise ApiError(409, "dac_not_checked", "The DAC has not been checked: " + why)
                if (self.settings.get("dac") or {}).get("format") == "DSD":
                    raise ApiError(400, "bad_request", DS.CHECK384_PCM_WORDS)
                self._dac_settle_hold()
                if (self.settings.get("dac") or {}).get("source") == "Audio device":
                    self._dac_hold(copy.deepcopy(self.settings))     # a device busy or gone refused now, as a DAC run's is
            self._stop_live_and_idle(None)
            if part == "quiet" and self.hookup is not None:      # the inputs are about to be shorted
                self.hookup = None
                self._log("hookup", "Hookup withdrawn: the 384 kHz check has the inputs shorted.")
            if part == "quiet" and self._dac_held is not None:
                self._dac_let_go("the analyzer's 384 kHz check has the inputs shorted")
            job = Job(self._next_job_id(), "check384", [])
            job.session = self.session
            job.c384_part = part
            job.char_unit = self._char_unit()
            # what part B plays, taken where it was checked: one snapshot for both rates, so a change of the DAC's
            # format or route during the job can't reach what plays
            job.c384_settings = copy.deepcopy(self.settings)
            job.hookup_key = self._hookup_key() if part == "dac" and self.hookup is not None else None
            job.step = {"measurement": "check384", "index": 0, "of": 1, "k": 0, "n": 1,
                        "message": "The 384 kHz check: " + CK.PART_NAMES[part]}
            self.job, self.jobs[job.id] = job, job
            self._clear_for_new_run(job.id)
            self._log("job", f"The 384 kHz check started: {CK.PART_NAMES[part]}" + (f" (by {who})" if who else "")
                      + ". The analyzer's outputs stay silent throughout.", job=job.id)
            job.thread = threading.Thread(target=self._check_384_main, args=(job,), name="qa403-app-job", daemon=True)
            job.thread.start()
            self._bump()
            return job.public()

    def _c384_clock(self, qa) -> Optional[Callable[[Any], float]]:
        """When a live block arrived, for the true rate: None (the computer's clock as each block arrived) for the
        real analyzer; for the simulated one its own time base (a fake that keeps one gives block_time(frames, rate);
        else the frames over the rate: it is a simulation, its blocks come on time)."""
        fake = getattr(qa, "transport", None)
        if not isinstance(fake, FakeAnalyzer):
            return None
        own = getattr(fake, "block_time", None)
        fs = int(qa.sample_rate)
        if callable(own):
            return lambda b: float(own(int(b.frame_start + len(b.left)), fs))
        return lambda b: (b.frame_start + len(b.left)) / float(fs)

    def _check_384_main(self, job: Job) -> None:
        from . import check384 as CK
        part = job.c384_part
        qa = self.qa
        fake = qa.transport if isinstance(getattr(qa, "transport", None), FakeAnalyzer) else None
        wiring0 = dict(fake.wiring) if fake is not None and part == "quiet" else None
        rate0 = int(qa.sample_rate)
        cap0 = self.settings["analyzer"].get("capture384", "Off")
        range0 = getattr(qa, "input_range", None)
        fw0 = self._unit_firmware(qa)                  # the firmware read as the part started: what its record is stamped with
        end: Optional[str] = None
        ctx = None
        try:
            def progress(k, n, msg):
                with self.lock:
                    job.step = {"measurement": "check384", "index": 0, "of": 1, "k": int(k), "n": int(n), "message": msg}
                    self._bump()

            ctx = E.Ctx(qa, copy.deepcopy(self.settings), should_stop=job.cancel.is_set, progress=progress)

            def pause(text, info):
                job.answer = None
                self._pause(job, ctx.qa, "unbalanced", text, info, rearm=False)
                if fake is not None and part == "quiet" and info.get("step") == "quiet":
                    fake.wiring = {"IN L": None, "IN R": None}       # demo: the bench as the person leaves it
                return E.Choice(job.choice) if job.choice is not None else job.answer
            ctx.pause = pause
            ctx.set_rate = lambda rate: self._rate_in_job(ctx, rate)
            ctx.wait_when_full = fake is not None
            with self.lock:
                if self.qa is not None:
                    self.qa.disarm()                   # nothing is armed in either part: nothing plays from the analyzer
                    if part == "quiet":                # the analyzer's own noise: nothing around it (part B: the page's)
                        self._bench_bare(self.qa)
            CK.ask(ctx, part)
            if part == "quiet":
                ctx.block_clock = None

                def to_rate(rate, _set=ctx.set_rate):
                    _set(rate)
                    ctx.block_clock = self._c384_clock(ctx.qa)
                ctx.set_rate = to_rate
                rec = CK.run_quiet(ctx)
            else:
                rec = self._check_384_dac(job, ctx, progress)
            with self.lock:
                # a cancel at any moment before the record is written keeps nothing; nor does another unit or firmware
                # at its end than at its start (the owner's decision of 16 December 2026)
                if job.cancel.is_set():
                    raise E.Cancelled("cancelled")
                now = self.qa
                if (now is None or not now.connected or ((now.info.serial if now.info else "") or "") != job.char_unit[1]
                        or str(self._unit_firmware(now)) != str(fw0)):
                    raise ValueError("the analyzer at the end of the part is not the one it started on (another unit, "
                                     "or another firmware): nothing was kept")
                rec["firmware"] = fw0
                CK.keep(self.store, self._c384_key(job.char_unit), part, rec)
                self._baselines = None
                rec["passed"] = CK.passed(rec, part)
                verdict = "passed" if rec["passed"] else "failed"
                bad = [r for r in rec.get("rows") or [] if r.get("verdict") != "pass"]
                words = (f"The 384 kHz check, {CK.PART_NAMES[part]}: {verdict}"
                         + (f", {len(bad)} of {len(rec['rows'])} figures not within their limits" if bad else "")
                         + ". Kept for this analyzer.")
                job.results.append({"measurement": "check384", "part": part, "passed": bool(rec.get("passed")),
                                    "ending": words, "rows": copy.deepcopy(rec.get("rows") or [])})
                self._log("job", words, job=job.id)
            end = "done"
        except E.Cancelled:
            with self.lock:
                end = "cancelled"
                why = getattr(job, "cancel_why", None)
                self._log("job", f"Cancelled: {why}" if why else "Cancelled", job=job.id)
        except Exception as e:                         # noqa: BLE001  anything: said, and nothing kept
            with self.lock:
                if job.cancel.is_set():
                    end = "cancelled"
                    self._log("job", f"Cancelled: {job.cancel_why}" if job.cancel_why else "Cancelled", job=job.id)
                else:
                    end, job.error = "failed", str(e) or type(e).__name__
                    self.error = f"The 384 kHz check could not be made: {job.error}"
                    if isinstance(e, Unplugged):
                        self._lost(self.qa)
                    self._log("error", self.error, job=job.id, trace=traceback.format_exc(limit=6))
        finally:
            with self.lock:
                try:
                    try:                               # the rate, the switches and the range as they were, as offered now
                        self._c384_restore(ctx, job, rate0, cap0, range0)
                    except Exception as e:             # noqa: BLE001  said; the job still ends
                        self._log("error", f"The capture rate couldn't be put back after the 384 kHz check: "
                                           f"{e or type(e).__name__}", job=job.id)
                    try:
                        if self.qa is not None:
                            self.qa.disarm()
                    except Exception:                  # noqa: BLE001
                        pass
                    if fake is not None and wiring0 is not None:
                        fake.wiring = wiring0
                    job.finished = _now()
                    job.prompt = None
                    if part == "quiet" and job.asked and self.hookup is not None:
                        self.hookup = None
                        self._log("hookup", "Hookup withdrawn: the 384 kHz check had the inputs shorted.", job=job.id)
                    try:
                        if self.qa is not None and self.qa.connected:
                            self._driver_from(self.qa)
                    except Exception as e:             # noqa: BLE001
                        self._log("error", f"The page's run settings couldn't be put back on the analyzer after the "
                                           f"384 kHz check: {e or type(e).__name__}", job=job.id)
                finally:
                    job.state = end or "failed"
                    job.done.set()
                    self._bump()

    @staticmethod
    def _c384_key(char_unit: Tuple[bool, str]) -> str:
        """The key the 384 kHz check is kept under: the unit's serial, the simulated analyzer's marked as such
        ("demo:" before it), so that a check passed on the simulation never stands for a real unit whose serial reads
        the same."""
        demo, serial = char_unit
        return (("demo:" if demo else "") + serial) if serial else ""

    def _c384_restore(self, ctx, job: Job, rate0: int, cap0: str, range0) -> None:
        """(the lock held) The way back after a part of the 384 kHz check, whatever its ending: the rate and the switch as
        they were where that is offered now, else 192 kHz and Off; a setting changed meanwhile that would refuse the way
        back is not let block it (the settings clamped as _no_384 clamps them, the analyzer opened at 192 kHz, said);
        with the analyzer gone, the settings put back and kept aside as at launch (_stash_384); the input range it had."""
        qa = self.qa
        if qa is None or not qa.connected:
            a = self.settings["analyzer"]
            a["rate"], a["capture384"] = rate0, cap0
            self.settings = self._stash_384(self.settings)
            return
        offered = self._capture_384()
        back, cap = (rate0, cap0) if offered or rate0 != P.CAPTURE_RATE else (192000, "Off")
        if not offered:
            cap = "Off"
        try:
            self._rate_in_job(ctx, back, capture384=cap)
        except Exception as e:                         # noqa: BLE001  the reopen failed: the settings as they are to stand
            a = self.settings["analyzer"]
            a["rate"], a["capture384"] = int(back), ("On" if int(back) == P.CAPTURE_RATE else cap)
            if not offered:
                self.settings = self._no_384(self.settings, allowed=False)
            self._log("analyzer", f"The analyzer couldn't be opened again at {int(back) / 1000:g} kHz after the 384 kHz "
                                  f"check ({e or type(e).__name__}): the settings put back at {int(back) / 1000:g} kHz.",
                      job=job.id)
            if self.qa is not None and self.qa.connected:
                try:
                    self._rate_in_job(ctx, int(back), capture384=a["capture384"], force=True)
                except Exception as e2:                # noqa: BLE001  let go of, said
                    self._log("analyzer", f"... nor opened at all: {e2 or type(e2).__name__}. Connect again.", job=job.id)
        if not self._capture_384():
            self.settings = self._no_384(self.settings, allowed=False)
        if self.qa is not None and self.qa.connected:
            try:
                E.set_bench(self.qa, self.settings)    # the page's bench again
                if range0 is not None and self.qa.input_range != range0:
                    self.qa.set_input_range(range0)
            except Exception as e:                     # noqa: BLE001  said; the settings are still saved below
                self._log("analyzer", f"The input range couldn't be put back after the 384 kHz check: {e or type(e).__name__}.",
                          job=job.id)
        try:
            self._save_settings()
        except OSError:
            pass

    def _check_384_dac(self, job: Job, ctx, progress) -> dict:
        """Part B: the DAC's two tones played by the routes DAC work has (app.dacsource.acquire, as for any DAC test),
        read at 192 kHz and then at 384 kHz, the analyzer's rate changed between them inside the job (its outputs
        silent at both)."""
        from . import check384 as CK
        from . import dacsource as DS
        raws: Dict[int, Any] = {}
        levels: Dict[str, Any] = {}
        unheard384: Optional[str] = None
        for k, fs in enumerate((CK.BESIDE, CK.RATE)):
            progress(k, 2, f"The DAC's tones, read at {fs // 1000} kHz")
            self._rate_in_job(ctx, fs)
            with self.lock:
                snap = copy.deepcopy(job.c384_settings)
                snap["analyzer"] = copy.deepcopy(self.settings["analyzer"])     # the rate in force, read
                snap.setdefault("dac", {})["capture"] = fs
            E.set_bench(ctx.qa, snap)                  # the gain before the inputs, as any DAC run reads with it
            dctx = E.Ctx(ctx.qa, snap, should_stop=job.cancel.is_set,
                         progress=lambda a, b, msg, fs=fs: progress(k, 2, f"At {fs // 1000} kHz: {msg}"), pause=ctx.pause)
            done = self._dac_ctx(job, DS.CHECK384, snap, ctx.qa, dctx)
            levels = getattr(dctx, "dac_levels", None) or {}
            try:
                if not (isinstance(levels, dict) and levels.get("l1Dbfs") is not None and levels.get("l2V")):
                    # never a default level: without the DAC's checked maximum nothing plays
                    raise ValueError("The DAC's check, its maximum level, is no longer there for the DAC as set up: nothing "
                                     "was played at " + f"{fs // 1000} kHz and nothing was kept. Run the DAC check, then this part again.")
                try:
                    raws[fs] = DS.acquire(dctx, DS.CHECK384)
                except E.Cancelled:
                    raise
                except E.MeasureError as e:
                    if fs != CK.RATE:              # at 192 kHz, the reference: could not be read
                        raise
                    # heard at 192 kHz and not at 384 kHz (a DAC muted meanwhile, a capture that read nothing): the
                    # analyzer at 384 kHz did not read what it read at 192 kHz, a failure kept (the owner's decision)
                    raws[fs] = None
                    unheard384 = str(e) or type(e).__name__
            finally:
                done()
                if ctx.qa is not None:
                    ctx.qa.disarm()
        at = CK.read_dac(raws)
        # the level each input should read: the DAC's checked maximum (its output at L1, per channel where the check
        # kept one) and the tone's place under it
        l2 = (levels.get("l2VByChannel") if isinstance(levels, dict) else None) or {}
        l2all = levels.get("l2V") if isinstance(levels, dict) else None
        expected = {ch: (20.0 * math.log10(float(l2.get(ch) or l2all)) + CK.TONE_DB_RE_L1)
                    if (l2.get(ch) or l2all) else None for ch in ("L", "R")}
        why = CK.dac_unread(raws, at, expected)
        if why:                                        # could not be read: nothing kept, and the words say why
            raise ValueError("; ".join(why) + ". Nothing was kept.")
        rows = CK.dac_rows(at)
        return CK.record(rows, getattr(ctx.qa, "firmware", None),
                         notes=[f"At 384 kHz the DAC's tones were not read: {unheard384}"] if unheard384 else (),
                         extra={"route": (job.c384_settings.get("dac") or {}).get("source")})

    def _characterise_main(self, job: Job, keys: List[str]) -> None:
        from . import characterise as CH
        qa = self.qa
        demo = bool(self.settings["analyzer"].get("demo"))
        fake = qa.transport if demo and isinstance(getattr(qa, "transport", None), FakeAnalyzer) else None
        wiring0 = dict(fake.wiring) if fake is not None else None
        end: Optional[str] = None                  # the state the job ends in, given it once the cleanup is done
        try:
            def progress(k, n, msg):
                with self.lock:
                    job.step = {"measurement": "characterise", "index": 0, "of": 1, "k": int(k), "n": int(n), "message": msg}
                    self._bump()

            ctx = E.Ctx(qa, copy.deepcopy(job.char_settings or self.settings), should_stop=job.cancel.is_set,
                        progress=progress)

            def pause(text, info):
                job.answer = None
                step = str(info.get("step") or "")
                drawn = HD.characterisation(step)        # its own wiring, whatever the project's, drawn with the steps
                if drawn is not None and "drawing" not in info:
                    info = dict(info, drawing=drawn)
                # the outputs are allowed again only after a prompt whose step plays (CH.TONE_PROMPTS): the shorted
                # inputs' noise and the polarity check are read with them disarmed
                self._pause(job, ctx.qa, "unbalanced", text, info, rearm=False)
                with self.lock:                        # the loopback the run plays into is the one confirmed when it started
                    self._char_holds(job, arming=step in CH.TONE_PROMPTS)
                    if step in CH.TONE_PROMPTS:        # armed under the lock a withdrawal takes, after the look above
                        if job.cancel.is_set():
                            raise E.Cancelled("cancelled at the prompt")
                        ctx.qa.arm(self._char_level_of(job, ctx.settings), output="unbalanced", channels="LR")
                if fake is not None and step in self._CHAR_DEMO_WIRING:
                    fake.wiring = dict(self._CHAR_DEMO_WIRING[step])    # demo: the bench as the person leaves it
                return E.Choice(job.choice) if job.choice is not None else job.answer
            ctx.pause = pause
            ctx.set_rate = lambda rate: self._rate_in_job(ctx, rate)
            ctx.own_level = True                       # its notes name the level chosen on the sheet, not a project's ceiling

            def part_done(partial):
                # each part kept as soon as it is read through, not when the job ends, under the unit
                # that owns the job and read it; one that can't be kept stops the job there, so no
                # more is read that couldn't be kept either
                with self.lock:
                    try:
                        CH.keep(self.store, partial["rate"], partial["wiring"], partial, unit=job.char_unit[1])
                        self._baselines = None
                    except Exception as e:             # noqa: BLE001
                        job.char_unsaved = True
                        job.char_write_failed = {"part": ([k for k in partial.get("stepsRun") or []][-1:] or [None])[0],
                                                 "rates": list(getattr(e, "written", []) or [])}
                        raise _CharNotKept(self._char_keep_words(partial, e)) from None
                    job.char_stored = list(partial.get("stepsRun") or [])
            ctx.part_done = part_done
            qa.input_wiring = "unbalanced"             # the steps' cabling: OUT+ to IN+, shorting caps on IN−
            with self.lock:                            # bare loopback [design 7.6]: no attenuator or gain a run before set
                self._bench_bare(qa)
                # a last look at the stop and the hookup before the first prompt. Nothing is armed here: every step
                # starts with a prompt, and the outputs are armed (never above the project's ceiling) only after the
                # prompt of a step that plays (pause above, CH.TONE_PROMPTS), so a run of silent steps only never has
                # them armed (docs/api.md: armed only while something is allowed to play; the program's own)
                if job.cancel.is_set():
                    raise E.Cancelled("cancelled")
                self._char_holds(job, arming=False)

            def between(phase, wired):
                # the baseline for analogue readings, read where the bench is already in its loopback (the owner, 25
                # November: shorted first, then the unbalanced loopback, the swap, the balanced loopback, the battery)
                want = getattr(job, "char_baseline", None)
                if want == "unbalanced" and phase == "loopback":
                    if not wired:                      # (its own step: its prompt arms nothing, each baseline step arms itself)
                        st = CH._step_of("loopback")
                        do = CH.bench_do("loopback", getattr(ctx, "char_bench", None))     # from the bench as it is
                        pause(" ".join(do) + " " + CH.BASELINE_READS,
                              {"measurement": CH.PROMPT, "step": "baseline", "head": st["head"], "steps": do,
                               "reads": CH.BASELINE_READS, "continueLabel": st["done"]})
                        ctx.char_bench = CH.BENCH_AFTER["baseline"]
                    self._char_baseline(job, ctx, "unbalanced", progress)
                elif want == "balanced" and phase == "swap":
                    do = CH.bench_do("baseline-balanced", getattr(ctx, "char_bench", None))
                    pause(" ".join(do) + " " + CH.BASELINE_READS,
                          {"measurement": CH.PROMPT, "step": "baseline-balanced", "head": CH.BALANCED_HEAD,
                           "steps": do, "reads": CH.BASELINE_READS, "continueLabel": CH.BALANCED_DONE})
                    ctx.char_bench = CH.BENCH_AFTER["baseline-balanced"]
                    self._char_baseline(job, ctx, "balanced", progress)
            ctx.between = between
            try:
                out = CH.run(ctx, keys) if keys or getattr(job, "char_baseline", None) else None
            except BaseException as e:
                self._char_ended(job, ctx, keys, getattr(e, "partial", None), stopped=e)
                raise
            self._char_ended(job, ctx, keys, out)
            end = "done"
        except E.Cancelled:
            with self.lock:
                end = "cancelled"
                why = getattr(job, "cancel_why", None)
                self._log("job", f"Cancelled: {why}" if why else "Cancelled", job=job.id)
        except Exception as e:                         # anything: the outputs are disarmed below
            with self.lock:
                if job.cancel.is_set():
                    end = "cancelled"
                    self._log("job", f"Cancelled: {job.cancel_why}" if job.cancel_why else "Cancelled", job=job.id)
                else:
                    end, job.error = "failed", str(e) or type(e).__name__
                    self.error = f"The characterisation failed: {job.error}"
                    if isinstance(e, Unplugged):
                        self._lost(self.qa)
                    self._log("error", self.error, job=job.id, trace=traceback.format_exc(limit=6))
        finally:
            with self.lock:
                try:
                    # a block past the inputs' limit: said (alert, log, hookup withdrawn) as after any run that played,
                    # before the cleanup below lets the driver go
                    self._input_limit_hit(self.qa, "Characterising the analyzer", job)
                    try:
                        if self.qa is not None:
                            self.qa.disarm()
                    except Exception:                      # noqa: BLE001
                        pass
                    if fake is not None and wiring0 is not None:
                        fake.wiring = wiring0
                    job.finished = _now()
                    job.prompt = None
                    if job.asked and self.hookup is not None:
                        # the person shorted, looped back, swapped and took off the cables: the confirmed hookup no longer holds
                        self.hookup = None
                        self._log("hookup", "Hookup withdrawn: the characterisation had the inputs shorted, looped back and "
                                            "swapped. See that the bench is as the Project page says, then confirm the hookup "
                                            "again.", job=job.id)
                    try:
                        if self.qa is not None and self.qa.connected:
                            self._driver_from(self.qa)
                    except Exception as e:                 # noqa: BLE001  (the job still ends: said in the log)
                        self._log("error", f"The page's run settings couldn't be put back on the analyzer after the "
                                           f"characterisation: {e or type(e).__name__}", job=job.id,
                                  trace=traceback.format_exc(limit=6))
                finally:
                    # the job ends only now, the outputs disarmed and the hookup withdrawn under this same lock: until then
                    # no other job is let start (_need_idle_analyzer), so none plays on the old confirmation or is disarmed
                    job.state = end or "failed"
                    job.done.set()
                    self._bump()

    @staticmethod
    def _char_keep_words(fig: dict, e: BaseException) -> str:
        """Why a part couldn't be kept, in words with no folder path in them (the window and the project's log show
        it)."""
        from . import characterise as CH
        names = CH.PART_NAMES
        last = [k for k in (fig.get("stepsRun") or [])][-1:] or ["a part"]
        why = (e.strerror if isinstance(e, OSError) and e.strerror else type(e).__name__)
        got = list(getattr(e, "written", []) or [])        # the rates its record reached before the write failed
        if got:
            return (f"{names.get(last[0], last[0])} was read and kept at {CH._rates_words(got)} only, not at its other "
                    f"rates: the program's settings folder couldn't be written ({why}). Nothing more was read.")
        return (f"{names.get(last[0], last[0])} was read but couldn't be kept: the program's settings folder couldn't be "
                f"written ({why}). Nothing more was read.")

    def _char_ended(self, job: Job, ctx, keys: List[str], out: Optional[dict], stopped: Optional[BaseException] = None) -> None:
        """The characterisation's end, however it came (the owner, 25 November: never an ending in silence): what it
        read is kept (all of it, or the parts finished where it stopped short), and the job's result says so in one
        line (`ending`) with the readout of what is now kept (`readout`, CH.readout) and what was not read."""
        from . import characterise as CH
        unit = job.char_unit[1]                        # the unit that owns the job: a key in the baselines only, never in the figures
        with self.lock:
            kept_fig = None
            ran = list((out or {}).get("stepsRun") or [])
            save_failed: Optional[BaseException] = None
            final_failed: Optional[str] = None
            if out is not None and ran and not getattr(job, "char_unsaved", False):
                # the baselines file read, merged and written whole under the lock that forgetting a baseline holds,
                # so neither undoes the other (a baseline forgotten meanwhile stays forgotten)
                try:
                    CH.keep(self.store, out["rate"], out["wiring"], out, unit=unit)
                    job.char_stored = list(ran)
                except Exception as e:                 # noqa: BLE001  said with what did reach storage
                    if set(ran) <= set(getattr(job, "char_stored", None) or []):
                        # every part read was saved as it finished: the last rewrite of the whole record is lost, nothing
                        # else, and no part is said not saved
                        final_failed = (e.strerror if isinstance(e, OSError) and e.strerror else type(e).__name__)
                    else:
                        save_failed = _CharNotKept(self._char_keep_words(out, e))
                        if stopped is None:
                            stopped = save_failed
            stored = [k for k in ran if k in (getattr(job, "char_stored", None) or [])]
            if stored:
                try:
                    kept_fig = CH.kept(self.store, out["rate"], out["wiring"], unit=unit)
                except Exception:                      # noqa: BLE001
                    kept_fig = None
            if getattr(self, "_baselines", None) is not None:
                self._baselines = None                 # read again: the characterisation sits beside the baselines
            ended_at = _now()
            when = self._when_words(ended_at)
            base = getattr(job, "char_base_kept", None)
            base_words = (f" Baseline kept for analogue readings ({base['wiring']}, at {base['rate'] / 1000:g} kHz)"
                          + (", flagged: " + " and ".join(base["flags"]) + " failed its mark" if base.get("flags") else "")
                          + "." if base else "")
            rates = CH._rates_words((kept_fig or {}).get("ratesRead") or [])
            names = CH.PART_NAMES
            nodac = "" if stored else " No DAC characterisation was kept."
            if stopped is None:
                if keys and ran:
                    at = f", at {rates}" if (kept_fig or {}).get("ratesRead") else ""
                    ending = (f"Characterisation finished and kept for this analyzer ({out['wiring']}{at}), {when}: "
                              + ", ".join(names.get(k, k) for k in ran) + "." + base_words)
                elif keys:
                    ending = ("The characterisation finished, but no part of it was read, so "
                              + ("no DAC characterisation was kept." if base else "nothing was kept.") + base_words)
                else:
                    # a baseline-only run: said plainly that no DAC characterisation came of it
                    ending = ((base_words.strip() + f" {when}. No DAC characterisation was kept: no part of it was "
                               "ticked.") if base else "Nothing was read, so nothing was kept.")
            else:
                why = (getattr(job, "cancel_why", None) or ("cancelled" if isinstance(stopped, E.Cancelled) else
                       str(stopped) or type(stopped).__name__))
                not_run = [k for k in keys if k not in ran]
                part_w = getattr(job, "char_write_failed", None) or {}
                partly = part_w.get("part") if part_w.get("rates") else None     # written at some rates, not all
                unsaved = [k for k in ran if k not in stored and k != partly]
                ending = (f"The characterisation stopped before it finished ({why.rstrip('.')}): "
                          + (f"kept {', '.join(names.get(k, k) for k in stored)} for this analyzer ({out['wiring']})"
                             if stored else "" if partly else "nothing of it was kept")
                          + (("; " if stored else "") + f"{names.get(partly, partly)} kept at "
                             f"{CH._rates_words(part_w['rates'])} only, not at its other rates" if partly else "")
                          + (f"; read but couldn't be kept: {', '.join(names.get(k, k) for k in unsaved)}" if unsaved else "")
                          + (f"; not read: {', '.join(names.get(k, k) for k in not_run)}" if not_run else "")
                          + "." + base_words + (nodac if keys and base else ""))
            if final_failed:
                ending += (f" Every part was saved as it finished, and stands; the last rewrite of the whole record "
                           f"couldn't be written ({final_failed}).")
            readout = CH.readout(kept_fig) if kept_fig else None
            summary = (f"Characterised: {', '.join(stored) or 'no step'}" + (f" (noise at {rates})" if stored else "")
                       + (", and the baseline" if base else ""))
            # what this run itself wrote (never figures it inherited): the parts saved, at the rate it ran at, and the
            # noise and waits at every rate it read them at; a part whose write failed, with the rates it reached
            # per part: the noise and the settling waits at the rates this run read them at, the loopback, the swap and
            # the polarity at the rate it ran at
            part_rates = {}
            for k in stored if out else []:
                if k == "shorted":
                    part_rates[k] = sorted({int(str(x).split("|")[1]) for x in (out.get("noiseDbv") or {})})
                elif k == "rate-wait":
                    part_rates[k] = sorted({int(float(x)) for x in (out.get("waitsS") or {})})
                else:
                    part_rates[k] = [int(out["rate"])]
            own_rates = sorted({r for v in part_rates.values() for r in v})
            try:
                unit_label = XP_unit_label(self.store, unit) if unit else None
            except (OSError, ValueError, TypeError):
                unit_label = None
            job.results.append({"measurement": "characterise", "runId": None, "summary": summary, "verdict": None,
                                # when it ended, and the words the ending used for it: the window says it in its own
                                # date style
                                "ending": ending, "endedAt": ended_at, "endedWords": when, "readout": readout,
                                "kept": {"wiring": (out or {}).get("wiring"), "stepsRun": stored,
                                         "rates": own_rates, "partRates": part_rates,
                                         "baseline": dict(base) if base else None, "unitLabel": unit_label,
                                         "notSaved": getattr(job, "char_write_failed", None)},
                                "checks": [{"level": "warn", "text": n} for n in (out or {}).get("notes") or []]})
            self._log("job", ending, job=job.id)
        if save_failed is not None and stopped is save_failed:
            raise save_failed

    def _char_baseline(self, job: Job, ctx, wiring: str, progress) -> None:
        """The analyzer's baseline for analogue readings read inside the characterisation (the owner, 25 November: one
        sheet for both), with the bench in that loopback: "Check the analyzer"'s steps, each read and graded as the
        recipe grades it, and kept as the baseline for the capture rate in force and this wiring (_keep_baseline_of).
        The runs are not kept in a project: the baseline needs none. Kept as soon as it is read."""
        rec = next(r for r in canned.load() if r["id"] == "analyzer")
        qa = ctx.qa
        qa.disarm()                                    # nothing plays until a step that plays arms it, on a hookup that holds
        with self.lock:
            # from the settings the job started with, at the program's own ceiling (the baseline's tones are at 0 dBV)
            base_s = ST.validate_patch(job.char_settings or self.settings, {
                "session": {"dut": "none", "ceiling": ST.CEILING_DBV}, "dac": {"source": "Analyzer outputs"},
                "path": {"mode": "Balanced" if wiring == "balanced" else "Unbalanced", "chan": "Both", "pad": 0.0,
                         "extL": 0.0, "extR": 0.0}})
        results: Dict[str, dict] = {}
        passed: Dict[str, bool] = {}
        steps = rec["steps"]
        for i, st in enumerate(steps):
            m = st["meas"]
            if job.cancel.is_set():
                raise E.Cancelled("cancelled")
            patch = copy.deepcopy(st.get("settings") or {})
            if RC.takes_limit(st):
                patch["limits"] = {m: st["limit"], "on": True}
            snap = ST.validate_patch(base_s, patch)
            w = ST.wiring(snap["path"])

            def prog(k, n, msg, i=i, st=st):
                progress(k, n, f"Baseline ({wiring}), step {i + 1} of {len(steps)}, {st['name']}: {msg}")
            prog(0, 1, "starting")
            qa.input_wiring = w["in"]
            E.set_bench(qa, snap)
            with self.lock:
                self._driver_from(qa, snap)
                qa.disarm()                            # a silent step (the noise) reads with the outputs off
                if E.needs_tone(m, snap):
                    if job.cancel.is_set():
                        raise E.Cancelled("cancelled")
                    self._char_holds(job)              # its hookup still stands, under the lock a withdrawal takes
                    qa.arm(E.arm_dbv(m, snap), output=w["out"], channels="LR")
            try:
                raw = E.ACQUIRE[m](E.Ctx(qa, snap, should_stop=job.cancel.is_set, progress=prog))
            finally:
                qa.disarm()
                with self.lock:
                    self._input_limit_hit(qa, "The analyzer's baseline", job)
            if job.cancel.is_set():
                raise E.Cancelled("cancelled")
            raw.meta["analyzer"] = self.analyzer_record(qa)
            res = E.ANALYSE[m](raw, snap)
            results[m] = res
            v = LM.grade(m, res, snap["limits"], snap.get("moreLimits"))
            passed[m] = bool((v or {}).get("pass", True))
        qa.input_wiring = "unbalanced"                 # back to the characterisation's own cabling, bare
        with self.lock:
            self._bench_bare(qa)
            kept = self._keep_baseline_of(results, passed, qa, wiring, job)
            job.char_base_kept = kept

    def characterisation(self) -> dict:
        """The analyzer's own figures for the unit connected (GET /analyzer/characterisation): the characterisation
        kept at the capture rate and input wiring in use (`figures`, or null with `words` saying why), the guided
        `steps`; and, for the welcome card, the Analyzer page and the sheet (the owner, 25 November): `connected`,
        `unit` {label} (never the serial), `wirings` (CH.standing for each wiring), `readout` (CH.readout of what is
        saved for unbalanced inputs), `baseline` {state, at, rate, wiring, words, flags, savedRates}, `others` (the
        other units with figures saved, by label: {label, wirings, baseline, baselines}), `hookup` (the characterisation's own, _char_hookup)
        and `sheet` {parts, options, stages}: what the sheet offers, pre-ticked where missing or out of date."""
        from . import characterise as CH
        from . import export as XP
        with self.lock:
            qa = self.qa
            connected = qa is not None and qa.connected
            rate = int(qa.sample_rate) if connected else int(self.settings["analyzer"]["rate"])
            # the rate the card speaks for: the one in use, or at 384 kHz (capture only) 192 kHz, where the procedure
            # plays and saves (CH.run)
            crate = 192000 if rate == P.CAPTURE_RATE else rate
            cs = self._char_settings()                 # with no project open: defaults, never the last project's
            wiring = ST.wiring(cs["path"])["in"]
            steps = [{"key": st["key"], "ask": st["ask"], "needs": st["needs"], "default": st["default"],
                      "do": list(st["do"]), "reads": st["reads"], "drawing": HD.characterisation(st["key"])}
                     for st in CH.STEPS]
            allb = self.store.baselines()
            serials = sorted({k for k in allb if k != BL.CHARACTERISATIONS}
                             | set((allb.get(BL.CHARACTERISATIONS) or {}).keys()))
            mine = (qa.info.serial if connected and qa.info else "") or ""

            def label(serial):
                try:
                    return XP.unit_label(self.store, serial) if serial else None
                except (OSError, ValueError, TypeError):
                    return None

            def standing_of(serial, r, firmware=None):
                out_w = []
                for w in CH.WIRINGS:
                    st = CH.standing(CH.kept(self.store, r, w, unit=serial) if w in CH.BUILT_WIRINGS else None, w,
                                     firmware=firmware)
                    # its record at each rate that plays (the loopback's parts stay with the rate they were read at;
                    # only the noise and the waits cover the others): {rate, state, made} for each rate holding one
                    st["savedRates"] = []
                    for rr in (CH.CHAR_RATES if w in CH.BUILT_WIRINGS else ()):
                        f = CH.kept(self.store, rr, w, unit=serial)
                        if f:
                            sr = CH.standing(f, w, firmware=firmware)
                            # steps: what that rate's own record was read with ("loopback" in it: its loopback's
                            # figures are there; the noise or the waits alone may be copies from another rate's run)
                            st["savedRates"].append({"rate": int(rr), "state": sr["state"], "made": sr["made"],
                                                     "steps": [k for k in CH.STEP_KEYS if k in (f.get("stepsRun") or [])]})
                    here = next((x for x in st["savedRates"] if x["rate"] == int(r)), None)
                    st["steps"] = here["steps"] if here else []
                    out_w.append(st)
                return out_w

            def base_of(serial, r, w):
                # the words say "characterised" or "not characterised", never "kept" (the owner, 16 December 2026); savedRates: every sample rate a baseline for this
                # wiring is saved at, so one saved at another rate only is said ("not saved (saved at 96 kHz)")
                mine_b = (allb.get(serial) or {}) if (serial or serial == "") else {}
                saved = sorted(({"rate": int(x["rate"]), "at": x.get("at")} for x in mine_b.values()
                                if isinstance(x, dict) and x.get("wiring") == w and not x.get("relockOnly")
                                and isinstance(x.get("rate"), (int, float))), key=lambda x: x["rate"])
                b = mine_b.get(BL.key(r, w))
                if b and b.get("relockOnly"):          # only its relock timed: no baseline yet
                    b = None
                W = w[0].upper() + w[1:]
                if not b:
                    other = [x["rate"] for x in saved if x["rate"] != r]
                    return {"state": "none", "at": None, "rate": r, "wiring": w, "flags": [], "savedRates": saved,
                            "words": f"{W}, {r / 1000:g} kHz: not characterised"
                                     + (f" (characterised at {CH._rates_words(other)})" if other else "") + "."}
                flags = list(b.get("flags") or [])
                # flagged: its own reading failed Check the analyzer's limit or read worse than the published figure
                # (_keep_baseline_of): said so, and nothing more (results set against it are not told of the flag)
                what = [{"noise": "noise", "thd": "distortion"}.get(f, f) for f in flags]
                return {"state": "flagged" if flags else "current", "at": b.get("at"), "rate": r, "wiring": w,
                        "flags": flags, "savedRates": saved, "words": f"{W}, {r / 1000:g} kHz: characterised "
                        f"{CH._day(b.get('at'))}" + (", flagged: its " + " and ".join(what)
                                                     + " read worse than a healthy analyzer's figures" if flags else "")
                        + "."}
            others = [{"label": label(x), "wirings": standing_of(x, crate),
                       "baseline": base_of(x, crate, wiring),
                       "baselines": [base_of(x, crate, w) for w in self.BASELINE_WIRINGS]} for x in serials if x and x != mine]
            others = [o for o in others if o["label"]]
            if not connected:
                return {"rate": rate, "cardRate": crate, "wiring": wiring, "figures": None, "steps": steps, "connected": False,
                        "words": "No analyzer is connected: its own figures are saved for the unit. Connect it to see "
                                 "them, or to make them.",
                        "unit": None, "wirings": [], "readout": None, "baseline": None, "baselines": [], "others": others,
                        "hookup": None, "sheet": None}
            figures = CH.kept(self.store, rate, wiring, unit=mine)
            out = {"rate": rate, "wiring": wiring, "figures": figures, "steps": steps, "connected": True}
            if figures is None:
                # about the DAC characterisation alone (a baseline may be saved beside it)
                out["words"] = ((f"No DAC characterisation is saved for this analyzer at {rate / 1000:g} kHz with "
                                 f"{wiring} inputs: characterise it (POST /api/v1/analyzer/characterise).")
                                if wiring in CH.BUILT_WIRINGS else
                                (f"No DAC characterisation for {wiring} inputs: this version cannot characterise "
                                 f"{wiring} inputs for DAC measurements."))
            unb = CH.kept(self.store, crate, "unbalanced", unit=mine)
            wirings = standing_of(mine, crate, self._unit_firmware(qa) if connected else None)
            base = base_of(mine, crate, wiring)
            from . import dacsource as DS
            cap = int(DS.dac_settings(cs).get("capture") or 192000)
            unb_st = wirings[0]
            blocked = (f"The Signal source is {TM.choice_label('dac', 'source', cs['dac']['source'])}: the analyzer's outputs are not "
                       "to play, so only the shorted inputs and the polarity can be read. Choose Generator first "
                       "for the rest." if ST.dac_digital(cs) else None)
            top = self._char_ceiling()

            def level_of(lv, adds):
                ok = lv <= top + 1e-9
                why = None if ok else (f"Above this project's ceiling, {self.char_level_words(top)}: close the project to "
                                       "characterise at this level, or raise its ceiling on its Project page.")
                return {"dbv": lv, "label": self.char_level_words(lv), "adds": adds, "enabled": ok, "why": why,
                        "hookup": self._char_hookup(lv)}
            out.update({
                "unit": {"label": label(mine)}, "wirings": wirings, "readout": CH.readout(unb), "baseline": base,
                "baselines": [base_of(mine, crate, w) for w in self.BASELINE_WIRINGS],
                # the rate the card speaks for (192 kHz while the analyzer captures at 384 kHz), and the rate DAC
                # measurements capture at (dac.capture), whose record a DAC run is judged against
                "cardRate": crate, "dacCapture": {"rate": cap},
                "others": others, "hookup": self._char_hookup(self.CHAR_LEVELS[0][0]),
                "sheet": {
                    "parts": [
                        {"key": "baseline", "label": "For analogue measurements (the baseline)", "enabled": not blocked,
                         "ticked": base["state"] == "none", "wiring": wiring, "wirings": list(self.BASELINE_WIRINGS),
                         "beside": base["words"] if base["state"] != "none" else "Not characterised for this wiring and rate."},
                        {"key": "unbalanced", "label": "For DAC measurements, unbalanced inputs", "enabled": not blocked,
                         "ticked": unb_st["state"] in ("none", "outOfDate"),
                         "beside": unb_st["words"] + (" " + unb_st["short"] if unb_st.get("short") else "")},
                        {"key": "balanced", "label": "For DAC measurements, balanced inputs", "enabled": False,
                         "ticked": False, "beside": "Not supported in this version: DAC readings with balanced inputs run, "
                                                    "but read 'not judged'."}]
                    # with a DAC as the source the shorted inputs' noise is a part of its own (it plays nothing): the
                    # parts that play are greyed
                    + ([{"key": "shorted", "label": "For DAC measurements: the shorted inputs' noise only", "enabled": True,
                         "ticked": unb_st["state"] in ("none", "outOfDate"),
                         "beside": "Every input range's own noise at each analyzer sample rate: it plays nothing, so it can be "
                                   "read while the signal comes from a DAC. The rest of the characterisation waits for "
                                   "the analyzer's outputs."}] if blocked else []),
                    "options": [
                        {"key": "polarity", "label": "Polarity, with a 1.5 V battery", "enabled": True,
                         "ticked": not (unb or {}).get("polarityKnown"),
                         "beside": "Needs a 1.5 V dry cell to hand. Checked once: DAC polarity readings are then "
                                   "absolute, not relative to an unverified input."},
                        {"key": "rate-wait", "label": "Sample-rate settling time", "enabled": not blocked, "ticked": False,
                         "beside": "A few minutes: times how long readings take to come right after each change of "
                                   "capture rate, so DAC runs wait no longer than they need."}],
                    # how loud this run may play, chosen here (0 dBV unless another is chosen): the louder points follow
                    # from it; inside an open project its ceiling holds (a level above it greyed, with why), and no
                    # ceiling is ever changed
                    "level": self.CHAR_LEVELS[0][0],
                    "levels": [level_of(lv, adds) for lv, adds in self.CHAR_LEVELS],
                    "playsBlocked": blocked,
                    # how long each part takes with its rewiring: this unit's own time where a run has kept one, else
                    # the program's plain estimate, said as one (CH.part_minutes)
                    "minutes": CH.part_minutes(unb),
                    # the cabling each part needs, in the order the run asks for it (the program's order, to rewire as
                    # little as possible: shorted, the unbalanced loopback, the swap, the balanced loopback, the cell)
                    "stages": [
                        {"stage": "shorted", "for": ["unbalanced", "shorted"], "words": "Four shorting caps, on IN L+, IN R+, IN L− "
                                                                             "and IN R− (whatever is on the inputs off first)"},
                        {"stage": "loopback", "for": ["unbalanced", "rate-wait", "baseline:unbalanced"],
                         "words": "Two loopback cables, unbalanced: OUT L+ to IN L+ and OUT R+ to IN R+, shorting caps "
                                  "on IN L− and IN R−"},
                        {"stage": "rate-wait", "for": ["rate-wait"], "words": "The loopback left as it is for a few "
                                                                              "minutes"},
                        {"stage": "swap", "for": ["unbalanced"], "words": "The cables swapped left for right at the "
                                                                          "inputs"},
                        {"stage": "baseline-balanced", "for": ["baseline:balanced"],
                         "words": "The loopback balanced, four connections: OUT L+ to IN L+, OUT L− to IN L−, OUT R+ to "
                                  "IN R+ and OUT R− to IN R− (the shorting caps off)"},
                        {"stage": "polarity", "for": ["polarity"], "words": "Nothing on the inputs, and a 1.5 V dry "
                                                                            "cell held on each in turn"}]}})
            for stage in (out.get("sheet") or {}).get("stages") or []:
                stage["drawing"] = HD.characterisation(stage["stage"])      # drawn as its prompt will draw it
            return out

    # -- Bench live mode ----------------------------------------------------------------------------------------------------
    def live_start(self, meas: str, show: Optional[bool] = None) -> dict:
        shows = self._shows(show)
        with self.lock:
            if meas not in ("thd", "noise"):
                raise ApiError(400, "not_live", "Live mode is for Level & distortion (thd) and Noise & hum (noise); run the others with POST /api/v1/run.")
            self._need_project("go live")
            self._need_qa()
            self._need_rate_in_force()
            self._need_idle_analyzer("go live")
            if E.live_digital_words(meas, self.settings):   # a DAC fed codes: no live mode [design 12.4], before anything plays
                # (the words are E.LIVE_DIGITAL_WORDS', written out so the API reference lists them; a test holds them equal)
                raise ApiError(409, "dac_live_not_offered", "Live mode isn't offered for a DAC fed from a digital source. "
                                                            f"The Signal source is {TM.choice_label('dac', 'source', self.settings['dac']['source'])}: run the "
                                                            "measurement once with Run, or choose Generator to go live.")
            self._need_tone_ok(meas)
            self._stop_live_and_idle(None)             # a view held from before goes: this one takes its place
            self.lives += 1
            try:
                self.live = LiveBench(self, meas)
            except (QA403Error, ValueError) as e:
                self.live = None
                if self.qa is not None:
                    self.qa.disarm()
                raise ApiError(502, "live_failed", str(e))
            self._clear_for_new_run(None)
            if shows:
                self._show_page(meas)
            self._log("live", f"Live: {ST.TITLES[meas]}")
            self._bump()
            return self.live.public()

    def outputs_off(self) -> dict:
        """Silence the analyzer, whatever is playing: a running job is cancelled, live stops, and so does the tone kept
        between runs. Nothing else had a way to stop that last one short of withdrawing the hookup."""
        with self.lock:
            job = self.job if self.job is not None and self.job.state in ("running", "waiting") else None
            if job is not None:
                job.cancel.set()
                job.resume.set()
                self._silence_job(job)
            was_live, was_idle = self.live is not None, self.idle is not None
            relock = self._relocking
            if relock is not None:                     # the relock measurement's tone: no further reading plays it
                relock.set()
                if self.qa is not None:
                    self.qa.disarm()
            self._stop_live_and_idle("the outputs were turned off")
            if was_live or was_idle or job is not None or relock is not None:
                self._log("outputs", "Outputs off: " + ", ".join(x for x, on in (("the run cancelled", job is not None), ("live stopped", was_live),
                                                                                ("the tone between runs stopped", was_idle),
                                                                                ("the relock measurement stopped", relock is not None)) if on))
            self._bump()
            return {"job": job.id if job is not None else None, "live": was_live, "idle": was_idle, "relock": relock is not None,
                    "outputOn": self._output_on()}

    def live_stop(self) -> dict:
        with self.lock:
            was = self.live is not None
            self._stop_live_and_idle("Stopped")
            if was:
                self._log("live", "Live stopped")
            self._bump()
            return {"stopped": was}

    def live_record(self, seconds: float) -> dict:
        """Record what the inputs hear while live, to a WAV file in the project's recordings folder (32-bit float, two
        channels, 1.0 = 1 V at the device: any gain before the inputs taken out)."""
        if isinstance(seconds, bool) or not isinstance(seconds, (int, float, str)):
            raise ApiError(400, "bad_request", "seconds is a number, from 0.5 to 600.")
        try:
            seconds = float(seconds)
        except ValueError:
            raise ApiError(400, "bad_request", "seconds is a number, from 0.5 to 600.") from None
        if not math.isfinite(seconds):
            raise ApiError(400, "bad_request", "seconds is a number, from 0.5 to 600.")
        if not 0.5 <= seconds <= 600:
            raise ApiError(400, "bad_request", "seconds is from 0.5 to 600.")
        with self.lock:
            sess = self._need_project("record")
            if self.live is None or self.live.session is None:
                raise ApiError(409, "not_live", "Start live mode first: the recorder takes what it hears.")
            if self.live.rec is not None and not self.live.rec["done"]:
                raise ApiError(409, "recording", "Already recording.")
            path = sess.path / "recordings" / f"{_dt.datetime.now().strftime('%Y-%m-%d_%H%M%S')}_{self.live.meas}.wav"
            out = self.live.start_recording(path, seconds)
            self._bump()
            return out

    def live_record_stop(self) -> dict:
        with self.lock:
            if self.live is None or self.live.rec is None:
                raise ApiError(409, "not_recording", "Nothing is recording.")
            out = self.live.stop_recording()
            self._bump()
            return out

    BUNDLE_HOME, BUNDLE_USER, BUNDLE_SERIAL = "~", "(this computer's user)", "(the unit's serial, left out)"
    BUNDLE_PATH = "(a folder, left out)"
    # the folders a path on this computer starts from (a file path, not an API route such as /api/v1/state)
    _ROOTS = ("Users", "Volumes", "private", "tmp", "var", "home", "mnt", "media", "opt", "srv", "usr", "etc",
              "Library", "Applications", "System", "Network", "cores", "root", "run", "data")

    @staticmethod
    def _bundle_homes() -> List[str]:
        homes = {os.path.expanduser("~")}
        homes.add(os.path.realpath(next(iter(homes))))
        return sorted((h for h in homes if h and h not in ("/", "~")), key=len, reverse=True)

    @classmethod
    def _bundle_known(cls, text: str, logins: List[str] = (), paths: List[str] = ()) -> str:
        """What the program itself knows to put out of a bundle's text, before _bundle_scrubbed: the folders on this
        computer it knows outside the home folder (`paths`: whole, spaces and all), and the sign-in names (`logins`,
        store.recorded_logins) where the program records them (store.shared_login, and a Continue line's "by" in
        events.log), never wherever such a word appears."""
        from .store import LOGIN_CONTINUE, shared_login
        homes = cls._bundle_homes()
        for p in sorted({str(x) for x in paths if x}, key=len, reverse=True):
            if p not in ("/", "~") and not any(p == h or p.startswith(h + os.sep) for h in homes):
                text = re.sub(re.escape(p) + r"(?![\w.-])", cls.BUNDLE_PATH, text)
        if logins:
            cont = LOGIN_CONTINUE.search(text) is not None
            text = shared_login(text, logins, cls.BUNDLE_USER)
            if cont:                                   # the Continue's log line: its "by" too (events.log's extras)
                for n in logins:
                    text = text.replace(json.dumps({"by": n}, ensure_ascii=False)[1:-1],
                                        json.dumps({"by": cls.BUNDLE_USER}, ensure_ascii=False)[1:-1])
        return text

    @classmethod
    def _bundle_scrubbed(cls, text: str, serials: List[str]) -> str:
        """A diagnostics bundle's text as it may be passed on (the program's own rule, as for an export [design F10
        step 1, 5]: no user name, no file path, and the serial only when asked): this computer's home folder as ~, any
        other path on this computer put out (one from a folder at the top of the disk; _bundle_known puts out the
        folders the program knows first), and the analyzer's serials put out. The sign-in name: _bundle_known."""
        for h in cls._bundle_homes():
            text = re.sub(re.escape(h) + r"(?![\w.-])", cls.BUNDLE_HOME, text)     # the folder, not a longer name
        try:
            tops = set(os.listdir("/"))
        except OSError:
            tops = set()
        tops = sorted((t for t in tops | set(cls._ROOTS) if t and t != "api" and re.fullmatch(r"[\w .-]+", t)),
                      key=len, reverse=True)
        text = re.sub(r"(?<![\w.~/:-])/(?:" + "|".join(re.escape(t) for t in tops) + r")(?=/|[\s\"'<>|,;)\]]|$)"
                      r"[^\s\"'<>|]*", cls.BUNDLE_PATH, text)
        for sn in sorted({str(x) for x in serials if x and len(str(x)) >= 4}, key=len, reverse=True):
            text = text.replace(sn, cls.BUNDLE_SERIAL)
        return text

    @classmethod
    def _bundle_json(cls, obj: Any, serials: List[str], logins: List[str], paths: List[str], said: bool = False) -> Any:
        """A bundle member's JSON with every text value through _bundle_known and _bundle_scrubbed: a key is never
        rewritten; the sign-in names are put out of a log entry's text only (said: this value is one), never out of a
        setting or anything else the person wrote, and a log entry's `by` only where it is the sign-in name a Continue
        that named no one was recorded under."""
        if isinstance(obj, dict):
            entry = isinstance(obj.get("text"), str) and "kind" in obj and "at" in obj     # a line of a log (_log)
            out = {k: cls._bundle_json(v, serials, logins, paths, entry and k == "text") for k, v in obj.items()}
            from .store import LOGIN_CONTINUE
            if (entry and LOGIN_CONTINUE.search(obj["text"])
                    and isinstance(obj.get("by"), str) and obj["by"] in logins):
                out["by"] = cls.BUNDLE_USER
            return out
        if isinstance(obj, (list, tuple)):
            return [cls._bundle_json(v, serials, logins, paths) for v in obj]
        if isinstance(obj, str):
            return cls._bundle_scrubbed(cls._bundle_known(obj, logins if said else (), paths), serials)
        return obj

    # the program's own words when a real unit connects (connect): the serial a log line may carry
    _CONNECTED_SERIAL = re.compile(r"Connected: QA403 (\S+) at ")

    @staticmethod
    def _project_ident(sess: Optional[Session]) -> Optional[str]:
        """A project's own mark in the app's events.log: from where its folder is, so that two projects of one name in
        different places are told apart (the program's own)."""
        if sess is None:
            return None
        import hashlib
        try:
            where = str(Path(sess.path).resolve())
        except OSError:
            where = str(sess.path)
        return hashlib.sha256(where.encode("utf-8")).hexdigest()[:8]

    @staticmethod
    def _bundle_events(text: str, project: Optional[str], ident: Optional[str] = None) -> str:
        """The app's events.log, as a bundle for the project open carries it: that project's lines (its name and its
        own mark, _project_ident) and the app's own ([-]), not another project's, nor one of the same name elsewhere;
        a line from before the mark was written cannot be told apart and is left out (a line that runs on keeps with
        the line it follows)."""
        keep, out = True, []
        own = ("[-] ",) + ((f"[{project}] #{ident} ",) if project is not None and ident else ())
        for line in text.splitlines():
            head, sp, rest = line.partition(" ")
            if sp and rest.startswith("[") and len(head) >= 19 and head[4:5] == "-" and head[10:11] == "T":
                keep = rest.startswith(own)
            if keep:
                out.append(line)
        return "\n".join(out)

    @staticmethod
    def _log_entries(text: str) -> List[str]:
        """A log file's entries: in events.log a line that runs on kept with the line it follows (told as
        _bundle_events tells them); a line that starts no entry, with none before it, an entry of its own (app.log)."""
        out: List[str] = []
        entry = False
        for line in text.split("\n"):
            head, sp, rest = line.partition(" ")
            starts = bool(sp and rest.startswith("[") and len(head) >= 19 and head[4:5] == "-" and head[10:11] == "T")
            if out and entry and not starts:
                out[-1] += "\n" + line
            else:
                out.append(line)
                entry = starts
        return out

    def diagnostics_bundle(self, request_trace: Optional[dict] = None) -> dict:
        """One zip of what someone helping would need: the app's log (the open project's lines and the app's own), the
        project's log and settings, the last runs' records (no recordings), the analyzer's status and calibration, the
        API's recent requests, and versions; with no home folder or other folder on this computer, no serial of an
        analyzer the program has seen, and the sign-in name put out where the program records it (_bundle_known,
        _bundle_scrubbed, _bundle_json: a key is never rewritten)."""
        import platform
        import sys as _sys
        import zipfile
        with self.lock:
            project = self.session.name if self.session is not None else None
            ident = self._project_ident(self.session)
            serials = [self.qa.info.serial] if self.qa is not None and getattr(self.qa, "info", None) else []
            # every unit the program has seen (its labels' table), connected or not [design F10 step 1, 5]
            try:
                from . import export as XP
                serials += list(XP._read_labels(self.store))
            except (OSError, ValueError, TypeError):
                pass
            # the folders on this computer the program knows: the project's, the projects', its own and the recent ones
            paths = [self.store.root, self.store.config_dir, CONFIG_DIR]
            if self.session is not None:
                paths += [self.session.path, self.session.path.parent]
            try:
                paths += [e.get("path") for e in self.store.recent()]
            except (OSError, ValueError, TypeError, AttributeError):
                pass
            paths = [str(p) for p in paths if p] + [os.path.realpath(str(p)) for p in paths if p]
            stamp = _dt.datetime.now().strftime("%Y-%m-%d_%H%M%S")
            where = (self.session.reports_dir() if self.session else self.store.root) / f"diagnostics_{stamp}.zip"
            parts = {
                "about.json": {"app": APP_VERSION, "python": _sys.version, "platform": platform.platform(),
                               "machine": platform.machine(), "numpy": np.__version__, "made": _now()},
                # without the unit's export label: beside the serial it would pair the two, which stay on the owner's
                # machine alone [design F10 step 1, 5]
                "status.json": {k: v for k, v in self.status().items() if k != "unitLabel"},
                "settings.json": self.settings,
                "alerts.json": self.alerts,
                "live.json": self.live.public() if self.live else None,
                "app_log.json": self.app_log,
                "requests.json": {k: (list(v.values()) if isinstance(v, dict) else list(v) if isinstance(v, list) else v)
                                  for k, v in (request_trace or {}).items()},
            }
            try:
                parts["calibration.json"] = self.calibration() if self.qa is not None and self.qa.connected else None
            except Exception as e:
                parts["calibration.json"] = {"error": str(e)}
            runs = []
            older: List[str] = []                      # the project's older logs' lines: a Continue's may be there
            if self.session:
                parts["project.json"] = {k: v for k, v in self.session.data.items()}
                older = [str(e.get("text", "")) for e in self.session.archived_log()]
                for info in self.session.runs[-5:]:
                    try:
                        runs.append(self.session.run_record(info["id"]))
                    except KeyError:
                        pass
            # taken under the lock, as the runs were chosen: the settings, alerts, logs and index the zip carries are
            # those of that moment, not what a run kept while it is written makes them (the program's own way)
            objs = json.loads(json.dumps(dict(parts, **{f"runs/{rec['id']}.json": rec for rec in runs}), default=str))
        where.parent.mkdir(parents=True, exist_ok=True)
        log_dir = self.store.config_dir or CONFIG_DIR
        serials += [(r.get("analyzer") or {}).get("serial") for r in runs if isinstance(r.get("analyzer"), dict)]
        logs = {}
        for name in ("events.log", "app.log"):           # what the app did, and what it printed: the last of each
            if (log_dir / name).exists():
                text = (log_dir / name).read_text(encoding="utf-8", errors="replace")
                if name == "events.log":
                    text = self._bundle_events(text, project, ident)
                    # the file a prompt asked to be played: this computer's log keeps it, a bundle never does
                    text = re.sub(r'"file": "(?:[^"\\]|\\.)*"', '"file": "' + self.BUNDLE_PATH + '"', text)
                logs[name] = "\n".join(text.splitlines()[-3000:])
        # the log texts the program wrote: the serials its connections named, and the sign-in names Continues that
        # named no one were recorded under (store.recorded_logins)
        said = [str(e.get("text", "")) for e in (objs.get("app_log.json") or []) + ((objs.get("project.json") or {})
                                                                                     .get("log") or [])
                if isinstance(e, dict)] + list(logs.values()) + older
        serials += [m.group(1) for t in said for m in self._CONNECTED_SERIAL.finditer(t)]
        from .store import recorded_logins
        logins = recorded_logins(said)
        with zipfile.ZipFile(where, "w", zipfile.ZIP_DEFLATED) as z:
            for name, obj in objs.items():
                z.writestr(name, json.dumps(self._bundle_json(obj, serials, logins, paths), indent=1))
            for name, text in logs.items():                # an entry at a time: a Continue's `by` is put out of its own
                z.writestr(name, self._bundle_scrubbed("\n".join(self._bundle_known(r, logins, paths)
                                                                for r in self._log_entries(text)), serials))
        with self.lock:
            self._log("diagnostics", f"Diagnostics bundle: {where}")
        return {"path": str(where), "bytes": where.stat().st_size, "runs": len(runs)}

    def live_peak_reset(self) -> dict:
        with self.lock:
            if self.live is None:
                raise ApiError(409, "not_live", "Live mode isn't running.")
            self.live.reset_peak()
            self._bump()
            return {"reset": True}

    def live_latest(self, after: int = 0) -> Optional[dict]:
        """The newest live result if its seq is above `after`; once live has stopped, the view held from it (marked
        live.stopped, with when and why), as it was: neither analysed nor graded again."""
        with self.lock:
            lv = self.live
            if lv is None:
                fz = self.frozen
                if fz is None or fz["seq"] <= after:
                    return None
                return self._live_present(fz.get("meas"), dict(fz["latest"]))
            if lv.latest is None or lv.seq <= after:
                return None
            res = dict(lv.latest)
            res["verdict"] = LM.grade(lv.meas, res, self.settings["limits"], self.settings.get("moreLimits"))
            return self._live_present(lv.meas, res)

    def _live_present(self, meas: Optional[str], res: dict) -> dict:
        """A live view of a page built on its presentation whose readings are rows of tables (Noise & hum): its
        presentation beside it (`present`), as a run's is, so the page draws the live view with its cards and tables."""
        if meas in PR.TABLED and isinstance(res, dict) and "present" not in res:
            try:
                # (read under today's settings: its external gain and units are today's, as a run kept from it has them)
                res["present"] = PR.present(meas, dict({"results": res, "verdict": res.get("verdict"), "runId": None},
                                                       **self._drawn_with(meas, self.settings)),
                                            "as measured", self.settings.get("limits"))
            except Exception:                          # (the tiles of the page draw it as before)
                pass
        return res

    def live_keep(self) -> dict:
        """Keep the live view (its current average) as a run, in the film strip and on show. Once live has stopped, the
        view held from it, analysed with the settings it stopped with; it is then no longer held."""
        with self.lock:
            self._need_project("keep a run")
            lv, fz = self.live, self.frozen
            if lv is not None and lv.blocks:
                meas, raw = lv.meas, lv.raw()
                raw.meta["analyzer"] = self.analyzer_record()
                snap = copy.deepcopy(self.settings)
                results = E.ANALYSE[meas](raw, snap)   # as a run: the block spectrogram too (a streaming update skips it)
            elif lv is None and fz is not None:
                meas, raw = fz["meas"], self._frozen_raw(fz)
                snap = copy.deepcopy(fz["settings"])
                results = E.ANALYSE[meas](raw, snap)
            else:
                raise ApiError(409, "nothing_live", "Nothing live to keep.")
            verdict = LM.grade(meas, results, snap["limits"], snap.get("moreLimits"))
            info = self.session.add_run(meas, snap, raw, results, verdict, {"live": True, "analyzer": raw.meta["analyzer"]})
            self.current[meas] = info["id"]
            if lv is None:
                self.frozen = None                     # kept: the run is what is on show now, and the blocks are let go of
                self._results[meas] = (E.ANALYSE[meas](raw, self._analysis_settings(meas, info["id"]))
                                       if self._analysis_differs(meas, snap) else results)
                self._log("run", f"Kept from live as it was when stopped at {fz['at'][11:19]}: {ST.TITLES[meas]}: "
                                 f"{results.get('summary', '')}", run=info["id"])
            else:
                self._results[meas] = results
                self._log("run", f"Kept from live: {ST.TITLES[meas]}: {results.get('summary', '')}", run=info["id"])
            self._bump()
            return info

    def _stop_live_and_idle(self, why: Optional[str] = "Stopped") -> None:
        """Stop live mode and the tone kept between runs. Live's last view is held, frozen, saying `why` it stopped in the
        app's words ("Stopped", or the reason a stop the app made gives; the session's own error comes first). With why
        None something else takes over (a run, live again, another project, quitting): nothing is held, and a view
        held from before goes too."""
        if why is None:
            self.frozen = None
        if self.live is not None:
            lv, self.live = self.live, None
            try:
                lv.stop()
            except Exception:
                pass
            if why is not None:
                self._freeze_live(lv, lv.error or why)
        if self.idle is not None:
            s, self.idle = self.idle, None
            try:
                s.stop()
            except Exception:
                pass
            if self.qa is not None:
                self.qa.disarm()

    def _freeze_live(self, lv: LiveBench, why: str) -> None:
        """(the lock held, the session stopped) Hold live's last view: the result and verdict as last analysed, when
        and why it stopped, and what Keep needs (the blocks of the average, the settings as they stand, the inputs'
        reach and the analyzer that read them). A session that never analysed a block leaves nothing held."""
        self.frozen = None
        if lv.latest is None or not lv.blocks or self.session is None:
            return
        snap = copy.deepcopy(self.settings)
        at = _now()
        res = dict(lv.latest)
        res["verdict"] = LM.grade(lv.meas, res, snap["limits"], snap.get("moreLimits"))
        res["live"] = dict(res.get("live") or {}, seq=lv.seq, stopped=True, at=at, why=why)
        f = getattr(lv.qa, "reach_summary", None)
        try:
            reach = f() if f is not None else None
        except Exception:
            reach = None
        self.frozen = {"meas": lv.meas, "id": lv.id, "seq": lv.seq, "at": at, "why": why, "latest": res,
                       "blocks": list(lv.blocks), "meta": dict(lv.meta), "rate": lv.qa.sample_rate, "reach": reach,
                       "settings": snap, "analyzer": self.analyzer_record(lv.qa)}

    @staticmethod
    def _frozen_raw(fz: dict) -> E.Raw:
        """The held view's recording, as LiveBench.raw makes it while live."""
        raw = E.Raw(fz["meas"], fz["rate"], {"L": np.stack([b[0] for b in fz["blocks"]]), "R": np.stack([b[1] for b in fz["blocks"]])},
                    dict(fz["meta"]))
        if fz["reach"]:
            raw.meta["reach"] = fz["reach"]
        raw.meta["analyzer"] = fz["analyzer"]
        return raw

    def frozen_info(self) -> Optional[dict]:
        """State's liveFrozen: the live view held after a stop, {measurement, id, seq, at, why, canKeep}, or None."""
        fz = self.frozen
        if fz is None:
            return None
        return {"measurement": fz["meas"], "id": fz["id"], "seq": fz["seq"], "at": fz["at"], "why": fz["why"],
                "canKeep": bool(fz["blocks"]) and self.session is not None}

    def _idle_tone(self, s: dict) -> tuple:
        """What the tone kept between runs plays by: the Level & distortion page's signal, frequency, level and how it is
        set, and the hookup. Any change to it stops the tone (patch_settings); the next run starts it again."""
        g = s["thd"]
        return (g.get("wave"), g.get("freq"), g.get("level"), g.get("round"), E.drive_key("thd", s), self.hookup_key_of(s))

    def _idle_refusal(self, job: Job) -> Optional[str]:
        """(the lock held) Why the tone between runs may not follow this finished job, in words, or None: it follows only
        a Level & distortion run that played its sine, at the tone the page has now, where Level & distortion may play now
        (_need_tone_ok: the jig, the hookup, 384 kHz, the ceiling, the attenuator, a level set at the output), and only when
        that run showed nothing past the load's rating, a divider's limit or the analyzer's inputs' (engine.parts_checks)."""
        if self.settings["session"].get("dut") == "jig":
            return "the impedance jig is connected"
        if ST.dac_digital(self.settings):              # [design 12.3]: in DAC work the analyzer's outputs are unconnected and stay silent
            return "the signal comes from a DAC"
        last = job.results[-1] if job.results else None
        if last is None or last.get("cancelled"):
            return "the job made no run"
        if last.get("measurement") != "thd":
            return f"the run before it was {ST.TITLES.get(last.get('measurement'), last.get('measurement'))}"
        try:
            rec = self.session.run_record(last["runId"])
            snap = rec["settings"]
        except Exception:
            return "the Level & distortion run before it can't be read"
        if not E.needs_tone("thd", snap) or self.settings["thd"]["wave"] != "Sine":
            return "Level & distortion's signal isn't a sine"
        if self._idle_tone(snap) != self._idle_tone(self.settings):
            return ("the Level & distortion run before it played another tone than its page has now, or on another hookup")
        try:
            self._need_tone_ok("thd")
        except ApiError as e:
            if e.code == "hookup_not_confirmed":
                return "the hookup isn't confirmed"
            if e.code == "capture_only":
                return "384 kHz is capture only"
            first = (e.message or e.code).split(". ")[0].rstrip(". ")
            return first[:1].lower() + first[1:]
        try:
            raw = self.session.raw(last["runId"])
            reach = (getattr(raw, "meta", None) or {}).get("reach")
            res = rec.get("results") or {}
            inputs = E.input_peak_checks(reach, res.get("overloaded") is True)
            parts = E.parts_checks(res, snap, E.raw_top_dbv(raw), reach)
        except Exception:
            return "the Level & distortion run before it can't be read"
        if inputs:
            return "the run's level took the analyzer's inputs past their limit"
        if any(k.get("level") == "bad" for k in parts):
            return "the run's level took the output past " + (E.parts_limit(snap)[1] or "what the bench's parts take")
        if parts:
            return "whether the run's level stayed within " + (E.parts_limit(snap)[1] or "the bench's parts' ratings") + " can't be told"
        return None

    def _start_idle(self, job: Job) -> None:
        """Idle output, Keep playing: after a Level & distortion run, its tone carries on (_idle_refusal says
        when it doesn't, and the log says why)."""
        if self.qa is None or getattr(self, "_closing", False) or job.cancel.is_set():
            return                                      # quitting, or stopped as it ended: nothing arms or plays
        why = self._idle_refusal(job)
        if why:
            self._log("outputs", f"The tone between runs wasn't started: {why}.", job=job.id)
            return
        if self.settings["thd"]["wave"] != "Sine" or self.hookup is None or self.hookup["key"] != self._hookup_key():
            return
        if self.qa.capture_only:                        # 384 kHz: nothing plays, between runs either
            return
        if self.qa.sample_rate != int(self.settings["analyzer"]["rate"]):   # nothing plays at a rate the page doesn't name
            return
        g = self.settings["thd"]
        w = ST.wiring(self.settings["path"])
        level = float(g["level"])
        if g.get("drive", "Generator") != "Generator":
            # Set at the output: carry on at the level the run on show found, if it was for this same target.
            d = (self._results.get("thd") or self._kept_results("thd") or {}).get("drive") or {}
            if d.get("key") != E.drive_key("thd", self.settings) or d.get("generatorDbv") is None:
                return
            level = float(d["generatorDbv"])
        try:
            E.set_bench(self.qa, self.settings)
            self.qa.arm(E.arm_dbv("thd", self.settings), output=w["out"], channels=self.hookup_outputs(self.settings))
            self.idle = self.qa.live(block=8192, tone_hz=float(g["freq"]), tone_dbv=level, channels=w["channels"], queue_blocks=1)
        except (QA403Error, ValueError):
            self.idle = None
            self.qa.disarm()

    def set_annotations(self, rid: str, items) -> list:
        """A run's notes on its graph: [{view, x, y, text}], x and y in the view's own units, at most 40. With x2 and
        y2 as well, the note is a box from (x, y) to (x2, y2)."""
        if not isinstance(items, list) or len(items) > 40:
            raise ApiError(400, "bad_annotations", "annotations is a list of at most 40 {view, x, y, text}.")
        clean = []
        for a in items:
            try:
                x, y, text = float(a["x"]), float(a["y"]), str(a["text"]).strip()
            except (KeyError, TypeError, ValueError):
                raise ApiError(400, "bad_annotations", "Each annotation needs x, y (numbers) and text.")
            if not (math.isfinite(x) and math.isfinite(y)) or not text:
                raise ApiError(400, "bad_annotations", "x and y must be finite numbers, and the text not empty.")
            item = {"view": str(a.get("view", ""))[:40], "x": x, "y": y, "text": text[:200]}
            if a.get("x2") is not None or a.get("y2") is not None:
                try:
                    x2, y2 = float(a["x2"]), float(a["y2"])
                except (KeyError, TypeError, ValueError):
                    raise ApiError(400, "bad_annotations", "A box needs both x2 and y2 (numbers).")
                if not (math.isfinite(x2) and math.isfinite(y2)):
                    raise ApiError(400, "bad_annotations", "x2 and y2 must be finite numbers.")
                item.update(x2=x2, y2=y2)
            clean.append(item)
        with self.lock:
            self._need_project("annotate a run")
            try:
                m = next((r["meas"] for r in self.session.runs if r["id"] == rid), None)
                if m is not None and self.current.get(m) == rid:
                    self._stamps[m] = self._stamps.get(m, 0) + 1          # the run on show: its notes are part of what is shown
                self.session.update_run(rid, annotations=clean)
            except KeyError:
                raise ApiError(404, "no_run", f"No run {rid} in this project.")
            self._bump()
            return clean

    def annotations(self, rid: Optional[str]) -> list:
        """A run's annotations, from the project's index (no file read); for a run imported before the index kept its
        notes, from its record, so the window shows them and its first edit keeps them."""
        if not rid or self.session is None:
            return []
        info = next((r for r in self.session.runs if r["id"] == rid), None)
        if info is None:
            return []
        if "annotations" not in info and info.get("importedFrom"):
            try:
                return list(self.session.run_record(rid).get("annotations") or [])
            except (KeyError, OSError, ValueError):
                return []
        return list(info.get("annotations") or [])

    def export_png(self, rid: Optional[str], m: Optional[str], view: Optional[str], theme: str = "light",
                   width: int = 1800, height: int = 780, overlays=None, zoom: Optional[dict] = None,
                   title: Optional[str] = None, stamp=None, stimulus: Optional[str] = None,
                   analysis: Optional[str] = None, fitted: bool = False, kept: bool = False,
                   channels: Optional[str] = None, axes: Optional[dict] = None) -> dict:
        """A PNG of a run's graph (default: the run on show of `m`) in the project's reports folder: light, dark or bw.
        overlays: run ids to lay on it (True: the ones on the window's graph); zoom {x0, x1, y0, y1}; title: instead of
        the graph's own; stamp: True for a line of date, run and project along the bottom, or your own text. On a page
        built on `present`: analysis "as measured" (the run's stored results) or "analysed again" (the page's mode by
        default); a digital run's tone (stimulus, the default tone by default; fitted: its fitted tones as stems;
        kept: what the run kept of it, in the run's own view named, spectrum-near or spectrum-log among them; channels:
        L, R or LR, those drawn), named in the file's name, so pictures of different tones never overwrite each other.
        A picture of one tone draws no overlay (each is named as left out, as the window leaves it out). axes: the
        window's axes for the view ({x, y: {lo, hi, unit, ticks}}, in data coordinates): the picture takes each whose
        unit it can put into its own (plots.window_ticks)."""
        from .plots import VIEW_MAP, render_png, views_of
        if theme not in ("light", "dark", "bw"):
            raise ApiError(400, "bad_theme", "theme is light, dark or bw.")
        # (a picture of the run on show while its recording is read waits for it, as GET /results does: never the
        # earlier result drawn with today's settings; the lock is not held while it waits)
        if not self.lock._is_owned():
            with self.lock:
                want = rid or (self.current.get(m) if m else None)
                page = None
                try:
                    page = self.run_record(want)["meas"] if want and self.session is not None else None
                except ApiError:
                    page = None
            if page and self.current.get(page) == want:
                self.results(page)
        with self.lock:
            self._need_project("export a graph")
            rid = rid or (self.current.get(m) if m else None)
            if not rid:
                raise ApiError(409, "nothing_on_show", "No run to export: run the measurement first.")
            rec = self.run_record(rid)
            meas = rec["meas"]
            if analysis is not None and analysis not in PR.MODES:
                raise ApiError(400, "bad_request", f"analysis is one of {', '.join(PR.MODES)}.")
            if channels is not None and channels not in ("L", "R", "LR"):
                raise ApiError(400, "bad_request", "channels is L, R or LR.")
            mode = analysis or (self._mode_of(meas, rid) if self.current.get(meas) == rid else "as measured")
            if meas in PR.PAGES and mode == "as measured":
                res = (self._as_measured(meas, rid) or {}).get("results") or rec["results"]
                if meas in PR.ANALOG2 and not res:     # (a record that kept no results: analysed for the picture, as an overlay is)
                    res = self.run_results(rid, "now")["results"]
            elif self.current.get(meas) == rid and self._results.get(meas):
                res = self._results[meas]
            elif meas in PR.PAGES:                     # analysed again, a run not on show: analysed again here
                res = self.run_results(rid, "now")["results"]
            else:
                res = rec["results"]
            settings = copy.deepcopy(self.settings)
            eg = self._gain_shown(meas, rid, mode)     # (drawn with the external gain the window says it is drawn with)
            if eg is not None:
                settings.setdefault(meas, {})["extGain"] = eg
            sess = self.session
        # (a tone's display read from its raw capture and worked out with the lock released, as an export's: _display_here)
        stim = self.picture_stimulus(meas, rid, res, stimulus, mode, fitted, kept, zoom)
        with self.lock:
            if self.session is not sess:
                raise ApiError(409, "project_changed", "Another project was opened while this picture was made: nothing "
                                                       "was written. Ask again.")
            if stim is None and meas in PR.SWEEPS and E.is_generic(res) and channels in ("L", "R"):
                stim = {"id": None, "name": "", "sweepLevel": True}        # (a DAC sweep: the channels on show alone)
            have = views_of(meas, res)                 # a DAC run's generic result: its own views by name too
            key = view if view in have else VIEW_MAP[meas].get(view or "")
            if view and key is None:                   # never another graph in its place
                raise ApiError(400, "bad_view", f"{ST.TITLES[meas]} has no view {view!r}: one of {', '.join(have)} "
                                                f"(or the setting's label: {', '.join(k for k in VIEW_MAP[meas] if k)}).")
            out = self.session.reports_dir() / "graphs"
            ov_ids = list(self.overlays.get(meas) or []) if overlays is True else [str(x) for x in (overlays or [])][:4]
            if stim is not None:                       # the graph of one tone: its view and channels, and no overlay
                from .plots import generic_view
                stim.update(view=generic_view(meas, res, key or "spectrum") or "spectrum", channels=channels or "LR")
            ovs = []
            for oid in ov_ids:
                if oid == rid:
                    continue
                orec = self.run_record(oid)
                if orec["meas"] != meas:
                    raise ApiError(400, "wrong_measurement", f"Run {oid} isn't a {ST.TITLES[meas]} run.")
                got = self.run_results(oid, "measured" if meas in PR.PAGES and mode == "as measured" else "now")
                if got.get("noResults"):               # (a picture asked for: a run that kept none is analysed for it)
                    got = self.run_results(oid, "now")
                ovs.append((oid + (" · " + orec["name"] if orec.get("name") else "") + (" · " + orec["nest"]["label"] if orec.get("nest") else "")
                            + "".join(" · " + w for w in got.get("measuredUnder") or []),     # (as the window's legend says it)
                            got["results"], got.get("extGainShown")))     # (drawn with its own run's external gain)
            if stamp is True:
                # the overlays named are the ones drawn: render_png hands the stamp their labels
                head, name = f"{rec.get('created', '')[:16].replace('T', ' ')} · {rid}", self.session.name
                stamp = ((lambda drawn: head + "".join(" + " + d for d in drawn) + f" · {name}") if ovs else f"{head} · {name}")
            elif stamp is False:
                stamp = None
        out.mkdir(parents=True, exist_ok=True)
        done = []
        png = render_png(meas, res, settings, view=key, width=width, height=height, theme=theme,
                         annotations=rec.get("annotations"), overlays=ovs, zoom=zoom if isinstance(zoom, dict) else None,
                         title=title, stamp=stamp, overlays_out=done, stimulus=stim,
                         axes=axes if isinstance(axes, dict) else None, channels=channels)
        ids = [i for i in ov_ids if i != rid]
        laid = [i for i, (_, ok, _w) in zip(ids, done) if ok]   # the name holds the overlays drawn, not those asked for
        off = [i for i, (_, ok, _w) in zip(ids, done) if not ok]  # and those left out apart: never the plain export's name
        tone = picture_tag(stim, mode if meas in PR.PAGES else None) + (f"_{channels}" if channels in ("L", "R") else "")
        p = out / (f"{rid}_{meas}{'_' + key if key else ''}{tone}_{theme}{'_with_' + '_'.join(laid) if laid else ''}"
                   f"{'_without_' + '_'.join(off) if off else ''}.png")
        p.write_bytes(png)
        answer = {"path": str(p), "bytes": len(png)}
        if ovs:
            answer["overlays"] = {"drawn": laid,
                                  "leftOut": [{"id": i, "why": why} for i, (_, ok, why) in zip(ids, done) if not ok]}
            cut = [{"id": i, "why": why} for i, (_, ok, why) in zip(ids, done) if ok and why]
            if cut:                                    # drawn, but partly off the main run's scales
                answer["overlays"]["cut"] = cut
        return answer

    # -- a run's recording as a WAV file -------------------------------------------------------------------------------
    @staticmethod
    def _audio_parts(raw) -> Dict[str, tuple]:
        """The left/right pairs a run's recording holds, by name: "main" (L, R), and whatever else the measurement
        kept (its noise or floor passes, each crosstalk pass, a response's separate sweeps...)."""
        parts = {}
        for k, a in raw.arrays.items():
            i = k.rfind("L")                           # the input is the last L or R of a name: xLL and xLR, L1 and R1
            if i < 0:
                continue
            twin = k[:i] + "R" + k[i + 1:]
            if (twin in raw.arrays and raw.arrays[twin].shape == a.shape and a.ndim in (1, 2) and a.size >= 16
                    and np.issubdtype(a.dtype, np.floating)):
                name = {"": "main", "s": "sweeps"}.get(k[:i] + k[i + 1:], k[:i] + k[i + 1:])
                # a name of one plain piece only (an imported run keeps its archive's names): it goes into the default
                # file name and the WAV's notes, so never a folder, "..", or a separator [design F10 step 1, 5]
                if _PART_NAME.fullmatch(name):
                    parts[name] = (k, twin)
        return parts

    def run_audio(self, rid: str, part: Optional[str] = None, normalise: bool = False, *, scale: str = "volts",
                  serial: bool = False):
        """(WAV bytes, what it is) for a run's recording: 2 channels (IN L, IN R), 32-bit float at the run's rate, 1.0
        for 1 V at the device, as the readings are: any gain before the inputs (path.extL, extR: `extDb`) taken out, so
        behind a -20 dB divider 1.0 is 0.1 V at the analyzer's input (or 1.0 for the recording's peak, normalised). part: "main" or another pair the
        run kept (without it: "main", or the first there is); blocks and steps follow one another.
        scale "range": 1.0 is the input range's full-scale peak at the device instead (an outside tool that clips at
        1.0 reads a run over 1 V whole), the factor back to volts in the notes. The file carries its notes
        [design F10 step 1, 5] (app.export) in a LIST/INFO chunk after the data: the volts at 1.0, the range, the rate,
        the measurement, run and part, and the analyzer unit's random label; the unit's serial number only when serial
        is True, each time asked; never a host name, user name or path."""
        wav, info, _text = self._run_audio(rid, part, normalise, scale, serial)
        return wav, info

    def _run_audio(self, rid: str, part: Optional[str], normalise: bool, scale: str, serial: bool):
        from . import export as XP
        if scale not in XP.SCALES:
            raise ApiError(400, "bad_scale", f"scale is one of {', '.join(XP.SCALES)}, not {scale!r}.")
        if normalise and scale == "range":
            raise ApiError(400, "bad_scale", "Normalise and the range form are two scales for 1.0: ask for one of them.")
        with self.lock:
            rec = self.run_record(rid)
            try:
                raw = self.session.raw(rid)
            except Exception as e:
                raise ApiError(500, "no_recording", f"Couldn't read {rid}'s recordings: {e}")
        # Readings over time keeps a row of readings for each channel, not sound: a run of 16 readings or more looked
        # like a recording to the pairing below, and came out as a WAV 196 bytes long (found on the bench, 11 Nov 2026).
        parts = {} if rec["meas"] == "trend" else self._audio_parts(raw)
        if not parts and part and rec["meas"] != "trend":
            raise ApiError(400, "bad_part", f"{rid} has no recording {str(part)!r} that can be exported.")
        if not parts:
            raise ApiError(409, "no_recording", f"{ST.TITLES[rec['meas']]} keeps readings, not a recording: {rid} has no audio to export.")
        name = str(part or ("main" if "main" in parts else sorted(parts)[0]))
        if name not in parts:
            raise ApiError(400, "bad_part", f"{rid} has no recording {name!r}: it has " + ", ".join(sorted(parts)) + ".")
        left, right = (np.asarray(raw.arrays[k], dtype=np.float64).ravel() for k in parts[name])
        peak = float(max(np.abs(left).max(initial=0.0), np.abs(right).max(initial=0.0)))
        # the gain before IN L, IN R the driver divided the samples by: as the Raw records it (the THD run's meta does),
        # else from the settings the run was taken with (set_bench gives the driver path.extL, extR from them; a DAC
        # run's Raw doesn't record it, and behind a 10:1 divider its samples reach ten times the range's full scale)
        got = raw.meta.get("ext_db")
        ext = [float(x) for x in (got if got else E.ext_db(rec.get("settings") or {}))]
        ranges = XP.run_ranges(raw.meta, rec.get("results") or {}, name)
        who_rec = rec.get("analyzer") or raw.meta.get("analyzer") or {}
        adc = who_rec.get("adcPeakV")
        ch = None
        if adc is None and isinstance(raw.meta.get("characterisation"), dict):    # a DAC run keeps the unit's [design 7.6] figures
            try:
                from dac.capture import Characterisation
                ch = Characterisation.from_json(raw.meta["characterisation"])
            except Exception:
                ch = None
        if scale == "range":
            full = XP.range_scale_v(ranges, ext, adc, ch)
            if full is None:
                raise ApiError(409, "no_range", f"{rid} has no input range recorded with it, so it can't be scaled to the range: export it in volts.")
        else:
            full = peak if normalise and peak > 0 else 1.0
        who = who_rec.get("serial") or ""
        # the unit's label: an export never fails for it (a table that can't be written gives a label for this export
        # alone; one that can't be read is set aside, never written over), and what happened is said
        label, kept, said = XP.export_label(self.store, who)
        if said:
            with self.lock:
                for w in said:
                    self._log("project", w)
        pairs = XP.notes(run_id=rid, measurement=rec["meas"], title=ST.TITLES.get(rec["meas"], rec["meas"]), part=name,
                         rate=int(raw.fs), volts_at_one=full, scale=scale, ranges=ranges, ext_db=ext, label=label,
                         normalised=bool(normalise and peak > 0), serial=who if serial else None, adc=adc, ch=ch,
                         label_kept=kept)
        try:
            wav = XP.wav_bytes(left, right, int(raw.fs), full, pairs, f"{rid} {rec['meas']} {name}")
        except ValueError as e:                       # longer than a WAV's 32-bit sizes hold (XP.wav_riff_size)
            raise ApiError(409, "too_long", str(e)) from None
        info = {"runId": rid, "measurement": rec["meas"], "part": name, "parts": sorted(parts), "rate": int(raw.fs), "frames": int(len(left)),
                "seconds": round(len(left) / raw.fs, 4), "peakV": E.num(peak, 6), "fullScaleV": E.num(full, 6),
                "extDb": ext,                         # the gain before IN L, IN R the samples were divided by
                "scale": scale, "voltsAtOne": float(full), "inputRange": ranges, "unitLabel": label, "serialIncluded": bool(serial and who),
                "unitLabelKept": bool(kept), "unitLabelWords": list(said)}
        return wav, info, XP.notes_text(pairs)

    def export_run_audio(self, rid: str, path: Optional[str] = None, part: Optional[str] = None, normalise: bool = False, *,
                         scale: str = "volts", serial: bool = False) -> dict:
        """Write a run's recording to a WAV file: in the project's recordings folder unless a path is given; its notes
        (run_audio's) also in a text file of the same name beside it, for tools that drop a WAV's chunks."""
        from . import export as XP
        wav, info, text = self._run_audio(rid, part, normalise, scale, serial)
        with self.lock:
            sess = self._need_project("export a recording")
            tail = ("" if info["part"] == "main" else "_" + info["part"]) + ("_range" if scale == "range" else "")
            given = path is not None and not (isinstance(path, str) and not path.strip())
            if given:
                # a whole path, as every other path the API takes: a relative one would land in the app's own folder
                p = self._full_path(path.strip() if isinstance(path, str) else path, "bad_path", "the WAV file to write")
            else:
                p = sess.path / "recordings" / f"{rid}_{info['measurement']}{tail}.wav"
                if p.parent != sess.path / "recordings" or p.name in (".", ".."):   # a file right in it, never elsewhere
                    raise ApiError(400, "bad_part", f"{rid}'s recording {info['part']!r} has no name a file can take.")
        if p.suffix.lower() not in (".wav", ".wave"):
            p = p.with_name(p.name + ".wav")
        notes = p.with_suffix(".txt")
        # [design F10 step 1, 5]: the WAV and its notes are one export, the serial in both or in neither. Both are
        # written beside their names first and only then put in place, one export at a time: a file that can't be
        # written leaves the pair there before as it was, and two exports to one name never leave one's WAV beside the
        # other's notes (the program's own way)
        with self._publish_lock:
            # a folder at the WAV's or the notes' name is never moved aside for it, nor answered as someone's file: the
            # export is refused before anything is written or moved
            if p.is_dir() or notes.is_dir():
                raise ApiError(400, "bad_path", f"{p if p.is_dir() else notes} is a folder, so a recording isn't written "
                               "there: give the WAV file's own name.")
            # the notes' name is one nobody asked for: a text file of that name that isn't an earlier export's notes is
            # someone's own, and is never written over (asked before anything is written, so nothing is left half done)
            # (a link is never one, and notes are an export's only while the WAV beside them carries them word for word)
            if (notes.is_symlink() or notes.exists()) and not XP.is_notes(notes, p):
                raise ApiError(409, "notes_in_the_way",
                               f"{notes.name} beside {p.name} is not an export's notes, so it isn't written over: choose "
                               "another name for the WAV, or move that file.")
            # the WAV's name in the recordings folder is the program's choice too: only an earlier export is written over
            if not given and (p.is_symlink() or p.exists()) and XP.wav_notes(p) is None:
                raise ApiError(409, "wav_in_the_way",
                               f"{p.name} in the recordings folder is not an export's WAV, so it isn't written over: give "
                               "the export a path, or move that file.")
            present = {f for f in (p, notes) if f.is_symlink() or f.exists()}
            staged: List[Tuple[Path, Path]] = []
            stage: Optional[Path] = None
            try:
                # written first in a folder of the export's own beside the names, made new for it (no file of anyone
                # else's is in it, so none is written over), and set aside there too (the program's own way)
                p.parent.mkdir(parents=True, exist_ok=True)
                import tempfile
                stage = Path(tempfile.mkdtemp(prefix=f".{p.stem}.", suffix=".partial", dir=p.parent))
                for final, data in ((p, wav), (notes, text)):
                    tmp = stage / final.name
                    staged.append((tmp, final))
                    if isinstance(data, bytes):
                        tmp.write_bytes(data)
                    else:
                        tmp.write_text(data, encoding="utf-8")
            except OSError as e:
                for tmp, _ in staged:
                    tmp.unlink(missing_ok=True)
                if stage is not None:
                    with contextlib.suppress(OSError):
                        stage.rmdir()
                what = (f"Couldn't write its notes, {notes}" if len(staged) == 2 else f"Couldn't write {p}")
                raise ApiError(400, "bad_path", f"{what}: {e}. Nothing was written: what was there before is as it was.")
            try:
                _publish_pair(staged, present)
            finally:
                # removed only when empty: an earlier file that couldn't be put back stays in it, never deleted
                with contextlib.suppress(OSError):
                    stage.rmdir()
        with self.lock:
            self._log("project", f"{rid}'s recording ({info['part']}, {info['seconds']:g} s) written to {p}")
        return dict(info, path=str(p), bytes=len(wav), notesPath=str(notes))

    def tvf_testfile(self, path: Optional[str] = None) -> dict:
        """A WAV file of the frequency sweep's tones (its From, To and Points), each held tvf.fileTone seconds with
        tvf.fileGap of silence after it, for an outside source to play back to the analyzer (tvf.source "Outside source")."""
        from . import outside as OUT
        with self.lock:
            sess = self._need_project("make a test file")
            g = dict(self.settings["tvf"])
            fs_an = int(self.settings["analyzer"]["rate"])
        rate, bits = int(g["fileRate"]), int(g["fileBits"])
        freqs = [f for f in E.step_points(g, "tvf") if f < 0.45 * rate]
        if not freqs:
            raise ApiError(400, "no_tones", f"No frequency of the sweep is below {0.45 * rate / 1000:g} kHz, the most a {rate // 1000 if rate % 1000 == 0 else rate / 1000:g} kHz file holds.")
        tone_s, gap_s, dbfs = float(g["fileTone"]), float(g["fileGap"]), float(g["fileLevel"])
        x = OUT.test_tones(freqs, rate, tone_s, gap_s, dbfs)
        wav = OUT.wav_bytes(x, rate, bits)
        lo, hi = int(round(min(freqs))), int(round(max(freqs)))
        p = Path(str(path).strip()).expanduser() if str(path or "").strip() else sess.path / "recordings" / f"test tones {lo}-{hi} Hz, {len(freqs)} tones, {rate} Hz {bits} bit.wav"
        if p.suffix.lower() not in (".wav", ".wave"):
            p = p.with_name(p.name + ".wav")
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(wav)
        except OSError as e:
            raise ApiError(400, "bad_path", f"Couldn't write {p}: {e}")
        need = OUT.least_tone_s(int(g["fft"]), int(g.get("avg") or 1), fs_an)
        with self.lock:
            self._log("project", f"Test file written to {p}: {len(freqs)} tones, {tone_s:g} s each, {rate} Hz, {bits} bits")
        return {"path": str(p), "bytes": len(wav), "rate": rate, "bits": bits, "tones": len(freqs), "frequencies": [round(f, 3) for f in freqs],
                "seconds": round(len(x) / rate, 2), "toneS": tone_s, "gapS": gap_s, "dbfs": dbfs, "needS": round(need, 2), "short": tone_s < need}

    def run_listen(self, rid: str) -> Tuple[bytes, dict]:
        """(WAV bytes, what it is) for what's left of a run, to be heard (engine.listen_signal): two channels, 16 bits,
        at the run's rate, raised to a comfortable level (gainDb says how far)."""
        from . import outside as OUT
        with self.lock:
            rec = self.run_record(rid)
            try:
                raw = self.session.raw(rid)
            except Exception as e:
                raise ApiError(500, "no_recording", f"Couldn't read {rid}'s recordings: {e}")
        try:
            sig, info = E.listen_signal(rec["meas"], raw, rec.get("results") or {})
        except E.MeasureError as e:
            raise ApiError(409, "nothing_to_hear", str(e))
        wav = OUT.wav_bytes(np.stack([sig["L"], sig["R"]], axis=1), int(info["rate"]), 16)
        return wav, dict(info, runId=rid, measurement=rec["meas"])

    def export_run_listen(self, rid: str, path: Optional[str] = None) -> dict:
        """Write what's left of a run, to be heard, to a WAV file: in the project's recordings folder unless a path is given."""
        wav, info = self.run_listen(rid)
        with self.lock:
            sess = self._need_project("save a residual")
            p = Path(str(path).strip()).expanduser() if str(path or "").strip() else sess.path / "recordings" / f"{rid}_{info['measurement']}_residual.wav"
        if p.suffix.lower() not in (".wav", ".wave"):
            p = p.with_name(p.name + ".wav")
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(wav)
        except OSError as e:
            raise ApiError(400, "bad_path", f"Couldn't write {p}: {e}")
        with self.lock:
            self._log("project", f"{rid}'s residual ({info['seconds']:g} s, raised {info['gainDb']:g} dB) written to {p}")
        return dict(info, path=str(p), bytes=len(wav))

    def run_stretch(self, rid: str, frm_ms: float, to_ms: float) -> dict:
        """A stretch of a Level & distortion, Signal generator or Noise & hum run's first block, from frm_ms to to_ms:
        its spectrum, waveform and level (engine.stretch_view)."""
        with self.lock:
            rec = self.run_record(rid)
            if rec["meas"] not in ("thd", "gen", "noise"):
                raise ApiError(400, "no_stretch", f"A stretch is read from Level & distortion, Signal generator and Noise & hum runs; {rid} is {ST.TITLES[rec['meas']]}.")
            try:
                raw = self.session.raw(rid)
            except Exception as e:
                raise ApiError(500, "no_recording", f"Couldn't read {rid}'s recordings: {e}")
        fs = int(raw.fs)
        xs = {c: (raw.arrays[c][0] if np.ndim(raw.arrays[c]) == 2 else raw.arrays[c]) for c in "LR"}
        n = min(len(x) for x in xs.values())
        a, b = sorted((int(round(float(frm_ms) / 1000 * fs)), int(round(float(to_ms) / 1000 * fs))))
        a, b = max(0, a), min(n, b)
        if b - a < 64:
            raise ApiError(400, "too_short", f"The stretch holds {max(0, b - a)} frames: 64 at least ({64 / fs * 1000:.2f} ms at {fs // 1000} kHz), within the block's {n / fs * 1000:.1f} ms.")
        g = (rec.get("settings") or {}).get(rec["meas"]) or {}
        f0 = (rec.get("results") or {}).get("fundamentalHz")
        return dict(E.stretch_view(xs, fs, a, b, g.get("win", "Hann"), f0), runId=rid, measurement=rec["meas"], blockMs=round(n / fs * 1000, 4))

    def step_preview(self, rid: str, i: int) -> dict:
        """A stepped run's step i (from 0): its spectrum and triggered waveform."""
        with self.lock:
            self._need_project("preview a step")
            try:
                rec = self.session.run_record(rid)
                raw = self.session.raw(rid)
            except KeyError:
                raise ApiError(404, "no_run", f"No run {rid} in this project.")
            digital = E.is_digital_raw(raw)
            # the analogue refusal first in the source, so the API reference (which takes a code's first message) gives it
            if not digital and not (raw.meta.get("steps") and rec["meas"] in ("tvf", "tvl")):
                raise ApiError(400, "not_stepped", f"{rid} isn't a stepped sweep: previews are for the frequency and level sweeps.")
            if digital:                                # its own words: the page is a sweep's, the run a DAC's
                raise ApiError(400, "not_stepped", f"{rid} is a DAC's, played from a digital source: it has no step previews. "
                                                   f"Its parts are in its readings and its graphs (GET /api/v1/runs/{rid}/plot.png).")
            win = (self.settings.get(rec["meas"]) or {}).get("win", "Hann")
        try:
            return E.step_preview(raw, i, win)
        except IndexError as e:
            raise ApiError(404, "no_step", str(e))

    # -- results, runs, overlays, the view --------------------------------------------------------------------------------
    def _kept_results(self, m: str) -> Optional[dict]:
        """The run on show's stored results (a page shown as measured keeps no analysed copy)."""
        rid = self.current.get(m)
        try:
            return (self.session.run_record(rid) or {}).get("results") if rid and self.session else None
        except KeyError:
            return None

    def _fresh_modes(self) -> None:
        """How each page built on `present` shows its run: every run put on show starts as measured. _mode_run: the run
        the mode was set for (a mode never carries over to another run: a new run, one deleted, restored or opened is
        shown as measured)."""
        self.analysis_mode = {m: "as measured" for m in ST.MEASUREMENTS}
        self._page_token: Dict[str, int] = {}           # page: moved by anything that changes what the page shows
        self._mode_run: Dict[str, Optional[str]] = {m: None for m in ST.MEASUREMENTS}
        self._display_cache = {}
        self._measured_cache = {}
        self._sweep_said: Dict[tuple, Optional[dict]] = {}     # (project, run): a DAC frequency sweep's response, as its card says it
        # what reads a recording, off the window's path (app.reads): one registry, its reads of the project left dropped
        if getattr(self, "_reads", None) is None:
            self._reads = RD.Reads(self.lock, self._bump)
            self._reads.held = self._held_for_capture
        else:
            self._reads.drop_all()
        self._read_failed: Dict[str, dict] = {}         # page: {run, why, keys} of an analysis again that failed (the last good stays)
        self._analysed_with: Dict[str, dict] = {}       # page: the settings the analysis on show (_results) was made with
        self._reads_landed: Dict[str, int] = {}         # page: how many reads have brought it something (the stamps move too)

    @property
    def analysing(self) -> Dict[str, str]:
        """page: the run whose recording is being analysed again (app.reads, "analysis")."""
        return {r["page"]: r["run"] for r in self._reads.public() if r["for"] == "analysis"}

    def _mode_of(self, m: str, rid: Optional[str]) -> str:
        """The page's mode for run `rid` (the lock held): "analysed again" only where it was set for that very run."""
        if self._mode_run.get(m) != rid:
            self.analysis_mode[m] = "as measured"
            self._mode_run[m] = rid
        return self.analysis_mode.get(m, "as measured")

    def _set_mode(self, m: str, mode: str) -> None:
        if mode == "as measured" and getattr(self, "_reads", None) is not None:
            self._reads.drop(("analysis", m))          # (shown as measured: an analysis again under way is no longer wanted)
        self.analysis_mode[m] = mode
        self._mode_run[m] = self.current.get(m)
        self._move_token(m)

    def _move_token(self, m: str) -> int:
        """(the lock held) A new token for page m: what an "Analyse again now" at work compares before it writes."""
        self._token_seq = getattr(self, "_token_seq", 0) + 1
        self._page_token[m] = self._token_seq
        return self._token_seq

    def _work_out_again(self, m: str, extra: Optional[str] = None, quiet: bool = False) -> None:
        """(the lock held) The run on show worked out again because what its analysis takes beside the settings changed
        (the user's weighting curve, the response correction): a page built on `present` then shows it analysed again,
        and says so, as it does after an analysis setting is changed. A digital run doesn't read the response
        correction (`extra` "frCorrection"): nothing moves, nothing is analysed."""
        if extra == "frCorrection" and self._digital_on_show(m):
            return
        if m in PR.PAGES and quiet:
            # (a setup applied: never analysed under the lock; its stored results, as measured, the change said beside)
            self._set_mode(m, "as measured")
            self._results[m] = None
            return
        if m in PR.PAGES:
            self._set_mode(m, "analysed again")
            self._start_analysis(m)                    # off the window's path (app.reads), as a changed setting is
            return
        self._reanalyse(m)

    def _start_analysis(self, m: str) -> Optional["RD.Read"]:
        """(the lock held) The run on show of page m analysed again from its recording under today's analysis settings,
        as a read off the window's path (app.reads): the page keeps what it showed (the last analysis, or the run as
        measured) and says it is being analysed again; the same analysis asked again joins this one, a newer one takes
        its place (this one's result is then dropped), and a failure leaves the last good analysis and is said on the
        page (results: readFailed). None with no run on show."""
        rid, sess = self.current.get(m), self.session
        if not rid or sess is None:
            return None
        try:
            snap = self._analysis_settings(m, rid)
        except Exception as e:                         # (its record unreadable: said as a failed analysis)
            self._read_failed[m] = {"run": rid, "why": f"Couldn't analyse {rid} again: {_failed_words(e)}"}
            return None
        ident = (rid, json.dumps(snap, sort_keys=True, default=str))
        cur = self._reads.find(("analysis", m))
        if cur is not None and cur.ident == self._ident(ident):
            return cur
        self._move_token(m)
        failed_before = self._read_failed.pop(m, None)
        self._stamps[m] = self._stamps.get(m, 0) + 1    # (to be analysed again: whoever follows the stamps asks again)
        # the settings this analysis applies: those that differ from what the figures on show were made with
        try:
            base = self._analysed_with.get(m) if self._results.get(m) is not None else ST.with_inferred(sess.run_record(rid).get("settings") or {}, m)
        except (KeyError, OSError, ValueError):
            base = {}
        keys = self._keys_between(m, base or {}, snap)
        if failed_before and failed_before.get("run") == rid:
            keys = sorted(set(keys) | set(failed_before.get("keys") or []))

        def work():
            try:
                raw = sess.raw(rid)
            except Exception as e:                     # noqa: BLE001
                raise _Unread(f"Run {rid}'s recording can't be read: {str(e) or type(e).__name__}.") from e
            return E.ANALYSE[m](raw, snap)

        def apply(r):
            # (written only for the run and project it was read for, and only if nothing took its place: another run
            # opened, "Show as measured", another project, a newer analysis each drop it, app.reads)
            if self.session is not sess or self.current.get(m) != rid:
                r.superseded = True
                return
            if r.error is None:
                self._results[m] = r.result
                self._analysed_with[m] = snap
                self.analysis_mode[m], self._mode_run[m] = "analysed again", rid
            else:
                e = r.error
                why = str(e) if isinstance(e, _Unread) else f"Couldn't analyse {rid} again: {_failed_words(e)}"
                self._read_failed[m] = {"run": rid, "why": why, "unread": isinstance(e, _Unread), "keys": keys}
                self._to_file("error", f"Couldn't analyse {rid} again: {type(e).__name__}: {e}")
                if self._results.get(m) is None:     # (nothing analysed to keep: shown as measured, as it was)
                    self.analysis_mode[m], self._mode_run[m] = "as measured", rid
            self._landed(m)
        rd = self._read_start(("analysis", m), ident, m, rid, "analysis", work, apply)
        if rd.ident == self._ident(ident):
            rd.extra["keys"] = keys                    # (the settings column tags these "Being applied", these alone)
        return rd

    def _keys_between(self, m: str, a: dict, b: dict) -> List[str]:
        """The settings that bear on page m's analysis ("group.key") whose values differ between two sets of settings."""
        out = []
        for k, f in ST.SCHEMA.get(m, {}).items():
            if f.kind == "analysis" and (a.get(m) or {}).get(k) != (b.get(m) or {}).get(k):
                out.append(f"{m}.{k}")
        for k in ST.DAC_ANALYSIS_KEYS:
            if (a.get("dac") or {}).get(k) != (b.get("dac") or {}).get(k):
                out.append(f"dac.{k}")
        if (a.get("noise") or {}).get("mains") != (b.get("noise") or {}).get("mains"):
            out.append("noise.mains")
        return out

    def _ident(self, ident, sess=None):
        """A read's identity with the project it is read in: the same run number in another project is another read."""
        sess = sess if sess is not None else self.session
        return (str(getattr(sess, "path", "")), id(sess), ident)

    def _read_start(self, slot, ident, page: str, run: str, what: str, work, apply=None, sess=None):
        """(the lock held) A read started through the registry, its identity with its project. `sess`: the project the
        request took its run from: refused (409 project_changed) if another is open now, so nothing of one project
        lands in another's caches."""
        if sess is not None and sess is not self.session:
            raise ApiError(409, "project_changed", "Another project was opened while this was asked: nothing was read. "
                                                   "Ask again if it is meant for the project open now.")
        return self._reads.start(slot, self._ident(ident, sess), page, run, what, work, apply)

    @contextlib.contextmanager
    def at_once(self):
        """A request in the window's form (?wait=0): a read it needs that has not ended answers 409 still_reading, or
        held_for_measurement while a measurement captures, at once, never holding the request (nor the browser's
        connection) on it; asked again once the read has ended, it is answered from what the read kept."""
        was = getattr(_REQUEST, "at_once", False)
        _REQUEST.at_once = True
        try:
            yield
        finally:
            _REQUEST.at_once = was

    @staticmethod
    def _at_once() -> bool:
        return getattr(_REQUEST, "at_once", False)

    def _held_for_capture(self) -> bool:
        """(the lock held) A measurement captures: a read waits before its work starts (app.reads), its state "held".
        A live view is not such a capture: reads start beside it, so a saved run opens while live listening runs (as
        0.17.1 had it); only a job running (a measurement, a sequence, a Repeat, a recipe, the characterisation) holds
        them."""
        j = self.job
        return j is not None and j.state == "running"

    def _landed(self, m: str) -> None:
        """(the lock held) A read brought page m something: its stamp moves (the window and a script that follows the
        stamps fetch it again), and its count of reads landed (the window's overlays don't follow that part)."""
        self._stamps[m] = self._stamps.get(m, 0) + 1
        self._reads_landed[m] = self._reads_landed.get(m, 0) + 1

    def _digital_on_show(self, m: str) -> bool:
        """(the lock held) Whether the run on show of m is a digital one (its stored results the generic kind)."""
        rid = self.current.get(m)
        try:
            return bool(rid) and E.is_generic(self.session.run_record(rid).get("results"))
        except (KeyError, AttributeError):
            return False

    def _stored_as_read(self, m: str, rid: str) -> Optional[dict]:
        """(the lock held) A digital run's stored results where opening it would read them again unchanged: made by this
        version, and every setting a digital run of m reads (its page's own reads, the dac group's analysis fields, the
        mains frequency) as it was then. None otherwise: it is then analysed again, as before (the paths listed in
        docs/api.md, "Opening a run")."""
        try:
            rec = self.session.run_record(rid)
        except (KeyError, AttributeError):
            return None
        res, snap = rec.get("results"), rec.get("settings")
        if not (isinstance(res, dict) and E.is_generic(res) and isinstance(snap, dict)) or rec.get("appVersion") != APP_VERSION:
            return None
        now = self.settings
        if any((snap.get(m) or {}).get(k) != (now.get(m) or {}).get(k) for k in ST.dac_own_reads(m)):
            return None
        if any((snap.get("dac") or {}).get(k) != (now.get("dac") or {}).get(k) for k in ST.DAC_ANALYSIS_KEYS):
            return None
        if (snap.get("noise") or {}).get("mains") != (now.get("noise") or {}).get("mains"):
            return None
        return res

    def _reanalyse(self, m: str) -> None:
        rid = self.current[m]
        if not rid:
            self._results[m] = None
            return
        try:
            raw = self.session.raw(rid)
            self._results[m] = E.ANALYSE[m](raw, self._analysis_settings(m, rid))
        except Exception as e:
            self._results[m] = None
            self.error = f"Couldn't analyse {rid} again: {_failed_words(e)}"
            self._to_file("error", f"Couldn't analyse {rid} again: {type(e).__name__}: {e}")   # (the detail, in the app's log file)

    def _analysis_settings(self, m: str, rid: str) -> dict:
        """The run's own acquisition settings (its Project page too: the rated output, load and device it was made with,
        which its readings are stated against) with the current analysis and display settings, the limits and the mains
        frequency applied."""
        snap = copy.deepcopy(self.session.run_record(rid)["settings"])
        held = ST.inferred(snap, m)                    # (what its record does not hold but it was made with: its own)
        snap.setdefault(m, {})                         # (a record that kept no group of its page: today's, but what is held)
        for k, f in ST.SCHEMA[m].items():
            if f.kind in ("analysis", "view"):
                snap[m][k] = held.get((m, k), self.settings[m][k])
        if held:                                       # (named beside them, so what lists them says they were inferred)
            snap[ST.INFERRED_KEY] = {f"{g}.{k}": v for (g, k), v in held.items()}
        if ST.dac_reads(m, snap):                      # a digital run is read with the dac group's analysis fields too
            for k in ST.DAC_ANALYSIS_KEYS:
                snap.setdefault("dac", {})[k] = self.settings["dac"][k]
        snap["limits"] = copy.deepcopy(self.settings["limits"])
        snap.setdefault("session", {})["name"] = self.settings["session"].get("name")      # a label: today's
        snap.setdefault("noise", {})["mains"] = self.settings["noise"]["mains"]           # the bench's, whatever the page
        for k in ANALYSIS_EXTRAS:                    # what analysis uses beside the settings: as it stands now, like them
            snap.pop(k, None)
            if self.settings.get(k) is not None:
                snap[k] = copy.deepcopy(self.settings[k])
        return snap

    @staticmethod
    def _demo_jig(qa, snap: dict) -> None:
        """Demo mode, the simulated loudspeaker on the impedance jig: its jig has the resistor the Project page names."""
        jig = getattr(getattr(qa, "transport", None), "jig", None)
        if (snap.get("analyzer") or {}).get("demo") and isinstance(jig, LoudspeakerDriver):
            jig.rs = float((snap.get("session") or {}).get("rs") or jig.rs)

    def _marginal_on(self, rid: Optional[str]) -> bool:
        """False for a run whose recipe step grades pass or fail only (marginal false), from the project's list of runs
        (the lock held)."""
        if not rid or self.session is None:
            return True
        info = next((x for x in reversed(self.session.runs) if x.get("id") == rid), None)
        return ((info or {}).get("recipe") or {}).get("marginal") is not False

    # how long a request that waits for a read of a recording waits at most (a script's; the window never waits)
    READ_WAIT_S = 600.0

    def results(self, m: str, wait: bool = True) -> dict:
        """The run on show of m, as its page shows it. What needs its recording (an analysis again under way, a DAC
        tone's spectrum, a spectrum's columns for another axis) is read off the window's path (app.reads): wait True
        (a script, as before) waits for it with the lock released and answers once it is in; wait False (the window)
        answers at once with what is to hand, `reading` saying what is being read and for what. Asked with the lock
        held, what is missing is worked out there, as before."""
        outer = self.lock._is_owned()
        end = time.monotonic() + self.READ_WAIT_S
        while True:
            reads: list = []
            with self.lock:
                out = self._results_now(m, None if outer else reads)
            if wait and reads and time.monotonic() < end:
                # (a read under way: waited for, the lock released, then asked again; each newer read replacing the
                # one waited for is waited for too, up to READ_WAIT_S in all)
                for r in reads:
                    RD.wait(r, max(0.0, end - time.monotonic()))
                continue
            if wait and reads:
                # (never an answer from before the wait as if it were today's: said plainly)
                raise ApiError(503, "still_reading", f"Run {out.get('runId') or ''}'s recording is still being read after "
                                                     f"{self.READ_WAIT_S:.0f} s: ask again, or with ?wait=0 for what is to hand.")
            # (the presentation, made from what was taken under the lock, with it released: on a long DAC run it is the
            # costliest part of an answer, and nothing else need wait for it)
            args = out.pop("_present", None)
            if args is not None:
                out["present"] = PR.present(*args)
            return out

    def _results_now(self, m: str, reads: Optional[list]) -> dict:
        """(the lock held) results(): what is to hand now; each read it needs started (or joined) and put in `reads`
        (None: worked out here instead)."""
        with self.lock:
            if m not in ST.MEASUREMENTS:
                raise ApiError(404, "bad_measurement", f"No measurement {m!r}.")
            rid = self.current[m]
            # an analysis again of this run under way: what the page showed stays till it is in (the last analysis, or
            # the run as measured), and says so
            busy = self._reads.find(("analysis", m)) if m in PR.PAGES else None
            busy = busy if busy is not None and busy.run == rid else None
            if busy is not None and reads is not None:
                reads.append(busy)
            if m in PR.PAGES and rid and self._results[m] is None and self._mode_of(m, rid) == "analysed again" and busy is None:
                self._set_mode(m, "as measured")       # (nothing worked out to show: as measured, never analysed in reply)
            shown_measured = m in PR.PAGES and rid and (self._mode_of(m, rid) == "as measured" or (busy is not None and self._results[m] is None))
            measured = self._as_measured(m, rid, reads) if shown_measured else None
            if measured is None and rid and self._results[m] is None and m not in PR.PAGES:
                self._reanalyse(m)
            res = measured["results"] if measured is not None else self._results[m]
            if rid and m in PR.PAGES and (res is None or ((m in PR.DAC_ONLY or m in PR.CHECK) and not E.is_generic(res))
                                          or (m in PR.ANALOGUE_ONLY and (not res or E.is_generic(res)))
                                          or (m in PR.ANALOG2 and not res)):
                # (and a page only a DAC plays whose record holds no DAC result, an empty one: no stored result either)
                # (a record that kept no results: on show as it is, its recording read only by "Analyse again now")
                return self._read_said(m, rid, busy, reads, {"measurement": m, "runId": rid, "results": None, "verdict": None,
                                                             "analysis": "as measured", "noResults": True})
            if res is None:
                return {"measurement": m, "runId": None, "results": None, "verdict": None}
            v = (measured["verdict"] if measured is not None else
                 _graded(m, res, self.settings["limits"], self.settings.get("moreLimits"), marginal=self._marginal_on(rid)))
            out = self._page_input(m, rid, res, v, "as measured" if measured is not None else "analysed again" if rid else "as measured",
                                   measured, reads, gain_mode="as measured" if measured is not None else "analysed again")
            if m in PR.PAGES:
                got = self._present_got(m, rid, out, measured is not None)
                if rid and "extGain" in ST.SCHEMA.get(m, {}):
                    out["measuredWith"] = self._measured_with(m, rid)
                out["_present"] = (m, got, out["analysis"], copy.deepcopy(self.settings.get("limits")))
                self._read_said(m, rid, busy, reads, out)
            return out

    def _page_input(self, m: str, rid: Optional[str], res: dict, v: Optional[dict], mode: str, measured: Optional[dict] = None,
                    reads: Optional[list] = None, limits: Optional[dict] = None, display: str = "read",
                    gain_mode: Optional[str] = None) -> dict:
        """(the lock held) A run's page's result as the window gets it (GET /results) and as the exports take it
        (present_of): its result and verdict, when and by which version it was made, what changed since, its notes,
        its own figures beside the analyzer's (own), its headline, the external gain its figures are said with
        (extGainShown), why a limit could not be graded (ungraded), the mode it is shown in, and a DAC tone's display
        (display "read": read as the window reads it, `reads` as there; "kept": only one already made, never read here).
        limits: those the ungraded reasons are read against (today's where None)."""
        own = self._own(m, rid, res)
        # when the run on show was made: the window hides its checks while a later job runs (they are that run's)
        made = next((r for r in (self.session.runs if self.session is not None else []) if r.get("id") == rid), {})
        if rid and not made.get("appVersion"):
            # (the project's list of runs keeps no version: the run's own record does, never one assumed older)
            try:
                made = dict(made, appVersion=self.session.run_record(rid).get("appVersion"))
            except (KeyError, AttributeError, OSError, ValueError):
                pass
        # the external gain this run's figures are said with, one for every place that draws them (cards, Detail,
        # spectrum, Bands, the headline, the readings' rows, a picture): its own shown as measured (0 dB where it
        # kept none: nothing was taken off then), today's analysed again
        eg = self._gain_shown(m, rid, gain_mode or mode)
        out = {"measurement": m, "runId": rid, "created": made.get("created"), "appVersion": made.get("appVersion"),
               "results": res, "verdict": v,
               "changes": self._changes_of(m), "annotations": self.annotations(rid), "own": own, "headline": HL.headline(m, res, own, ext_db=eg or 0.0)}
        if eg is not None:                             # (the page's own measurement's changes alone: all_changes()[m])
            out["extGainShown"] = eg
        # a condition the run was measured under that this version no longer has (a gate, a mass on the cone), and, analysed
        # again, what this version took out that its record held: said by the server, one rule (reanalyse)
        self._taken_out_words(m, rid, res, mode, out)
        # a limit set (limits on) that no channel could be graded against: which, and why, where the verdict would stand
        lim = self.settings["limits"] if limits is None else limits
        ug = None if v is not None or _cut_short(res) or not (lim or {}).get("on") else E.ungraded(m, res, lim)
        if ug:
            out["ungraded"] = ug
        if m in PR.PAGES:
            out["analysis"] = mode
            if measured is not None:
                out["gradedNow"] = measured["gradedNow"]
                out["drawnAgain"] = measured["drawnAgain"]
            if E.is_generic(res) and rid and m not in PR.TONELESS:     # (a sweep's page draws no tone's spectrum, nor a log's)
                if display == "read":
                    disp = self._display(m, rid, res, mode, defer=reads)
                else:                                  # (an export: what is made already, never a read under the lock)
                    key, _work = self._display_work(m, rid, res, mode, None, None)
                    disp = self._display_cache.get(key)
                if disp:
                    out["display"] = disp
        return out

    def _taken_out_words(self, m: str, rid: Optional[str], res: Any, mode: Optional[str], out: dict) -> None:
        """(the lock held) A kept run's words for what this version took out: `measuredUnder` (reanalyse.measured_under,
        the result shown and the run's own settings) and, shown analysed again, `takenOut` (what its record held,
        reanalyse.taken_out). Neither where there is nothing to say."""
        from . import reanalyse as RA
        if not rid or self.session is None:
            return
        try:
            rec = self.session.run_record(rid)
        except (KeyError, AttributeError, OSError, ValueError):
            return
        said = RA.measured_under(m, rec.get("settings"), res)
        if said:
            out["measuredUnder"] = said
        if mode == "analysed again":
            gone = RA.taken_out(m, rec.get("results"))
            if gone:
                out["takenOut"] = gone

    def _present_got(self, m: str, rid: Optional[str], out: dict, measured: bool) -> dict:
        """(the lock held) What a run's presentation is made from beside its result (out: results, verdict, analysis,
        ...): what the page draws its readings with (the external gain the run was read through, today's Display
        units, the load named) and the run's own settings where a page reads them. The window's page and the report
        (app.report) take it from here alike, so the report says what the window says. measured: shown as measured."""
        got = out
        res = out.get("results")
        if rid and any(g == m for g, _ in ST.INFERRED_WHY):
            # (a setting its record does not hold that the run was made with all the same: listed as inferred, as
            # measured and analysed again alike, since every analysis of it holds that value)
            try:
                inf = ST.inferred_said(m, self.session.run_record(rid).get("settings"))
            except (KeyError, AttributeError):
                inf = []
            if inf:
                got = dict(got, inferred=inf)
        if m in PR.TABLED and rid:
            # the external gain the run's noise is referred through: its own, as measured (its density was read
            # with it); today's, analysed again; the units the Display panel draws it in today's
            try:
                snap = self._display_settings(m, rid, out["analysis"]) if measured else self._made_with(m)
                got = dict(got, **self._drawn_with(m, snap))
            except Exception:                  # (a record without its settings: today's units, no gain)
                got = dict(got, **self._drawn_with(m, {}))
            if m in PR.ANALOG2:
                # (the generator's level in the page's units, its dBr reference and THD's unit: today's Display)
                pg = dict(self.settings.get(m) or {})
                got = dict(got, page=pg, dbrRef=pg.get("dbrRef"), dbrVal=pg.get("dbrVal"), thdUnit=pg.get("thdUnit"))
                try:                           # (and the run's own settings: what an older record never kept)
                    got = dict(got, settings=self.session.run_record(rid).get("settings") or {})
                except (KeyError, AttributeError):
                    pass
        if m == "thd" and not (res or {}).get("dac"):
            # (Level & distortion's level card in today's Display units, as the other pages' cards: its dBr
            # reference and the load named beside them)
            pg, sess = dict(self.settings.get(m) or {}), self.settings.get("session") or {}
            got = dict(got, units=str(pg.get("units") or "dBV"), dbrRef=pg.get("dbrRef"), dbrVal=pg.get("dbrVal"),
                       load=float(sess.get("load") or 0.0) if sess.get("dut") == "device" else 0.0)
        if m in PR.ANALOGUE_ONLY and rid:
            # (the run's own settings beside it, as measured and analysed again alike: CMRR's analysis reads the mains
            # its recording was made on (app.cmrr.analyse, meta["mains"]), so that mains names its CMRR there)
            try:
                got = dict(got, settings=self.session.run_record(rid).get("settings") or {})
            except (KeyError, AttributeError):
                pass
        if m in PR.CHECK and rid:
            # (the check page: the set of path checks the run played, from its own settings, never today's)
            try:
                got = dict(got, settings=self.session.run_record(rid).get("settings") or {})
            except (KeyError, AttributeError):
                pass
        return got

    def typed_words(self) -> List[str]:
        """The words a person typed or the system named that the window's word passes leave as written wherever they
        stand (present.js P.typedNow): the project's name, the device's and the session's, what was said of the DAC, the
        DAC's own name and those it offers, and every run's name, note and device; each with a figure or a bracket in
        it, longest first. The run's own are its presentation's (`typed`)."""
        from . import shown as SH
        with self.lock:
            S = self.settings or {}
            sess, d = S.get("session") or {}, S.get("dac") or {}
            xs = [getattr(self.session, "name", None) if self.session is not None else None, sess.get("device"), sess.get("name")]
            xs += [d.get(k) for k in ("shows", "shownFilter", "shownMode", "shownFirmware", "volume", "shownRate", "supply", "computer", "output", "control")]
            # (the DAC's names as dac_info lists them, read from what is kept: nothing asked of a device, nothing presented)
            devices = self._dac_devices(bool((S.get("analyzer") or {}).get("demo")))
            xs += [x.get("name") for x in devices if isinstance(x, dict)]
            if d.get("source") == "Test files":
                from dac.sink.files import DEVICE_NAME
                xs.append(DEVICE_NAME)
            for r in (self.session.runs if self.session is not None else []):
                xs += [r.get("name"), r.get("note"), r.get("device")]
        return SH.typed_of(xs)

    def present_of(self, rec: dict, mode: str = "as measured", limits: Optional[dict] = None) -> Optional[dict]:
        """A run's presentation as its page draws it (the report's and the CSV's words): rec a run record with the results
        and verdict it is given with, mode "as measured" or "analysed again", limits those it is graded with (today's
        where None). Made from what _present_got takes under the lock, with it released; None for a page not built on
        a presentation or a record with no results (a presentation that fails raises, for the caller to say so)."""
        m, rid = rec.get("meas"), rec.get("id")
        if m not in PR.PAGES or not isinstance(rec.get("results"), dict):
            return None
        with self.lock:                                # (what the window's page is made from, taken under the lock)
            lim = copy.deepcopy(self.settings.get("limits") if limits is None else limits)
            # (the open project's run only where its number AND when it was made are this record's: another project's
            # r0001 is not this one's)
            mine = next((r for r in (self.session.runs if self.session is not None else []) if r.get("id") == rid), None)
            try:
                if mine is None or (rec.get("created") and mine.get("created") != rec.get("created")):
                    raise LookupError(rid)
                if rec.get("createdUtc") and self.session.run_record(rid).get("createdUtc") != rec.get("createdUtc"):
                    raise LookupError(rid)                 # (made in the same second: told apart by the instant it was made)
                out = self._page_input(m, rid, rec["results"], rec.get("verdict"), mode, limits=lim, display="kept")
                got = self._present_got(m, rid, out, mode == "as measured")
            except Exception:                          # noqa: BLE001  (a run not in the open project: its own record alone)
                got = {"measurement": m, "runId": rid, "created": rec.get("created"), "appVersion": rec.get("appVersion"),
                       "results": rec["results"], "verdict": rec.get("verdict"), "analysis": mode, "settings": rec.get("settings") or {}}
        return PR.present(m, got, mode, lim)           # (made with it released)

    def _read_said(self, m: str, rid: Optional[str], busy, reads: Optional[list], out: dict) -> dict:
        """(the lock held) What a page's results carry of the reads of its run's recording: `reading`, those at work
        (each {for, run, state, since}: "analysis" the run analysed again under today's settings, the results on show
        being the last analysis or the run as measured meanwhile; "spectrum" a DAC tone's spectrum from its raw
        capture; "axis" the spectrum's columns for today's frequency axis), and `readFailed`, why the last analysis
        again failed (the last good one is on show)."""
        at = [r for r in ([busy] if busy is not None else []) + [r for r in (reads or []) if r is not busy] if r.active]
        if at:
            out["reading"] = [r.public() for r in at]
        f = self._read_failed.get(m)
        if f and rid and f.get("run") == rid:
            out["readFailed"] = f["why"]
            out["readFailedKeys"] = list(f.get("keys") or [])     # (the settings that couldn't be applied)
        return out

    def _measured_with(self, m: str, rid: str) -> dict:
        """(the lock held) What run `rid` was measured with that the window draws its readings with, shown as measured:
        {extGain}: the external gain its levels were read through, dB. None where the run kept none (an older run, made
        before the setting: nothing was taken off its levels, and _gain_shown draws it at 0 dB, the window saying so)."""
        try:
            g = (self.session.run_record(rid).get("settings") or {}).get(m) or {}
        except (KeyError, AttributeError, OSError, ValueError):
            g = {}
        x = g.get("extGain")
        return {"extGain": float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else None}

    def _gain_shown(self, m: str, rid: Optional[str], mode: str) -> Optional[float]:
        """(the lock held) The external gain, dB, run `rid`'s figures are drawn and said with on page m: shown as
        measured, its own (0 where it kept none: it was made before the setting, nothing was taken off); analysed again,
        today's (its analysis took today's settings). None for a page with no external gain."""
        if "extGain" not in ST.SCHEMA.get(m, {}):
            return None
        if rid and mode == "as measured":
            return self._measured_with(m, rid)["extGain"] or 0.0
        return float((self._made_with(m).get(m) or {}).get("extGain") or 0.0)

    def _made_with(self, m: str) -> dict:
        """(the lock held) The settings the analysis on show of page m was made with: the last that landed (an analysis
        again that failed since leaves the earlier one, and its settings, on show); today's where none is known."""
        got = self._analysed_with.get(m)
        return got if got is not None and self._results.get(m) is not None else self.settings

    def _drawn_with(self, m: str, snap: Optional[dict]) -> dict:
        """What a page drawn from its presentation draws a reading with beside the run: the external gain the readings
        were read through (snap's), and today's Display units, what is connected and the load named (the lock held)."""
        sess = self.settings.get("session") or {}
        return {"extGain": float(((snap or {}).get(m) or {}).get("extGain") or 0.0),
                "units": str((self.settings.get(m) or {}).get("units") or "dBV"),
                "dut": sess.get("dut"), "load": float(sess.get("load") or 0.0) if sess.get("dut") == "device" else 0.0}

    def _as_measured(self, m: str, rid: str, defer: Optional[list] = None) -> Optional[dict]:
        """A run as it was measured (the lock held): its stored results and its stored grade, never analysed again. Its
        grade is today's only where the limits have changed since (graded again from the stored readings: gradedNow); its
        spectrum, a display, is drawn again only where today's frequency axis differs from the run's (drawnAgain: the
        readings stay the stored ones). None where the record holds no results (the page then reads it as before).
        defer: a list, where the columns not yet made are read off the window's path (app.reads, "axis"), that read put
        in it, the stored columns given meanwhile; None, made here."""
        try:
            rec = self.session.run_record(rid)
        except (KeyError, AttributeError):
            return None
        res = rec.get("results")
        if not isinstance(res, dict):
            return None
        snap = rec.get("settings") or {}
        same_limits = (snap.get("limits") or {}) == (self.settings.get("limits") or {}) and \
            (snap.get("moreLimits") or None) == (self.settings.get("moreLimits") or None)
        # (Noise & hum grades the noise or its S/N against a reference, by a setting: today's limit is a figure of today's
        # rule, so a run graded by the other rule, or against another reference, keeps its own grade and its own rule)
        other_rule = m == "noise" and any((snap.get("noise") or {}).get(k) != (self.settings.get("noise") or {}).get(k) for k in ("grade", "snrRef"))
        same_limits = same_limits or other_rule
        v = LM.verdict_now(m, rec.get("verdict"), res) if same_limits else _graded(m, res, self.settings["limits"], self.settings.get("moreLimits"),
                                                                                  marginal=self._marginal_on(rid))
        drawn = False
        want = (self.settings.get(m) or {}).get("fscale")
        # (Noise & hum, Intermodulation and Readings over time: their analysis has no columns-only path, so their stored
        # spectrum stands on the axis it was made for; nothing of the recording is read on opening)
        if (snap.get(m) or {}).get("fscale") != want and not E.is_generic(res) and (m not in PR.TABLED or m == "gen"):
            # the spectrum's columns for today's axis: a display made from THIS run with ITS OWN saved settings (only the
            # axis today's), its readings the stored ones, the columns alone made (nothing read); kept by run and axis
            key = (rid, want)
            sp = self._measured_cache.get(key)
            if sp is None:
                sess, s = self.session, dict(self._display_settings(m, rid, "as measured"), _columns=True)

                def work():
                    try:
                        again = self._columns(m, sess.raw(rid), s)
                        return ((again or {}).get("graph") or {}).get("spectrum") or False
                    except Exception:                  # the stored columns stand, on the axis they were made for
                        return False

                def keep(r):
                    if self.session is not sess:
                        r.superseded = True
                        return
                    if len(self._measured_cache) > 32:
                        self._measured_cache.clear()
                    self._measured_cache[key] = r.result if r.error is None else False
                    if self.current.get(m) == rid:
                        self._landed(m)
                if defer is not None:                  # (the stored columns meanwhile, on the axis they were made for)
                    defer.append(self._read_start(("axis", f"{m}:{rid}"), key, m, rid, "axis", work, keep))
                    sp = False
                else:
                    sp = work()
                    if len(self._measured_cache) > 32:
                        self._measured_cache.clear()
                    self._measured_cache[key] = sp
            if sp:
                res = dict(res, graph=dict(res.get("graph") or {}, spectrum=sp))
                drawn = True
        return {"results": res, "verdict": v, "gradedNow": not same_limits, "drawnAgain": drawn}

    def _display_settings(self, m: str, rid: str, mode: str) -> dict:
        """The settings a display of run `rid` is drawn under: as measured, the run's own with today's view settings
        (how the page draws, never how the run is read); analysed again, the page's analysis settings of today."""
        if mode != "as measured":
            return self._analysis_settings(m, rid)
        snap = ST.with_inferred(self.session.run_record(rid).get("settings") or {}, m)
        snap.setdefault(m, {})
        for k, f in ST.SCHEMA[m].items():
            if f.kind == "view":
                snap[m][k] = self.settings[m][k]
        return snap

    def _display(self, m: str, rid: str, res: dict, mode: str, part: Optional[str] = None,
                 zoom: Optional[Tuple[float, float]] = None, defer: Optional[list] = None) -> Optional[dict]:
        """A digital run's tones drawn from its raw capture, for display only (app.dacdisplay): {spectrum: {part:
        columns}} for every tone a spectrum is kept of, or one part's columns zoomed; None where the raw capture is gone
        (an older run, a run imported without its recordings): the page then draws what the run kept, and says so.
        Kept by run, mode, window, size, axis, part and zoom. defer: a list, where one not yet made is read off the
        window's path (app.reads, "spectrum"), that read put in it and None given meanwhile; None, made here."""
        key, work = self._display_work(m, rid, res, mode, part, zoom)
        if key in self._display_cache:
            return self._display_cache[key]
        whole = self._display_cache.get(key[:5] + (None, None)) if part is not None and zoom is None else None
        if whole and part in (whole.get("spectrum") or {}):
            return whole["spectrum"][part]             # (one tone of the display of every tone: the same columns)
        sess = self.session

        def keep(r):
            if self.session is not sess:
                r.superseded = True
                return
            self._keep_display(key, r.result if r.error is None else None)
            if self.current.get(m) == rid:
                self._landed(m)
        if defer is not None:
            defer.append(self._read_start(("spectrum", f"{m}:{rid}"), key, m, rid, "spectrum", work, keep))
            return None
        try:
            out = work()
        except (KeyError, OSError, ValueError, AttributeError):
            return None
        self._keep_display(key, out)
        return out

    def _keep_display(self, key, out) -> None:
        if len(self._display_cache) > 64:
            self._display_cache.clear()
        self._display_cache[key] = out

    def _display_work(self, m: str, rid: str, res: dict, mode: str, part: Optional[str],
                      zoom: Optional[Tuple[float, float]]):
        """(the lock held) A display's key, and the work that makes it from the raw capture with the lock released
        (nothing of the controller read there): see _display."""
        from . import dacdisplay as DD
        s = self._display_settings(m, rid, mode)
        lin = (s.get(m) or {}).get("fscale") == "Linear"
        g = s.get(m) or {}
        key = (rid, mode, g.get("win"), g.get("fft"), lin, part, zoom)
        wanted = [x.get("id") for x in PR.dac_stimuli(res)] if part is None else []
        sess = self.session

        def work():
            raw = sess.raw(rid)
            parts = DD.kept(raw)
            if part is not None:
                return DD.part_spectrum(raw, part, s, zoom, lin) if part in parts else None
            got = {p: DD.part_spectrum(raw, p, s, None, lin) for p in parts if p in wanted}
            return {"spectrum": {k: v for k, v in got.items() if v}} if any(got.values()) else None
        return key, work

    def picture_stimulus(self, m: str, rid: Optional[str], res: Optional[dict], stimulus: Optional[str] = None,
                         analysis: Optional[str] = None, fitted: bool = False, kept: bool = False,
                         zoom: Optional[dict] = None) -> Optional[dict]:
        """The tone a picture of a digital run that played several is drawn at: {id, name, spectrum, fitted} (the
        default tone unless `stimulus` names one; its spectrum drawn from the raw capture, for display, where kept,
        under the page's analysis mode unless `analysis` names one), for plots.draw; None for a run with no tones to
        choose from (an analogue run: a stimulus named for one is 400). kept: what the run kept of the tone (its
        remainder floor and fitted lines), never its raw capture; zoom {x0, x1}: the stretch the window shows, its columns
        made for it as the window's are, so the picture holds the points on screen."""
        if rid and E.is_generic(res) and m in PR.SWEEPS:
            # a DAC sweep: the level its page draws one at a time (a frequency sweep's THD+N), its series alone
            levels = PR.present(m, {"results": res}).get("stimuli") or []
            pick = next((x for x in levels if x["id"] == stimulus), None) if stimulus else None
            if stimulus and pick is None:
                raise ApiError(400, "bad_stimulus", f"Run {rid} has no level {stimulus!r}"
                                                    + (f": one of {', '.join(x['id'] for x in levels)}." if levels else ": it reads one."))
            return {"id": pick["id"], "name": pick["name"], "sweepLevel": True} if pick else None
        if not (rid and E.is_generic(res) and m in PR.PAGES and m not in PR.TONELESS):
            if stimulus:
                raise ApiError(400, "bad_stimulus", "This run plays one tone: no stimulus to choose.")
            return None
        if analysis is not None and analysis not in PR.MODES:
            raise ApiError(400, "bad_request", f"analysis is one of {', '.join(PR.MODES)}.")
        stims = PR.dac_stimuli(res)
        part = stimulus or next((x["id"] for x in stims if x.get("default")), None)
        pick = next((x for x in stims if x["id"] == part), None)
        if pick is None:
            if stimulus:
                raise ApiError(400, "bad_stimulus", f"Run {rid} has no tone {stimulus!r}: one of {', '.join(x['id'] for x in stims)}.")
            return None
        mode = analysis or (self._mode_of(m, rid) if rid == self.current.get(m) else "as measured")
        box = None
        if isinstance(zoom, dict) and all(isinstance(zoom.get(k), (int, float)) for k in ("x0", "x1")) and 0 < zoom["x0"] < zoom["x1"]:
            box = (float(zoom["x0"]), float(zoom["x1"]))
        sp = None if kept else self._display_here(m, rid, res, mode, part, box)
        return {"id": part, "name": pick["name"], "spectrum": sp, "fitted": bool(fitted), "kept": bool(kept), "mode": mode}

    def _display_here(self, m: str, rid: str, res: dict, mode: str, part: Optional[str], box) -> Optional[dict]:
        """A DAC tone's display for a picture or an export: what is made already, else made here from the raw capture
        with the lock released (only its key and its work taken under the lock), and kept as the window's is."""
        with self.lock:
            key, work = self._display_work(m, rid, res, mode, part, box)
            if key in self._display_cache:
                return self._display_cache[key]
            whole = self._display_cache.get(key[:5] + (None, None)) if part is not None and box is None else None
            if whole and part in (whole.get("spectrum") or {}):
                return whole["spectrum"][part]
            sess = self.session
        try:
            out = work()
        except (KeyError, OSError, ValueError, AttributeError):
            return None
        with self.lock:
            if self.session is sess:
                self._keep_display(key, out)
        return out

    def set_analysis(self, m: str, mode: str, wait: bool = True) -> dict:
        """Show the run on show of a page built on `present` as measured (its stored results and grade) or analysed
        again (under today's analysis settings): the page says which, and "Show as measured" puts it back. Analysed
        again, its recording is read off the window's path (app.reads): the page keeps what it showed meanwhile and
        says it is being analysed again; asked again with the same settings, the same analysis is joined; a newer one
        takes its place. wait True (as before): answered once it is in (409 no_recording where the recording can't be
        read); False: answered at once, `reading` saying so."""
        if mode not in PR.MODES:
            raise ApiError(400, "bad_request", f"mode is one of {', '.join(PR.MODES)}.")
        r = None
        with self.lock:
            if m not in PR.PAGES:
                raise ApiError(400, "bad_measurement", f"{ST.TITLES.get(m, m)} doesn't show its runs both ways yet.")
            rid = self.current.get(m)
            if mode == "as measured" or not rid:
                self._reads.drop(("analysis", m))      # (an analysis again under way: no longer wanted)
                self._read_failed.pop(m, None)
                self._set_mode(m, mode)
                self._results[m] = None                # the stamp moves: the window fetches the run again, in this mode
                self._bump()
            else:
                # analysed again: its recording analysed under today's settings, always (never its stored results)
                r = self._start_analysis(m)
                self.analysis_mode[m], self._mode_run[m] = "analysed again", rid   # (the token stays the read's)
                self._bump()
        if r is not None and wait:
            end = time.monotonic() + self.READ_WAIT_S    # (one limit for the whole request, whatever replaces what)
            RD.wait(r, self.READ_WAIT_S)
            while r.state == "superseded" and r.successor is not None:      # (a newer analysis took its place: that one)
                r = RD.wait(r.successor, max(0.0, end - time.monotonic()))
            if not r.ended.is_set():
                raise ApiError(503, "still_reading", f"Run {rid}'s recording is still being read after "
                                                     f"{self.READ_WAIT_S:.0f} s: ask again, or with wait false.")
            if r.state == "failed" and isinstance(r.error, _Unread):
                # (the request that could not read the recording says so, whatever earlier analysis is still shown)
                raise ApiError(409, "no_recording", str(r.error))
        return self.results(m, wait=wait)

    @staticmethod
    def _columns(m: str, raw, s: dict) -> dict:
        """A spectrum's columns alone, nothing read (a zoom, another axis): Level & distortion's analysis, which the
        Signal generator's runs through with its own settings (app.gen.as_thd)."""
        if m == "gen":
            from . import gen as GEN
            return E.analyse_thd(E.Raw("thd", raw.fs, raw.arrays, raw.meta), GEN.as_thd(s))
        return E.ANALYSE[m](raw, s)

    def spectrum_zoom(self, m: str, fmin: float, fmax: float, rid: Optional[str] = None, stimulus: Optional[str] = None,
                      analysis: Optional[str] = None) -> dict:
        """The spectrum of the run on show (or run `rid`) from fmin to fmax Hz at the graph's full number of columns:
        every bin of a narrow stretch, for a zoomed view. On a page built on `present` it is drawn as the page shows the
        run (analysis: "as measured", its own settings, or "analysed again"; the page's mode by default). A digital run's
        is one tone's (stimulus: a part's code, the default tone by default), drawn from its raw capture for display:
        none where the raw capture wasn't kept (409: its kept points are what can be zoomed)."""
        with self.lock:
            if m not in ("thd", "noise", "gen", "imd"):
                raise ApiError(400, "no_spectrum", "A spectrum belongs to thd, noise, gen and imd (at one level).")
            if not (math.isfinite(fmin) and math.isfinite(fmax) and 0 < fmin < fmax):
                raise ApiError(400, "bad_range", "fmin and fmax in Hz, fmin below fmax.")
            if analysis is not None and analysis not in PR.MODES:
                raise ApiError(400, "bad_request", f"analysis is one of {', '.join(PR.MODES)}.")
            rid = rid or self.current[m]
            if not rid:
                raise ApiError(409, "nothing_on_show", "No run is shown: run the measurement first.")
            rec = self.run_record(rid)
            if rec["meas"] != m:
                raise ApiError(400, "wrong_measurement", f"Run {rid} isn't a {ST.TITLES[m]} run.")
            mode = analysis or (self._mode_of(m, rid) if m in PR.PAGES and rid == self.current[m] else
                                "as measured" if m in PR.PAGES else "analysed again")
            sess, box = self.session, (float(fmin), float(fmax))
            dac = E.is_generic(rec.get("results"))
            if dac:                                    # never analysed again: a display of one tone's raw capture
                stims = PR.dac_stimuli(rec["results"])
                part = stimulus or next((x["id"] for x in stims if x.get("default")), None)
                if part not in [x["id"] for x in stims]:
                    raise ApiError(400, "bad_stimulus", f"Run {rid} has no tone {part!r}: one of "
                                                        f"{', '.join(x['id'] for x in stims) or 'none'}.")
                key, work = self._display_work(m, rid, rec["results"], mode, part, box)
                sp = self._display_cache.get(key)
            else:
                if stimulus is not None:
                    raise ApiError(400, "bad_stimulus", f"Run {rid} plays one tone: no stimulus to choose.")
                s = self._display_settings(m, rid, mode) if m in PR.PAGES else self._analysis_settings(m, rid)
                s["_zoom"] = box
                if m in ("thd", "gen"):
                    s["_columns"] = True               # the columns alone: nothing is read for a zoom
        # (read off the window's path, the lock released: a newer zoom of this page takes the place of one still waiting)
        if dac:
            if sp is None:
                def dac_work():
                    try:
                        return work()
                    except (KeyError, OSError, ValueError, AttributeError):
                        return None
                sp = self._read_here(("zoom", m), key, m, rid, "zoom", dac_work, sess=sess)
                with self.lock:
                    if self.session is sess:
                        self._keep_display(key, sp)
            if not sp:
                raise ApiError(409, "no_spectrum", f"Run {rid}'s raw capture of that tone wasn't kept: what it kept "
                                                   f"(the remainder floor and fitted lines) is all there is to zoom.")
            return {"measurement": m, "runId": rid, "stimulus": part, "analysis": mode, "spectrum": sp}

        def zoom_work():
            try:
                raw = sess.raw(rid)
                res = self._columns(m, raw, s) if s.get("_columns") else E.ANALYSE[m](raw, s)
            except Exception as e:
                raise ApiError(500, "analysis_failed", f"Couldn't analyse {rid}: {e}")
            sp = (res.get("graph") or {}).get("spectrum")
            if not sp:
                raise ApiError(409, "no_spectrum", "This run has no spectrum (an intermodulation sweep has one per level, not one).")
            return sp
        sp = self._read_here(("zoom", m), (rid, mode, box, json.dumps(s, sort_keys=True, default=str)), m, rid, "zoom", zoom_work, sess=sess)
        out = {"measurement": m, "runId": rid, "spectrum": sp}
        if m in PR.PAGES:
            out["analysis"] = mode
        return out

    def _read_here(self, slot, ident, page: str, run: str, what: str, work, follow: bool = False, sess=None):
        """A read a request waits for (a zoom, an overlay analysed again): worked out off the window's path with the
        lock released (app.reads), the same one asked again joined, its result answered; asked with the lock held, it
        is worked out here, as before. A read whose place a newer one of its slot took answers with that one's result
        where `follow` (an overlay: today's analysis of the same run), else 409 superseded."""
        if self.lock._is_owned():
            return work()
        with self.lock:
            done = self._reads.kept.get((slot, self._ident(ident, sess)), _NOTHING)
            if isinstance(done, RD.Failed):
                # (a read that failed after a request in the window's form was told to ask again: said once, to that
                # asking, so the window says why and stops asking; asked after that, the recording is read again)
                del self._reads.kept[(slot, self._ident(ident, sess))]
                if self._at_once():
                    raise done.error
                done = _NOTHING
            if done is not _NOTHING:                   # (read already: its result kept, never read twice)
                return done
            r = self._read_start(slot, ident, page, run, what, work, sess=sess)
            if self._at_once() and not r.ended.is_set():
                r.asked_later = True
                # (the window's form, ?wait=0: never a request held on a read; it asks again once the read has ended)
                held = r.state == "held" or self._held_for_capture()
                raise ApiError(409, "held_for_measurement" if held else "still_reading",
                               f"Run {run}'s recording " + ("waits for the measurement to finish before it is read"
                                                            if held else "is being read") + ": ask again once it is.")
        end = time.monotonic() + self.READ_WAIT_S        # (one limit for the whole request, whatever replaces what)
        while True:
            RD.wait(r, max(0.0, end - time.monotonic()))
            if r.state == "superseded" and follow and r.successor is not None:
                r = r.successor
                continue
            break
        if r.state == "superseded":
            raise ApiError(409, "superseded", "A newer request of the same kind for this page took this one's place "
                                              "before its recording was read: ask again if it is still wanted.")
        if not r.ended.is_set():
            raise ApiError(503, "still_reading", f"Run {run}'s recording is still being read: ask again shortly.")
        if r.error is not None:
            raise r.error
        return r.result

    def runs(self, suspect: bool = False) -> List[dict]:
        """The open project's runs; suspect: only those marked suspect (flags), as they are shown (_runs_listed)."""
        with self.lock:
            return [r for r in self._runs_listed(self.session.runs if self.session else []) if not suspect or r.get("flags")]

    def _runs_listed(self, runs: List[dict]) -> List[dict]:
        """(the lock held) The project's runs as the window and the API list them: a run whose kept flags include a
        two-ranges check's that its evidence now reads as quiet or confirmed (engine.shown_flags), or a check line this
        version took out (dac.names.RETIRED_CHECKS), is listed without it, its record and the project's list unchanged. Such a run's record is read once and remembered."""
        if self.session is None:
            return list(runs)
        from dac import names as NM
        out = []
        for r in runs:
            fl = r.get("flags")
            if fl and any(NM.retired_check(r.get("meas"), x) for x in fl):
                # (a check line this version took out with what made it: kept in the project's list, read nowhere)
                fl = [x for x in fl if not NM.retired_check(r.get("meas"), x)]
                r = dict(r, flags=fl) if fl else {k: v for k, v in r.items() if k != "flags"}
            if fl and E.quiet_flagged(fl):
                kept = self._kept_flags_shown(r.get("id"), fl)
                if kept != fl:                         # (the lists, not their lengths: one quiet, the next in its place)
                    r = dict(r, flags=kept) if kept else {k: v for k, v in r.items() if k != "flags"}
            out.append(r)
        return out

    def run_record(self, rid: str) -> dict:
        with self.lock:
            sess = self._need_project("look at runs")
            try:
                return sess.run_record(rid)
            except KeyError:
                raise ApiError(404, "no_such_run", f"No run {rid} in this project.")

    def run_csv(self, rid: str, analysis: str = "now", stimulus: Optional[str] = None, fitted: bool = False) -> str:
        """A run's data as the report's CSV has it: its details, every reading, then every point of its graphs. analysis:
        "now", as the window shows it (analysed again with the analysis settings and limits in force, as the report's
        default), or "measured", as it was made; its `analysis` row says which. stimulus: a digital run's tone, whose
        spectrum on show follows (drawn from the raw capture for display, or what the run kept of it, said so)."""
        import tempfile
        from .readings import as_measured_words, as_now_words, write_csv
        if analysis not in ("now", "measured"):
            raise ApiError(400, "bad_analysis", 'analysis is "now" (as the window shows the run) or "measured" (as it was made).')
        with self.lock:
            rec = self.run_record(rid)
            sess = self.session                        # (the record's project: the results must be the same one's)
            rec["analysis"] = as_measured_words(rec.get("created"))
            if analysis == "now":
                settings = self._analysis_settings(rec["meas"], rid)
        mode = "as measured"
        if analysis == "now":
            try:
                got = self.run_results(rid, own_settings=True)
                if self.session is not sess:
                    raise ApiError(409, "project_changed", "Another project was opened while this was read: nothing was "
                                                           "written. Ask again for the project open now.")
                rec.update(results=got["results"], verdict=got["verdict"], settings=got.get("_settings") or settings,
                           analysis=as_now_words(_dt.datetime.now()))
                mode = "analysed again"
            except ApiError as e:                      # its recording unreadable, or an analysis that fails now: as made, saying why
                if e.code == "project_changed":
                    raise
                rec["analysis"] = as_measured_words(rec.get("created"), f"it couldn't be recalculated: {e.message}")
                try:                                   # (as the window shows a run as measured: graded with today's limits
                    got = self.run_results(rid, "measured")       # where they have changed since)
                    if not got.get("noResults"):
                        rec.update(results=got["results"], verdict=got["verdict"])
                except ApiError:
                    pass
        rec["_mode"] = mode
        view = None
        try:                                           # its words its page's in the window (app.runpage)
            from . import runpage as RPG
            pres = self.present_of(rec, mode, None if analysis == "now" else (rec.get("settings") or {}).get("limits"))
            view = RPG.page(rec["meas"], rec, pres, self.typed_words()) if pres is not None else None
        except Exception:                              # noqa: BLE001  (a record its page cannot present: its readings as kept)
            view = None
        with self.lock:
            q = rec["recipe"].get("run") if isinstance(rec.get("recipe"), dict) else None       # its recipe run: the round reads "1 of 3" as the report's CSV has it
            entry = self._recipe_runs_listed(copy.deepcopy(next((e for e in (self.session.data.get("recipeRuns") or []) if q and e.get("id") == q), None))) if self.session is not None else None
        with tempfile.TemporaryDirectory(prefix="qa403-csv-") as d:
            p = Path(d) / f"{rid}.csv"
            stim = self.picture_stimulus(rec["meas"], rid, rec.get("results"), stimulus,
                                         "as measured" if analysis == "measured" else "analysed again", fitted) if stimulus else None
            write_csv(p, rec["meas"], rec, entry, stim, view=view)
            return p.read_text(encoding="utf-8")

    def run_results(self, rid: str, analysis: str = "now", own_settings: bool = False) -> dict:
        """_run_results, with `measuredUnder` where the run was measured under a condition this version no longer has
        (reanalyse.measured_under: an overlay's legend says it, as the run on show's line does)."""
        from . import reanalyse as RA
        out = self._run_results(rid, analysis, own_settings)
        try:
            said = RA.measured_under(out.get("measurement"), self.run_record(rid).get("settings"), out.get("results"))
        except (KeyError, ApiError):
            said = []
        if said:
            out["measuredUnder"] = said
        return out

    def _run_results(self, rid: str, analysis: str = "now", own_settings: bool = False) -> dict:
        """One run analysed with the current analysis settings: what an overlay of it shows. analysis "measured": as it
        was measured (its stored results; its stored grade unless the limits changed since), as an overlay on a page
        that shows its own run so (a page built on `present`). Its recording is read off the window's path, the lock
        released (app.reads, "overlay"): the request waits for it, and a newer analysis of the same run asked meanwhile
        (the settings changed) answers in its place."""
        if analysis not in ("now", "measured"):
            raise ApiError(400, "bad_analysis", 'analysis is "now" (recalculated) or "measured" (as it was made).')
        outer = self.lock._is_owned()
        end = time.monotonic() + self.READ_WAIT_S        # (one limit for the whole request)
        while True:
            reads: list = []
            with self.lock:
                rec = self.run_record(rid)
                m = rec["meas"]
                if analysis == "measured":
                    got = self._as_measured(m, rid, None if outer else reads)
                    if got is not None and m in PR.CHECK and not E.is_generic(got["results"]):
                        got = None                      # (a check kept with no results: answered as the page answers it)
                    if got is not None and m in PR.ANALOGUE_ONLY and not got["results"]:
                        got = None                      # (... and a run of a page only the analyzer plays kept empty)
                    if got is not None and m in PR.ANALOG2 and not got["results"]:
                        got = None                      # (an empty stored result: answered as the page answers it)
                    if got is not None and not reads:
                        out = {"runId": rid, "measurement": m, "created": rec["created"], "results": got["results"],
                               "verdict": got["verdict"], "analysis": "as measured"}
                        eg = self._gain_shown(m, rid, "as measured")
                        if eg is not None:
                            out["extGainShown"] = eg       # (an overlay is drawn with its own gain, never the run's under it)
                        return out
                    if got is None and m in PR.PAGES:
                        # (a record that kept no results: an overlay of it as measured has nothing to draw, and its
                        # recording is read only when asked, never on opening)
                        return {"runId": rid, "measurement": m, "created": rec["created"], "results": None, "verdict": None,
                                "analysis": "as measured", "noResults": True}
                if not reads:
                    settings = self._analysis_settings(m, rid)
                    limits = copy.deepcopy(self.settings["limits"])
                    more = copy.deepcopy(self.settings.get("moreLimits"))     # with the limits, in one read: one set graded
                    sess = self.session
            if not reads:
                break
            if self._at_once():                        # (the window's form: never held on the columns being read)
                held = any(r.state == "held" for r in reads)
                raise ApiError(409, "held_for_measurement" if held else "still_reading",
                               f"Run {rid}'s recording " + ("waits for the measurement to finish before it is read" if held
                                                            else "is being read") + ": ask again once it is.")
            if time.monotonic() >= end:
                raise ApiError(503, "still_reading", f"Run {rid}'s recording is still being read after "
                                                     f"{self.READ_WAIT_S:.0f} s: ask again.")
            for r in reads:                            # (the columns for today's axis, read off the window's path)
                RD.wait(r, max(0.0, end - time.monotonic()))

        def work():
            try:
                raw = sess.raw(rid)
            except Exception as e:
                raise ApiError(500, "analysis_failed", f"Couldn't read {rid}'s recordings: {e}")
            try:
                # (the settings and the limits it is analysed and graded with travel with it: a request that follows a
                # newer read answers that read's analysis with that read's own set, never a mix)
                return E.ANALYSE[m](raw, settings), settings, limits, more
            except Exception as e:
                raise ApiError(500, "analysis_failed", f"Couldn't analyse {rid}: {e}")
        res, used, limits, more = self._read_here(("overlay", rid), json.dumps([settings, limits, more], sort_keys=True, default=str),
                                                  m, rid, "overlay", work, follow=True, sess=sess)
        out = {"runId": rid, "measurement": m, "created": rec["created"], "results": res,
               "verdict": _graded(m, res, limits, more, marginal=((rec.get("recipe") or {}).get("marginal") is not False))}
        if "extGain" in (used.get(m) or {}):
            out["extGainShown"] = float(used[m].get("extGain") or 0.0)     # (the gain this analysis was made with)
        if own_settings:
            out["_settings"] = used                    # (run_csv's: the settings this analysis was made with)
        return out

    def open_run(self, rid: str, settings: str = "page", wait: bool = True) -> dict:
        """Put a run on show. settings "page" (the default): analysed with the page's analysis settings, as they stand.
        "run": the page's analysis settings of its measurement are first put to the run's own (as Put back, Applied,
        does: one step for Undo; a recipe's step set them no longer), so it is shown as it was graded when kept. The
        limits are the project's either way. "run" is refused while a measurement runs or the relock is being measured
        (409 busy). wait: as results() (False: answered at once, what is being read of its recording said)."""
        if settings not in ("page", "run"):
            raise ApiError(400, "bad_request", "settings is page (the page's analysis settings) or run (the run's own).")
        with self.lock:
            rec = self.run_record(rid)
            m = rec["meas"]
            if settings == "run":
                self._no_undo_in_recipe("put to a run's own")
                self._need_idle_analyzer("put a run on show with its own settings")
            if self.frozen is not None and self.frozen["meas"] == m:
                self.frozen = None                     # a run chosen in the film strip is shown in place of a held live view
            if self.live is not None and getattr(self.live, "meas", None) == m:
                # ... and in place of live listening on its page: what is on show is the run chosen, never the live view
                self._stop_live_and_idle(None)
                self._log("live", f"Live stopped: run {rid} put on show")
            self.current[m] = rid
            self._results[m] = None
            self._set_mode(m, "as measured")           # a run put on show starts as it was measured
            self._reads.drop(("analysis", m))          # (the run before's analysis again: no longer wanted)
            self._read_failed.pop(m, None)
            patch: Dict[str, dict] = {}
            if settings == "run":                      # its own analysis settings, as revert(m, "applied") puts them back
                snap = rec.get("settings") or {}
                ch = ST.changes(m, self.settings, snap)
                for c in ch["applied"]:
                    patch.setdefault(c["group"], {})[c["key"]] = snap.get(c["group"], {}).get(c["key"], ST.SCHEMA[c["group"]][c["key"]].default)
                for c in ch["run"]:                    # (a value its record does not hold that it was made with: that one)
                    if c.get("inferred"):
                        patch.setdefault(c["group"], {})[c["key"]] = c["was"]
                # a band edge the run read to at 384 kHz, past what the capture in force reads: clamped as _no_384
                # clamps it, and said, so the run still opens
                edge = (patch.get("dac") or {}).get("bandEdge")
                cap_now = float((self.settings.get("dac") or {}).get("capture") or 192000)
                if "capture" not in (patch.get("dac") or {}) and isinstance(edge, (int, float)) and edge > ST.DAC_READ_SHARE * cap_now + 1e-6:
                    patch["dac"]["bandEdge"] = ST.DAC_READ_SHARE * cap_now
                    self._log("run", f"{rid}'s upper band-edge, {edge / 1000:g} kHz, is past what {cap_now / 1000:g} kHz "
                                     f"capture reads: put at {ST.DAC_READ_SHARE * cap_now / 1000:g} kHz.", run=rid)
            if patch:
                self._quiet_pages = True               # (a page built on present: nothing analysed under the lock)
                try:
                    self.patch_settings(patch)
                finally:
                    self._quiet_pages = False
                if m in PR.PAGES:                      # its own settings: what it shows is what it was measured with
                    self._set_mode(m, "as measured")
            if self._results[m] is None and not (m in PR.PAGES and self._mode_of(m, rid) == "as measured"):
                stored = self._stored_as_read(m, rid) if m not in PR.PAGES else None
                if stored is not None:
                    self._results[m] = stored          # as it was read: analysing it again would give it again
                else:
                    self._reanalyse(m)                 # (docs/api.md, "Opening a run": the paths that still analyse)
            self.view["page"] = m
            self._bump()
        return self.results(m, wait=wait)

    @contextlib.contextmanager
    def _files_still(self):
        """The controller's lock, taken once no archive is being written: a move of a project's files waits for the
        archives taken before it (export_project, export_runs), so each archive is one state of the project. The wait is
        made without the lock, so nothing else waits with it; another project opened meanwhile refuses the move, which
        was asked of the one open then (the program's own arrangement)."""
        asked_of = self.session
        while True:
            with self._exports_cv:
                while self._exports:
                    self._exports_cv.wait()
            self.lock.acquire()
            if not self._exports:                      # an export starts only with the lock held: none can start now
                break
            self.lock.release()
        try:
            if self.session is not asked_of:
                raise ApiError(409, "project_changed", "Another project was opened while this waited for an archive "
                                                       "being written: nothing was done. Send it again if it is meant "
                                                       "for the project open now.")
            yield
        finally:
            self.lock.release()

    @contextlib.contextmanager
    def _exporting(self):
        """An archive being written: the moves of the project's files (_files_still) wait until it ends. Entered with
        the lock held."""
        with self._exports_cv:
            self._exports += 1
        try:
            yield
        finally:
            with self._exports_cv:
                self._exports -= 1
                self._exports_cv.notify_all()

    def delete_run(self, rid: str) -> dict:
        with self._files_still():
            sess = self._need_project("delete a run")
            try:
                rec = sess.run_record(rid)
                sess.delete_run(rid)
            except KeyError:
                raise ApiError(404, "no_such_run", f"No run {rid} in this project.")
            self._log("run", f"{rid} ({ST.TITLES[rec['meas']]}) moved to the trash", run=rid)
            self._reads.drop_run(rid)                  # (its reads: nothing of them shown, listed or kept)
            m = rec["meas"]
            if self.current[m] == rid:
                left = [r["id"] for r in self.session.runs if r["meas"] == m]
                self.current[m] = left[-1] if left else None
                self._results[m] = None
                self._set_mode(m, "as measured")       # (what the page shows moved: shown as measured)
            for k in self.overlays:
                self.overlays[k] = [x for x in self.overlays[k] if x != rid]
            self._bump()
            return {"deleted": rid, "trash": True}

    def restore_run(self, rid: str) -> dict:
        with self._files_still():
            sess = self._need_project("restore a run")
            try:
                info = sess.restore_run(rid)
            except KeyError:
                raise ApiError(404, "not_in_trash", f"{rid} isn't in the trash.")
            if not self.current[info["meas"]]:
                self.current[info["meas"]] = rid
                self._results[info["meas"]] = None
                self._set_mode(info["meas"], "as measured")
            self._log("run", f"{rid} ({ST.TITLES[info['meas']]}) restored from the trash", run=rid)
            self._bump()
            return info

    def empty_trash(self) -> dict:
        with self._files_still():
            sess = self._need_project("empty the trash")
            n = sess.empty_trash()
            if n:
                self._log("run", f"The trash emptied: {n} run{'' if n == 1 else 's'} deleted for good")
            self._bump()
            return {"deleted": n}

    # -- reference curves: LTspice AC exports, drawn on Frequency response ------------------------------------------------
    def import_ltspice(self, path: Optional[str] = None, text: Optional[str] = None, name: Optional[str] = None,
                       traces: Optional[List[str]] = None, f0: Optional[float] = None, cycles: Optional[int] = None) -> dict:
        """A simulation from LTspice: an AC analysis (the text export or the .raw file) as curves for Frequency response,
        or a transient (.raw or text) read for its harmonics and THD, for Level & distortion. traces: the ones to take
        from a .raw (V(out), or the first voltages, unless named); f0, cycles: a transient's fundamental and how many of
        its last cycles to analyse (found, and the second half's, unless given)."""
        from . import ltspice
        if path:
            p = Path(str(path)).expanduser()
            try:
                if p.stat().st_size > 400_000_000:
                    raise ApiError(400, "too_big", "That file is too big to read.")
                raw = p.read_bytes()
            except OSError as e:
                raise ApiError(400, "bad_file", f"Couldn't read {p}: {e}")
            source = p.name
        elif text is not None:
            raw, source = str(text).encode("utf-8"), "pasted text"
        else:
            raise ApiError(400, "bad_request", "Give a path to an LTspice export or .raw file, or an export's text.")
        if traces is not None and (not isinstance(traces, list) or not traces):
            raise ApiError(400, "bad_request", "traces is a list of trace names, like [\"V(out)\"].")
        try:
            f0 = None if f0 is None else float(f0)
            cycles = None if cycles is None else int(cycles)
        except (TypeError, ValueError):
            raise ApiError(400, "bad_request", "f0 is a frequency in Hz and cycles a whole number.")
        if (f0 is not None and not 0 < f0 < 1e9) or (cycles is not None and not 1 <= cycles <= 4096):
            raise ApiError(400, "bad_request", "f0 is above 0 Hz; cycles is 1 to 4096.")
        try:
            got = ltspice.load(raw, traces, f0, cycles, {"H5": 5, "H10": 10}.get(self.settings["thd"].get("harm"), 20))   # as L&D counts them
        except ltspice.LtspiceError as e:
            raise ApiError(400, "not_ltspice", f"Couldn't read it as an LTspice AC analysis or transient: {e}")
        found = got["traces"]
        with self.lock:
            sess = self._need_project("import a simulation")
            info = sess.add_reference((name or (Path(source).stem if path else "LTspice")).strip()[:80] or "LTspice", source, found, got["kind"])
            what = "a transient" if got["kind"] == "tran" else "an AC analysis"
            self._log("project", f"Imported {source} from LTspice, {what}: {len(found)} trace{'' if len(found) == 1 else 's'}"
                                 + (f", THD {found[0]['thd']:.1f} dB at {found[0]['f0']:g} Hz" if got["kind"] == "tran" else ""))
            self._bump()
            return dict(info, available=got["available"])

    def reference(self, rid: str) -> dict:
        with self.lock:
            sess = self._need_project("look at a simulation")
            try:
                return sess.reference(rid)
            except KeyError:
                raise ApiError(404, "no_reference", f"No reference {rid} in this project.")

    def update_reference(self, rid: str, shown=None, name=None) -> dict:
        fields = {}
        if shown is not None:
            fields["shown"] = bool(shown)
        if name is not None and str(name).strip():
            fields["name"] = str(name).strip()[:80]
        with self.lock:
            sess = self._need_project("change a simulation")
            try:
                info = sess.update_reference(rid, **fields)
            except KeyError:
                raise ApiError(404, "no_reference", f"No reference {rid} in this project.")
            self._bump()
            return info

    def delete_reference(self, rid: str) -> dict:
        with self.lock:
            sess = self._need_project("delete a simulation")
            try:
                sess.delete_reference(rid)
            except KeyError:
                raise ApiError(404, "no_reference", f"No reference {rid} in this project.")
            self._bump()
            return {"deleted": rid}

    @staticmethod
    def _weighting_points(points) -> list:
        """A weighting curve's points, checked and sorted: [[Hz, dB], ...], 2 to 2000 of them, all finite (points at or
        below 0 Hz are left out), 1 Hz to 200 kHz, gains within ±120 dB, one gain per frequency. Whatever route the curve comes by (PUT /weighting, a setup, a template, a project file)
        it passes this; ApiError 400 bad_curve otherwise."""
        try:
            if not isinstance(points, list) or not all(isinstance(q, (list, tuple)) for q in points):
                raise TypeError
            pts = sorted([float(f), float(db)] for f, db in points if float(f) > 0)
        except (TypeError, ValueError):
            raise ApiError(400, "bad_curve", "points is a list of [Hz, dB].")
        if len(pts) < 2 or len(pts) > 2000 or not all(math.isfinite(v) for p in pts for v in p):
            raise ApiError(400, "bad_curve", "A weighting curve needs 2 to 2000 points, [Hz, dB], all finite.")
        # what a file read wrongly gives (an index column taken for Hz, Hz taken for dB)
        # is refused here rather than analysed: a gain of 20000 dB overflowed every reading made through the curve
        for f, db in pts:
            if not 1.0 <= f <= 200000.0:
                raise ApiError(400, "bad_curve", f"A weighting curve's frequencies are 1 Hz to 200 kHz: the point at {f:g} Hz is outside them.")
            if abs(db) > 120.0:
                raise ApiError(400, "bad_curve", f"A weighting curve's gains are within ±120 dB: {db:g} dB at {f:g} Hz is outside them "
                                                 "(is the file two columns, Hz then dB?).")
        for a, b in zip(pts, pts[1:]):
            if a[0] == b[0] and a[1] != b[1]:
                raise ApiError(400, "bad_curve", f"The curve gives two gains at {a[0]:g} Hz ({a[1]:g} and {b[1]:g} dB): "
                                                 "one point per frequency (write a step as two points a little apart).")
        return pts

    @staticmethod
    def _fr_curve_points(points) -> list:
        """A correction curve's points, checked and sorted: [[Hz, dB] or [Hz, dB, degrees], ...], 2 to 5000 of them, all
        finite, phase for every point or for none. ApiError 400 bad_curve otherwise, whatever the route."""
        try:
            if not isinstance(points, list) or not all(isinstance(q, (list, tuple)) for q in points):
                raise TypeError
            pts = sorted([float(v) for v in q[:3]] for q in points if float(q[0]) > 0)
        except (TypeError, ValueError, IndexError):
            raise ApiError(400, "bad_curve", "points is a list of [Hz, dB] or [Hz, dB, degrees].")
        if len(pts) < 2 or len(pts) > 5000 or any(len(q) < 2 for q in pts) or not all(math.isfinite(v) for q in pts for v in q):
            raise ApiError(400, "bad_curve", "A correction curve needs 2 to 5000 points, [Hz, dB] or [Hz, dB, degrees], all finite.")
        if not all(len(q) > 2 for q in pts):
            pts = [q[:2] for q in pts]             # phase for every point, or for none
        return pts

    @staticmethod
    def _fr_cal_ok(cal) -> bool:
        """Whether a stored loopback calibration (frCorrection.cal, as set_fr_calibration makes one) is one the analysis can
        take: f, 3 or more finite frequencies above 0 Hz, rising; L and R each absent or {gain, phase}, as many finite
        values as f; the sample rate a number."""
        def finite(xs, n=None):
            return (isinstance(xs, list) and (n is None or len(xs) == n)
                    and all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) for x in xs))
        if not isinstance(cal, dict):
            return False
        f = cal.get("f")
        if not finite(f) or len(f) < 3 or f[0] <= 0 or any(b <= a for a, b in zip(f, f[1:])):
            return False
        for c in "LR":
            ch = cal.get(c)
            if ch is None:
                continue
            if not isinstance(ch, dict) or not finite(ch.get("gain"), len(f)) or not finite(ch.get("phase"), len(f)):
                return False
        rate = cal.get("rate")
        return rate is None or (isinstance(rate, (int, float)) and not isinstance(rate, bool) and math.isfinite(rate))

    @classmethod
    def _checked_extras(cls, src: dict) -> tuple:
        """What rides beside the settings (userWeighting, frCorrection, moreLimits) in a setup, a template or a project
        file, each passed through the same checks as PUT /weighting, PUT /fr/curve and the limit routes: ({key: value
        checked}, [what was refused and why]). A key src doesn't carry as a dict is left out of the first, so the caller
        keeps what it has; one it carries as anything but a dict or null is refused, and said, with the rest."""
        out, refused = {}, []
        uw = src.get("userWeighting")
        if isinstance(uw, dict):
            try:
                out["userWeighting"] = {"name": (str(uw.get("name") or "User").strip() or "User")[:60],
                                        "points": cls._weighting_points(uw.get("points"))}
            except ApiError as e:
                refused.append(f"userWeighting: {e.message}")
        elif uw is not None:                           # null is no curve; anything else not an object is refused and said
            refused.append("userWeighting: {name?, points: [[Hz, dB], ...]}.")
        fc = src.get("frCorrection")
        if isinstance(fc, dict):
            new, ok = {}, True
            if fc.get("cal") is not None:
                if cls._fr_cal_ok(fc["cal"]):
                    new["cal"] = copy.deepcopy(fc["cal"])
                else:
                    ok = False
                    refused.append("frCorrection.cal: not a loopback calibration this app can take (f, 3 or more rising "
                                   "frequencies; L and R each {gain, phase} at those frequencies, all finite)")
            cv = fc.get("curve")
            if cv is not None:
                try:
                    if not isinstance(cv, dict):
                        raise ApiError(400, "bad_curve", "{name?, points: [[Hz, dB] or [Hz, dB, degrees], ...]}.")
                    new["curve"] = {"name": (str(cv.get("name") or "Curve").strip() or "Curve")[:60],
                                    "points": cls._fr_curve_points(cv.get("points"))}
                except ApiError as e:
                    ok = False
                    refused.append(f"frCorrection.curve: {e.message}")
            if ok:
                out["frCorrection"] = new
        elif fc is not None:
            refused.append("frCorrection: {cal?, curve?}.")
        ml = src.get("moreLimits")
        if isinstance(ml, dict):
            # each limit and each limit curve on its own: one that fails its check is left out and named, the others
            # stand (dropping them all would let runs pass that they fail)
            rules, curves = ml.get("rules") or [], ml.get("curves") or {}
            if isinstance(rules, list) and isinstance(curves, dict):
                kept = {"rules": [], "curves": {}}
                for i, r in enumerate(rules):
                    if i >= LM.MAX_RULES:
                        refused.append(f"limits on readings: limits {LM.MAX_RULES + 1} to {len(rules)}: at most {LM.MAX_RULES} are kept")
                        break
                    try:
                        kept["rules"] += LM.check_rules([r])
                    except LM.LimitError as e:
                        why = str(e)
                        if why.startswith("Limit 1"):  # checked alone, it is the first: named by its place in the list
                            why = f"Limit {i + 1}" + why[len("Limit 1"):]
                        refused.append(f"limits on readings: {why}")
                for k, v in curves.items():
                    try:
                        kept["curves"][k] = LM.check_curve(k, v)
                    except LM.LimitError as e:
                        refused.append(f"limits on readings: the limit curve of {ST.TITLES.get(k, k)}: {e}")
                out["moreLimits"] = kept
            else:
                refused.append("limits on readings: {rules: [...], curves: {fr?, tvf?}}")
        elif ml is not None:
            refused.append("limits on readings: {rules: [...], curves: {fr?, tvf?}}")
        return out, refused

    @staticmethod
    def _curve_file_points(text: str, counts: tuple, what: str) -> list:
        """The points of a curve file of `counts` columns (Hz first): double quotes round cells are taken out, then lines
        starting #, ;, * and headings (a quoted note such as a calibration file's first line among them) are skipped; a
        file written with decimal commas is read as such (textnums); a line written with the other decimal mark where
        textnums.mixed can tell, or with another count of numbers, is 400 bad_curve. A decimal comma that keeps a
        comma-separated line's count of fields can't be told from a separator and is read as one. A line led by a number
        with words besides its numbers and units (TN.plain: '48 kHz 24 bit', '1 kHz = 0 dB', '20 -50.5 (lower limit)')
        may be a title or a point with a note, which can't be told apart: 400 bad_curve wherever it stands, naming the
        line (skipped, a first point with a note went without a word; read, a title became a point); a note after #
        on a point's line is passed over. A frequency written with kHz or k is read in Hz."""
        from . import textnums as TN
        why = TN.quoted_comma(text.splitlines())      # before the quotes go: a comma inside a quoted cell is no separator
        if why:
            raise ApiError(400, "bad_curve", why)
        rows = [(n, TN.unquote(ln)) for n, ln in enumerate(text.splitlines(), 1)]
        rows = [(n, ln) for n, ln in rows if not ln.lstrip().startswith(("#", ";", "*")) and TN.is_data(ln)]
        rows = [(n, ln.split("#", 1)[0]) for n, ln in rows]     # a note after # on a point's line is passed over
        for n, ln in rows:                            # a title's numbers are no point: '48 kHz 24 bit' read 48 Hz, +24 dB
            if not TN.plain(ln):
                raise ApiError(400, "bad_curve", TN.wordy(n, what))
        dc = TN.decimal_comma([ln for _, ln in rows])
        why = TN.mixed(rows, dc)
        if why:
            raise ApiError(400, "bad_curve", why)
        points = []
        for n, ln in rows:
            nums = TN.numbers_scaled(ln, dc)
            if not nums:
                continue
            if len(nums) not in counts:
                raise ApiError(400, "bad_curve", TN.too_many(n, len(nums), what))
            points.append(nums)
        return points

    def set_user_weighting(self, name: str = "", points=None, path: Optional[str] = None) -> dict:
        """The project's own weighting curve: [[Hz, dB], ...], or a text file of two columns (Hz, dB; headings and
        lines starting #, ;, * and headings skipped, quotes round cells taken out; decimal commas read as such). None clears it."""
        if path:
            p = Path(str(path)).expanduser()
            try:
                text = p.read_text(encoding="utf-8", errors="replace")
            except OSError as e:
                raise ApiError(400, "bad_file", f"Couldn't read {p}: {e}")
            points = self._curve_file_points(text, (2,), "Hz and dB")
            name = name or p.stem
        with self.lock:
            self._need_project("set a weighting curve")
            if points is None:
                self.settings.pop("userWeighting", None)
            else:
                pts = self._weighting_points(points)
                self.settings["userWeighting"] = {"name": (str(name or "User").strip() or "User")[:60], "points": pts}
            for m in self._on_the_user_curve():
                self._work_out_again(m)
            self._save_settings()
            self._bump()
            return {"userWeighting": self.settings.get("userWeighting")}

    def _on_the_user_curve(self) -> List[str]:
        """(the lock held) The measurements whose run on show is analysed with the project's weighting curve: Weighting
        User, or With the user curve On over a standard one (engine.weighting_of), as the run is analysed again (its
        own settings where the weighting is the run's, as in Readings over time)."""
        out = []
        for m in ST.MEASUREMENTS:
            rid = self.current.get(m)
            if not rid or "weight" not in ST.SCHEMA.get(m, {}) or m not in E.ANALYSE:
                continue
            try:
                g = self._analysis_settings(m, rid).get(m) or {}
            except Exception:                          # noqa: BLE001  a run that can't be read: analysed again, to say so
                out.append(m)
                continue
            if g.get("weight") == "User" or g.get("weightUser") == "On":
                out.append(m)
        return out

    # -- a loudspeaker's impedance, for the response an output impedance gives into it ----------------------------------------
    def speaker(self) -> dict:
        with self.lock:
            sp = self.settings.get("speaker")
            return {"speaker": copy.deepcopy(sp) if sp else None}

    def set_speaker(self, points=None, name: Optional[str] = None, path: Optional[str] = None, run: Optional[str] = None) -> dict:
        """The project's own loudspeaker impedance: points [[Hz, ohms, degrees], ...], a ZMA-style text file (path), or an
        Impedance run of this project (run); none of them: removed. Output impedance then predicts the response into it
        (zout.spk "Imported")."""
        from . import speaker as SPK
        if path:
            p = Path(path).expanduser()
            try:
                if p.stat().st_size > 5_000_000:
                    raise ApiError(400, "bad_file", f"{p.name} is too big to be an impedance curve.")
                points = SPK.parse_text(p.read_text(encoding="utf-8", errors="replace"))
            except OSError as e:
                raise ApiError(400, "bad_file", f"Couldn't read {p}: {e}")
            name = name or p.stem
        with self.lock:
            self._need_project("set a loudspeaker")
            if run:
                rec = self.run_record(str(run))
                if rec["meas"] != "imp":
                    raise ApiError(400, "wrong_measurement", f"Run {run} isn't an Impedance run.")
                gr = rec["results"]["graph"]
                points = [[f, m, ph] for f, m, ph in zip(gr["f"], gr["mag"], gr["phase"]) if m]
                name = name or (rec.get("name") or (rec["settings"]["session"].get("device") or "").strip() or f"Impedance run {run}")
            if points is None:
                self.settings.pop("speaker", None)
            else:
                try:
                    self.settings["speaker"] = {"name": (str(name or "Loudspeaker").strip() or "Loudspeaker")[:60], "points": SPK.check_points(points)}
                except ValueError as e:
                    raise ApiError(400, "bad_curve", str(e))
                # (a curve imported is the one used: chosen here, with the rest, never by a second change that would
                # analyse the run on show again; as measured it stays so until "Analyse again now")
                self.settings.setdefault("zout", {})["spk"] = "Imported"
            rid = self.current["zout"]
            if rid:
                # a run on show as measured stays so, nothing of its recording read, the change said beside it, until
                # "Analyse again now" (as a setup's response correction); one analysed again is worked out again with it
                self._work_out_again("zout", "speaker", quiet=self._mode_of("zout", rid) != "analysed again")
            self._save_settings()
            self._bump()
            return self.speaker()

    # -- the bench's parts: loads with their ratings, dividers with what they take -------------------------------------------
    def parts(self) -> dict:
        """{"loads": [{name, ohms, watts}], "dividers": [{name, db, maxV}]}: kept with the app, for every project."""
        with self.lock:
            return self.store.parts()

    def set_parts(self, parts: dict) -> dict:
        """Replace the parts list. A load: {name?, ohms, watts (0: not known)}; a divider: {name?, db (negative: it divides),
        maxV (volts RMS at its input, 0: not known)}."""
        if not isinstance(parts, dict):
            raise ApiError(400, "bad_parts", "{loads: [...], dividers: [...]}.")

        def num(v, what, lo, hi):
            try:
                x = float(v)
            except (TypeError, ValueError):
                raise ApiError(400, "bad_parts", f"{what}: {v!r} isn't a number.")
            if not math.isfinite(x) or not lo <= x <= hi:
                raise ApiError(400, "bad_parts", f"{what}: {x:g} is outside {lo:g} to {hi:g}.")
            return x
        loads, divs = [], []
        for i, p in enumerate(parts.get("loads") or []):
            if not isinstance(p, dict):
                raise ApiError(400, "bad_parts", f"Load {i + 1}: {{name?, ohms, watts}}.")
            ohms, watts = num(p.get("ohms"), f"Load {i + 1}, ohms", 0.01, 1e6), num(p.get("watts") or 0, f"Load {i + 1}, watts", 0, 10000)
            loads.append({"name": (str(p.get("name") or "").strip() or f"{ohms:g} Ω" + (f", {watts:g} W" if watts else ""))[:60], "ohms": ohms, "watts": watts})
        for i, p in enumerate(parts.get("dividers") or []):
            if not isinstance(p, dict):
                raise ApiError(400, "bad_parts", f"Divider {i + 1}: {{name?, db, maxV}}.")
            db, mv = num(p.get("db"), f"Divider {i + 1}, dB", -60, 60), num(p.get("maxV") or 0, f"Divider {i + 1}, volts", 0, 5000)
            divs.append({"name": (str(p.get("name") or "").strip() or f"{db:g} dB" + (f", {mv:g} V" if mv else ""))[:60], "db": db, "maxV": mv})
        if len(loads) > 100 or len(divs) > 100:
            raise ApiError(400, "bad_parts", "At most a hundred of each.")
        with self.lock:
            self.store.save_parts({"loads": loads, "dividers": divs})
            self._bump()
            return self.store.parts()

    def _rating_for(self, ohms: float) -> float:
        """The power rating the parts list gives a load of this many ohms: the least, where several match; 0 when none does."""
        w = [float(p.get("watts") or 0) for p in self.store.parts()["loads"] if abs(float(p.get("ohms") or 0) - ohms) <= 1e-6 * max(ohms, 1) and p.get("watts")]
        return min(w) if w else 0.0

    def _step_load_rating(self, ohms: float, start: Optional[dict], since: Optional[Dict[float, float]] = None) -> float:
        """The power rating of a load a recipe's step connects: a load's rating belongs to the load, so the one the Project
        page named with its rating when the run began (`start`: the session as it stood then) keeps that rating whenever a
        step connects that value again, besides what the parts list gives a load of this many ohms, and a load the page gave
        a rating as a step took it off (`since`: Job.load_ratings, a rating typed by hand during the run among them) takes
        that one too. The smallest of those given, never above any (0 when none is): a rating lowered during the run
        stands, one raised doesn't loosen the one the run began with, and one cleared leaves the others."""
        same = lambda was: was > 0 and abs(was - ohms) <= 1e-6 * max(ohms, 1)
        given = [w for w in (self._rating_for(ohms),) if w > 0]
        if start and start.get("dut") == "device":
            was, typed = float(start.get("load") or 0.0), float(start.get("loadWatts") or 0.0)
            if typed > 0 and same(was):
                given.append(typed)
        given += [w for was, w in (since or {}).items() if w > 0 and same(was)]
        return min(given) if given else 0.0

    def _keep_load_rating(self, job: Job) -> None:
        """Note the rating the Project page gives the load it names (lock held), as a recipe's step takes that load off:
        what a step connecting it again takes (_step_load_rating), so a rating typed by hand during the run isn't lost."""
        s = self.settings["session"]
        load = float(s.get("load") or 0.0)
        if s.get("dut") == "device" and load > 0:
            job.load_ratings[load] = float(s.get("loadWatts") or 0.0)

    # -- limits on any reading, and limit curves ----------------------------------------------------------------------------
    def more_limits(self) -> dict:
        """The project's limits beyond each measurement's own: {"rules": [{meas, reading, channel, min, max, margin}],
        "curves": {fr|tvf: {name, points: [[Hz, lowest, highest]]}}}."""
        with self.lock:
            ml = self.settings.get("moreLimits") or {}
            return {"rules": copy.deepcopy(ml.get("rules") or []), "curves": copy.deepcopy(ml.get("curves") or {})}

    def _restamp_limits(self, was: Optional[dict], now: Optional[dict], skip: Optional[dict] = None) -> None:
        """Raise the stamp of each measurement on show whose verdict the change of limits on readings or limit curves
        (moreLimits, `was` to `now`) can change: GET /results grades with them, so a script that follows the stamps
        fetches it again. `skip`: stamps as they stood before something that may have raised them already."""
        def key(ml, m):
            ml = ml or {}
            rules, curve = ml.get("rules") or [], (ml.get("curves") or {}).get(m)
            return (bool(rules) or bool(curve), [r for r in rules if r.get("meas") == m], curve)
        for m in ST.MEASUREMENTS:
            if self.current.get(m) and key(was, m) != key(now, m) and (skip is None or self._stamps.get(m) == skip.get(m)):
                self._stamps[m] = self._stamps.get(m, 0) + 1

    def _set_more_limits(self, rules=None, curves=None) -> dict:
        was = copy.deepcopy(self.settings.get("moreLimits"))
        ml = self.more_limits()
        if rules is not None:
            ml["rules"] = rules
        if curves is not None:
            ml["curves"] = curves
        new = dict(self.settings)
        if ml["rules"] or ml["curves"]:
            new["moreLimits"] = ml
        else:
            new.pop("moreLimits", None)
        # saved first (0.31.0): a change the project file can't take is no change, the stamps not raised (_saved_first)
        self._saved_first(self.settings, new)
        self.settings = new
        self._restamp_limits(was, self.settings.get("moreLimits"))
        self._bump()
        return self.more_limits()

    def set_limit_rules(self, rules) -> dict:
        """Replace the limits on readings: a list of {meas, reading, channel? (LR, L, R), min?, max?, margin?}. A reading
        is named as the readings table names it; min and max are in its own unit."""
        with self.lock:
            self._need_project("set limits")
            try:
                return self._set_more_limits(rules=LM.check_rules(rules, kept=(self.settings.get("moreLimits") or {}).get("rules") or []))
            except LM.LimitError as e:
                raise ApiError(400, "bad_limit", str(e))

    def edit_limit_rule(self, edit: Any) -> dict:
        """One limit on a reading added, changed or removed, as the list stands now (limits.apply_edit): {rule} adds it;
        {index, was, rule} changes the rule that was `was` (rule null: removes it); `project`, the project's path the edit
        was made in, refused (409 project_changed) where another is open now. An edit made against a rule changed or
        removed meanwhile is refused (409 limit_changed) and nothing changes: two quick edits never lose the first."""
        with self.lock:
            sess = self._need_project("set limits")
            # (an edit naming the project it was made in, refused where another is open: never made to that one)
            if isinstance(edit, dict) and edit.get("project") is not None and str(edit["project"]) != str(sess.path):
                raise ApiError(409, "project_changed", "This limit was edited in another project than the one open now: "
                                                       "the edit was not made. The limits shown are this project's.")
            kept = (self.settings.get("moreLimits") or {}).get("rules") or []
            try:
                rules = LM.apply_edit(kept, edit)
            except LM.LimitError as e:
                code = "limit_changed" if isinstance(edit, dict) and isinstance(edit.get("was"), dict) and "meanwhile" in str(e) else "bad_limit"
                raise ApiError(409 if code == "limit_changed" else 400, code, str(e))
            try:
                return self._set_more_limits(rules=LM.check_rules(rules, kept=kept))
            except LM.LimitError as e:
                raise ApiError(400, "bad_limit", str(e))

    def set_limit_curve(self, m: str, curve: Optional[dict] = None, path: Optional[str] = None) -> dict:
        """Set (or, with neither, remove) the limit curve of the frequency response or the frequency sweep. curve:
        {name?, points: [[Hz, lowest, highest], ...]}; path: a text file of such lines instead."""
        if path:
            p = Path(path).expanduser()
            try:
                if p.stat().st_size > 2_000_000:
                    raise ApiError(400, "bad_file", f"{p.name} is too big to be a limit curve.")
                pts = LM.parse_curve_text(p.read_text(encoding="utf-8", errors="replace"))
            except LM.LimitError as e:
                raise ApiError(400, "bad_limit", str(e))
            except OSError as e:
                raise ApiError(400, "bad_file", f"Couldn't read {p}: {e}")
            curve = {"name": (curve or {}).get("name") or p.stem, "points": pts}
        with self.lock:
            self._need_project("set a limit curve")
            if m not in LM.CURVED:
                raise ApiError(400, "bad_limit", "A limit curve belongs to the frequency response (fr) or the frequency sweep (tvf).")
            curves = self.more_limits()["curves"]
            if curve is None:
                curves.pop(m, None)
            else:
                try:
                    curves[m] = LM.check_curve(m, curve)
                except LM.LimitError as e:
                    raise ApiError(400, "bad_limit", str(e))
            return self._set_more_limits(curves=curves)

    # -- the frequency response's stored calibration and correction curve -----------------------------------------------------
    def fr_correction(self) -> dict:
        """What is stored: {cal: {runId, created, rate, wiring, points} or None, curve: {name, points: n, from, to} or None}."""
        with self.lock:
            fc = self.settings.get("frCorrection") or {}
            cal, cv = fc.get("cal"), fc.get("curve")
            return {"cal": None if not cal else {"runId": cal.get("runId"), "created": cal.get("created"), "rate": cal.get("rate"),
                                                 "wiring": cal.get("wiring"), "target": cal.get("target"), "inputRange": cal.get("inputRange"), "points": len(cal["f"]),
                                                 "channels": [c for c in "LR" if cal.get(c)]},
                    "curve": None if not cv else {"name": cv["name"], "points": len(cv["points"]), "from": cv["points"][0][0],
                                                  "to": cv["points"][-1][0], "phase": all(len(q) > 2 for q in cv["points"])}}

    def _fr_changed(self) -> dict:
        for m in ("fr", "tvf", "tvl"):                 # the stepped sweeps take the stored calibration out too (D10)
            if self.current[m]:
                self._work_out_again(m, "frCorrection")
        self._save_settings()
        self._bump()
        return self.fr_correction()

    def set_fr_calibration(self, rid: Optional[str] = None) -> dict:
        """Store a Frequency response run (the one on show unless named) as the loopback calibration: its response
        against the generator, both channels, with no calibration, correction or reference applied."""
        with self.lock:
            self._need_project("store a calibration")
            rid = rid or self.current["fr"]
            if not rid:
                raise ApiError(409, "no_run", "No Frequency response run to store: measure the path without the device first.")
            rec = self.run_record(rid)
            if rec["meas"] != "fr":
                raise ApiError(400, "wrong_measurement", f"Run {rid} isn't a Frequency response run.")
            snap = copy.deepcopy(rec["settings"])
            # the path as it is, flat: a run read against RIAA would otherwise store the inverse curve as the path's
            snap["fr"].update(norm="Absolute", ref="Generator", loop="Off", delay="Removed", smooth="24", target="Flat")
            for k in ("cal", "corr"):
                snap["fr"][k] = "Off"
            snap.pop("frCorrection", None)
            try:
                raw = self.session.raw(rid)
                res = E.ANALYSE["fr"](raw, snap)
            except Exception as e:
                raise ApiError(500, "analysis_failed", f"Couldn't analyse {rid}: {e}")
            cal = {"runId": rid, "created": rec.get("created"), "rate": res["fs"], "wiring": _wiring_of(rec["settings"]), "f": None,
                   "target": "Flat", "inputRange": raw.meta.get("input_range"), "outWiring": ST.wiring(rec["settings"]["path"])["out"],
                   "inWiring": ST.wiring(rec["settings"]["path"])["in"]}
            for c in res["channelsPlayed"]:
                g = res["graph"][c]
                if cal["f"] is None:
                    cal["f"] = g["f"]
                if len(g["f"]) == len(cal["f"]):
                    cal[c] = {"gain": g["gain"], "phase": g["phase"]}
            if not cal["f"] or len(cal["f"]) < 3:
                raise ApiError(400, "bad_calibration", f"Run {rid} holds too little to calibrate from.")
            self.settings.setdefault("frCorrection", {})["cal"] = cal
            self._log("project", f"Frequency response calibration stored from {rid}")
            return self._fr_changed()

    def clear_fr_calibration(self) -> dict:
        with self.lock:
            self._need_project("forget a calibration")
            (self.settings.get("frCorrection") or {}).pop("cal", None)
            return self._fr_changed()

    def set_fr_curve(self, name: str = "", points=None, path: Optional[str] = None) -> dict:
        """The project's correction curve: [[Hz, dB] or [Hz, dB, degrees], ...], or a text file of two or three columns
        (lines starting #, ;, * and headings skipped, quotes round cells taken out; decimal commas read as such). None clears it."""
        if path:
            p = Path(str(path)).expanduser()
            try:
                text = p.read_text(encoding="utf-8", errors="replace")
            except OSError as e:
                raise ApiError(400, "bad_file", f"Couldn't read {p}: {e}")
            points = self._curve_file_points(text, (2, 3), "Hz and dB (and degrees)")
            name = name or p.stem
        with self.lock:
            self._need_project("set a correction curve")
            if points is None:
                (self.settings.get("frCorrection") or {}).pop("curve", None)
                return self._fr_changed()
            pts = self._fr_curve_points(points)
            self.settings.setdefault("frCorrection", {})["curve"] = {"name": (str(name or "Curve").strip() or "Curve")[:60], "points": pts}
            self._log("project", f"Correction curve {name or 'Curve'}: {len(pts)} points")
            return self._fr_changed()

    def set_generator_reference(self, dbv: Optional[float] = None, rid: Optional[str] = None, meas: str = "thd") -> dict:
        """The generator reference (0 dBrG): a level in dBV, or the generator level a run used (its own level, or the
        one its probe found when the level was set at the output); the run on show of `meas` unless named."""
        with self.lock:
            self._need_project("set the generator reference")
            if dbv is None:
                rid = rid or self.current.get(meas)
                if not rid:
                    raise ApiError(409, "nothing_on_show", "No run to take the generator level from: run the measurement first.")
                res = self.run_record(rid)["results"]
                d = res.get("drive") or {}
                dbv = d.get("generatorDbv")
                if dbv is None:
                    dbv = (res.get("tone") or {}).get("dbv")
                if dbv is None:
                    dbv = res.get("level")
                if dbv is None:
                    raise ApiError(409, "no_level", f"Run {rid} has no single generator level to take.")
            try:
                self.patch_settings({"path": {"genRef": float(dbv)}})
            except (TypeError, ValueError):
                raise ApiError(400, "bad_level", "dbv is a number.")
            return {"genRef": self.settings["path"]["genRef"], "from": rid}

    def set_run_name(self, rid: str, name) -> dict:
        """A run's own name beside its number: 60 characters at most, one line; empty removes it."""
        text = " ".join(str(name or "").split())[:60]
        with self.lock:
            self._need_project("name a run")
            try:
                self.session.update_run(rid, name=text)
            except KeyError:
                raise ApiError(404, "no_such_run", f"No run {rid} in this project.")
            self._bump()
            return {"id": rid, "name": text}

    # -- presets: a measurement's settings under a name, kept with the app (not with a project) ------------------------
    def presets(self, m: Optional[str] = None):
        """Every measurement's saved setups, {measurement: [{name, made, settings, limit, retired?}]}, or one measurement's
        list. `retired`: the keys of its settings the program took out since, or holding a choice it took out (applying it
        leaves them out, and says so)."""
        if m is not None and m not in ST.MEASUREMENTS:
            raise ApiError(404, "bad_measurement", f"No measurement {m!r}.")

        def one(x, n, p):
            q = dict(p, name=n)
            st = p.get("settings") if isinstance(p, dict) else None
            gone = sorted(k for k, v in st.items() if (x, k) in ST.RETIRED_KEYS or ST.retired_choice(x, k, v)) if isinstance(st, dict) else []
            if gone:
                q["retired"] = gone
            return q
        with self.lock:
            saved = self.store.presets()
            out = {x: [one(x, n, p) for n, p in sorted((saved.get(x) or {}).items(), key=lambda kv: kv[0].lower())]
                   for x in ST.MEASUREMENTS}
            return out[m] if m is not None else out

    def save_preset(self, m: str, name, settings: Optional[dict] = None, limit=None) -> dict:
        """Keep `m`'s settings under a name (replacing one of that name): the ones in force, or the ones given (checked
        as a change to the ones in force would be; they aren't applied)."""
        if m not in ST.MEASUREMENTS or m not in ST.SCHEMA:
            raise ApiError(404, "bad_measurement", f"No measurement {m!r}.")
        name = " ".join(str(name or "").split())[:60]
        if not name:
            raise ApiError(400, "bad_request", "A preset needs a name.")
        with self.lock:
            src = self.settings
            if settings is not None:
                if not isinstance(settings, dict):
                    raise ApiError(400, "bad_request", "settings is an object of this measurement's settings.")
                patch = {m: settings}
                if limit is not None and m in ST.SCHEMA["limits"]:
                    patch["limits"] = {m: limit}
                try:
                    src = self._vp(self.settings, patch)
                except ST.SettingsError as e:
                    raise ApiError(400, "bad_settings", str(e))
            saved = self.store.presets()
            many = saved.setdefault(m, {})
            if name not in many and len(many) >= 40:
                raise ApiError(409, "too_many", f"{ST.TITLES[m]} has 40 presets already: delete one first.")
            many[name] = {"made": _now(), "settings": {k: copy.deepcopy(src[m][k]) for k in ST.SCHEMA[m] if k in src[m]},
                          "limit": src["limits"].get(m) if m in ST.SCHEMA["limits"] else None}
            self.store.save_presets(saved)
            self._bump()
            return {"measurement": m, "presets": self.presets(m)}

    def apply_preset(self, m: str, name: str) -> dict:
        """Put a saved setup's settings (and its limit) in force. What no longer fits this app is listed, not applied."""
        with self.lock:
            self._need_no_check384("apply a preset")
            p = (self.store.presets().get(m) or {}).get(str(name)) if m in ST.MEASUREMENTS else None
            if p is None:
                raise ApiError(404, "no_preset", f"No preset {name!r} for {ST.TITLES.get(m, m)}.")
            self._need_project("apply a preset")
            ignored = [f"{m}.{k}" for k in p.get("settings", {}) if k not in ST.SCHEMA[m]]
            # (a choice taken out since it was kept, a removed view: left out before the group is checked, so the rest
            # applies whole as it did, and listed)
            ignored += [ST.retired_words(m, k, v) for k, v in (p.get("settings") or {}).items() if k in ST.SCHEMA[m] and ST.retired_choice(m, k, v)]
            grp = {k: v for k, v in (p.get("settings") or {}).items() if k in ST.SCHEMA[m] and not ST.retired_choice(m, k, v)}
            st384 = self.capture_384_state()           # (a DAC page's preset may hold its capture rate: 384 kHz only where offered)
            cap = {"capture_384": bool(st384["available"]), "why_384": st384["words"]}
            try:
                new = ST.validate_patch(self.settings, {m: grp}, **cap)
            except ST.SettingsError:                         # something in it no longer fits: each on its own
                new = copy.deepcopy(self.settings)
                for k, v in grp.items():
                    try:
                        new = ST.validate_patch(new, {m: {k: v}}, **cap)
                    except ST.SettingsError as e:
                        ignored.append(f"{m}.{k}: {e}")
            patch = {m: {k: new[m][k] for k in new[m] if new[m][k] != self.settings[m].get(k)}}
            if p.get("limit") is not None and m in ST.SCHEMA["limits"] and p["limit"] != self.settings["limits"].get(m):
                patch["limits"] = {m: p["limit"]}
            patch = {g: kv for g, kv in patch.items() if kv}
            if patch:
                try:
                    self.patch_settings(patch)
                except ApiError as e:
                    if "limits" not in patch or len(patch) == 1:
                        raise
                    ignored.append(f"limits.{m}: {e}")
                    self.patch_settings({m: patch[m]})
                    patch.pop("limits")
            self._log("project", f"{ST.TITLES[m]}: the setup {str(name)!r} applied")
            return {"measurement": m, "name": str(name), "changed": sum(len(v) for v in patch.values()), "ignored": ignored}

    def delete_preset(self, m: str, name: str) -> dict:
        with self.lock:
            saved = self.store.presets()
            if m not in ST.MEASUREMENTS or str(name) not in (saved.get(m) or {}):
                raise ApiError(404, "no_preset", f"No preset {name!r} for {ST.TITLES.get(m, m)}.")
            del saved[m][str(name)]
            self.store.save_presets(saved)
            self._bump()
            return {"measurement": m, "presets": self.presets(m)}

    def set_note(self, rid: str, note) -> dict:
        """A run's note: free text, 2000 characters at most; empty removes it."""
        text = str(note or "").strip()[:2000]
        with self.lock:
            self._need_project("write a note")
            try:
                self.session.update_run(rid, note=text)
            except KeyError:
                raise ApiError(404, "no_such_run", f"No run {rid} in this project.")
            self._bump()
            return {"id": rid, "note": text}

    def compare(self, m: str, run_ids: Optional[List[str]] = None, analysis: str = "now") -> dict:
        """One measurement's runs side by side: every reading, a column for each run, and the second less the first (two
        runs) or the spread (more). run_ids: in column order, at most eight; left out: the runs laid over the graph, then
        the run on show. analysis: "now", each run analysed with the page's analysis settings and limits as they stand,
        as its overlay and the tiles show it (a run that can't be is given as measured, and its column's note says why);
        or "measured", each as it was made, with `differs` naming the analysis settings that differ between the runs.
        `analysis` and `analysisWords` say which. Called without the lock held when analysis is "now"."""
        from . import compare as CP
        from .readings import as_measured_words, as_now_words
        if analysis not in ("now", "measured"):
            raise ApiError(400, "bad_analysis", 'analysis is "now" (each run as the page is set now) or "measured" (as each was made).')
        with self.lock:
            if m not in ST.MEASUREMENTS:
                raise ApiError(404, "bad_measurement", f"No measurement {m!r}.")
            ids = list(dict.fromkeys(run_ids)) if run_ids else [x for x in self.overlays[m] if x != self.current[m]] + ([self.current[m]] if self.current[m] else [])
            if not ids:
                raise ApiError(409, "nothing_on_show", f"No {ST.TITLES[m]} run to compare: run it first, or name the runs.")
            if len(ids) > 8:
                raise ApiError(400, "too_many_runs", "At most eight runs side by side.")
            recs = []
            for rid in ids:
                rec = self.run_record(rid)
                if rec["meas"] != m:
                    raise ApiError(400, "wrong_measurement", f"Run {rid} isn't a {ST.TITLES[m]} run.")
                recs.append(rec)
            shown = self.current[m]
            page = dict(self.settings.get(m) or {}) if analysis == "now" else None   # the tiles' units and External gain
        notes = {}
        if analysis == "now":
            made = _dt.datetime.now()
            for rec in recs:
                try:
                    with self.lock:                    # (_mode_of writes the page's mode: under the lock)
                        own_page = rec["id"] == shown and not (m in PR.PAGES and self._mode_of(m, shown) == "as measured")
                    got = self.results(m, wait=not self._at_once()) if own_page else None      # the run on show: the page's own results, when they are today's
                    if got and got.get("reading") and self._at_once():
                        raise ApiError(409, "still_reading", f"Run {rec['id']}'s recording is being read: ask again once it is.")
                    if not got or got.get("runId") != rec["id"] or got.get("results") is None:
                        got = self.run_results(rec["id"])                       # any other: as its overlay is analysed
                    rec["results"], rec["verdict"] = got["results"], got["verdict"]
                except ApiError as e:                  # its recording unreadable, or an analysis that fails now: as made, saying why
                    if e.code in ("still_reading", "held_for_measurement"):
                        raise                          # (the window's form: the table is asked again once the reads end)
                    notes[rec["id"]] = as_measured_words(rec.get("created"), f"it couldn't be recalculated: {e.message}")
            words = as_now_words(made)
            differs: List[str] = []
            # (a run whose record does not hold a setting it was made with is worked out with that, whatever is set now)
            held = [f"{rec['id']} with {x['label']} {x['said']}" for rec in recs for x in ST.inferred_said(m, rec.get("settings"))]
            if held:
                words += "; but " + ", ".join(held) + ", as it was made"
        else:
            words = "As measured: each run with the figures it was analysed and graded with when it was made, with the analysis settings and limits then in force"
            differs = []

            def bears(f, s):                           # a setting that bears on a run made with settings s
                try:
                    return bool(f.relevant(s))
                except Exception:                      # noqa: BLE001  (an older run's settings the test doesn't fit: say it may)
                    return True
            for k, f in ST.SCHEMA[m].items():
                if f.kind != "analysis":
                    continue
                ss = [ST.with_inferred(r.get("settings") or {}, m).get(m) or {} for r in recs]     # (the settings each was analysed with)
                if f.relevant is not None and not any(bears(f, s) for s in ss):
                    continue
                if len({json.dumps(s.get(k, f.default), sort_keys=True, default=str) for s in ss}) > 1:
                    differs.append(f.label)
            if differs:
                words += f"; {', '.join(differs)} differ{'s' if len(differs) == 1 else ''} between the runs: a change in a reading {'it bears' if len(differs) == 1 else 'they bear'} on is partly the setting"
        # a condition a run was measured under that this version no longer has (a gate, a mass on the cone): where the
        # runs differ in it, said beside the settings that differ (reanalyse.measured_under, as each is given here)
        from . import reanalyse as RA
        under = {rec["id"]: RA.measured_under(m, rec.get("settings"), rec.get("results")) for rec in recs}
        values = [RA.condition_values(m, rec.get("settings"), rec.get("results")) for rec in recs]      # (held to the values)
        if any(v != values[0] for v in values[1:]):
            said = [f"{rid} {', '.join(v)}" for rid, v in under.items() if v]
            differs += list(dict.fromkeys(w for v in under.values() for w in v))
            words += "; " + "; ".join(said) + ": a reading it bears on differs partly by that"
        if m in ("thd", "noise"):
            # one run cross-correlated and another not: their noise readings stand on different floors, said so
            crossed = [rec["id"] for rec in recs if ((rec.get("results") or {}).get("xcorr") or {}).get("shown")]
            plain = [rec["id"] for rec in recs if rec["id"] not in crossed]
            if crossed and plain:
                words += (f"; {', '.join(crossed)} {'has' if len(crossed) == 1 else 'have'} cross-correlated figures, {', '.join(plain)} "
                          "not: those rows are compared only where every run has them")
                differs.append("Cross-correlation")
        t = CP.table(m, recs, page)
        for r in t["runs"]:
            r["note"] = notes.get(r["id"])
        t["analysis"], t["analysisWords"], t["differs"] = analysis, words, differs
        return t

    def compare_words(self, m: str, t: dict):
        """The words "Runs side by side" says the table in (pages.js compare): the page's (app.shown.Words) of the run on
        show where its page is built on a presentation, else the newest of the table's runs; None where neither is (the
        table's words then as they are)."""
        from . import shown as SH
        if m not in PR.PAGES:
            return None
        rid = self.current.get(m) or ((t.get("runs") or [{}])[-1]).get("id")
        try:
            rec = self.run_record(rid)
            pres = self.present_of(rec, "as measured", (rec.get("settings") or {}).get("limits"))
        except Exception:                              # noqa: BLE001  (a run its page cannot present: the words as they are)
            return None
        return SH.Words(m, pres, [rec.get("name"), rec.get("note")] + self.typed_words()) if pres else None

    def save_compare(self, m: str, run_ids: Optional[List[str]] = None, analysis: str = "now") -> dict:
        """The side-by-side table as a CSV in the project's reports folder: {path, name, rows}. analysis as compare's;
        the CSV's first line says which."""
        from . import compare as CP
        with self.lock:
            made_for = self.session
        t = self.compare(m, run_ids, analysis)        # outside the lock: it analyses the runs again
        text = CP.to_csv(t, self.compare_words(m, t))  # (its words made with the lock released)
        with self.lock:
            sess = self._need_project("save runs side by side")
            if sess is not made_for:                   # (never one project's runs saved into another opened meanwhile)
                raise ApiError(409, "project_changed", "Another project was opened while the runs side by side were made: "
                                                       "nothing was saved. Ask again for the project open now.")
            stamp = time.strftime("%Y-%m-%d_%H%M%S")
            where = sess.reports_dir() / f"compare_{m}_{stamp}.csv"
            where.write_text(text, encoding="utf-8")
            self._log("report", f"Runs side by side saved: {ST.TITLES[m]}, {', '.join(r['id'] for r in t['runs'])} · reports/{where.name}")
            return {"path": str(where), "name": f"reports/{where.name}", "rows": len(t["rows"]), "runs": [r["id"] for r in t["runs"]],
                    "analysis": t["analysis"]}

    def set_overlays(self, m: str, run_ids: List[str]) -> dict:
        with self.lock:
            if m not in ST.MEASUREMENTS:
                raise ApiError(404, "bad_measurement", f"No measurement {m!r}.")
            for rid in run_ids:
                if self.run_record(rid)["meas"] != m:
                    raise ApiError(400, "wrong_measurement", f"Run {rid} isn't a {ST.TITLES[m]} run.")
            self.overlays[m] = list(dict.fromkeys(run_ids))[:4]
            self._bump()
            return {"measurement": m, "overlays": self.overlays[m]}

    # What a script may ask of the window itself: the commands of its menus (app/ui/js/main.js, QA.command), by name.
    WINDOW_COMMANDS = ("looks", "run", "once", "repeat", "run-mode", "stop", "check", "guide", "explain", "find", "undo", "redo", "mono-toggle", "layout-next",
                       "layout-A", "layout-B", "layout-C", "layout-D", "theme-toggle", "theme-dark", "theme-light", "theme-auto", "run-older", "run-newer",
                       "zoom", "zoom-back", "zoom-reset", "cursor", "cursor-clear", "pin", "pin-remove", "pins-clear", "marker", "marker-close",
                       "channel", "snap", "dates", "fold", "tile", "tiles-all", "sort", "plot-height", "stimulus", "graph-view", "fitted",
                       "topic-close", "topic-KEY", "page-PAGE")

    def ask_window(self, command: str, args: Optional[dict] = None, timeout: float = 3.0) -> dict:
        """Ask the window to do something of its own: a menu command, a Guide topic opened, a graph zoomed, a cursor
        placed, a tile hidden. The ask goes out with the state; the window does it and says so (window_done), with how
        it then looks (window: its page, layout, appearance, the graph's ranges, the cursor's and the pins' readings,
        which panels are folded and tiles hidden). done false: no window is open (window is then None), or the command
        had nothing to do just now (reason says which). The command `looks` does nothing but ask how it looks."""
        command = str(command or "")
        known = command in self.WINDOW_COMMANDS[:-2] or re.fullmatch(r"topic-[A-Za-z0-9_]+|page-[a-z0-9]+", command)
        if not known:
            raise ApiError(400, "bad_command", "command is one of: " + ", ".join(self.WINDOW_COMMANDS) + ".")
        if args is not None and not isinstance(args, dict):
            raise ApiError(400, "bad_request", "args is an object, for example {x0: 900, x1: 1100} with zoom.")
        with self.lock:
            self._ask_n += 1
            n = self._ask_n
            ask = [threading.Event(), None, None]
            self._asks[n] = ask
            self.window_ask = {"n": n, "command": command, "args": args or {}}
            self._bump()
        ask[0].wait(max(0.0, min(float(timeout), 30.0)))
        with self.lock:
            self._asks.pop(n, None)
        done = ask[1]
        return {"n": n, "command": command, "done": done is True, "window": ask[2],
                "reason": None if done is True else "No window answered: none is open (the app runs headless, or the window is still loading)." if done is None
                else "The window had nothing to do for it just now: not on this page, or not in this state."}

    def window_done(self, n, ok, looks=None) -> dict:
        """The window's answer to an ask, with how it looks now."""
        with self.lock:
            ask = self._asks.get(int(n)) if isinstance(n, (int, float)) else None
            if ask is not None:
                ask[1] = bool(ok)
                ask[2] = looks if isinstance(looks, dict) else None
                ask[0].set()
        return {"received": ask is not None}

    def set_view(self, view: dict) -> dict:
        with self.lock:
            page = view.get("page", self.view["page"])
            if page == "project":
                page = "session"                            # the Project page (its old name stays in the API)
            if page not in ST.MEASUREMENTS + ("session", "analyzer", "signal", "recipes"):
                raise ApiError(400, "bad_page", "page is " + ", ".join(ST.MEASUREMENTS) + ", project (or session), recipes, analyzer or signal")
            self.view = {"page": page}
            self._bump()
            return self._view()

    def _view(self) -> dict:
        """The page on show."""
        return {"page": self.view["page"]}

    # -- projects -----------------------------------------------------------------------------------------------------------
    def _switch(self, sess: Optional[Session], keep_settings: bool = False) -> None:
        """Make `sess` the open project (None: close it), with its settings, its runs on show and a fresh hookup check."""
        self._need_idle_analyzer("change projects")
        self._need_no_report("change projects")
        self._stop_live_and_idle(None)
        self._save_log_now()                           # the project being left: its log lines in its file before it goes
        a_old = dict(self.settings["analyzer"])
        if sess is None and self.session is not None:
            # closed: the settings stay on, and with them what the noise limit was set as (a floor or a ceiling)
            self._noise_limit_as()
            self._no_project["noiseLimitAs"] = dict(self.session.data["noiseLimitAs"])
        if self.session is not None and self.session is not sess:
            # the project left is no longer in use here: let go now, not when the last job that refers to it goes
            self.session.release()
        self.session = sess
        self.job = None                                # the job that ended was the last project's: its card isn't this one's
        left = []
        if sess is not None:
            sess.log_later = self._save_log_soon
            self.job_count = max(self.job_count, self._jobs_used(sess))      # a job's id goes on from the highest the project has used
        self._384_wanted = None                        # what was kept aside was the project's that is let go of
        if sess is not None and not keep_settings:
            demo = self.settings["analyzer"]["demo"]
            self.settings = self._stash_384(self._merge_defaults(sess.data.get("settings") or {}))
            self.settings["analyzer"]["demo"] = demo
            if self.qa is not None and self.qa.connected:
                self._honour_384()                     # the analyzer is known already: honoured, or said why not
            left = self._left_out(sess.data.get("settings") or {})
        self.current = {m: None for m in ST.MEASUREMENTS}
        for r in sess.runs if sess else []:
            self.current[r["meas"]] = r["id"]
        self._results = Shown(self._stamps, ST.MEASUREMENTS)
        # how a page built on `present` (present.PAGES) shows its run: "as measured" (its stored results and grade, the
        # default, whatever was set since) or "analysed again" (under today's analysis settings, as the page asks, or
        # as a change of an analysis setting makes it); each run put on show starts as measured
        self._fresh_modes()
        self.overlays = {m: [] for m in ST.MEASUREMENTS}
        # who measured each run (see _own): a project deleted and made again at the same folder numbers its runs from
        # r0001 again, so what was known of the last project's runs is not this one's
        self._own_who = {}
        self._undo, self._redo = [], []                # another project: its settings have no history here
        self.recipe_set = {}
        self.hookup = None
        self.alerts.clear()                            # the last project's clipping and drops: its runs, not this one's
        if not self._error_is_analyzers():             # the last project's (a job, live mode, an analysis): not this one's
            self.error = None
        self._analyzer_follows(a_old)                  # first: connecting again at the project's rate clears the error
        self._left_said = self._left_out_said(left)
        if left and self.error is None:                # said in the window too, not only in the log
            self.error = self._left_said
        self._bump()

    def _left_out(self, saved: dict) -> list:
        """What a project's settings carry beside the settings that _merge_defaults left out, as it failed its check:
        each logged, at start-up as when a project is opened later. The reasons, for _left_out_said."""
        left = self._checked_extras(saved)[1]
        for why in left:
            self._log("project", f"Left out of the project's settings, as it couldn't be used: {why}")
        return left

    @staticmethod
    def _left_out_said(left: list) -> Optional[str]:
        """The error line naming what _left_out found (None where nothing was left out)."""
        if not left:
            return None
        return (f"Left out of this project's settings, as {'it' if len(left) == 1 else 'they'} couldn't be used: "
                + "; ".join(x.rstrip(".") for x in left) + ".")

    def _error_is_analyzers(self) -> bool:
        """(the lock held) The error on show says why the analyzer isn't connected (a Connect that failed, or one lost
        and looked for): so in any project. Anything else it says is of the project it happened in."""
        if not self.error or (self.qa is not None and self.qa.connected):
            return False
        return self.error.startswith("The QA403 stopped answering") or self.error == self._connect_said

    def _analyzer_follows(self, a_old: dict) -> None:
        """A project opened (the lock held): the connected analyzer follows its Analyzer page. Another sample rate (or
        demo device) connects again at the project's; failing that it is left disconnected, the error saying why. Else
        the output range and the waits go to the driver."""
        qa = self.qa
        if qa is None or not qa.connected:
            return
        a = self.settings["analyzer"]
        if qa.sample_rate != int(a["rate"]) or (a["demo"] and a_old.get("demoDevice") != a.get("demoDevice")):
            try:
                self.connect()
            except ApiError:                           # connect let go of it and said why in self.error
                self._log("analyzer", f"The analyzer couldn't be opened at {int(a['rate']) / 1000:g} kHz for this project: "
                                      "it is disconnected. Connect again.")
            return
        self._driver_from(qa)

    def projects(self) -> dict:
        return {"folder": str(self.store.root), "projects": self.store.list_projects(), "recent": self.store.recent(),
                "prefs": self.store.prefs()}

    # -- setups: every setting but the device's identity, to export, import and keep as templates ----------------------
    # and what belongs to this computer (ST.SETUP_PRIVATE: the DAC's audio device), kept in the project only
    # [design 12.2]
    SETUP_SKIP = {("session", "name"), ("session", "serial"), ("session", "operator"), ("session", "notes"), ("analyzer", "demo")} \
        | set(ST.SETUP_PRIVATE)

    @staticmethod
    def _local_file(v: Any) -> bool:
        """A file named by where it lies on this computer (an absolute path, ~ included): the Generator's file as chosen
        here, which a setup or recipe written out to share leaves out [design 12.2]. The program's own rule."""
        t = v.strip() if isinstance(v, str) else ""
        # "~" or "~name" (a home folder, even one of an account this computer hasn't), a Windows drive or share
        return bool(t) and (t.startswith(("/", "~")) or re.match(r"^([A-Za-z]:[\\/]|[\\/]{2})", t) is not None)

    def setup(self, local: bool = False) -> dict:
        """Every setting but the device's identity and what belongs to this computer (SETUP_SKIP), to export or share;
        the Generator's file too, where it is a path on this computer, unless `local` (a template, kept here)."""
        with self.lock:
            return {"format": "qa403-setup", "version": 1, "app": APP_VERSION, "made": _now(),
                    "from": self.settings["session"].get("name", ""),
                    "settings": {g: {k: copy.deepcopy(v) for k, v in grp.items() if (g, k) not in self.SETUP_SKIP
                                     and (local or (g, k) != ("gen", "file") or not self._local_file(v))}
                                 for g, grp in self.settings.items() if g in ST.SCHEMA},
                    "userWeighting": copy.deepcopy(self.settings.get("userWeighting")),
                    "frCorrection": copy.deepcopy(self.settings.get("frCorrection")),
                    "moreLimits": copy.deepcopy(self.settings.get("moreLimits"))}

    def apply_setup(self, setup) -> dict:
        """Apply a setup's settings, each checked on its own: what doesn't fit this app is listed, not applied. While a
        recipe runs, one that would change what its run was checked against (_project_held) is refused as a whole, 409
        busy, nothing of it applied."""
        if not isinstance(setup, dict) or setup.get("format") != "qa403-setup":
            raise ApiError(400, "not_a_setup", "That isn't a QA403 setup (format qa403-setup).")
        with self.lock:
            self._need_no_check384("apply a setup")
            new, applied, ignored = copy.deepcopy(self.settings), 0, []
            st384 = self.capture_384_state()           # whether this analyzer's 384 kHz check lets a setup ask for it
            cap384, why384 = bool(st384["available"]), st384["words"]
            for g, grp in ST.renamed_keys(setup.get("settings") or {}).items():     # (keys renamed since: their new names)
                if g in ("sequence", "prompts"):        # groups of an earlier version (ticked measurements): gone, and no loss
                    continue
                if g not in ST.SCHEMA or not isinstance(grp, dict):
                    ignored.append(str(g))
                    continue
                for k, v in grp.items():
                    if (g, k) in self.SETUP_SKIP or (g, k) == ("session", "loadList"):
                        continue
                    if k not in ST.SCHEMA[g]:
                        ignored.append(f"{g}.{k}")
                        continue
                    if ST.retired_choice(g, k, v):        # (a choice taken out since it was kept: not applied, said so)
                        ignored.append(ST.retired_words(g, k, v))
                        continue
                    if (g, k) == ("session", "kind") and not self._kind_ok(v, self.settings["session"].get("kind")):
                        ignored.append(f"session.kind: no sequence {v!r} here")
                        continue
                    if not cap384 and g == "analyzer" and ((k == "capture384" and v == "On") or (k == "rate" and str(v) == str(P.CAPTURE_RATE))):
                        ignored.append(f"{g}.{k}: 384 kHz sample rate is greyed out ({why384})")
                        continue
                    try:
                        new = ST.validate_patch(new, {g: {k: v}}, capture_384=cap384, why_384=why384)
                        applied += 1
                    except ST.SettingsError as e:
                        ignored.append(f"{g}.{k}: {e}")
            patch = {g: {k: new[g][k] for k in new[g] if new[g][k] != self.settings[g].get(k)} for g in new if g in ST.SCHEMA}
            patch = {g: kv for g, kv in patch.items() if kv}
            # what goes on beside the settings, kept to put back where the settings are refused as a whole (409 busy: a
            # held field of the Project page's while a recipe runs), so nothing of the setup is applied then
            extras = {k: copy.deepcopy(self.settings[k]) for k in ("userWeighting", "frCorrection", "moreLimits") if k in self.settings}
            # each passes the same check as when it is PUT on its own (and as when a project is opened): what is refused
            # is listed, not applied, and what was in force stays
            checked, refused = self._checked_extras(setup)
            ignored += refused
            ml_in, ml_new = setup.get("moreLimits"), checked.get("moreLimits")
            if ml_new is not None:
                # a limit curve refused leaves the one in force for that page; the limits on readings go as one list, so
                # one of them refused leaves the list in force as it is (applying the rest would grade by a list nobody
                # wrote, losing the one in force with the refused one)
                was = self.settings.get("moreLimits") or {}
                for k in (ml_in.get("curves") or {}):
                    if k not in ml_new["curves"] and k in (was.get("curves") or {}):
                        ml_new["curves"][k] = copy.deepcopy(was["curves"][k])
                n_in, n_ok = len(ml_in.get("rules") or []), len(ml_new["rules"])
                if n_ok != n_in:
                    ml_new["rules"] = copy.deepcopy(was.get("rules") or [])
                    why = []
                    if n_in > LM.MAX_RULES:
                        # _checked_extras' "at most N are kept" holds where a project opens with its first N; here none
                        # of the list is kept, so that line goes and this one says why
                        cut = f"limits on readings: limits {LM.MAX_RULES + 1} to {n_in}: at most {LM.MAX_RULES} are kept"
                        ignored = [x for x in ignored if x != cut]
                        why.append(f"it holds {n_in}, more than the {LM.MAX_RULES} a list can")
                    if n_ok < min(n_in, LM.MAX_RULES):  # one of those checked was refused (and is named above)
                        why.append("one couldn't be used")
                    ignored.append("limits on readings: the setup's limits on readings were not applied, as "
                                   + " and ".join(why) + ": the ones in force stay")
            for k, v in checked.items():
                self.settings[k] = v
            moved = {k for k in checked if checked[k] != extras.get(k)}
            stamps0 = dict(self._stamps)
            if patch:
                try:
                    self.patch_settings(patch)
                except ApiError:
                    for k in ("userWeighting", "frCorrection", "moreLimits"):
                        if k in extras:
                            self.settings[k] = extras[k]
                        else:
                            self.settings.pop(k, None)
                    raise
            if moved:
                # the runs on show that the changed curves touch are worked out again (as PUT /weighting, PUT /fr/curve and
                # the limit routes do), unless the settings just did so; then the project keeps it and the state moves
                again, quiet = set(), set()
                if "userWeighting" in moved:
                    again |= set(self._on_the_user_curve())
                if "frCorrection" in moved:
                    quiet |= {"fr", "tvf", "tvl"} - again   # (a setup's correction: never analysed under the lock)
                    again |= {"fr", "tvf", "tvl"}
                for m in sorted(again):
                    if self.current[m] and self._stamps.get(m) == stamps0.get(m):
                        self._work_out_again(m, "frCorrection" if m in quiet else None, quiet=m in quiet)
                if "moreLimits" in moved:
                    self._restamp_limits(extras.get("moreLimits"), self.settings.get("moreLimits"), skip=stamps0)
                self._save_settings()
                self._bump()
            self._log("project", f"Setup applied from {setup.get('from') or 'a file'}: {applied} settings"
                                 + (f", {len(ignored)} left out" if ignored else ""))
            return {"applied": applied, "changed": sum(len(v) for v in patch.values()), "ignored": ignored}

    @staticmethod
    def _written_path(path, what: str) -> Path:
        """Where a file is to be written: a blank path is no path (refused, never a file named with spaces)."""
        text = str(path or "").strip()
        if not text:
            raise ApiError(400, "bad_path", f"path says where {what} goes: a file to write.")
        return Path(text).expanduser()

    def export_setup(self, path: str) -> dict:
        p = self._written_path(path, "the setup")
        if not p.name.endswith(".json"):
            p = p.with_name(p.name + ".qa403setup.json")
        data = self.setup()
        try:
            p.write_text(json.dumps(data, indent=1), encoding="utf-8")
        except OSError as e:
            raise ApiError(400, "bad_path", f"Couldn't write {p}: {e}")
        return {"path": str(p)}

    def import_setup(self, path: str) -> dict:
        p = Path(str(path)).expanduser()
        try:
            if p.stat().st_size > 2_000_000:
                raise ApiError(400, "too_big", "That file is too big to be a setup.")
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise ApiError(400, "bad_file", f"Couldn't read a setup from {p}: {e}")
        return self.apply_setup(data)

    def apply_template(self, name: str) -> dict:
        t = self.store.templates().get(name)
        if t is None:
            raise ApiError(404, "no_template", f"No template {name!r}.")
        return self.apply_setup(t)

    def templates(self) -> List[dict]:
        return [{"name": n, "from": t.get("from"), "made": t.get("made")} for n, t in sorted(self.store.templates().items())]

    def save_template(self, name: str) -> dict:
        name = str(name or "").strip()[:80]
        if not name:
            raise ApiError(400, "bad_request", "A template needs a name.")
        with self.lock:
            self._need_project("save a template")
            self.store.save_template(name, self.setup(local=True))
            self._log("project", f"Saved as the template {name!r}")
            self._bump()
        return {"templates": self.templates()}

    def delete_template(self, name: str) -> dict:
        try:
            self.store.delete_template(name)
        except KeyError:
            raise ApiError(404, "no_template", f"No template {name!r}.")
        with self.lock:
            self._bump()
        return {"templates": self.templates()}

    def _archive_serial(self, serial: Any) -> Optional[List[str]]:
        """An archive's `serial` (/project/export, /runs/export): True (or left out), the analyzer's serial goes as the
        project keeps it (None); False, it is left out: the serials of every unit the program has seen, connected or
        not, beside those the archive's own records name (app.store.write_project) [design F10 step 1, 5]."""
        if not isinstance(serial, bool):
            raise ApiError(400, "bad_request", "serial is true (the archive carries the analyzer's serial number as "
                                               "the project keeps it) or false (left out).")
        if serial:
            return None
        known = [self.qa.info.serial] if self.qa is not None and getattr(self.qa, "info", None) else []
        try:
            from . import export as XP
            known += list(XP._read_labels(self.store))
        except (OSError, ValueError, TypeError):
            pass
        return [str(x) for x in known if x]

    def _read_taken(self, take, files):
        """The files an archive took (take(read)), read without the lock (app.store.read_taken); taken again with the
        lock held when one changed meanwhile, and after three such tries read with the lock held, so the archive is
        always one state of the project (the program's own way)."""
        for _ in range(3):
            got = read_taken(files)
            if got is not None:
                return got
            with self.lock:
                files = take(False)
        with self.lock:
            return take(True)

    def export_project(self, path: str, serial: Any = True) -> dict:
        # the project file written and read and the project's files listed with the lock held: a run moved to the
        # trash meanwhile waits for the archive (_files_still), so the archive is one state of the project and an
        # older index is never written back over the move. The other files are read (_read_taken) and the archive,
        # every recording compressed again, written without the lock, so Stop, Outputs off and withdrawing the hookup
        # never wait for them (the program's own way)
        with contextlib.ExitStack() as held:
            with self.lock:
                sess = self._need_project("export the project")
                serials = self._archive_serial(serial)
                dest = self._written_path(path, "the project's archive")
                try:
                    files = self.store.take_project(sess, read=False)
                except OSError as e:
                    raise ApiError(400, "bad_path", f"Couldn't write the archive: {e}")
                held.enter_context(self._exporting())
            try:
                files = self._read_taken(lambda read: self.store.take_project(sess, read=read), files)
                dest = self.store.write_project(files, dest, serials)
            except OSError as e:
                raise ApiError(400, "bad_path", f"Couldn't write the archive: {e}")
        with self.lock:
            if self.session is sess:
                self._log("project", f"Exported to {dest}")
        return {"path": str(dest), "bytes": dest.stat().st_size, "serialIncluded": serials is None}

    # -- runs between projects -----------------------------------------------------------------------------------------
    def export_runs(self, run_ids, path: str, serial: Any = True) -> dict:
        """Write the named runs of the open project, recordings and all, to a .qa403runs.zip another project can import
        (serial: _archive_serial)."""
        if not isinstance(run_ids, list) or not run_ids:
            raise ApiError(400, "bad_request", "runIds is a list of this project's runs.")
        ids = list(dict.fromkeys(str(r) for r in run_ids))
        with contextlib.ExitStack() as held:           # the runs taken with the lock held, written without it, as export_project
            with self.lock:
                sess = self._need_project("export runs")
                have = {r["id"] for r in sess.runs}
                for rid in ids:
                    if rid not in have:
                        raise ApiError(404, "no_such_run", f"No run {rid} in this project.")
                if not str(path or "").strip():
                    raise ApiError(400, "bad_path", "path says where the archive goes.")
                serials = self._archive_serial(serial)
                try:
                    taken = self.store.take_runs(sess, ids, APP_VERSION, read=False)
                except OSError as e:
                    raise ApiError(400, "bad_path", f"Couldn't write the archive: {e}")
                held.enter_context(self._exporting())
            try:
                latest = [taken]                       # the runs' list in runs.json as they were taken last

                def take(read):
                    latest[0] = self.store.take_runs(sess, ids, APP_VERSION, read=read)
                    return latest[0][1]
                files = self._read_taken(take, taken[1])
                dest = self.store.write_runs((latest[0][0], files), Path(str(path)).expanduser(), serials)
            except OSError as e:
                raise ApiError(400, "bad_path", f"Couldn't write the archive: {e}")
        with self.lock:
            if self.session is sess:
                self._log("project", f"Exported {len(ids)} run{'s' if len(ids) != 1 else ''} to {dest}")
        return {"path": str(dest), "bytes": dest.stat().st_size, "runs": ids, "serialIncluded": serials is None}

    def _runs_source(self, path: str):
        if not str(path or "").strip():
            raise ApiError(400, "bad_path", "path names a runs archive, a project's export or a project folder.")
        p = Path(str(path)).expanduser()
        with self.lock:
            if self.session is not None and p.resolve() == self.session.path.resolve():
                raise ApiError(400, "same_project", "That is the project that's open: its runs are here already.")
        try:
            return self.store.runs_source(p)
        except (OSError, ValueError) as e:
            raise ApiError(400, "bad_archive", f"Couldn't read runs from {p}: {e}")

    def runs_in(self, path: str) -> dict:
        """The runs a source holds (a runs archive, a project's export, a project folder): what import_runs can take."""
        src = self._runs_source(path)
        try:
            runs = [r for r in src.listing() if r["meas"] in ST.MEASUREMENTS]
            return {"path": str(src.src), "from": src.name, "runs": runs}
        finally:
            src.close()

    def import_runs(self, path: str, run_ids=None) -> dict:
        """Copy runs from a source into the open project (all of them, or the ones named, by the source's numbers): each
        gets this project's next number and says where it came from. Nothing on show changes."""
        if run_ids is not None and (not isinstance(run_ids, list) or not run_ids):
            raise ApiError(400, "bad_request", "runIds is a list of the source's runs (leave it out for all of them).")
        src = self._runs_source(path)
        try:
            with self.lock:
                sess = self._need_project("import runs")
                ids = list(dict.fromkeys(str(r) for r in run_ids)) if run_ids is not None else sorted(src.files)
                if not ids:
                    raise ApiError(400, "nothing_to_import", f"There are no runs in {src.src.name}.")
                loaded = []
                for rid in ids:                                # everything read and checked before anything is written
                    try:
                        rec, npz = src.record(rid), src.recording(rid)
                    except KeyError:
                        raise ApiError(404, "no_such_run", f"No run {rid} in {src.src.name}.")
                    except (OSError, ValueError) as e:
                        raise ApiError(400, "bad_archive", f"Couldn't read {rid} from {src.src.name}: {e}")
                    if rec.get("meas") not in ST.MEASUREMENTS:
                        raise ApiError(400, "bad_archive", f"{rid} is of a measurement this app doesn't have ({rec.get('meas')!r}).")
                    loaded.append((rid, rec, npz))
                done = []
                for rid, rec, npz in loaded:
                    info = sess.import_run(rec, npz, {"project": src.name, "id": rid})
                    done.append({"id": info["id"], "from": rid, "measurement": info["meas"]})
                self._log("project", f"Imported {len(done)} run{'s' if len(done) != 1 else ''} from {src.name}: "
                                     + ", ".join(f"{d['from']} as {d['id']}" for d in done[:12]) + ("…" if len(done) > 12 else ""))
                self._bump()
                return {"from": src.name, "imported": done}
        finally:
            src.close()

    def import_project(self, path: str, folder: Optional[str] = None) -> dict:
        with self.lock:
            self._need_idle_analyzer("open another project")     # checked before the archive is unpacked: a refusal leaves nothing
            self._need_no_report("open another project")
            try:
                dest = self.store.import_project(Path(str(path)).expanduser(), Path(folder).expanduser() if folder else None)
            except (OSError, ValueError) as e:
                raise ApiError(400, "bad_archive", f"Couldn't import {path}: {e}")
            return self.open_project(str(dest))

    def new_project(self, name: str, fields: Optional[dict] = None, location: Optional[str] = None,
                    folder: Optional[str] = None, template: Optional[str] = None) -> dict:
        with self.lock:
            if name is not None and not isinstance(name, str):
                raise ApiError(400, "bad_request", "name is the project's name, as text.")
            name = (name or "").strip()
            if not name:
                raise ApiError(400, "bad_request", "A new project needs a name.")
            if folder and not location:
                location = str(Path(folder).expanduser() / project_folder_name(name))
            self._need_idle_analyzer("start a new project")
            self._need_no_report("start a new project")
            tpl = None
            if template:                               # checked first: a project isn't made from a template that isn't there
                tpl = self.store.templates().get(template)
                if tpl is None:
                    raise ApiError(404, "no_template", f"No template {template!r}.")
            # Limits start off in a new project (their figures carry over); a template puts its own back below
            patch = {"session": dict(ST.defaults()["session"], **(fields or {}), name=name), "limits": {"on": False}}
            if isinstance(fields, dict) and "kind" in fields:
                self._check_kind(fields["kind"], None)
            try:
                settings = self._vp(self.settings, patch)
                unit = self._unit_for_kind(settings["session"], None, fields)     # the rating's unit follows the kind
                if unit:
                    settings = self._vp(settings, {"session": {"ratedUnit": unit}})
                # a new project starts with its kind's limits, but of the Test sequence of the project it is made from,
                # with that one's (as 0.26.0 carried them); a template's, applied below, win
                start = self._new_project_limits(self.settings, settings)
                if start:
                    settings = self._vp(settings, start)
            except ST.SettingsError as e:
                raise ApiError(400, "invalid_setting", str(e))
            try:
                sess = self.store.new_project(name, settings, location)
            except ProjectExists as e:
                raise ApiError(409, "project_exists", str(e))
            except OSError as e:
                raise ApiError(400, "bad_location", f"Couldn't make the project there: {e}")
            self._noise_limit_as()                     # the limits carried over keep what the noise limit was set as
            carried = dict((self.session.data if self.session is not None else self._no_project)["noiseLimitAs"])
            if "noise" in start:                       # (judged by the level from here: the limit set as a level)
                carried = {"limit": settings["limits"].get("noise"), "level": True}
            self.settings = settings
            self._switch(sess, keep_settings=True)
            sess.data["noiseLimitAs"] = carried
            if tpl is not None:
                self.apply_setup(tpl)
            return self.project_info()

    def open_project(self, path: str) -> dict:
        with self.lock:
            self._need_idle_analyzer("open another project")
            self._need_no_report("open another project")
            self._save_log_now()                       # the open project's waiting lines in its file before any is read (it may be this one)
            try:
                sess = self.store.open_project(path)
            except KeyError:
                raise ApiError(404, "no_such_project", f"No project at {path}.")
            except ProjectInUse as e:                  # held by another running process: readable, but not here
                raise ApiError(409, "project_in_use", str(e))
            except SessionUnreadable as e:
                raise ApiError(409, "session_unreadable", str(e))
            self._switch(sess)
            self._log("project", "Opened")
            return self.project_info()

    def save_project_as(self, name: str, location: Optional[str] = None, include_runs: bool = True,
                        folder: Optional[str] = None) -> dict:
        with self.lock:
            sess = self._need_project("save it under another name")
            if name is not None and not isinstance(name, str):
                raise ApiError(400, "bad_request", "name is the copy's name, as text.")
            name = (name or "").strip() or sess.name
            if folder and not location:
                location = str(Path(folder).expanduser() / project_folder_name(name))
            self._need_idle_analyzer("change projects")     # checked before the copy is made: a refusal leaves nothing
            self._need_no_report("change projects")
            self._save_settings()
            try:
                new = self.store.save_as(sess, location, name, include_runs)
            except ProjectExists as e:
                raise ApiError(409, "project_exists", str(e))
            except OSError as e:
                raise ApiError(400, "bad_location", f"Couldn't copy the project there: {e}")
            self._switch(new)
            return self.project_info()

    def close_project(self) -> dict:
        with self.lock:
            self._need_idle_analyzer("close the project")
            self._need_no_report("close the project")
            if self.session is not None:
                self._log("project", "Closed")
                self._save_settings()
            self._switch(None)
            return {"closed": True}

    def delete_project(self, confirm: str) -> dict:
        with self._files_still():
            sess = self._need_project("delete it")
            if confirm != sess.name:
                raise ApiError(400, "confirm_name", f"To delete the project and everything in it, send its name as "
                                                    f"confirm: {sess.name!r}.")
            self._switch(None)
            path = str(sess.path)
            self.store.delete_project(sess)
            self._log("project", f"Deleted {path}")
            return {"deleted": path}

    def forget_recent(self, path: str) -> dict:
        with self.lock:
            if not self.store.forget(path):
                raise ApiError(404, "no_such_project", f"No project at {path or '(no path given)'} is on the recent list: "
                                                       "nothing was taken off it. Send the path as the list gives it.")
            self._bump()
            return {"recent": self.store.recent()}

    def set_prefs(self, patch: dict) -> dict:
        with self.lock:
            try:
                p = self.store.set_prefs(patch or {})
            except ValueError as e:
                raise ApiError(400, "bad_request", str(e))
            self._bump()
            return p

    def project_info(self) -> Optional[dict]:
        sess = self.session
        if sess is None:
            return None
        return {"id": sess.id, "name": sess.name, "path": str(sess.path), "created": sess.data.get("created"),
                "fields": dict(self.settings["session"]), "runs": len(sess.runs)}

    session_info = project_info

    def log(self, after: int = 0, everything: bool = False) -> List[dict]:
        """The open project's log (the app's own on the welcome screen), entries after number `after`. everything: with
        the older entries that were moved out of the project file to log.old.jsonl beside it."""
        with self.lock:
            src = self.session.data["log"] if self.session else self.app_log
            if everything and self.session is not None:
                first = src[0]["n"] if src else 1 << 60
                src = [e for e in self.session.archived_log() if e["n"] < first] + list(src)
            return [e for e in src if e["n"] > after]

    # -- the whole state ------------------------------------------------------------------------------------------------------
    def state(self) -> dict:
        with self.lock:
            info = self.project_info()
            recipes, unreadable = self._recipe_listing()
            return {"rev": self.rev, "app": {"version": APP_VERSION, "build": app_build(), "dataDir": str(self.store.root),
                                             "projectsFolder": str(self.store.root)},
                    "analyzer": self.status(), "project": info, "session": info, "settings": copy.deepcopy(self.settings),
                    "changes": self.all_changes(), "current": dict(self.current), "overlays": copy.deepcopy(self.overlays),
                    "view": self._view(), "job": self.job.public() if self.job else None,
                    # the last characterisation, its ending kept apart from a project's job (opening one keeps it) until
                    # the next run starts
                    "charJob": self.char_job.public() if self.char_job is not None else None,
                    "live": self.live.public() if self.live else None, "liveFrozen": self.frozen_info(), "hookup": self.hookup_info(),
                    "runs": self._runs_listed(self.session.runs[-60:]) if self.session else [], "recent": self.store.recent(),
                    "templates": self.templates(), "presets": self.presets(), "capture384Available": self._capture_384(),
                    "capture384": self.capture_384_state(),
                    "recipes": recipes, "recipeFolder": self.recipe_folder(), "recipeUnreadable": unreadable,
                    "recipeRuns": self._recipe_runs_listed(copy.deepcopy((self.session.data.get("recipeRuns") or [])[-12:])) if self.session else [],
                    "recipeLevels": self._kept_listed(recipes) if self.session else {},
                    "recipeWorked": self._worked_listed(recipes),
                    "recipeSeries": self._series_listed(recipes),
                    "recipeEvery": self._kept_every_listed(recipes) if self.session else {},
                    "recipeSet": self.recipe_set_info(),
                    "baseline": BL.summary(self.baseline()["baseline"]), "parts": self.store.parts(), "history": self.undo_info(),
                    "limitDefaults": self.limit_defaults(),
                    "prefs": self.store.prefs(), "stamps": dict(self._stamps), "analysisMode": {m: self._mode_of(m, self.current.get(m)) for m in PR.PAGES}, "analysing": self.analysing,
                    # what is being read of a run's recording, off the window's path (app.reads), and for what
                    "reading": self._reads.public(), "readsLanded": dict(self._reads_landed), "windowAsk": self.window_ask,
                    "quitAsk": self.quit_ask,
                    "references": list(self.session.references) if self.session else [],
                    "alerts": copy.deepcopy(self.alerts),
                    "dac": self.dac_info(),
                    "trash":[{k: r.get(k) for k in ("id", "meas", "created", "summary", "deletedAt")} for r in self.session.trash][-60:]
                    if self.session else [],
                    "error": self.error}

    SHUTDOWN_WAIT_S = 10.0              # how long shutdown waits for the job and the relock measurement to end

    def shutdown(self) -> None:
        """Stop everything and let the analyzer and the DAC go. Nothing new starts from the first moment
        (_need_idle_analyzer); the job running is stopped with its outputs silenced at once and, waiting at a prompt,
        woken to end; the relock measurement is stopped, as withdrawing the hookup does; live and the tone between runs
        stop at once. They are waited for, without the lock, for up to SHUTDOWN_WAIT_S; one still running then (live's
        reader among them) keeps what it uses (the analyzer, the DAC and its files are not let go under it, and the
        process's end lets them go) (the program's own way)."""
        with self.lock:
            self._closing = True
            self._reconnect_stop.set()
            self._reads.drop_all()                     # (reads at work end on their own, nothing of them kept)
            gate, self._reads.gate = self._reads.gate, None
            if gate is not None:
                gate.set()
            job = self.job if self.job is not None and self.job.state in ("running", "waiting") else None
            if job is not None:
                job.cancel_why = "the app is quitting"
                job.cancel.set()
                job.resume.set()                       # a job waiting at a prompt wakes, to end
                self._silence_job(job)                 # nothing more plays from here
            live = self.live
            self._stop_live_and_idle(None)             # live and the tone between runs stop at once: a settings change
                                                       # meanwhile restarts nothing
            relock = self._relocking
            if relock is not None:                     # the relock measurement's tone stops too
                relock.set()
                if self.qa is not None:
                    try:
                        self.qa.disarm()
                    except Exception:
                        pass
        until = time.monotonic() + self.SHUTDOWN_WAIT_S
        if self.job is not None and self.job.thread is not None:
            self.job.thread.join(timeout=max(0.0, until - time.monotonic()))
        while self._relocking is not None and time.monotonic() < until:
            time.sleep(0.05)                           # its own ending lets go of it (measure_relock's finally)
        reader = live.reader if live is not None else None
        if reader is not None and reader is not threading.current_thread():
            reader.join(timeout=max(0.0, until - time.monotonic()))
        while self.reports_writing and time.monotonic() < until:
            time.sleep(0.05)                           # a report of the project ends with its log line (app.report)
        while self._exports and time.monotonic() < until:
            time.sleep(0.05)                           # an archive of the project ends once written (_exporting)
        with self.lock:
            busy = ((self.job is not None and self.job.thread is not None and self.job.thread.is_alive())
                    or self._relocking is not None or (reader is not None and reader.is_alive()))
            pl = getattr(self.job, "dac_player", None) if self.job is not None else None
        if pl is not None:
            # a job still running past the wait: its player's copies go now, its play halted already (_silence_job)
            try:
                pl.close()
            except Exception:                          # noqa: BLE001
                pass
        with self.lock:
            writing = self.reports_writing > 0 or self._exports > 0    # a report or an archive still writing keeps
                                                                        # the project: not the analyzer
            self._stop_live_and_idle(None)
            if busy:
                self._log("app", "Quitting with a measurement still ending: the analyzer and the DAC are left to the "
                                 "process's end rather than let go under it.")
            else:
                self._dac_let_go("the app is quitting")    # [design 4.1]: the DAC's settings put back, its record removed, the guard told
                self._close_qa()
            self._save_log_now()                       # the log lines not yet in the project file
            if self._dac_tmp is not None and not busy:
                shutil.rmtree(self._dac_tmp, ignore_errors=True)
                self._dac_tmp = None
            if self.session is not None and not busy and not writing:
                # the project let go once nothing uses it: a controller kept in hand after quitting no longer holds
                # it, nor writes to it (the program's own way)
                sess, self.session = self.session, None
                sess.log_later = None
                sess.release()
