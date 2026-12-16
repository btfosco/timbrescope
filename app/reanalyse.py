"""A kept run analysed again [design F10 step 1, 2]: the run's own recording, read from its project or on its own
[design F10 step 1, 4], analysed with the settings the run was made and analysed with, as its record keeps them, and
nothing else. No analyzer and no audio device is opened, and nothing plays: the recording holds everything the analysis
reads. The whole of it is the program's own method; no publication describes it.

    python -m app.reanalyse PROJECT_FOLDER rNNNN [--set group.key=value ...] [--keep] [--json]
    python -m app.reanalyse path/to/rNNNN.npz [--set group.key=value ...] [--json]

Digit for digit [design F10 step 1, 3]: with its own settings, a kept run analysed again gives the figures its record
holds, exactly (the
stored numbers equal, not only alike in print). That holds for the kept record (the .json and .npz pair) and for the
same version of the program; a WAV export of a recording is 32-bit float and rounds, so it is not exact. Across versions
the figures may differ because the analysis changed: the result names the record's version and the program's.

What may be changed for the re-analysis [design F10 step 1, 2]: settings of the analysis and view kinds (how a capture is read: weighting,
band, window, notch, limits, the dac group's band edge, notch Q and clock gate...). Settings that say what was captured
(the run kind: rate, level, signal, range, channel...) are refused: the capture can't be changed after the fact.

Keeping it (keep=True) stores the result as a new run of the same project, its recording a byte-for-byte copy, whose
record names the run it came from (reanalysedFrom) and both versions. The original's two files are never written.

Anything the first analysis used beside the recording's settings is read from the record or the recording, never from
this machine or the project of the moment: the free-air run an Impedance run with an added mass paired with (its
record's results name it, and a run kept from a re-analysis carries it as freeAir), the system a DAC run was played on
(the recording's meta "system") and which resampler made a digital run's figures (the record's "resampler"). Only where
an older record lacks one is it found again (the pairing by the controller's own rule, Controller._paired) or taken
from here, and the result says so in `assumed`; likewise a value the recording's notes (its meta) lack, which the
analysis then takes as its default (META_ASSUMED) [design F10 step 1, 3].
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import sys
import threading
import types
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import APP_VERSION
from . import engine as E
from . import settings as ST
from . import store as SR

__all__ = ["analyse_again", "analyse_capture", "analyse_file", "for_app", "Refused", "parse_sets", "check_changes",
           "own_settings", "project_paired", "recorded_free_air", "same_figures", "EXACT_WORDS", "META_ASSUMED", "main"]

# Which kept form is exact [design F10 step 1, 3]: said by the help and the API documents in these words.
EXACT_WORDS = ("Exact: the kept record (the run's .json with its .npz): recalculated with its own settings by the same "
               "version of the program it gives the stored figures digit for digit. Not exact: a WAV export, which is "
               "32-bit float and rounds the recording.")
CAPTURE_WORDS = ("{label} ({where}) says what was captured: a kept capture can't be changed after the fact, so analysing "
                 "it again can't give it a new value. Make a new run with the setting you want.")
LABEL_WORDS = ("{label} ({where}) is a label kept with the run (what was measured, with what, by whom), not a way of "
               "reading the capture: recalculating doesn't change it.")
IN_USE_WORDS = ("The project is open in a running Timbrescope, which keeps its runs: close it there (or quit the app) "
                "before keeping a run recalculated from the command line, or keep it from the app.")
UNHELD_WORDS = ("The project's folder can't be marked in use (it may be read-only), so a run can't be kept in it safely: "
                "nothing was kept.")
STALE_WORDS = ("The project was closed or opened again while {rid} was being analysed: nothing was kept, so that no run "
               "kept since is written over. Analyse it again in the project now open.")
DIFFERENCES_SHOWN = 20          # paths of differing figures listed in a result (all of them are counted)
# The compiled resampler and its NumPy reference (the one resampler of [design 8.2]) agree to rounding, not bit for bit
# [design F10 step 1, 3]: figures made by the other one are compared to this relative tolerance (or this absolute one
# near zero), words with their digits left out. The two tolerances are the program's own judgement, not a source's.
RESAMPLER_REL, RESAMPLER_ABS = 1e-6, 1e-9

# Values a recording's notes (its meta) carry that the analysis reads with a fallback: a recording kept before one was
# written is still analysed, its default taken, and the result says so. {key: (value assumed, what that means)}. Keys
# whose absence is the normal state (a run cancelled, a step retaken...) are not here: they are flags, not values.
# An older record still analysed, and what was assumed said, is [design F10 step 1, 3].
META_ASSUMED: Dict[str, Tuple[Any, str]] = {
    "reach": (None, "what each block reached at the inputs isn't known, so no input-peak check is made"),
    "block_starts": (None, "where each block sat in the recording isn't known: the blocks are taken as one after another"),
    "block_segments": (None, "which blocks were read together isn't known: each block is counted as its own reading"),
    "ext_db": ([0.0, 0.0], "no gain before the analyzer's inputs (0 dB on each) was taken"),
    "load_ohms": (None, "the load the run was made into isn't known: no power into it is given"),
    "in_wiring": (None, "how the inputs were wired isn't known: the calibration's wiring isn't checked against it"),
    "out_wiring": (None, "how the outputs were wired isn't known: unbalanced was taken where it counts, and the "
                                   "calibration's wiring isn't checked against it"),
    "drive": (None, "how the outputs were driven isn't known: no drive ceiling is given"),
    "channels": ("LR", "which channels played isn't known: both were taken"),
    "exact": (False, "whether the tone was on a bin isn't known: it was taken as not"),
    "analyzer": (None, "the analyzer's own figures at the time (its loopback delay) aren't known"),
    "system": (None, "the system the run was played on wasn't kept with it: this machine's was given instead"),
}
# Measurements whose recordings are made without one of those keys today, so its absence there is no older recording's
META_NOT_WRITTEN: Dict[str, set] = {"block_segments": {"thd", "gen"}, "drive": {"cmrr"}}


class _Watched(dict):
    """A recording's meta that remembers the keys an analysis looked for and didn't find (by get, or by `in`)."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.missing: set = set()

    def get(self, key, default=None):
        if not dict.__contains__(self, key):
            self.missing.add(key)
        return dict.get(self, key, default)

    def __contains__(self, key):
        found = dict.__contains__(self, key)
        if not found:
            self.missing.add(key)
        return found


class Refused(ValueError):
    """Asked for something a re-analysis can't do: `code` (as the API would answer it) and words that say why."""

    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


# -- the settings: the run's own, and what may be changed -------------------------------------------------------------

def _where(group: str, key: str) -> str:
    return f"{group}.{key}"


def change_refusal(group: str, key: str) -> Optional[Refused]:
    """Why `group.key` can't be given a new value for a re-analysis, or None when it can (a field of the analysis or
    view kind, or one of the dac group's analysis fields) [design F10 step 1, 2]."""
    key = ST.renamed_key(group, key)                      # (dac.readS: an earlier version's key for dac.acquisitionS)
    f = (ST.SCHEMA.get(group) or {}).get(key)
    if f is None:
        return Refused("no_such_setting", f"{_where(group, key)}: there is no such setting.")
    if f.kind in ("analysis", "view") or (group == "dac" and key in ST.DAC_ANALYSIS_KEYS):
        return None
    if f.kind == "run":
        return Refused("capture_setting", CAPTURE_WORDS.format(label=f.label, where=_where(group, key)))
    return Refused("label_setting", LABEL_WORDS.format(label=f.label, where=_where(group, key)))


def parse_sets(items: List[str]) -> Dict[str, Dict[str, Any]]:
    """--set group.key=value, as {group: {key: value}}: the value read as JSON where it is (5, -3.5, null, true, "a b"),
    else as the text it is (Hann, AES17-2020)."""
    out: Dict[str, Dict[str, Any]] = {}
    for it in items or []:
        name, eq, text = str(it).partition("=")
        group, dot, key = name.strip().partition(".")
        if not eq or not dot or not group or not key:
            raise Refused("bad_request", f"{it!r}: give a setting as group.key=value, such as thd.win=Hann.")
        try:
            value = json.loads(text)
        except ValueError:
            value = text
        out.setdefault(group, {})[key] = value
    return out


def own_settings(record: Optional[dict]) -> Tuple[dict, List[dict]]:
    """The settings a run was made and analysed with, as its record keeps them, and what had to be assumed: a value
    newer code reads that an older record lacks is the program's default, each one listed [{setting, value, words}],
    but for one whose value the run was made with is known (settings.inferred: the IMD summation method before runs kept
    it), which is that value, listed as inferred. No record at all (a capture standing alone): the defaults throughout, said once [design F10 step 1, 3, 4]."""
    assumed: List[dict] = []
    if record is None:
        assumed.append({"setting": "*", "value": None,
                        "words": "No record stands beside the capture: it was analysed with the program's default "
                                 "settings, not with those it was made with."})
        return ST.defaults(), assumed
    # keys renamed since, before any default fills, and none this version took out (a view or a setting gone)
    settings = copy.deepcopy(ST.without_retired(ST.renamed_keys(record.get("settings") or {})))
    made = record.get("appVersion")
    by = f"version {made}" if made else "a version that didn't name itself in its records"
    held = ST.inferred(settings, record.get("meas"))      # (what it was made with all the same: never the default)
    for group, fields in ST.SCHEMA.items():
        have = settings.get(group)
        if not isinstance(have, dict):
            settings[group] = have = {}
        for key, f in fields.items():
            if key not in have and (group, key) in held:
                v = held[(group, key)]
                have[key] = v
                assumed.append({"setting": _where(group, key), "value": v,
                                "words": f"{f.label} ({_where(group, key)}) isn't in the record (made by {by}, before "
                                         f"runs kept it): {v}, as it was made, was {ST.INFERRED_WORD}."})
            elif key not in have:
                have[key] = copy.deepcopy(f.default)
                if ST.shown_only(group, key):        # (what is only shown changes no figure: not said to be assumed;
                    continue                         # a limit or the frequency scale is, as the checks and figures read them)
                assumed.append({"setting": _where(group, key), "value": f.default,
                                "words": f"{f.label} ({_where(group, key)}) isn't in the record (made by {by}): the "
                                         f"program's default, {_shown(f.default)}, was assumed."})
    return settings, assumed


ANSWER_KEYS = ("shownRate", "shownFormat", "volume", "fullScaleV", "shows", "shownFilter", "shownMode", "shownFirmware")


def _kept_answer_settings(settings: dict, assumed: List[dict]) -> None:
    """A recalculation kept as a run: its settings without the DAC's typed answers that own settings filled with the
    program's defaults (listed as assumed), so it holds what the first run kept, no more, and a recalculation of the
    copy gives what the first run would (0.31.0)."""
    filled = {a["setting"][len("dac."):] for a in assumed if str(a.get("setting") or "").startswith("dac.")}
    d = settings.get("dac")
    if isinstance(d, dict) and filled & set(ANSWER_KEYS):
        settings["dac"] = {k: v for k, v in d.items() if not (k in ANSWER_KEYS and k in filled)}


def _kept_answers(results: Any, assumed: List[dict]) -> None:
    """A converter run's record of the DAC's typed answers, analysed again, without those its record did not keep (own
    settings filled them with the program's defaults, each listed as assumed): it is given what it kept (0.31.0)."""
    rec = ((results or {}).get("dac") or {}).get("record") if isinstance(results, dict) else None
    ans = rec.get("answers") if isinstance(rec, dict) else None
    if isinstance(ans, dict):
        filled = {a["setting"][len("dac."):] for a in assumed if str(a.get("setting") or "").startswith("dac.")}
        for k in [k for k in ans if k in filled]:
            del ans[k]


def _shown(v: Any) -> str:
    if v is None:
        return "none"
    if isinstance(v, bool):
        return "on" if v else "off"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def check_changes(settings: dict, changes: Optional[dict]) -> Tuple[dict, List[dict]]:
    """`settings` with `changes` ({group: {key: value}}) applied, each value checked as the settings check it, and the
    list of what changed [{setting, from, to}]. Refused for a setting that says what was captured, a label, one that
    doesn't exist, or a value that doesn't fit."""
    if not changes:
        return settings, []
    if not isinstance(changes, dict) or not all(isinstance(kv, dict) for kv in changes.values()):
        raise Refused("bad_request", "settings is {group: {key: value}}, such as {\"thd\": {\"win\": \"Hann\"}}.")
    out = copy.deepcopy(settings)
    changed: List[dict] = []
    changes = ST.renamed_keys(changes)                    # (a key of an earlier version, dac.readS, under its name now)
    for group, kv in changes.items():
        for key, value in kv.items():
            why = change_refusal(group, key)
            if why is not None:
                raise why
            try:
                v = ST.check_value(group, key, value)
            except ST.SettingsError as e:
                raise Refused("invalid_setting", str(e)) from None
            before = out.setdefault(group, {}).get(key)
            out[group][key] = v
            changed.append({"setting": _where(group, key), "from": before, "to": v})
    try:
        # CCIR-RMS is read RMS [AES17 5.2.7, 5.2.3]: the settings' own rule, the detector it turns listed as changed
        was = ST.ccir_rms_detector(out, changes)
        if was is not None:
            changed.append({"setting": _where("noise", "detector"), "from": was, "to": "RMS"})
        # a digital source's limits only where the change names them, as for a change of settings (the program's own rule)
        ST.check_consistency(out, patch=changes)
    except ST.SettingsError as e:
        raise Refused("invalid_setting", str(e)) from None
    except (KeyError, TypeError, ValueError) as e:     # own_settings fills a record whole: a gap here is refused, not passed
        raise Refused("invalid_setting", f"The settings with these changes can't be checked together ({type(e).__name__}: "
                                         f"{e}): nothing was analysed.") from None
    return out, changed


# -- the comparison with the kept figures -------------------------------------------------------------------------------

def _tree(x: Any) -> Any:
    """What a result is as its record keeps it: through JSON, as Session.add_run writes it."""
    return json.loads(json.dumps(x, default=SR._json_default))


def _number(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


# what a record says beside its figures, never one of them: what a figure was made from (dac.names.stamp: a reading's
# or series' stimulus, a check's evidence), a check's id, outcome, the figures it bears on, what and which channel it is
# about, and the own limit's channels beside a verdict's; a record kept before they were said has none, and is the
# same for that
BESIDE_FIGURES = ("stimulus", "evidence", "id", "outcome", "affects", "about", "channel", "ownPerChannel")


def _differ(a: Any, b: Any, path: str, out: List[str], rounding: bool = False) -> None:
    if isinstance(a, dict) and isinstance(b, dict):
        for k in list(a) + [k for k in b if k not in a]:
            if k in BESIDE_FIGURES and (k not in a or k not in b):
                continue
            if k not in a or k not in b:
                out.append(f"{path}.{k}" if path else str(k))
            else:
                _differ(a[k], b[k], f"{path}.{k}" if path else str(k), out, rounding)
        return
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            out.append(f"{path} (length {len(a)}, kept {len(b)})")
            return
        for i, (x, y) in enumerate(zip(a, b)):
            _differ(x, y, f"{path}[{i}]", out, rounding)
        return
    if isinstance(a, float) and isinstance(b, float) and math.isnan(a) and math.isnan(b):
        return
    if rounding and _number(a) and _number(b):
        if abs(a - b) <= max(RESAMPLER_ABS, RESAMPLER_REL * max(abs(a), abs(b))):
            return
    elif rounding and isinstance(a, str) and isinstance(b, str):
        if "".join(c for c in a if not c.isdigit()) == "".join(c for c in b if not c.isdigit()):
            return
    if type(a) is not type(b) or a != b:
        out.append(path)


def as_read(results: Any) -> Any:
    """A result with the lines of its run's checks as the program reads them now, both sides of a comparison alike: a
    two-ranges check its evidence reads as quiet or confirmed (dac.names.quiet_lines) is "ok" with that outcome, as a run
    made now keeps it, however the run kept it."""
    if not isinstance(results, dict) or not isinstance(results.get("checks"), list):
        return results
    from dac import names as NM
    from dac import text as T
    read = NM.quiet_lines(results)
    if not read:
        return results
    out = dict(results)
    out["checks"] = [dict(c, level="ok", outcome=read[T.minus(str(c.get("text") or ""))])
                     if isinstance(c, dict) and T.minus(str(c.get("text") or "")) in read else c for c in results["checks"]]
    return out


# A result's graph members a version added or took out, by the version: a run kept before (or after) holds them or not as
# its version made it, and their being there or not is no figure that moved. Compared only where both sides hold one.
VERSION_GRAPHS = {"spectrogram": "0.32.0 (a log sweep's spectrogram, added)", "csd": "0.32.0 (the Waterfall, taken out)",
                  "burst": "0.32.0 (Burst decay, taken out)"}


# A result's own members a version took out, by the version: a run kept before holds them; one analysed now doesn't.
# Where the kept one said nothing (null: no gate, no driver's resonance) its being there is no figure that moved, and
# it is not compared; where it said something it is, and what it changed elsewhere (the curve, the summary) counts too.
VERSION_RESULTS = {"gate": "0.33.0 (the Impulse gate of Frequency response, taken out)"}


def _versions_apart(new: Any, kept: Any) -> Tuple[Any, Any]:
    """new and kept ({"results": ...}) less the graph members of VERSION_GRAPHS that only one of them holds, and the
    members of VERSION_RESULTS that the kept one holds as null and the new one lacks."""
    rn = (new or {}).get("results") if isinstance(new, dict) else None
    rk = (kept or {}).get("results") if isinstance(kept, dict) else None
    if not isinstance(rn, dict) or not isinstance(rk, dict):
        return new, kept
    said_nothing = {k for k in VERSION_RESULTS if k not in rn and k in rk and rk[k] is None}
    if said_nothing:
        rk = {k: v for k, v in rk.items() if k not in said_nothing}
        kept = dict(kept, results=rk)
    gn, gk = rn.get("graph"), rk.get("graph")
    if not isinstance(gn, dict) or not isinstance(gk, dict):
        return new, kept
    alone = {k for k in VERSION_GRAPHS if (k in gn) != (k in gk)}
    if not alone:
        return new, kept
    cut = lambda side, g: dict(side, results=dict(side["results"], graph={k: v for k, v in g.items() if k not in alone}))   # noqa: E731
    return cut(new, gn), cut(kept, gk)


def same_figures(new: Any, kept: Any, rounding: bool = False) -> List[str]:
    """Where `new` (a result as analysis gives it) differs from `kept` (as a record holds it): the paths of every
    number, word or list that isn't equal, as stored (NaN equals NaN). Empty: the same, digit for digit. rounding:
    numbers within RESAMPLER_REL (or RESAMPLER_ABS) and words alike but for their digits count as the same (figures
    made by the other resampler). "Exactly" as [design F10 step 1, 3] means it: the stored numbers equal."""
    out: List[str] = []
    new, kept = _versions_apart(new, kept)
    _differ(_tree(new), _tree(kept), "", out, rounding)
    return out


# -- the pairing of an Impedance run with an added mass ------------------------------------------------------------------

def _with_mass(m: str, settings: dict) -> bool:
    return m == "imp" and float((settings.get("imp") or {}).get("mass") or 0.0) > 0       # as Controller._paired asks


def recorded_free_air(record: Optional[dict]) -> Tuple[bool, Optional[dict]]:
    """(known, {"id", "fs", "why"} or None): the free-air run an added-mass Impedance run was paired with, as its record
    holds it: a run kept from a re-analysis carries it whole (freeAir); a paired run's results name the run and its fs
    (results.ts.pairedWith and freeFs, which is all the pairing reads when it pairs). (False, None) where the record
    doesn't say (a run made unpaired): then the rule finds it again."""
    rec = record or {}
    if "freeAir" in rec:
        return True, copy.deepcopy(rec["freeAir"])
    ts = (rec.get("results") or {}).get("ts")
    if isinstance(ts, dict) and ts.get("pairedWith"):
        return True, {"id": ts["pairedWith"], "fs": ts.get("freeFs"), "why": None}
    return False, None


def project_paired(session: "SR.Session") -> Callable[..., dict]:
    """The controller's own pairing rule (Controller._paired and _free_air, the code the app runs) bound to a project
    read here, without the app: an Impedance run with an added mass pairs with the most recent Impedance run before it
    made with none. A free-air run whose record predates its readout is read again with its own settings (the app
    reads it with the page's)."""
    from .controller import Controller
    shim = types.SimpleNamespace(session=session, lock=threading.RLock())

    def analysis_settings(m: str, rid: str) -> dict:
        return own_settings(session.run_record(rid))[0]
    shim._analysis_settings = analysis_settings
    shim._free_air = lambda before: Controller._free_air(shim, before)
    return lambda m, snap, rid=None: Controller._paired(shim, m, snap, rid)


# -- the analysis -------------------------------------------------------------------------------------------------------

def _verdict(m: str, raw: E.Raw, results: dict, s: dict, record: Optional[dict]) -> Optional[dict]:
    """The verdict as the run was graded when kept: against its own limits, none for a run a cancel cut short, and pass or
    fail only for a recipe's step that turned the marginal grade off."""
    from .controller import _graded
    if raw.meta.get("cancelled"):
        return None
    rec = record or {}
    marginal = (rec.get("recipe") or {}).get("marginal") is not False and rec.get("marginal") is not False
    return _graded(m, results, s.get("limits") or {}, s.get("moreLimits"), marginal=marginal)


def _resampler() -> Optional[str]:
    """Which resampler a DAC run's analysis uses on this machine (the compiled one and the NumPy reference agree to
    rounding, not bit for bit): said with a digital run's result, and kept in its record (Session.add_run)."""
    return SR.resampler_in_use()


def analyse_capture(raw: E.Raw, record: Optional[dict], *, changes: Optional[dict] = None,
                    paired: Optional[Callable[..., dict]] = None, rid: Optional[str] = None) -> dict:
    """A capture (`raw`) analysed again with its record's settings (`record`, None for one standing alone), `changes`
    applied. paired(m, settings, rid): the pairing rule for an Impedance run with an added mass (None: no project to
    pair in, and such a run says it is unpaired). Nothing here opens a device: the Raw holds everything
    [design F10 step 1, 2]."""
    m = str((record or {}).get("meas") or raw.meas)
    if m not in E.ANALYSE:
        raise Refused("no_such_measurement", f"{rid or 'The capture'} is a run of {m!r}, which this version of the "
                                             f"program doesn't analyse.", status=409)
    settings, assumed = own_settings(record)
    settings, changed = check_changes(settings, changes)
    asked = {c["setting"] for c in changed}
    assumed = [a for a in assumed if a["setting"] not in asked]     # (a value asked for is used, and said in `changed`)
    made = (record or {}).get("appVersion")
    if record is not None and not made:
        assumed.append({"setting": "appVersion", "value": None,
                        "words": "The record doesn't name the program version that made it (it was kept before "
                                 "records did): its figures may differ from these because the analysis changed since."})
    s = settings
    if _with_mass(m, settings):
        known, free = recorded_free_air(record)
        if known:                                      # as the record holds it: not the project of the moment
            s = dict(settings, _tsFree=free)
        elif paired is not None:
            s = paired(m, settings, rid)
            assumed.append({"setting": "pairedWith", "value": (s.get("_tsFree") or {}).get("id"),
                            "words": "The record doesn't name a free-air run this added-mass run was paired with: the "
                                     "project's rule found it again (the latest Impedance run before it with no mass)."})
        else:
            assumed.append({"setting": "pairedWith", "value": None,
                            "words": "The record doesn't name a free-air run this added-mass run was paired with, and "
                                     "there is no project to look in: it was analysed unpaired."})
    digital = E.is_digital_raw(raw)
    here = _resampler() if digital else None
    rounding = False
    if digital and record is not None:
        was = record.get("resampler")
        if was is None:
            assumed.append({"setting": "resampler", "value": here,
                            "words": f"The record doesn't say which resampler made its figures (it was kept before "
                                     f"records did): this machine's, the {here}, was taken as the same."})
        elif was != here:
            rounding = True
            assumed.append({"setting": "resampler", "value": here,
                            "words": f"The figures were made with the {was} resampler and this machine has the {here} "
                                     f"one: the two agree to rounding, not bit for bit, so the figures are compared to "
                                     f"within a millionth of each and the words but for their digits."})
    watched = _Watched(raw.meta or {})
    seen = E.Raw(raw.meas, raw.fs, raw.arrays, watched)         # a copy of the notes: the analysis can't change the kept
    try:
        results = E.ANALYSE[m](seen, s)
    except Exception as e:                             # noqa: BLE001  (said, not raised: the caller shows why)
        raise Refused("analysis_failed", f"Couldn't analyse {rid or 'the capture'} again: {str(e) or type(e).__name__}",
                      status=500) from e
    for key in sorted(k for k in watched.missing & set(META_ASSUMED) if m not in META_NOT_WRITTEN.get(k, ())):
        value, what = META_ASSUMED[key]
        assumed.append({"setting": f"meta.{key}", "value": value,
                        "words": f"The recording's notes have no {key} (it was kept before they did): {what}."})
    if digital and record is not None:
        _kept_answers(results, assumed)
    verdict = _verdict(m, seen, results, s, record)
    out: Dict[str, Any] = {"runId": rid, "measurement": m, "title": ST.TITLES.get(m, m),
                           "created": (record or {}).get("created"), "settings": settings, "changed": changed,
                           "results": results, "verdict": verdict,
                           "versions": {"record": made, "program": APP_VERSION, "same": made == APP_VERSION},
                           "assumed": assumed, "exact": EXACT_WORDS}
    if "_tsFree" in s:                                 # what an added-mass Impedance run paired with
        out["pairedWith"] = copy.deepcopy(s["_tsFree"])
    if digital:
        out["resampler"] = here
    if record is not None and not changed:
        diff = same_figures({"results": as_read(results), "verdict": verdict},
                            {"results": as_read(record.get("results")), "verdict": record.get("verdict")}, rounding=rounding)
        out["sameAsKept"] = not diff
        out["compared"] = "to rounding" if rounding else "exactly"
        out["differences"] = diff[:DIFFERENCES_SHOWN]
        out["differenceCount"] = len(diff)
    else:
        out["sameAsKept"] = None                       # changed on purpose (or nothing kept to hold it against)
    return out


def analyse_again(session: "SR.Session", rid: str, *, changes: Optional[dict] = None, keep: bool = False,
                  paired: Optional[Callable[..., dict]] = None, lock: Any = None,
                  current: Optional[Callable[[], bool]] = None) -> dict:
    """Run `rid` of an open project analysed again with its own settings (and `changes`, analysis and view settings
    only): its result with the settings used, the versions (the record's and the program's), what was assumed for an
    older record, and whether the figures are those kept. keep: the result stored as a new run naming the run it came
    from (`keptAs` its id); the original's files are never written. paired: the app's pairing rule
    (Controller._paired); None: the same rule bound to this project (project_paired). lock: what the project's
    reads and the keeping are done under (the controller's lock, from the app); the analysis itself runs outside it.
    current: asked under the lock before keeping whether `session` is still the project open (from the app); when it
    is not, nothing is kept (Refused project_changed): a session read before the project was opened again holds an
    index that no longer counts the runs kept since. [design F10 step 1, 2]"""
    lock = lock if lock is not None else _NoLock()
    with lock:
        try:
            record = session.run_record(rid)
        except KeyError:
            raise Refused("no_such_run", f"No run {rid} in this project.", status=404) from None
        try:
            raw = session.raw(rid)
        except KeyError:
            raise Refused("no_recording", f"{rid}'s recording (runs/{rid}.npz) isn't there: nothing to analyse.",
                          status=409) from None
        except Exception as e:                         # noqa: BLE001
            raise Refused("no_recording", f"Couldn't read {rid}'s recording: {e}", status=500) from e
    m = str(record.get("meas") or raw.meas)
    if paired is None and m == "imp":
        paired = project_paired(session)
    out = analyse_capture(raw, record, changes=changes, paired=paired, rid=rid)
    out["keptAs"] = None
    if keep:
        settings = {k: v for k, v in out["settings"].items() if k != "_tsFree"}
        _kept_answer_settings(settings, out["assumed"])   # (a DAC's answers the first run never kept: not kept now either)
        extra: Dict[str, Any] = {"reanalysedFrom": {"id": rid, "created": record.get("created"),
                                                    "appVersion": record.get("appVersion")},
                                 "versions": {"record": record.get("appVersion"), "program": APP_VERSION}}
        for k in ("analyzer", "load", "live"):         # what made the capture, as the original says it
            if record.get(k) is not None:
                extra[k] = copy.deepcopy(record[k])
        if (record.get("recipe") or {}).get("marginal") is False or record.get("marginal") is False:
            extra["marginal"] = False                  # graded pass or fail only, as the recipe's step was: so again
        if "pairedWith" in out:                        # the pairing it was analysed with, so it is exact in its turn
            extra["freeAir"] = copy.deepcopy(out["pairedWith"])
        if out.get("resampler"):
            extra["resampler"] = out["resampler"]
        if out["changed"]:
            extra["changed"] = copy.deepcopy(out["changed"])
        if out["assumed"]:
            extra["assumed"] = copy.deepcopy(out["assumed"])
        what = ", ".join(f"{c['setting']} {_shown(c['to'])}" for c in out["changed"])
        with lock:
            if current is not None and not current():
                raise Refused("project_changed", STALE_WORDS.format(rid=rid), status=409)
            if not any(r.get("id") == rid for r in session.runs):   # trashed while it was analysed: nothing to keep from
                raise Refused("no_such_run", f"{rid} went to the trash while it was recalculated: nothing was kept.",
                              status=409)
            info = session.add_run(m, settings, raw, out["results"], out["verdict"], extra, recording_of=rid)
            session.log("run", f"{ST.TITLES.get(m, m)}: {rid} recalculated" + (f" with {what}" if what else "")
                        + f" and kept as {info['id']}", run=info["id"], source=rid)
        out["keptAs"] = info["id"]
        out["kept"] = info
    return out


class _NoLock:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def for_app(ctl: Any, rid: str, body: Optional[dict]) -> dict:
    """POST /api/v1/runs/{id}/analyse {settings?, keep?} on the app's open project: analyse_again with the controller's
    own pairing rule and lock, a refusal as the controller's ApiError; a kept run wakes the window (its runs list).
    The command in the programming interface of [design F10 step 1, 2]."""
    from .controller import ApiError
    body = body if isinstance(body, dict) else {}
    keep = body.get("keep", False)
    if not isinstance(keep, bool):
        raise ApiError(400, "bad_request", "keep is true or false: whether the result is kept as a new run.")
    with ctl.lock:
        sess = ctl._need_project("analyse a run again")

    def paired(m: str, snap: dict, run: Optional[str] = None) -> dict:
        # the pairing in the project the run was read from: the app's rule while that project is still the one open
        # (asked under the lock, as the rule reads it), else the same rule bound to that project, never another
        # project's free-air run [design F10 step 1, 3]
        with ctl.lock:
            if ctl.session is sess:
                return ctl._paired(m, snap, run)
        return project_paired(sess)(m, snap, run)
    try:
        out = analyse_again(sess, rid, changes=body.get("settings"), keep=keep, paired=paired, lock=ctl.lock,
                            current=lambda: ctl.session is sess)
    except Refused as e:
        raise ApiError(e.status, e.code, e.message) from None
    if out.get("keptAs"):
        with ctl.lock:
            ctl._bump()
    return out


def analyse_file(path, *, changes: Optional[dict] = None) -> dict:
    """A kept capture file (rNNNN.npz) analysed on its own, with no project open: with the record beside it when there
    is one (its settings), else the program's defaults, said in `assumed`. An Impedance run with an added mass has no
    project to pair in here: it says it is unpaired. [design F10 step 1, 4]"""
    try:
        raw, record = SR.read_kept(path)
    except KeyError:
        raise Refused("no_recording", f"There is no capture at {path}.", status=404) from None
    rid = (record or {}).get("id") or Path(path).stem
    out = analyse_capture(raw, record, changes=changes, rid=rid)
    out["keptAs"] = None
    return out


# -- the command line ---------------------------------------------------------------------------------------------------

def _num(x: Any) -> str:
    return "none" if x is None else str(x)


def _text(res: dict) -> str:
    """The result in a few lines a person reads."""
    v = res["versions"]
    lines = [f"{res['runId']}, {res['title']}, recalculated"
             + (" with " + ", ".join(f"{c['setting']} {_shown(c['to'])} (was {_shown(c['from'])})" for c in res["changed"])
                if res["changed"] else " with its own settings"),
             f"Made by version {_num(v['record'])}; analysed by version {v['program']}"
             + ("" if v["same"] else ": the figures may differ because the analysis changed")]
    summary = (res.get("results") or {}).get("summary")
    if summary:
        lines.append(f"Summary: {summary}")
    verdict = res.get("verdict")
    if isinstance(verdict, dict) and "pass" in verdict:
        lines.append("Verdict: " + ("pass" if verdict["pass"] else "fail"))
    if res.get("sameAsKept") is True and res.get("compared") == "to rounding":
        lines.append("The figures are those kept, to rounding (they were made with the other resampler).")
    elif res.get("sameAsKept") is True:
        lines.append("The figures are those kept, digit for digit.")
    elif res.get("sameAsKept") is False:
        lines.append(f"{res['differenceCount']} figures differ from those kept, the first at "
                     + ", ".join(res["differences"][:5]))
    for a in res.get("assumed") or []:
        lines.append(f"Assumed: {a['words']}")
    if res.get("keptAs"):
        lines.append(f"Kept as {res['keptAs']}.")
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m app.reanalyse",
                                 description="Analyse a kept run again from its recording, with its own settings. No "
                                             "analyzer or audio device is opened and nothing plays.")
    ap.add_argument("where", help="a project folder (Name.qa403), or a kept capture file (rNNNN.npz) read on its own")
    ap.add_argument("run", nargs="?", help="the run, rNNNN (with a project folder)")
    ap.add_argument("--set", dest="sets", action="append", default=[], metavar="GROUP.KEY=VALUE",
                    help="an analysis or view setting to read the capture with instead of the run's own (repeatable)")
    ap.add_argument("--keep", action="store_true", help="keep the result as a new run of the project naming its source")
    ap.add_argument("--json", action="store_true", help="print the whole result as JSON")
    a = ap.parse_args(argv)
    try:
        changes = parse_sets(a.sets)
        where = Path(a.where).expanduser()
        if where.is_file():
            if a.keep:
                raise Refused("bad_request", "--keep needs the project: give its folder and the run, not the capture file.")
            res = analyse_file(where, changes=changes)
        else:
            if not a.run:
                raise Refused("bad_request", "Name the run to analyse again: python -m app.reanalyse PROJECT_FOLDER rNNNN.")
            try:
                sess = SR.read_project(where)
            except KeyError:
                raise Refused("no_such_project", f"There is no project at {where}.", status=404) from None
            except SR.SessionUnreadable as e:
                raise Refused("session_unreadable", str(e), status=409) from None
            if a.keep and SR.project_in_use(sess.path):
                raise Refused("project_in_use", IN_USE_WORDS, status=409)
            held = sess.hold() if a.keep else False   # nobody opens it in the app while the run is being kept
            if a.keep and not held:
                if SR.project_in_use(sess.path):
                    raise Refused("project_in_use", IN_USE_WORDS, status=409)
                raise Refused("project_not_writable", UNHELD_WORDS, status=409)
            if held:
                try:
                    sess.reread()                     # under the hold: the runs kept by whoever held it last are counted
                except (KeyError, SR.SessionUnreadable) as e:
                    sess.release()
                    raise Refused("session_unreadable", f"The project at {where} can't be read again: {e}",
                                  status=409) from None
            try:
                res = analyse_again(sess, a.run, changes=changes, keep=a.keep)
            finally:
                sess.release()
    except Refused as e:
        print(f"Refused ({e.code}): {e.message}", file=sys.stderr)
        return 2 if e.status < 500 else 1
    if a.json:
        print(json.dumps(res, default=SR._json_default, ensure_ascii=False, indent=1))
    else:
        print(_text(res))
    return 0


if __name__ == "__main__":
    sys.exit(main())
