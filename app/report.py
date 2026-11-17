"""Reports: CSV (one file per run, every reading and graph point) and PDF, written to the session's reports folder.
The PDF is built from sections: a cover (the session, the analyzer), a summary of the runs and their verdicts, the
results graded against their limits, a contents page, a page per run (its graph, readings, checks, settings and note,
each optional; readings that don't fit continue on a page of their own; further views of the run two to a page; a
harmonics chart and table), the runs of a measurement together on one chart, and the project's log; in colour or black
and white. A recipe's runs come together under their recipe run (its heading on the first page of them, each run titled
by its step), and a run at every level's rounds under their series (a page listing every round, those that couldn't
run too). Pages are numbered; the contents page gets its numbers from a first pass that lays the report out without
drawing it."""
from __future__ import annotations

import copy
import datetime as _dt
import functools
import math
import re
from pathlib import Path
from typing import List, Optional

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt                                            # noqa: E402
from matplotlib.backends.backend_pdf import PdfPages                       # noqa: E402
from matplotlib.font_manager import FontProperties                         # noqa: E402

from . import APP_VERSION                                                  # noqa: E402
from . import plots                                                        # noqa: E402
from . import settings as ST                                               # noqa: E402
from . import words as W                                                   # noqa: E402
from .controller import ApiError                                           # noqa: E402
from .readings import analyzer_line as _analyzer_line, drive_line, levels_text, readings_rows, write_csv   # noqa: E402,F401



class _Book:
    """The PDF being written, page by page. Dry: laid out but not drawn or saved (to learn the page numbers)."""

    def __init__(self, pdf, dry: bool):
        self.pdf, self.dry, self.pages = pdf, dry, 0

    def save(self, fig) -> None:
        self.pages += 1
        if not self.dry:
            fig.text(0.92, 0.025, str(self.pages), fontsize=8, ha="right", color="0.35")
            self.pdf.savefig(fig)
        plt.close(fig)


# -- text measured as it is drawn: lines wrapped to the room they have, nothing cut at an edge ------------------------------
PAGE_W, PAGE_H = 8.27, 11.69                        # inches, A4
LEFT, RIGHT, BOTTOM = 0.08, 0.92, 0.06              # the page's text margins, as shares of the page
_RENDERER = None
_FONTS: dict = {}


@functools.lru_cache(maxsize=50000)
def _width(text: str, size: float, weight: str = "normal", style: str = "normal") -> float:
    """A line of text's width as drawn in the PDF (the font's own outlines, unhinted), as a share of the page's width."""
    global _RENDERER
    if _RENDERER is None:
        from matplotlib.textpath import TextToPath
        _RENDERER = TextToPath()
    key = (size, weight, style)
    if key not in _FONTS:
        _FONTS[key] = FontProperties(size=size, weight=weight, style=style)
    w, _, _ = _RENDERER.get_text_width_height_descent(str(text), _FONTS[key], ismath=False)
    return w / 72.0 / PAGE_W


def _line_h(size: float) -> float:
    """The pitch of wrapped lines of text at this size, as a share of the page's height."""
    return size * 1.3 / 72.0 / PAGE_H


def _wrap(text, width: float, size: float, weight: str = "normal", style: str = "normal", indent: str = "") -> List[str]:
    """Text broken into lines no wider than `width` (a share of the page's width) as drawn: at spaces, and inside a word
    only where one word alone is wider. Never cut."""
    out: List[str] = []
    for para in str(text).split("\n"):
        lead = para[:len(para) - len(para.lstrip(" "))]          # a sub-row's indent kept, on every line of it
        para, indent = para[len(lead):], lead + indent
        cur = lead
        for word in para.split(" "):
            cand = cur + word if not cur.strip() else cur + " " + word
            if _width(cand, size, weight, style) <= width or not cur.strip():
                cur = cand
            else:
                out.append(cur)
                cur = indent + word
            while _width(cur, size, weight, style) > width and len(cur) > 1:          # one word wider than the room: broken
                k = len(cur) - 1
                while k > 1 and _width(cur[:k], size, weight, style) > width:
                    k -= 1
                out.append(cur[:k])
                cur = indent + cur[k:]
        out.append(cur)
    return out or [""]


def _put(fig, x: float, y: float, lines: List[str], size: float, step: Optional[float] = None, **kw) -> float:
    """Lines drawn from y down; returns the y under the last. Drawn as plain text (a $ is a $, not mathematics)."""
    step = _line_h(size) if step is None else step
    for ln in lines:
        if fig is not None:
            fig.text(x, y, ln, fontsize=size, parse_math=False, **kw)
        y -= step
    return y


def _text_page(book, lines, title):
    """Lines of text (None: a gap; "**": bold; a pair: the second at the right margin), wrapped to the page as drawn and
    continuing on further pages as needed."""
    fig, y = None, 0.0
    size, step = 9.5, 0.022
    num_w = _width("0000", size) + 0.02            # room kept for a page number, whatever it is (the first pass counts lines)

    def new_page(t):
        f = plt.figure(figsize=(PAGE_W, PAGE_H))
        tl = _wrap(t, RIGHT - LEFT, 16, "bold")
        yy = _put(f, LEFT, 0.94, tl, 16, weight="bold")
        return f, yy - 0.018
    first = True
    for ln in list(lines) + ["\x00end"]:
        if ln == "\x00end":
            if fig is not None:
                book.save(fig)
            break
        if ln is None:
            parts, bold, right = [], False, None
        elif isinstance(ln, tuple):
            parts, bold, right = _wrap(ln[0], RIGHT - LEFT - num_w, size), False, str(ln[1])
        else:
            bold = ln.startswith("**")
            parts, right = _wrap(ln.strip("*"), RIGHT - LEFT, size, "bold" if bold else "normal", indent="      "), None
        need = 0.012 if ln is None else step * len(parts)
        if fig is None or y - need < BOTTOM:
            if fig is not None:
                book.save(fig)
            fig, y = new_page(title if first else (title if title.endswith("(continued)") else title + " (continued)"))
            first = False
            if ln is None:
                continue
        if ln is None:
            y -= 0.012
            continue
        if right is not None:
            fig.text(RIGHT, y, right, fontsize=size, ha="right", parse_math=False)
        y = _put(fig, LEFT, y, parts, size, step, weight="bold" if bold else "normal")


SECTIONS = ("cover", "summary", "grades", "contents", "graph", "harmonics", "readings", "checks", "settings", "notes", "combined", "log")
DEFAULT_SECTIONS = {k: k not in ("log", "contents", "harmonics", "combined") for k in SECTIONS}
SCOPES = ("shown", "latest", "all")
STATE_WORDS = {"done": "ran through", "failed": "couldn't run", "stopped": "stopped at a failed step", "cancelled": "cancelled"}
KEPT = 200                      # the recipe runs a project keeps (the newest)
MARGIN_DB = 3.0                 # a result that passes by less than this is marginal
RATIO = ("wave", "pop", "wf")   # limits that are a percentage or a voltage: compared as a ratio, in dB
TOLERANCE = ("fr",)             # a limit that is itself a +/- dB tolerance: the room is the dB left of it
TOLERANCE_USED = 0.75           # a tolerance more than this share used is marginal (the margin in dB is for absolute limits)
UNITS = {"thd": "dB", "fr": "dB", "noise": "dBV", "tvf": "dB", "tvl": "dB", "imd": "dB", "xtalk": "dB", "wave": "%", "pop": "V", "wf": "%"}


def grade(meas: str, verdict: Optional[dict], margin_db: float = MARGIN_DB) -> Optional[dict]:
    """A verdict graded: pass, marginal or fail, from the verdict's own pass (which counts the limits on readings and the
    limit curve too), and by how much: dB of room against the page's own limit (the worse channel; a percentage or a
    voltage compared with its limit as a ratio; a +/- dB tolerance as the dB left of it; a limit the reading must reach,
    as the S/N against a reference, by how far the worse channel is over it), None where the page has no own limit.
    Marginal: a +/- dB tolerance more than three quarters used; any other limit passed by less than the margin. Rules
    and curves that failed are listed."""
    if not verdict:
        return None
    unit = UNITS.get(meas, "dB")
    failed = [x.get("reading") or x.get("metric") or "a reading" for x in (verdict.get("more") or []) if x.get("ok") is False]
    curve = verdict.get("curve")
    if curve is not None and not curve.get("pass"):
        failed.append("the limit curve")
    by, used = None, None
    lim = verdict.get("limit")
    if verdict.get("values") and lim is not None:
        lim = float(lim)
        vals = [float(v) for v in verdict["values"].values()]
        worst = max(vals)
        if verdict.get("atLeast"):
            by = min(vals) - lim                          # a floor (S/N against the reference): how far the worse is over it
            unit = "dB"
        elif meas in TOLERANCE:
            by = lim - worst                              # dB of tolerance left (not 20 log of a ratio of dBs)
            used = worst / lim if lim > 0 else None
        elif meas in RATIO:
            by = 200.0 if worst <= 0 else (-200.0 if lim <= 0 else 20 * math.log10(lim / worst))
        else:
            by = lim - worst
        by = max(-200.0, min(200.0, by))
    passed = bool(verdict["pass"]) if "pass" in verdict else (by is None or by >= 0)
    if not passed:
        grade_ = "fail"
    elif used is not None:
        grade_ = "marginal" if used > TOLERANCE_USED else "pass"
    else:
        grade_ = "marginal" if (by is not None and by < margin_db) else "pass"
    return {"grade": grade_, "byDb": None if by is None else round(by, 2), "metric": verdict.get("metric"),
            "limit": lim, "unit": unit, "values": dict(verdict.get("values") or {}), "failed": failed,
            "atLeast": bool(verdict.get("atLeast")), "used": None if used is None else round(used, 3),
            "more": sum(1 for x in (verdict.get("more") or []) if x.get("ok") is not None),
            "morePassed": sum(1 for x in (verdict.get("more") or []) if x.get("ok"))}


def _pick(ctl, run_ids, scope) -> List[str]:
    """The runs a report covers: as listed, or those on show, the latest of each measurement, or every run."""
    if run_ids is not None:
        return list(run_ids)
    if scope == "all":
        return [r["id"] for r in ctl.session.runs]
    if scope == "latest":
        last = {}
        for r in ctl.session.runs:
            last[r["meas"]] = r["id"]
        return [last[m] for m in ST.MEASUREMENTS if m in last]
    return [ctl.current[m] for m in ST.MEASUREMENTS if ctl.current[m]]


def _views_for(m: str, settings: dict, views) -> List[str]:
    """The views of a run a report draws: the one its settings show (the default, "shown"), every one ("all"), or the
    ones named ({measurement: [view]}, by the plot's name or the setting's label; a plain list: wherever they apply)."""
    own = plots.default_view(m, settings)
    if views in (None, "", "shown"):
        return [own]
    if views == "all":
        return [own] + [v for v in plots.VIEWS[m] if v != own]
    strict = isinstance(views, dict)
    want = views.get(m) if strict else views
    if want is None:
        return [own]
    if isinstance(want, str):
        want = [want]
    if not isinstance(want, (list, tuple)):
        raise ApiError(400, "bad_views", 'views is "shown", "all", a list of views, or {measurement: [views]}.')
    keys = []
    for v in want:
        key = v if v in plots.VIEWS[m] else plots.VIEW_MAP[m].get(str(v))
        if key is None:
            if strict:
                raise ApiError(400, "bad_view", f"{ST.TITLES[m]} has no view {v!r}: " + ", ".join(plots.VIEWS[m]) + ".")
            continue
        if key not in keys:
            keys.append(key)
    return keys or [own]


def _run_name(rec: dict, title: str = "") -> str:
    """A run as a report names it: its id, with its own name, its load (unless `title`, what the run is headed by, names
    it already: a step "into 4 Ω") and its place in a nested sweep, if any."""
    bits = [rec["id"]]
    if rec.get("name"):
        bits.append("“" + str(rec["name"]) + "”")
    if rec.get("load") and not re.search(r"(?<![\d.])" + re.escape(f"{rec['load']:g} Ω"), title):
        bits.append(f"{rec['load']:g} Ω")
    if rec.get("nest"):
        bits.append(str(rec["nest"].get("label", "")))
    return " · ".join(b for b in bits if b)


# -- recipe runs: the report groups a recipe's runs under it, and a run at every level's rounds under their series --------
def _ref(rec: dict) -> Optional[dict]:
    """The recipe run a run was a step of (its record's `recipe`), or None for a run of its own."""
    ref = rec.get("recipe")
    return ref if isinstance(ref, dict) and ref.get("run") else None


def _run_title(rec: dict) -> str:
    """What a run's page is headed by: its step's name for a recipe's step, else its measurement."""
    ref = _ref(rec)
    return str(ref.get("stepName")) if ref and ref.get("stepName") else ST.TITLES[rec["meas"]]


def _run_label(rec: dict) -> str:
    """A run named with its recipe's step, where it was one: 'r0003 · 8 Ω · Gain and distortion at 1 W'."""
    if _ref(rec) is None:
        return _run_name(rec)
    head = _run_title(rec)
    return f"{_run_name(rec, head)} · {head}"


def _series_groups(rr: List[dict]) -> List[List[dict]]:
    """The project's runs at every level in turn: the rounds kept one after another under one job. A job id met again
    with its round count starting over (a project from before job ids were kept across launches) starts a new series."""
    groups: List[List[dict]] = []
    cur: Optional[List[dict]] = None
    for e in rr:
        s = e.get("series")
        if not isinstance(s, dict):
            cur = None
            continue
        if cur is not None and cur[-1].get("job") == e.get("job") and int(s.get("index") or 0) != 0:
            cur.append(e)
        else:
            cur = [e]
            groups.append(cur)
    return groups


def _q_number(q) -> Optional[int]:
    """A recipe run's number (q0007: 7), or None."""
    m = re.fullmatch(r"q(\d+)", str(q or ""))
    return int(m.group(1)) if m else None


def _stand_in(ref: dict, rr: List[dict]) -> dict:
    """A recipe run the project has no entry for, from what its run's record says of it. `missing`: "old", one older
    than the oldest the project keeps (it keeps the newest 200, and this one went); "unknown", any other."""
    n, kept = _q_number(ref["run"]), [k for k in (_q_number(x.get("id")) for x in rr) if k is not None]
    e = {"id": ref["run"], "recipe": ref.get("id"), "name": ref.get("name") or ref.get("id") or "a recipe",
         "missing": "old" if n is not None and kept and n < min(kept) else "unknown", "levels": dict(ref.get("levels") or {})}
    if ref.get("pass") is not None:
        e["series"], e["levelText"] = {"index": ref["pass"], "of": None}, ref.get("level")
    return e


def _live(ctl) -> Optional[dict]:
    """The recipe run in progress in this project (a recipe running, or waiting at a prompt between its steps) as an
    entry like a kept one, with `live` and `at` (the step it is at): a recipe run is kept when it ends, but its runs are
    in the project as they are made. None when no recipe is running here."""
    job = getattr(ctl, "job", None)
    if job is None or getattr(job, "kind", None) != "recipe" or job.state not in ("running", "waiting"):
        return None
    if getattr(job, "session", None) is not None and job.session is not ctl.session:
        return None                                    # it runs in another project than the one open
    p = job.public()
    ref = p.get("recipe") or {}
    if not ref.get("run"):
        return None
    s = p.get("series") if isinstance(p.get("series"), dict) else None
    k = int(s.get("index") or 0) if s else 0
    rows = [r for r in p.get("results") or [] if r.get("step") is not None and int(r.get("pass") or 0) == k]   # this round's
    verdicts = [(r.get("verdict") or {}).get("pass") for r in rows]
    prog = p.get("progress") or {}
    e = {"id": ref["run"], "recipe": ref.get("id"), "name": ref.get("name") or ref.get("id"), "job": p.get("id"),
         "state": p.get("state"), "live": True, "started": getattr(job, "pass_started", None) or p.get("created"),
         "passed": verdicts.count(True), "failed": verdicts.count(False),
         "at": {"index": int(prog.get("index") or 0), "of": prog.get("of")}}
    if ref.get("levels"):
        e["levels"] = dict(ref["levels"])
    if s:
        e["series"] = {"level": s.get("level"), "index": k, "of": s.get("of")}
        if s.get("skipped"):
            e["series"]["skipped"] = [dict(x) for x in s["skipped"] if isinstance(x, dict)]
    return e


def _round_level(e: dict) -> str:
    """The entry a round ran at, in words."""
    s = e.get("series") or {}
    return str((e.get("levels") or {}).get(s.get("level")) or e.get("levelText") or "")


def _round_words(e: dict) -> str:
    """'round 2 of 3', or 'round 2' where the count isn't known."""
    s = e.get("series") or {}
    k = int(s.get("index") or 0) + 1
    return f"round {k} of {s['of']}" if s.get("of") else f"round {k}"


def _recipe_title(e: dict, own_round: bool = True) -> str:
    """A recipe run's heading: '“Line stage” · round 2 of 3 · at 1 V' (a round of a series), '“Line stage” · at 1 V'."""
    bits = [f"“{e.get('name') or e.get('recipe') or 'a recipe'}”"]
    if isinstance(e.get("series"), dict):
        if own_round:
            bits.append(_round_words(e))
        lv = _round_level(e)
    else:
        lv = levels_text(e.get("levels"))
    if lv:
        bits.append(f"at {lv}")
    return " · ".join(bits)


def _note_of(e: dict) -> str:
    """A recipe run's note, without the "Round 2 of 3, at 20 W, " its heading says already."""
    note = W.minus(str(e.get("note") or "").strip())
    s = e.get("series")
    if isinstance(s, dict) and note:
        for word in ("Round", "Pass"):
            lead = f"{word} {int(s.get('index') or 0) + 1} of {s.get('of')}, at {_round_level(e)}, "
            if note.startswith(lead) and len(note) > len(lead):
                return note[len(lead)].upper() + note[len(lead) + 1:]
    return note


def _couldnt_steps(e: dict) -> List[tuple]:
    """The steps of a recipe run that couldn't run while the rest of it went on (step state failed): [(index, step)]."""
    return [(i, x) for i, x in enumerate(e.get("steps") or []) if isinstance(x, dict) and x.get("state") == "failed"]


_COULDNT_LEAD = re.compile(r"\b\d+ of \d+ steps? couldn['’]t run: ")


def _outcome(e: dict) -> str:
    """How a recipe run ended, in words: 'ran through, 2 passed, 0 failed', "couldn't run: why", "ran, 1 of 2 steps
    couldn't run, 1 passed, 0 failed. Step 1, …: why", 'cancelled (the hookup was withdrawn), 0 passed, 0 failed', or
    one still going: 'in progress, waiting at step 2 of 2: 1 passed, 0 failed so far'."""
    if e.get("missing") == "old":
        return f"no longer kept in the project (the newest {KEPT} recipe runs are kept)"
    if e.get("missing"):
        return "not among the project's kept recipe runs"
    if e.get("live"):
        at = e.get("at") or {}
        where = f", {'waiting at' if e.get('state') == 'waiting' else 'at'} step {int(at.get('index') or 0) + 1} of {at['of']}" if at.get("of") else ""
        return f"in progress{where}: {e.get('passed', 0)} passed, {e.get('failed', 0)} failed so far"
    st = str(e.get("state") or "")
    note = _note_of(e)
    if st == "failed":
        return STATE_WORDS[st] + (f": {note}" if note else "")
    words = STATE_WORDS.get(st, st)
    if st == "cancelled":                              # why, where something other than a Stop cancelled it: said once
        m = re.search(r"(?:^|\s)Cancelled: (.+?)\.?$", note, re.S)
        if m:
            words, note = f"{words} ({m.group(1).strip()})", note[:m.start()].strip()
    bad = _couldnt_steps(e)
    if bad:                                            # it went on past steps that couldn't run: it didn't run through
        n = sum(1 for x in e.get("steps") or [] if isinstance(x, dict) and x.get("state") != "once")
        words = ("ran" if st == "done" else words) + f", {len(bad)} of {n} step{'' if n == 1 else 's'} couldn't run"
        if _COULDNT_LEAD.search(note):
            note = _COULDNT_LEAD.sub("", note, count=1)          # the count is said already; each step's reason stays
        elif "couldn't run" not in note and "couldn’t run" not in note:
            why = "; ".join(f"Step {i + 1}, {x.get('name') or ''}: {W.minus(str(x.get('why') or 'no reason kept')).rstrip('.')}" for i, x in bad)
            note = f"{note} {why}.".strip()
    words += f", {e.get('passed', 0)} passed, {e.get('failed', 0)} failed"
    return words + (f". {note}" if note else "")


def _outcome_sentence(e: dict) -> str:
    """How a recipe run ended, as a sentence's end: 'it was cancelled (…)', 'it is in progress, …', "it couldn't run: …"."""
    return ("it is " if e.get("live") else "it was " if e.get("state") == "cancelled" else "it ") + _outcome(e).rstrip(".")


def _series_title(rounds: List[dict], label: str) -> str:
    """A series' heading: '“Line stage” at each entry of “Measurement level” in turn'."""
    return f"“{rounds[0].get('name') or rounds[0].get('recipe') or 'a recipe'}” at each entry of “{label}” in turn"


def _round_kind(e: dict) -> str:
    """How a round counts in its series, as the Recipes card counts it: couldn't (it couldn't run, or a step of it
    couldn't while the rest went on), cancelled, stopped (at a failed step), done (ran through), or live (in progress)."""
    if e.get("live"):
        return "live"
    if e.get("state") == "failed" or _couldnt_steps(e):
        return "failed"
    return str(e.get("state") or "")


def _series_count(rounds: List[dict]) -> str:
    """How a series went, counted: '3 rounds, 2 ran through, 1 couldn't' (a round with a step that couldn't run is one
    that couldn't run through); one still going: '2 of 3 rounds, 1 ran through, 1 in progress'."""
    n = len(rounds)
    of = max([int((e.get("series") or {}).get("of") or 0) for e in rounds] or [0])
    kinds = [_round_kind(e) for e in rounds]
    bits = [(f"{n} of {of} rounds" if of > n else f"{n} round{'' if n == 1 else 's'}"), f"{kinds.count('done')} ran through"]
    for st, word in (("failed", "couldn't"), ("stopped", "stopped at a failed step"), ("cancelled", "cancelled"), ("live", "in progress")):
        if kinds.count(st):
            bits.append(f"{kinds.count(st)} {word}")
    return ", ".join(bits)


def _skipped(rounds: List[dict]) -> str:
    """The entries a series left out because they came to the same level as another (its rounds' series.skipped), in
    words, or ""."""
    seen: List[str] = []
    for e in rounds:
        for x in ((e.get("series") or {}).get("skipped") or []):
            if isinstance(x, dict) and x.get("entry"):
                t = f"{x['entry']} was left out: on this project it comes to the same level as {x.get('same') or 'another entry'}."
                if t not in seen:
                    seen.append(t)
    return " ".join(seen)


def _blocks(recs: List[dict], rr: List[dict], one_round: bool = False) -> List[dict]:
    """The report's runs as it prints them, in the order their first run comes: a series ({kind: series, rounds: every
    round it kept, those that kept no runs too, recs: {q id: [run]}}), a recipe run ({kind: recipe, entry, recs}) or a
    run of its own ({kind: run, rec}). one_round: a report of one recipe run, its series' other rounds left out."""
    by_id = {e.get("id"): e for e in rr}
    groups = _series_groups(rr)
    series_of = {e.get("id"): k for k, g in enumerate(groups) for e in g}
    blocks: List[dict] = []
    where: dict = {}
    for rec in recs:
        ref = _ref(rec)
        if ref is None:
            blocks.append({"kind": "run", "rec": rec})
            continue
        q = ref["run"]
        if q in series_of and not one_round:
            key = ("series", series_of[q])
            if key not in where:
                where[key] = len(blocks)
                blocks.append({"kind": "series", "group": series_of[q], "rounds": groups[series_of[q]], "recs": {}})
            blocks[where[key]]["recs"].setdefault(q, []).append(rec)
            continue
        key = ("recipe", q)
        if key not in where:
            where[key] = len(blocks)
            blocks.append({"kind": "recipe", "entry": by_id.get(q) or _stand_in(ref, rr), "recs": []})
        blocks[where[key]]["recs"].append(rec)
    return blocks


def _recipe_runs_in(blocks: List[dict]) -> List[str]:
    """The recipe runs a report lists, rounds that kept no runs among them: [q id]."""
    out: List[str] = []
    for b in blocks:
        for e in (b["rounds"] if b["kind"] == "series" else [b["entry"]] if b["kind"] == "recipe" else []):
            if e.get("id") not in out:
                out.append(e.get("id"))
    return out


def _level_label(ctl, e: dict) -> str:
    """The name the level a series stepped through goes by (its label in the recipe), else its name."""
    name = str((e.get("series") or {}).get("level") or "")
    try:
        decl = ((ctl._stored_recipe(e.get("recipe")).get("levels") or {}).get(name) or {})
        return str(decl.get("label") or name or "its level")
    except Exception:                                  # noqa: BLE001  (the recipe deleted since, or renamed)
        return name or "its level"


def _scoped(ctl, rr: List[dict], recipe_run: Optional[str], series: Optional[str]) -> List[str]:
    """The runs of one recipe run (recipeRun) or of a series (series: its rounds' job), those still in the project, in
    the order they were made."""
    if recipe_run is not None:
        e = next((x for x in rr if x.get("id") == recipe_run), None)
        if e is None:
            raise ApiError(404, "no_such_recipe_run", f"No recipe run {recipe_run} in this project: GET /api/v1/recipe-runs lists them.")
        wanted, what = [e], recipe_run
    else:
        groups = [g for g in _series_groups(rr) if g[0].get("job") == series]
        if len(groups) > 1:
            raise ApiError(409, "ambiguous_series", f"{series} names {len(groups)} series in this project (its job id was used again "
                           "after a restart, before ids were kept across launches): report one of their recipe runs with recipeRun ("
                           + "; ".join(", ".join(e["id"] for e in g) for g in groups) + ").")
        if not groups:
            single = [x.get("id") for x in rr if x.get("job") == series]
            if single:                                 # the job of a recipe run on its own: not taken for a series
                raise ApiError(404, "no_such_series", f"{series} is not a run at every level in turn: it ran the recipe run "
                               f"{', '.join(single)} on its own. Report it with recipeRun \"{single[-1]}\".")
            raise ApiError(404, "no_such_series", f"No series {series} in this project: a series is named by its recipe runs' job "
                           "(GET /api/v1/recipe-runs lists them).")
        wanted, what = groups[0], f"the series {series}"
    qs = {x.get("id") for x in wanted}
    have = [r["id"] for r in ctl.session.runs]
    ids = {st.get("runId") for x in wanted for st in (x.get("steps") or []) if st.get("runId")}
    ids |= {r["id"] for r in ctl.session.runs if isinstance(r.get("recipe"), dict) and r["recipe"].get("run") in qs}
    out = [rid for rid in have if rid in ids]          # still in the project (a run moved to the trash is left out)
    if not out:
        if ids:
            raise ApiError(409, "nothing_to_report", f"The runs of {what} are no longer in the project (deleted, or in its trash).")
        if len(wanted) == 1:
            raise ApiError(409, "nothing_to_report", f"{wanted[0].get('id')} "
                           f"{'has kept no runs yet' if wanted[0].get('live') else 'kept no runs'}: {_outcome_sentence(wanted[0])}.")
        raise ApiError(409, "nothing_to_report", f"{what[0].upper()}{what[1:]} "
                       f"{'has kept no runs yet' if any(x.get('live') for x in wanted) else 'kept no runs'}: {_series_count(wanted)}.")
    return out


def make_report(ctl, fmt: str = "both", run_ids: Optional[List[str]] = None, scope: Optional[str] = None,
                sections: Optional[dict] = None, theme: str = "light", title: Optional[str] = None, views=None,
                margin_db: Optional[float] = None, recipe_run: Optional[str] = None, series: Optional[str] = None) -> dict:
    """The runs: those listed (run_ids), a scope (on show, the latest of each measurement, every run), one recipe run's
    (recipe_run, its q id) or a series' (series: the job id its rounds were kept under); one way only."""
    if fmt not in ("pdf", "csv", "both"):
        raise ApiError(400, "bad_format", "format is pdf, csv or both")
    named = [k for k, v in (("runIds", run_ids), ("scope", scope), ("recipeRun", recipe_run), ("series", series)) if v is not None]
    if len(named) > 1:
        raise ApiError(400, "bad_request", f"Name the runs to report one way: {' or '.join(named)}, not more than one.")
    if scope is not None and scope not in SCOPES:
        raise ApiError(400, "bad_scope", "scope is shown, latest or all (one recipe run: recipeRun; a series: series)")
    if recipe_run is not None and (not isinstance(recipe_run, str) or not recipe_run.strip()):
        raise ApiError(400, "bad_request", "recipeRun is a recipe run's id, such as \"q0003\" (GET /api/v1/recipe-runs lists them).")
    if series is not None and (not isinstance(series, str) or not series.strip()):
        raise ApiError(400, "bad_request", "series is the job id a run at every level in turn kept its rounds under, such as \"j0004\" "
                       "(a recipe run's job).")
    if theme not in ("light", "bw"):
        raise ApiError(400, "bad_theme", "theme is light or bw")
    sec = dict(DEFAULT_SECTIONS)
    for k, v in (sections or {}).items():
        if k not in SECTIONS:
            raise ApiError(400, "bad_section", f"sections are {', '.join(SECTIONS)}")
        sec[k] = bool(v)
    try:
        margin = MARGIN_DB if margin_db is None else float(margin_db)
    except (TypeError, ValueError):
        raise ApiError(400, "bad_margin", "marginDb is a number of dB.")
    if not 0 <= margin <= 40:
        raise ApiError(400, "bad_margin", "marginDb is 0 to 40 dB.")
    if views is not None and not isinstance(views, (str, list, tuple, dict)) or isinstance(views, str) and views not in ("", "shown", "all"):
        raise ApiError(400, "bad_views", 'views is "shown", "all", a list of views, or {measurement: [views]}.')
    if isinstance(views, dict) and any(m not in ST.MEASUREMENTS for m in views):
        raise ApiError(400, "bad_views", "views names measurements: " + ", ".join(ST.MEASUREMENTS) + ".")
    title = (str(title).strip() if title else "") or "QA403 measurement report"
    if run_ids is not None:
        if not isinstance(run_ids, (list, tuple)) or not all(isinstance(r, str) for r in run_ids):
            raise ApiError(400, "bad_request", "runIds is a list of run ids, such as [\"r0001\"].")
    with ctl.lock:
        ctl._need_project("make a report")
        rr = copy.deepcopy(ctl.session.data.get("recipeRuns") or [])
        live = _live(ctl)                              # a recipe run in progress: its runs so far, under it, as it stands
        if live is not None and not any(x.get("id") == live["id"] for x in rr):
            rr.append(live)
        if recipe_run is not None or series is not None:
            ids = _scoped(ctl, rr, recipe_run.strip() if recipe_run else None, series.strip() if series else None)
        else:
            ids = _pick(ctl, run_ids, scope or "shown")
        if not ids:                                    # an empty runIds is refused too, not taken for the runs on show
            raise ApiError(409, "nothing_to_report", "No runs to report: run a measurement first." if run_ids is None else
                           "No runs to report: runIds names none. List the runs to report, or leave runIds out for the runs on show.")
        recs = []
        for rid in ids:
            try:
                recs.append(ctl.session.run_record(rid))
            except KeyError:
                raise ApiError(404, "no_such_run", f"No run {rid}.")
        run_views = {rec["id"]: _views_for(rec["meas"], rec["settings"], views) for rec in recs}
        blocks = _blocks(recs, rr, one_round=recipe_run is not None)
        labels = {b["group"]: _level_label(ctl, b["rounds"][0]) for b in blocks if b["kind"] == "series"}
        entry_of = {e.get("id"): e for e in rr}
        session = dict(ctl.settings["session"])
        analyzer_line = _analyzer_line(recs, ctl)
        log = list(ctl.session.data.get("log", []))[-120:]
        base = ctl.session.reports_dir() / _dt.datetime.now().strftime("%Y-%m-%d_%H%M%S")
        out_dir, k = base, 2
        while out_dir.exists():                        # two reports in the same second: never write over the first
            out_dir, k = base.with_name(f"{base.name}-{k}"), k + 1
        out_dir.mkdir(parents=True)
    grades = []
    for rec in recs:
        g = grade(rec["meas"], rec.get("verdict"), margin)
        if g is not None:
            grades.append(dict(g, runId=rec["id"], measurement=rec["meas"]))
    files, pages = [], 0
    if fmt in ("csv", "both"):
        for rec in recs:
            p = out_dir / f"{rec['id']}_{rec['meas']}.csv"
            write_csv(p, rec["meas"], rec, entry_of.get((_ref(rec) or {}).get("run")))
            files.append(str(p))
    if fmt in ("pdf", "both"):
        p = out_dir / "report.pdf"
        job = {"recs": recs, "sec": sec, "theme": theme, "title": title, "session": session, "analyzer": analyzer_line,
               "log": log, "views": run_views, "grades": grades, "margin": margin, "blocks": blocks, "labels": labels}
        toc = _write(_Book(None, True), job, None) if sec["contents"] else []      # a first pass for the page numbers
        with PdfPages(p) as pdf:
            book = _Book(pdf, False)
            _write(book, job, toc)
            pages = book.pages
        files.append(str(p))
    with ctl.lock:
        ctl.session.log("report", f"Report: {', '.join(Path(f).name for f in files)}", dir=str(out_dir))
    return {"dir": str(out_dir), "files": files, "runs": [r["id"] for r in recs], "recipeRuns": _recipe_runs_in(blocks),
            "pages": pages, "grades": grades, "views": run_views}


def _num(v: float, unit: str, tolerance: bool = False) -> str:
    """A figure as the report says it, with its unit: dB to one decimal (a tolerance's deviation to three), a percentage
    or a voltage to three significant figures; the minus sign the window prints."""
    if v is None:
        return "—"
    v = float(v)
    if unit in ("dB", "dBV", "dBu", "dBr"):
        return f"{W.fixed(v, 3 if tolerance else 1)} {unit}"
    return f"{W.sig(v)} {unit}".rstrip()


def _limit_num(lim: float, unit: str) -> str:
    """A limit as typed, with its unit: −40 dB, 0.5 dB, 95 dB, 10 %, 0.1 V."""
    return f"{W.sig(float(lim), 4)} {unit}".rstrip()


def _verdict_words(meas: str, v: dict, how: str = "limit") -> str:
    """A verdict's limit in words with its unit: 'THD+N limit −40 dB', 'Deviation from 1 kHz limit ±0.5 dB', 'S/N against
    0 dBV limit 80 dB, at least'; how '≤': the run page's 'THD+N ≤ −40 dB', '… within ±0.5 dB', '… ≥ 80 dB'."""
    if v.get("limit") is None:
        return str(v.get("metric") or "")
    unit = "dB" if v.get("atLeast") else UNITS.get(meas, "dB")
    lim = _limit_num(v["limit"], unit)
    tol = meas in TOLERANCE
    if how == "limit":
        return f"{v['metric']} limit {'±' if tol else ''}{lim}" + (", at least" if v.get("atLeast") else "")
    return f"{v['metric']} " + (f"within ±{lim}" if tol else f"≥ {lim}" if v.get("atLeast") else f"≤ {lim}")


def _grade_line(g: dict, head: Optional[str] = None) -> str:
    """A run graded against its limit, in a line; head: a recipe's step's name, said before its measurement."""
    word = {"pass": "PASS", "marginal": "MARGINAL", "fail": "FAIL"}[g["grade"]]
    what = ST.TITLES[g["measurement"]] if head is None else f"{head} ({ST.TITLES[g['measurement']]})"
    if g.get("limit") is None or not g.get("values"):
        own = f"{g['metric']}: {g.get('morePassed', 0)} of {g.get('more', 0)} pass"
        by = ""
    else:
        tol = g["measurement"] in TOLERANCE
        unit = g["unit"]
        vals = " / ".join(f"{c} {_num(v, unit, tol).rsplit(' ', 1)[0]}" for c, v in sorted(g["values"].items()))
        lim = _limit_num(g["limit"], unit)
        own = f"{g['metric']} {vals} {unit}, limit " + ("±" if tol else "") + lim + (", at least" if g.get("atLeast") else "")
        if g.get("used") is not None and g["grade"] != "fail":
            by = f"{100 * g['used']:.0f} % of the tolerance used"
        else:
            by = f"by {abs(g['byDb']):.1f} dB" if g.get("byDb") is not None and abs(g["byDb"]) < 200 else ""
    more = ("  (failed: " + ", ".join(g["failed"]) + ")") if g.get("failed") else ""
    passes = g["grade"] == "marginal" and by.startswith("by")
    return W.minus(f"{g['runId']}  {what}  ·  {own}  ·  {word}{':' if by and not by.startswith('by') else ''} "
                   f"{('passes ' + by) if passes else by}").rstrip() + more


def _answers_text(rec: dict) -> str:
    """What was typed at a recipe's step, kept with the run: 'Mains volts: 230 V'."""
    a = rec.get("answers") or {}
    return "; ".join(f"{k}: {v}" for k, v in a.items() if str(v).strip())


def _write(book, job: dict, toc_in: Optional[list]) -> list:
    """Lay the report out into the book. Returns its contents: [(what, the page it starts on)]."""
    recs, sec, theme, title, session = job["recs"], job["sec"], job["theme"], job["title"], job["session"]
    toc, lines = [], []
    if sec["cover"]:
        lines += [f"**Session: {session.get('name', '')}",
                  "Device under test: " + ("none (loopback check)" if session.get("dut") == "none" else
                                           ", ".join(x for x in (session.get("device"), session.get("model"), session.get("serial"), session.get("tubes")) if x)),
                  f"Operator: {session.get('operator') or '—'}", f"Notes: {session.get('notes') or '—'}", None,
                  job["analyzer"],
                  f"Report made {_dt.datetime.now().strftime('%d %b %Y %H:%M')} by Timbrescope {APP_VERSION}", None]
    blocks, labels = job["blocks"], job["labels"]
    if sec["summary"]:
        passed = sum(1 for r in recs if r.get("verdict") and r["verdict"]["pass"])
        failed = sum(1 for r in recs if r.get("verdict") and not r["verdict"]["pass"])
        lines.append(f"**Runs: {len(recs)}" + (f" · {passed} pass, {failed} fail" if passed or failed else ""))
        kept = _recipe_runs_in(blocks)
        if kept:                                       # counted as the Recipes page counts them: each round a recipe run
            going = any(e.get("live") for b in blocks for e in (b["rounds"] if b["kind"] == "series" else
                                                                [b["entry"]] if b["kind"] == "recipe" else []))
            lines.append(f"Recipe runs: {len(kept)}" + ("" if not going else ", still in progress" if len(kept) == 1 else ", one of them still in progress"))

        def run_line(rec, pad=""):
            v = rec.get("verdict")
            verdict = "" if v is None else ("  PASS" if v["pass"] else "  FAIL") + f" ({_verdict_words(rec['meas'], v)})"
            head = _run_title(rec)
            what = head if _ref(rec) is None else f"{head} ({ST.TITLES[rec['meas']]})"
            return (f"{pad}{_run_name(rec, head)}  {what}  {rec['created'].replace('T', ' ')}  ·  {rec['results'].get('summary', '')}{verdict}"
                    + ("".join("  ⚠ " + f["text"] for f in rec["flags"][:2]) if rec.get("flags") else ""))
        for b in blocks:                               # the recipe runs, then the runs not from a recipe, together
            if b["kind"] == "run":
                continue
            if b["kind"] == "series":
                lines.append(f"**{_series_title(b['rounds'], labels[b['group']])} · {b['rounds'][0].get('job')}: {_series_count(b['rounds'])}")
                if _skipped(b["rounds"]):
                    lines.append("   " + _skipped(b["rounds"]))
                for e in b["rounds"]:              # every round, one that couldn't run with its reason
                    lines.append(f"   {_round_words(e)[0].upper()}{_round_words(e)[1:]}" + (f" · at {_round_level(e)}" if _round_level(e) else "")
                                 + f" · {e.get('id')}: {_outcome(e)}")
                    lines += [run_line(rec, "         ") for rec in b["recs"].get(e.get("id"), [])]
            else:
                e = b["entry"]
                lines.append(f"**{_recipe_title(e)} · {e.get('id')}: {_outcome(e)}")
                lines += [run_line(rec, "      ") for rec in b["recs"]]
        loose = [b["rec"] for b in blocks if b["kind"] == "run"]
        if loose and kept:
            lines.append("**Runs not from a recipe")
        lines += [run_line(rec) for rec in loose]
        lines.append(None)
    if sec["grades"] and job["grades"]:
        gs = job["grades"]
        heads = {r["id"]: _run_title(r) for r in recs if _ref(r) is not None}
        tally = {k: sum(1 for g in gs if g["grade"] == k) for k in ("pass", "marginal", "fail")}
        lines.append(f"**Against the limits: {tally['pass']} pass, {tally['marginal']} marginal, {tally['fail']} fail"
                     f"  (marginal: passes by less than {job['margin']:g} dB; a ± tolerance more than three quarters used)")
        lines += [_grade_line(g, heads.get(g["runId"])) for g in sorted(gs, key=lambda g: (g["grade"] != "fail", g["grade"] != "marginal",
                                                                                             g["byDb"] if g["byDb"] is not None else 999))]   # the worst first
    per_run = any(sec[k] for k in ("graph", "harmonics", "readings", "checks", "settings", "notes"))
    groups = {}
    for rec in recs:
        groups.setdefault(rec["meas"], []).append(rec)
    together = [(m, rs) for m, rs in groups.items() if len(rs) > 1] if sec["combined"] else []

    def run_entry(rec):
        return f"{_run_title(rec)}  ·  {_run_name(rec, _run_title(rec))}"
    # the report's parts in order, each (its line in the contents, what draws it): a series' page of rounds, then each
    # round's runs, the first headed by its recipe run; a recipe run's runs, the first headed by it; a run of its own
    parts: list = []
    if per_run:
        for b in blocks:
            if b["kind"] == "run":
                parts.append((run_entry(b["rec"]), ("run", b["rec"], None, None)))
            elif b["kind"] == "series":
                head = f"{_series_title(b['rounds'], labels[b['group']])} · {b['rounds'][0].get('job')}"
                parts.append((head, ("series", b, head)))
                for e in b["rounds"]:
                    rs = b["recs"].get(e.get("id"), [])
                    for k, rec in enumerate(rs):
                        if k == 0:
                            parts.append((f"  {_round_words(e)[0].upper()}{_round_words(e)[1:]}" + (f" · at {_round_level(e)}" if _round_level(e) else "")
                                          + f" · {e.get('id')}", None))
                        parts.append(("    " + run_entry(rec), ("run", rec, _band(e) if k == 0 else None, e)))
            else:
                e = b["entry"]
                for k, rec in enumerate(b["recs"]):
                    if k == 0:
                        parts.append((f"{_recipe_title(e)} · {e.get('id')}", None))
                    parts.append(("  " + run_entry(rec), ("run", rec, _band(e) if k == 0 else None, e)))
    # the contents' entries, known before the pages are: the first pass lays them out as the second will
    names = ([("Summary" if sec["summary"] or sec["grades"] else "Cover")] if lines else []) + [what for what, _ in parts] \
        + [f"{ST.TITLES[m]}: {len(rs)} runs together" for m, rs in together] + (["Project log"] if sec["log"] and job["log"] else [])
    if lines:
        toc.append((names[0], book.pages + 1))
        _text_page(book, lines, title)
    if sec["contents"]:
        if toc_in is None:
            _text_page(book, [(what, "000") for what in names], "Contents")      # the first pass: the same lines, to count its pages
        else:
            _text_page(book, [(what, str(page)) for what, page in toc_in], "Contents")
    for what, draw in parts:
        toc.append((what, book.pages + 1))             # a recipe run's heading: the page its first run starts on
        if draw is None:
            continue
        if draw[0] == "series":
            _series_page(book, draw[1], draw[2])
        else:
            rec = draw[1]
            _run_pages(book, rec, sec, theme, job["views"][rec["id"]], draw[2], draw[3])
    for m, rs in together:
        toc.append((f"{ST.TITLES[m]}: {len(rs)} runs together", book.pages + 1))
        _together_page(book, m, rs, theme)
        _side_by_side_pages(book, m, rs)              # the newest of them as a table, reading by reading, with what changed
    if sec["log"] and job["log"]:
        toc.append(("Project log", book.pages + 1))
        _text_page(book, [f"{e.get('at', '').replace('T', ' ')[:16]}  {e.get('kind', '')}: {e.get('text', '')}" for e in job["log"]],
                   "Project log")
    return toc


def _page_title(fig, text: str) -> None:
    """A page's title over a fixed layout (more views, harmonics): one line at 14 pt, or wrapped smaller when a step's
    long name needs two, so it never runs off the page or into the graph under it."""
    size = 14 if len(_wrap(text, RIGHT - LEFT, 14, "bold")) == 1 else 11
    _put(fig, LEFT, 0.95, _wrap(text, RIGHT - LEFT, size, "bold"), size, weight="bold")


def _band(e: dict) -> List[str]:
    """The heading a recipe run's first run page carries above the run's own title: the recipe, its round and level, then
    the recipe run's id, start and how it ended."""
    when = str(e.get("started") or "").replace("T", " ")[:16]
    return [_recipe_title(e), " · ".join(x for x in (e.get("id"), f"started {when}" if when else "", _outcome(e)) if x)]


def _series_page(book, b: dict, head: str) -> None:
    """A series' own page: how it went, and every round with its outcome, a round that couldn't run with its reason, and
    the runs of each in this report."""
    lines = [f"**{_series_count(b['rounds'])}"] + ([_skipped(b["rounds"])] if _skipped(b["rounds"]) else []) + [None]
    for e in b["rounds"]:
        lines.append(f"**{_round_words(e)[0].upper()}{_round_words(e)[1:]}" + (f" · at {_round_level(e)}" if _round_level(e) else "")
                     + f" · {e.get('id')}")
        when = str(e.get("started") or "").replace("T", " ")[:16]
        lines.append((f"Started {when}: " if when else "") + _outcome(e))
        rs = b["recs"].get(e.get("id"), [])
        if rs:
            lines.append("In this report: " + ", ".join(f"{_run_title(r)} ({r['id']})" for r in rs))
        elif e.get("state") != "failed" and any(st.get("runId") for st in e.get("steps") or []):
            lines.append("Its runs aren't in this report.")
        lines.append(None)
    _text_page(book, lines, head)


BRAND_W = 0.13                                      # the Timbrescope mark above a graph's top right corner, as a share of the page
TITLE_SIZE = 8.5                                    # a graph's title in a report, wrapped to the frame


def _graph(book, fig, box, m, r, s, view, theme, notes) -> None:
    """One view of a run in a box of the page; a view with nothing to draw says so rather than stopping the report. The
    graph's title is wrapped inside the frame, clear of the mark above its right corner."""
    if book.dry:
        return
    ax = fig.add_axes(box)
    plots.brand(fig, theme, x=box[0] + box[2], y=box[1] + box[3] + 0.004, anchor="right", size=7.0)      # above the graph's top right corner
    try:
        plots.draw(ax, m, r, s, view, theme, notes)
    except Exception as e:                             # noqa: BLE001  (a view this run has no data for)
        ax.clear()
        ax.set_axis_off()
        ax.text(0.5, 0.5, f"{plots.view_label(m, view) or view}: nothing to draw for this run ({type(e).__name__})",
                ha="center", va="center", fontsize=9, transform=ax.transAxes)
    title = ax.get_title(loc="left")
    if title:
        lines = _wrap(title, box[2] - BRAND_W, TITLE_SIZE)
        ax.set_title("\n".join(lines), fontsize=TITLE_SIZE, loc="left", color=ax.title.get_color())


def _setting_words(f, v) -> str:
    """A setting's value as the window shows it, with its unit: 1 kHz, 1 W, −46.0 dBV, 16384; no float artefacts."""
    if v is None or v == "":
        return "—"
    if isinstance(v, bool):
        return "on" if v else "off"
    if not isinstance(v, (int, float)):
        return str(v)
    u = getattr(f, "unit", "") or ""
    x = float(v)
    if u == "Hz":
        return W.hz(x, 6)
    if u == "W":
        return W.power(x, 6)
    if u == "V":
        return W.volts(x, 6)
    if u == "Ω":
        return W.ohms(x, 6)
    if u in ("dBV", "dB", "dBu", "dBr"):
        # a range (input or output, a choice of levels) signed as the window shows it: +6 dBV, −12 dBV
        signed = u == "dBV" and bool(getattr(f, "choices", ()))
        return f"{W.sig(x, 6, signed) if x == round(x) else W.fixed(x, 1, signed)} {u}"
    return f"{W.sig(x, 6) if x != round(x) else str(int(round(x)))}" + (f" {u}" if u else "")


def _settings_text(rec: dict, m: str) -> str:
    s = rec["settings"]
    g = s.get(m, {})
    keys = [k for k, f in ST.SCHEMA[m].items() if f.kind in ("run", "analysis") and (f.relevant is None or f.relevant(g))]
    setting = ", ".join(f"{ST.SCHEMA[m][k].label} {_setting_words(ST.SCHEMA[m][k], g.get(k))}" for k in keys)
    w = ST.wiring(s["path"])
    return f"Wiring: outputs {w['out']}, inputs {w['in']}, channels {w['channels']}.  Settings: " + setting + "."


READ_SIZE = 8.5
READ_COLS = (0.08, 0.53, 0.73, RIGHT)               # the reading's name, L, R: each column's left edge, then the right margin
READ_GAP = 0.012


def _reading_lines(row) -> tuple:
    """A readings row laid out: (name lines, L lines, R lines, spans). A row with nothing under R holds one figure for
    the pair (or the only channel): it spans both columns."""
    name, lv, rv = (list(row) + ["", ""])[:3]
    span = (str(rv) == "" and str(lv) != "")
    nw = READ_COLS[1] - READ_COLS[0] - READ_GAP
    lw = (READ_COLS[3] if span else READ_COLS[2]) - READ_COLS[1] - READ_GAP
    rw = READ_COLS[3] - READ_COLS[2]
    return (_wrap(name, nw, READ_SIZE), _wrap(lv, lw, READ_SIZE), [] if span else _wrap(rv, rw, READ_SIZE), span)


def _reading_rows_drawn(fig, y: float, rows, bottom: float) -> tuple:
    """As many readings rows as fit above `bottom`, from y down (a row wraps within its columns). Returns (y after,
    the rows that didn't fit)."""
    pitch, extra = 0.019, _line_h(READ_SIZE)
    for k, row in enumerate(rows):
        a, b, c, _ = _reading_lines(row)
        n = max(len(a), len(b), len(c) or 1)
        h = pitch + extra * (n - 1)
        if y - h < bottom:
            return y, rows[k:]
        y -= pitch
        for x, lines in ((READ_COLS[0], a), (READ_COLS[1], b), (READ_COLS[2], c)):
            _put(fig, x, y, lines, READ_SIZE, extra)
        y -= extra * (n - 1)
    return y, []


def _reading_head(fig, y: float) -> float:
    for x, t in zip(READ_COLS, ("Reading", "L", "R")):
        if fig is not None:
            fig.text(x, y, t, fontsize=9, weight="bold")
    return y


def _run_pages(book, rec: dict, sec: dict, theme: str, views: List[str], band: Optional[List[str]] = None,
               entry: Optional[dict] = None) -> None:
    """A run's pages: its title (a recipe's step: the step's name, the measurement and the step's place in its recipe
    run on the line under it; the first run of a recipe run headed by it, `band`), then whichever of graph, readings,
    checks, settings and note were chosen; readings that didn't fit continue on pages of their own; further views two
    to a page; its harmonics as a chart and a table. Every line is wrapped to the page as drawn: nothing is cut at an
    edge or printed over another."""
    m, r, s = rec["meas"], rec["results"], rec["settings"]
    fig = plt.figure(figsize=(PAGE_W, PAGE_H))
    width = RIGHT - LEFT
    y = 0.955
    if band:                                           # the recipe run this run begins: its heading, a rule under it
        y = _put(fig, LEFT, y, _wrap(band[0], width, 11, "bold"), 11, weight="bold")
        y = _put(fig, LEFT, y, _wrap(band[1], width, 8.5), 8.5, color="0.3")
        rule = y + _line_h(8.5) - 0.012
        fig.add_artist(plt.Line2D([LEFT, RIGHT], [rule, rule], linewidth=0.6, color="0.55", transform=fig.transFigure))
        y = rule - 0.03
    head = _run_title(rec)
    y = _put(fig, LEFT, y, _wrap(f"{head}  ·  {_run_name(rec, head)}", width, 14, "bold"), 14, weight="bold") + _line_h(14) - 0.025
    v = rec.get("verdict")
    ref = _ref(rec)
    sub = rec["created"].replace("T", " ") + "  ·  " + r.get("summary", "")
    if ref is not None:                                # the measurement, and where the run sits in its recipe run
        place = f"step {int(ref.get('step') or 0) + 1} of “{ref.get('name') or ref.get('id')}”"
        if ref.get("pass") is not None:            # a round: of how many, where its recipe run (entry) says
            of = ((entry or {}).get("series") or {}).get("of")
            place += f", round {int(ref['pass']) + 1}" + (f" of {of}" if of else "") + (f" at {ref['level']}" if ref.get("level") else "")
        sub = f"{ST.TITLES[m]}  ·  {place} ({ref['run']})  ·  " + sub
    if v is not None:
        sub += "  ·  " + ("PASS" if v["pass"] else "FAIL") + f" ({_verdict_words(m, v, '≤')})"
    y = _put(fig, LEFT, y, _wrap(sub, width, 9), 9) + _line_h(9) - 0.02
    answers = _answers_text(rec)
    if answers:                                        # what was typed at the recipe's step, kept with the run
        y = _put(fig, LEFT, y, _wrap("Typed at the step: " + answers, width, 8.5), 8.5) + _line_h(8.5) - 0.018
    if drive_line(r):
        y = _put(fig, LEFT, y, _wrap(drive_line(r), width, 8), 8) + _line_h(8) - 0.018
    if sec["notes"] and rec.get("note"):
        y = _put(fig, LEFT, y, _wrap("Note: " + str(rec["note"]), width, 8.5, style="italic"), 8.5, style="italic") + _line_h(8.5) - 0.016
    notes = rec.get("annotations") if sec["notes"] else None
    if sec["graph"]:
        _graph(book, fig, [0.1, y - 0.375, 0.85, 0.325], m, r, s, views[0], theme, notes)
        y -= 0.42
    # what goes under the readings, at the foot of the page: the checks and the settings, wrapped
    chk = [("✓ " if c["level"] == "ok" else "! ") + c["text"] for c in r.get("checks", [])] if sec["checks"] else []
    chk_lines = [ln for t in chk for ln in _wrap(t, width, 8, indent="   ")]
    foot = _wrap(_settings_text(rec, m), width, 7) if sec["settings"] else []
    below = (0.03 + _line_h(8) * len(chk_lines) if chk_lines else 0.0) + (0.01 + _line_h(7) * len(foot) if foot else 0.0)
    rest = []
    on_page = BOTTOM + below < y - 0.15                # room for them at the foot of this page, under some readings
    if sec["readings"]:
        rows = readings_rows(m, r)
        y -= 0.01
        _reading_head(fig, y)
        y, rest = _reading_rows_drawn(fig, y, rows, BOTTOM + below if on_page else BOTTOM)

    def foot_block(f, yy):
        if chk_lines:
            yy = _put(f, LEFT, yy - 0.03 + _line_h(8), chk_lines, 8)
        if foot:
            yy = max(yy - 0.01, BOTTOM + _line_h(7) * len(foot))       # the settings at the foot of the page
            _put(f, LEFT, yy, foot, 7)

    def cont_page(title):
        f = plt.figure(figsize=(PAGE_W, PAGE_H))
        return f, _put(f, LEFT, 0.95, _wrap(title, width, 14, "bold"), 14, weight="bold") + _line_h(14) - 0.03
    if (chk_lines or foot) and on_page:
        foot_block(fig, y)
    pending = bool(chk_lines or foot) and not on_page      # no room under the first readings: they go after the last
    name = f"{head}  ·  {rec['id']}: more readings"
    while rest:                                        # readings that didn't fit continue on pages of their own
        book.save(fig)
        fig, y = cont_page(name)
        _reading_head(fig, y)
        y, rest = _reading_rows_drawn(fig, y, rest, BOTTOM)
        name = name if name.endswith("(continued)") else name + " (continued)"
    if pending:
        if y - below - 0.02 < BOTTOM:
            book.save(fig)
            fig, y = cont_page(f"{head}  ·  {rec['id']} (continued)")
        foot_block(fig, y)
    book.save(fig)
    name = f"{head}  ·  {rec['id']}"
    more = views[1:] if sec["graph"] else []
    for k in range(0, len(more), 2):                   # further views of the run, two to a page
        fig = plt.figure(figsize=(PAGE_W, PAGE_H))
        _page_title(fig, name + ": more views")
        for j, view in enumerate(more[k:k + 2]):
            _graph(book, fig, [0.1, 0.53 - 0.44 * j, 0.85, 0.35], m, r, s, view, theme, notes)
        book.save(fig)
    if sec["harmonics"]:
        _harmonics_page(book, rec, theme, name)


def _harmonics_page(book, rec: dict, theme: str, name: str) -> None:
    """A run's harmonics (Level & distortion, the generator page): bars against the tone, and the table under them. A
    harmonic under the noise reads "<" its floor, and the floor is drawn as a short line where its bar would be, as the
    window shows them."""
    ch = rec["results"].get("channels") or {}
    hl, hr = (ch.get("L") or {}).get("harmonics") or [], (ch.get("R") or {}).get("harmonics") or []
    orders = sorted({h["n"] for h in hl + hr})
    if not orders:
        return
    by = {c: {h["n"]: h for h in hs} for c, hs in (("L", hl), ("R", hr))}
    fig = plt.figure(figsize=(PAGE_W, PAGE_H))
    _page_title(fig, name + ": harmonics")
    seen = [by[c].get(n, {}).get("dbc") for c in "LR" for n in orders]
    floors = [by[c].get(n, {}).get("floorDbc") for c in "LR" for n in orders]
    if not book.dry:
        t = plots.THEMES.get(theme, plots.THEMES["light"])
        ax = fig.add_axes([0.1, 0.62, 0.85, 0.28])
        vals = [v for v in seen + floors if v is not None]
        # the scale as the window's bars have it: to the highest reading or floor, at least 40 dB deep
        top = min(0.0, math.ceil((max(vals or [-80.0]) + 2) / 10) * 10)
        base = min(top - 40, 10 * math.floor(min(vals or [-120.0]) / 10))
        for k, c in enumerate("LR"):
            xs = [i + (k - 0.5) * 0.38 for i, n in enumerate(orders) if by[c].get(n, {}).get("dbc") is not None]
            hs = [by[c][n]["dbc"] - base for n in orders if by[c].get(n, {}).get("dbc") is not None]
            if xs:
                ax.bar(xs, hs, width=0.36, bottom=base, color=t.get(c, "0.3" if c == "L" else "0.6"), label="IN " + c,
                       hatch="//" if theme == "bw" and c == "R" else None, edgecolor=t.get("text", "black") if theme == "bw" else None, linewidth=0.4)
            fx = [i + (k - 0.5) * 0.38 for i, n in enumerate(orders) if by[c].get(n, {}).get("floorDbc") is not None]
            fy = [by[c][n]["floorDbc"] for n in orders if by[c].get(n, {}).get("floorDbc") is not None]
            if fx:                                     # the noise where each harmonic would be: a short line
                ax.hlines(fy, [x - 0.17 for x in fx], [x + 0.17 for x in fx], colors=t.get(c, "0.3" if c == "L" else "0.6"),
                          linewidth=1.2, linestyles="dotted" if theme == "bw" and c == "R" else "solid", label=f"IN {c}, its floor")
        ax.set_xticks(range(len(orders)))
        ax.set_xticklabels([f"H{n}" for n in orders], fontsize=7)
        ax.set_ylabel("dBc", fontsize=8)
        ax.set_ylim(base, top)
        ax.tick_params(labelsize=7)
        ax.grid(True, axis="y", linewidth=0.3, alpha=0.5)
        handles, labels = ax.get_legend_handles_labels()
        if labels:                                     # a column a channel: its bars, then its floor
            order = sorted(range(len(labels)), key=lambda i: (labels[i][3], "floor" in labels[i]))
            ax.legend([handles[i] for i in order], [labels[i] for i in order], fontsize=7, frameon=False, loc="upper right",
                      ncol=2 if len(labels) > 2 else 1)
        ax.set_title("Harmonics against the tone; under the noise: no bar, its floor the short line"
                     + ("" if any(v is not None for v in seen) else " (every harmonic is under it)"), fontsize=8, loc="left")
    cols = (0.08, 0.17, 0.30, 0.42, 0.54, 0.66, 0.78, 0.88)

    def head(f, y):
        for x, hd in zip(cols, ("Harmonic", "Hz", "L dBc", "L dBV", "L phase", "R dBc", "R dBV", "R phase")):
            f.text(x, y, hd, fontsize=8.5, weight="bold")

    def cell(h, k, fmt):
        h = h or {}
        if k == "dbc" and h.get("dbc") is None and h.get("floorDbc") is not None:
            return "< " + W.fixed(h["floorDbc"], 1)                     # under the noise: below its floor there
        v = h.get(k)
        return "—" if v is None or (k in ("dbv", "phase") and h.get("dbc") is None) else W.minus(fmt.format(v))
    y = 0.57
    head(fig, y)
    for n in orders:
        if y - 0.019 < BOTTOM:                         # more orders than one page holds: the table goes on
            book.save(fig)
            fig = plt.figure(figsize=(PAGE_W, PAGE_H))
            _page_title(fig, name + ": harmonics (continued)")
            y = 0.91
            head(fig, y)
        y -= 0.019
        a, b = by["L"].get(n), by["R"].get(n)
        hz = (a or b or {}).get("hz")
        row = (f"H{n}", "—" if hz is None else f"{hz:,.1f}", cell(a, "dbc", "{:.1f}"), cell(a, "dbv", "{:.1f}"), cell(a, "phase", "{:+.0f}°"),
               cell(b, "dbc", "{:.1f}"), cell(b, "dbv", "{:.1f}"), cell(b, "phase", "{:+.0f}°"))
        for x, txt in zip(cols, row):
            fig.text(x, y, txt, fontsize=8.5)
    book.save(fig)


def _side_by_side_pages(book, m: str, recs: List[dict]) -> None:
    """The newest runs of one measurement (three at most) side by side: every reading, a column a channel a run, and
    what changed from the first to the last of them (two runs) or the spread (three). As the window's own table. Each
    cell and name is wrapped to its column as drawn, so nothing overprints its neighbour or runs off the page."""
    from . import compare as CP
    shown = recs[-3:]
    if len(shown) < 2:
        return
    t = CP.table(m, shown)
    rows = [r for r in t["rows"] if any(x and x != "—" for x in r["L"] + r["R"])]
    n = len(shown)
    what = "change" if t["delta"] == "difference" else "spread"
    x0, x1, name_w, wide = 0.06, 0.95, 0.21, (1.7 if n == 2 else 1.15)     # two runs' changes may carry a percentage too: a wider column
    size = 6.6 if n == 2 else 6.2
    pitch, extra = 0.0148, _line_h(size)
    gap = 0.008
    cw = (x1 - x0 - name_w) / (2 * n + 2 * wide)
    edges, x = [], x0 + name_w                             # each column's right edge, in order: L runs, L change, R runs, R change
    widths = []
    for _ in "LR":
        for i in range(n + 1):
            w_ = cw * (wide if i == n else 1.0)
            x += w_
            edges.append(x)
            widths.append(w_ - gap)

    def lay(row) -> tuple:
        cells = []
        # a figure of the pair of channels (nothing under R in every run): under L only, the R columns left blank, not
        # dashed as if R had no reading
        pair = all(str(x) == "" for x in row["R"]) and any(str(x) != "" for x in row["L"])
        for ci, chan in enumerate("LR"):
            if chan == "R" and pair:
                continue
            for i, cell in enumerate(row[chan]):
                cells.append((ci * (n + 1) + i, _wrap(str(cell or "—"), widths[ci * (n + 1) + i], size), "normal"))
            cells.append((ci * (n + 1) + n, _wrap(str(row["delta" + chan] or "—"), widths[ci * (n + 1) + n], size, "bold"), "bold"))
        name = _wrap(row["reading"], name_w - gap, 7)
        return name, cells, max([len(name)] + [len(c[1]) for c in cells])

    def heads(r) -> List[str]:
        label = str(r["label"])
        return [label] if label != r["id"] else [r["id"]]
    head_cells = []
    for ci, chan in enumerate("LR"):
        for i, r in enumerate(t["runs"]):
            head_cells.append((ci * (n + 1) + i, _wrap(f"{chan} · {heads(r)[0]}", widths[ci * (n + 1) + i], 6.5, "bold")))
        head_cells.append((ci * (n + 1) + n, _wrap(f"{chan} · {what}", widths[ci * (n + 1) + n], 6.5, "bold")))
    head_n = max(len(c[1]) for c in head_cells)
    steps = {r["id"]: _run_title(r) for r in shown if _ref(r) is not None}           # a recipe's step: its name says which
    intro = _wrap("Left to right: " + ", ".join((r["id"] if str(r["label"]).startswith(r["id"]) else f"{r['label']} ({r['id']})")
                                                + (f": {steps[r['id']]}" if r["id"] in steps else "") for r in t["runs"])
                  + (". The last columns: the second less the first." if n == 2 else ". The last columns: the most less the least."), x1 - x0, 8.5)
    k = 0
    first = True
    while first or k < len(rows):
        fig = plt.figure(figsize=(PAGE_W, PAGE_H))
        fig.text(x0, 0.95, f"{ST.TITLES[m]}: {n} runs side by side" + ("" if first else " (continued)"), fontsize=14, weight="bold")
        y = _put(fig, x0, 0.928, intro, 8.5) + _line_h(8.5) - 0.033
        fig.text(x0, y, "Reading", fontsize=7.5, weight="bold")
        for col, lines in head_cells:
            _put(fig, edges[col] - 0.004, y, lines, 6.5, _line_h(6.5), weight="bold", ha="right")
        y -= _line_h(6.5) * (head_n - 1)
        first = False
        while k < len(rows):
            name, cells, lines_n = lay(rows[k])
            h = pitch + extra * (lines_n - 1)
            if y - h < BOTTOM:
                break
            y -= pitch
            _put(fig, x0, y, name, 7, extra)
            for col, lines, weight in cells:
                _put(fig, edges[col] - 0.004, y, lines, size, extra, ha="right", weight=weight)
            y -= extra * (lines_n - 1)
            k += 1
        book.save(fig)


def _together_page(book, m: str, recs: List[dict], theme: str) -> None:
    """The report's runs of one measurement on one chart: the newest drawn as itself, up to four before it laid on it."""
    shown = recs[-5:]
    main, earlier = shown[-1], shown[:-1][::-1]
    fig = plt.figure(figsize=(PAGE_W, PAGE_H))
    fig.text(0.08, 0.95, f"{ST.TITLES[m]}: {len(recs)} runs together", fontsize=14, weight="bold")
    _put(fig, 0.08, 0.925, _wrap(f"Drawn as itself: {_run_label(main)}. Laid on it: " + ", ".join(_run_label(r) for r in earlier)
                                 + (f". The newest five of {len(recs)}." if len(recs) > 5 else "."), RIGHT - LEFT, 8.5), 8.5)
    if not book.dry:
        ax = fig.add_axes([0.1, 0.47, 0.85, 0.40])
        plots.brand(fig, theme, x=0.95, y=0.874, anchor="right", size=7.0)
        try:
            view = plots.default_view(m, main["settings"])
            plots.draw(ax, m, main["results"], main["settings"], view, theme)
            plots.draw_overlays(ax, m, [(_run_name(r), r["results"]) for r in earlier], main["settings"], view, theme)
            if ax.get_legend_handles_labels()[1]:
                ax.legend(loc="best", fontsize=7, frameon=False)
            title = ax.get_title(loc="left")
            if title:
                ax.set_title("\n".join(_wrap(title, 0.85 - BRAND_W, TITLE_SIZE)), fontsize=TITLE_SIZE, loc="left", color=ax.title.get_color())
        except Exception as e:                         # noqa: BLE001
            ax.clear()
            ax.set_axis_off()
            ax.text(0.5, 0.5, f"These runs can't be drawn together ({type(e).__name__})", ha="center", va="center", fontsize=9, transform=ax.transAxes)
    y = 0.42
    cols = (0.08, 0.34, 0.52)

    def head(f, yy):
        for x, hd in zip(cols, ("Run", "Measured", "Result")):
            f.text(x, yy, hd, fontsize=9, weight="bold")
    head(fig, y)
    pitch, extra = 0.02, _line_h(8.5)
    for rec in recs[-18:][::-1]:
        v = rec.get("verdict")
        a = _wrap(_run_label(rec), cols[1] - cols[0] - 0.01, 8.5)
        c = _wrap(rec["results"].get("summary", "") + ("" if v is None else "  PASS" if v["pass"] else "  FAIL"), RIGHT - cols[2], 8.5)
        lines_n = max(len(a), len(c))
        if y - pitch - extra * (lines_n - 1) < BOTTOM:             # the list goes on over the page
            book.save(fig)
            fig = plt.figure(figsize=(PAGE_W, PAGE_H))
            fig.text(0.08, 0.95, f"{ST.TITLES[m]}: {len(recs)} runs together (continued)", fontsize=14, weight="bold")
            y = 0.91
            head(fig, y)
        y -= pitch
        _put(fig, cols[0], y, a, 8.5, extra)
        fig.text(cols[1], y, rec["created"].replace("T", " ")[:16], fontsize=8.5)
        _put(fig, cols[2], y, c, 8.5, extra)
        y -= extra * (lines_n - 1)
    book.save(fig)
