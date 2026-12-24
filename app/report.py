"""Reports: CSV (one file per run, every reading and graph point) and PDF, written to the session's reports folder.
The PDF is built from sections: a cover (the session, the analyzer), a summary of the runs and their verdicts, the
results graded against their limits, a contents page, a page per run (its graph, readings, checks, settings and note,
each optional; readings that don't fit continue on a page of their own; further views of the run two to a page; a
harmonics chart and table), the runs of a measurement together on one chart, and the project's log; in colour or black
and white. A recipe's runs come together under their recipe run (its heading on the first page of them, each run titled
by its step), and a run at every level's rounds under their series (a table first, each step down and each level
across with the step's figure and grade there, then a page listing every round, those that couldn't run too; the CSV
gets the table as series_summary.csv). Pages are numbered; the contents page gets its numbers from a first pass that
lays the report out without drawing it."""
from __future__ import annotations

import copy
import datetime as _dt
import functools
import math
import re
from pathlib import Path
from typing import Any, List, Optional, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt                                            # noqa: E402
from matplotlib.backends.backend_pdf import PdfPages                       # noqa: E402
from matplotlib.font_manager import FontProperties                         # noqa: E402

from . import APP_VERSION                                                  # noqa: E402
from . import terms as TM
from . import shown as _SH
from . import engine as E                                                  # noqa: E402
from . import limits as LM                                                 # noqa: E402
from . import plots                                                        # noqa: E402
from . import settings as ST                                               # noqa: E402
from . import words as W                                                   # noqa: E402
from .controller import ApiError                                           # noqa: E402
from .readings import analyzer_line as _analyzer_line, as_measured_words, as_now_words, as_shown_measured_words, as_window, drive_line, levels_text, readings_rows, write_csv   # noqa: E402,F401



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


# a figure's unit: never put on a line of its own, away from its figure ("−148 dBc", "0.000 dB", "2 V", "28.8 nV/√Hz")
_UNIT_WORD = re.compile(r"^(?:dB[\w()/√.-]*|[kMmµnp]?(?:V|W|Hz|Ω|s|A|F|H)(?:/√Hz|pp|/s)?|%|ppm(?:/s)?|bits?|°|LSB|frames?|points|"
                        r"p-p|pk|min|°C|litres|cm²|g)[,;:.)]*$")
# the words after a unit that are of the unit still ("dB CCIR-RMS", "dB SA-CD", "LSB RMS", "dB FS peak", "V p-p")
_UNIT_MORE = re.compile(r"^(?:CCIR-RMS|SA-CD|RMS|FS|peak|p-p|A-weighted|CCIR|ITU-R)[,;:.)]*$")
_FIGURE_END = re.compile(r"[\d]$")
_BOUND = re.compile(r"^(?:[<>≤≥±~]|at (?:least|most))$")


def _words_of(para: str) -> List[str]:
    """A line's words for wrapping: a figure and the unit after it kept as one ("−148 dBc", "117 dB CCIR-RMS"), and a
    bound or a ± with its figure ("< −140 dB"), as the window keeps them."""
    out: List[str] = []
    unit_end = False
    for w in para.split(" "):
        if out and _BOUND.match(out[-1]) and w[:1] not in ("", " "):
            out[-1] += " " + w
            unit_end = False
        elif out and _UNIT_WORD.match(w) and _FIGURE_END.search(out[-1]):
            out[-1] += " " + w
            unit_end = True
        elif out and unit_end and _UNIT_MORE.match(w):
            out[-1] += " " + w
        else:
            out.append(w)
            unit_end = False
    return out


def _wrap(text, width: float, size: float, weight: str = "normal", style: str = "normal", indent: str = "") -> List[str]:
    """Text broken into lines no wider than `width` (a share of the page's width) as drawn: at spaces (never between a
    figure and its unit), and inside a word only where one word alone is wider, at a character. Never cut, and every
    turn of it goes on: an indent as wide as the room is dropped, and a piece cut off is at least a character."""
    out: List[str] = []
    for para in str(text).split("\n"):
        lead = para[:len(para) - len(para.lstrip(" "))]          # a sub-row's indent kept, on every line of it
        para, ind = para[len(lead):], lead + indent
        if ind and _width(ind + "MM", size, weight, style) > width:
            ind = ""                                   # (no room for an indent and a letter after it: none)
        cur = lead if _width(lead + "MM", size, weight, style) <= width else ""
        for word in _words_of(para):
            cand = cur + word if not cur.strip() else cur + " " + word
            if _width(cand, size, weight, style) <= width or not cur.strip():
                cur = cand
            else:
                out.append(cur)
                cur = ind + word
            pre = len(cur) - len(cur.lstrip(" "))
            while _width(cur, size, weight, style) > width and len(cur) > pre + 1:     # one word wider than the room: broken
                k = len(cur) - 1
                while k > pre + 1 and _width(cur[:k], size, weight, style) > width:
                    k -= 1
                out.append(cur[:k])
                cur = ind + cur[k:]
                pre = len(ind)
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
    continuing on further pages as needed; a bold line (a heading) goes on with the first line under it, never alone at
    a page's foot."""
    fig, y = None, 0.0
    size, step = 9.5, 0.022
    num_w = _width("0000", size) + 0.02            # room kept for a page number, whatever it is (the first pass counts lines)

    def new_page(t):
        f = plt.figure(figsize=(PAGE_W, PAGE_H))
        tl = _wrap(t, RIGHT - LEFT, 16, "bold")
        yy = _put(f, LEFT, 0.94, tl, 16, weight="bold")
        return f, yy - 0.018
    first = True
    lines = list(lines)
    for k, ln in enumerate(lines + ["\x00end"]):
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
        if bold and k + 1 < len(lines) and lines[k + 1] is not None:
            need += step                               # room for the first line under a heading too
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


SECTIONS = ("cover", "summary", "grades", "contents", "graph", "harmonics", "readings", "checks", "settings", "notes", "combined", "log",
            "record")
# "record": a run's full record (every reading procedure by procedure, the figures no card gives, the evidence of the
# confirmed checks), off by default: the run's CSV holds it whatever is chosen
DEFAULT_SECTIONS = {k: k not in ("log", "contents", "harmonics", "combined", "record") for k in SECTIONS}
SCOPES = ("shown", "latest", "all")
# what a run's figures and verdict are: "now", analysed again with the analysis settings, view and limits in force (as
# the window shows a run, its own on show and any opened or laid over it), or "measured", as they were when it was made
ANALYSES = ("now", "measured")
# A run that played several tones (a DAC's Level & distortion): its spectrum drawn at the default tone with the others'
# figures in a table under it (the default), at the tone on show in the window, or once per tone
TONES = ("default", "shown", "every")
TONE_WORDS = {"default": "The default tone, the others in a table", "shown": "The tone on screen", "every": "Every tone"}
# how a recipe run ended, in words: an execution state never reads as a verdict ("couldn't run", not "failed"; a run
# stopped by a step that failed its limit says so)
STATE_WORDS = {"done": "ran through", "failed": "couldn't run", "stopped": "stopped at a step that failed its limit", "cancelled": "cancelled"}
KEPT = 200                      # the recipe runs a project keeps (the newest)
MARGIN_DB = 3.0                 # a result that passes by less than this is marginal
RATIO = ("wave", "pop", "wf")   # limits that are a percentage or a voltage: compared as a ratio, in dB
TOLERANCE = ("fr",)             # a limit that is itself a +/- dB tolerance: the room is the dB left of it
CURVE_PART = "the limit curve, not read in full"     # a curve the run didn't reach the ends of: no pass, and named so
TOLERANCE_USED = 0.75           # a tolerance more than this share used is marginal (the margin in dB is for absolute limits)
UNITS = {"thd": "dB", "fr": "dB", "noise": "dBV", "tvf": "dB", "tvl": "dB", "imd": "dB", "xtalk": "dB", "wave": "%", "pop": "V", "wf": "%"}


def grade(meas: str, verdict: Optional[dict], margin_db: float = MARGIN_DB) -> Optional[dict]:
    """A verdict graded: pass, marginal or fail, from the verdict's own pass (which counts the limits on readings and the
    limit curve too), and by how much: dB of room against the page's own limit (the worse channel; a percentage or a
    voltage compared with its limit as a ratio; a +/- dB tolerance as the dB left of it; a limit the reading must reach,
    as the S/N against a reference, by how far the worse channel is over it), None where the page has no own limit.
    Marginal: a +/- dB tolerance more than three quarters used, or a response's limit curve more than three quarters
    used (`curveUsed`: limits.tolerance_used, toward the side the response lies on, from the reference, so a one-sided
    +0 / -1 dB curve is measured toward its -1 dB side); any other limit passed by less than the margin; and, as the
    window grades it, a limit on a reading passed inside its own margin (the verdict's `marginal`; those rules listed in
    `inMargin`). Never marginal: a +/- tolerance tighter than limits.TOLERANCE_FLOOR (`tight`: its band would lie inside
    the analyzer's own flatness), and a run whose recipe step turns the marginal grade off (the verdict's marginalOff):
    pass or fail only. Rules and curves that failed are listed; `curveBy` and `curveAt` are the curve's least room
    (negative: how far outside) and where, the worse channel's."""
    if not verdict:
        return None
    unit = UNITS.get(meas, "dB")
    # (a verdict a run kept "as measured" names a rule as the readings table did then: as the table names it now)
    # (a rule with a place: named as the limits editor's list says it, so a failed "re rated output" says which)
    said = lambda x: ((LM.place_text(x) if LM.placed(x) else TM.rule_reading(meas, x["reading"])) if x.get("reading") else None) or x.get("metric") or "a reading"     # noqa: E731
    failed = [said(x) for x in (verdict.get("more") or []) if x.get("ok") is False]
    inside = [said(x) for x in (verdict.get("more") or []) if x.get("state") == "marginal"]
    curve = verdict.get("curve")
    covered = None
    if curve is not None and curve.get("pass") is None and curve.get("channels"):
        # inside where graded, but the run doesn't reach the curve's ends: not read in full, so no pass (limits._grade)
        failed.append(CURVE_PART)
        spans = [ch["covered"] for ch in curve["channels"].values() if ch.get("covered")]
        # the span it covered, where that is why (a channel short of an end); a step inside it with no THD+N figure is
        # named by the grade line itself (curveUngraded)
        if spans and not all(ch.get("whole", True) for ch in curve["channels"].values()):
            covered = {"from": max(float(x["from"]) for x in spans), "to": min(float(x["to"]) for x in spans),
                       "curveFrom": curve.get("from"), "curveTo": curve.get("to")}
    elif curve is not None and not curve.get("pass"):
        failed.append("the limit curve")
    by, used, tight = None, None, False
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
            tight = lim < LM.TOLERANCE_FLOOR
        elif meas in RATIO:
            by = 200.0 if worst <= 0 else (-200.0 if lim <= 0 else 20 * math.log10(lim / worst))
        else:
            by = lim - worst
        by = max(-200.0, min(200.0, by))
    shares = [float(ch["used"]) for ch in ((curve or {}).get("channels") or {}).values() if ch.get("used") is not None]
    curve_used = max(shares) if shares else None
    rooms = [ch for ch in ((curve or {}).get("channels") or {}).values() if ch.get("by") is not None]
    tightest = min(rooms, key=lambda ch: float(ch["by"])) if rooms else None       # the curve's least room (negative: outside)
    passed = bool(verdict["pass"]) if "pass" in verdict else (by is None or by >= 0)
    off = bool(verdict.get("marginalOff"))
    if not passed:
        grade_ = "fail"
    else:
        # a rule passed inside its own margin is marginal here as on the page (the verdict's marginal, F7)
        near = _close(used, tight, by, curve_used, margin_db) or bool(verdict.get("marginal"))
        grade_ = "marginal" if near and not off else "pass"
    return {"grade": grade_, "byDb": None if by is None else round(by, 2), "metric": verdict.get("metric"),
            "limit": lim, "unit": unit, "values": dict(verdict.get("values") or {}), "shown": dict(verdict.get("shown") or {}), "failed": failed,
            "lowerBound": dict(verdict.get("lowerBound") or {}), "byAtLeast": _by_at_least(verdict),
            "unsure": dict(verdict.get("unsure") or {}), "upperBound": dict(verdict.get("upperBound") or {}),
            "atLeast": bool(verdict.get("atLeast")), "used": None if used is None else round(used, 3),
            "curveUsed": None if curve_used is None else round(curve_used, 3), "tight": tight, "marginalOff": off,
            "inMargin": [] if off or not passed else inside,
            "curveBy": None if tightest is None else round(float(tightest["by"]), 3), "curveAt": None if tightest is None else tightest.get("at"),
            "curveCovered": covered, "curveUngraded": list((curve or {}).get("ungraded") or []),
            "more": sum(1 for x in (verdict.get("more") or []) if x.get("ok") is not None),
            "morePassed": sum(1 for x in (verdict.get("more") or []) if x.get("ok"))}


def _close(used: Optional[float], tight: bool, by: Optional[float], curve_used: Optional[float], margin_db: float) -> bool:
    """A pass close enough to its limit to be marginal (grade() says when): a ± tolerance (not a tight one) or a limit
    curve more than three quarters used, any other limit passed by less than the margin."""
    return (((used > TOLERANCE_USED and not tight) if used is not None else (by is not None and by < margin_db))
            or (curve_used is not None and curve_used > TOLERANCE_USED))


def _pick(ctl, run_ids, scope) -> List[str]:
    """The runs a report covers: as listed, or those on show, the latest of each measurement (the newest by when it was
    made: a run imported from another project keeps its own date, whatever its number; the later in the list on a tie),
    or every run."""
    if run_ids is not None:
        return list(run_ids)
    if scope == "all":
        return [r["id"] for r in ctl.session.runs]
    if scope == "latest":
        last: dict = {}
        for r in ctl.session.runs:
            m = r["meas"]
            if m not in last or str(r.get("created") or "") >= str(last[m].get("created") or ""):
                last[m] = r
        return [last[m]["id"] for m in ST.MEASUREMENTS if m in last]
    return [ctl.current[m] for m in ST.MEASUREMENTS if ctl.current[m]]


def _views_for(m: str, settings: dict, views, results: Optional[dict] = None) -> List[str]:
    """The views of a run a report draws: the one its settings show (the default, "shown"), every one ("all"), or the
    ones named ({measurement: [view]}, by the plot's name or the setting's label; a plain list: wherever they apply).
    A digital run (its generic result, `results`) draws each of its own views once: the page's views that stand for
    the same one of them (a DAC-capable measurement's [design 12.4]) are drawn as the first that does, and "all" adds
    every view of the result's own that no page view stands for (spectrum-near, thdn-frequency, ...); its own views
    can be named too."""
    generic = plots.is_generic(results)
    keys = _views_wanted(m, settings, views, plots.views_of(m, results) if generic else None)
    if not generic:
        return keys
    if views == "all":
        keys += [v for v in plots.views_of(m, results) if v not in keys]
    out, seen = [], set()
    for v in keys:
        to = plots.generic_view(m, results, v)
        if to is None or to not in seen:
            out.append(v)
            seen.add(to)
    return out


def _views_wanted(m: str, settings: dict, views, own_views: Optional[List[str]] = None) -> List[str]:
    """own_views: the views a digital run's generic result can be drawn in by name (plots.views_of), else the page's."""
    have = own_views or list(plots.VIEWS[m])
    try:
        own = plots.default_view(m, settings)
    except ValueError as e:                            # a view with no plot: said, not drawn as another
        raise ApiError(400, "bad_view", f"{ST.TITLES[m]}: {e}") from None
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
        key = v if v in have else plots.VIEW_MAP[m].get(str(v))
        if key is None:
            if strict:
                raise ApiError(400, "bad_view", f"{ST.TITLES[m]} has no view {v!r}: " + ", ".join(have) + ".")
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
    e = {"id": ref["run"], "recipe": ref.get("id"), "name": ref.get("name") or ref.get("id") or "a sequence",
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
    verdicts = [r["verdict"].get("pass") for r in rows if LM.in_force(r.get("verdict"))]     # only a verdict in force counts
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
    bits = [f"“{e.get('name') or e.get('recipe') or 'a sequence'}”"]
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
    note = W.minus(str(e.get("note") or "").strip()).replace(".; ", "; ")      # each step's reason ends with its own stop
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
    """How a recipe run ended, in words: 'ran through, 2 passed, 0 failed', "couldn't run: why", "done, 1 of 2 ran, 1
    passed, 0 failed. Couldn't run: Step 1, …: why" (it went on past steps that couldn't run: never a plain done; passed
    and failed are verdicts, couldn't run is not one), 'cancelled (the hookup was withdrawn), 0 passed, 0 failed', or one
    still going: 'in progress, waiting at step 2 of 2: 1 passed, 0 failed so far'."""
    if e.get("missing") == "old":
        return f"no longer in the project (up to {KEPT} recent sequence runs remain; older ones are removed)"
    if e.get("missing"):
        return "not among the project's saved sequence runs"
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
        own = [x for x in e.get("steps") or [] if isinstance(x, dict) and x.get("state") != "once"]
        n = len(own)
        if st == "done":                               # "done, 6 of 8 ran": the steps of its own that ran
            words = f"done, {sum(1 for x in own if x.get('state') in ('done', 'cancelled'))} of {n} ran"
            lead = "Couldn't run: "
        else:
            words += f", {len(bad)} of {n} step{'' if n == 1 else 's'} couldn't run"
            lead = ""
        if _COULDNT_LEAD.search(note):
            note = _COULDNT_LEAD.sub(lead, note, count=1)        # the count is said already; each step's reason stays
        elif "couldn't run" not in note and "couldn’t run" not in note:
            why = "; ".join(f"Step {i + 1}, {x.get('name') or ''}: {W.minus(str(x.get('why') or 'no reason saved')).rstrip('.')}" for i, x in bad)
            note = f"{note} {lead}{why}.".strip()
    # a pass on one channel only (the other not graded: a step's ungraded) is no pass of the whole step: counted apart
    part = sum(1 for x in e.get("steps") or [] if isinstance(x, dict) and x.get("pass") is True and x.get("ungraded"))
    words += f", {e.get('passed', 0)} passed{f' ({part} on one channel only)' if part else ''}, {e.get('failed', 0)} failed"
    return words + (f". {note}" if note else "")


def _partial(e: dict) -> bool:
    """A recipe run that didn't run through because a step couldn't run, or none could: its outcome is marked (⚠, amber
    in colour) where it heads its runs, never shown as a plain done."""
    return not e.get("live") and not e.get("missing") and (e.get("state") == "failed" or bool(_couldnt_steps(e)))


def _mark(e: dict) -> str:
    return "⚠ " if _partial(e) else ""


def _outcome_sentence(e: dict) -> str:
    """How a recipe run ended, as a sentence's end: 'it was cancelled (…)', 'it is in progress, …', "it couldn't run: …"."""
    words = _outcome(e).rstrip(".")
    return ("it is " if e.get("live") else "it was " if e.get("state") == "cancelled" or words.startswith("done") else "it ") + words


def _series_title(rounds: List[dict], label: str) -> str:
    """A series' heading: '“Line stage” at each entry of “Measurement level” in turn'."""
    return f"“{rounds[0].get('name') or rounds[0].get('recipe') or 'a sequence'}” at each entry of “{label}” in turn"


def _round_kind(e: dict) -> str:
    """How a round counts in its series, as the Recipes card counts it: done (ran through), part (done, going on past a
    step that couldn't run), failed (couldn't run through: not one step could), stopped (at a step that failed its
    limit), cancelled, or live (in progress)."""
    if e.get("live"):
        return "live"
    if e.get("state") == "done" and _couldnt_steps(e):
        return "part"
    return str(e.get("state") or "")


def _ran_of(e: dict) -> Tuple[int, int]:
    """A recipe run's own steps that ran (a cancelled sweep too: it ran as far as it got), and those it was to run (a
    step its series ran once in another round isn't one), as the Recipes card counts them."""
    own = [x for x in e.get("steps") or [] if isinstance(x, dict) and x.get("state") != "once"]
    return sum(1 for x in own if x.get("state") in ("done", "cancelled")), len(own)


def _series_count(rounds: List[dict]) -> str:
    """How a series went, counted as the Recipes card counts it: "3 rounds, 1 ran through, 1 done (2 of 3 ran), 1
    couldn't run through" (done with how many of their steps ran, together, for the rounds that went on past a step
    that couldn't run; couldn't run through for one where not one step could); one still going: '2 of 3 rounds, 1 ran
    through, 1 in progress'."""
    n = len(rounds)
    of = max([int((e.get("series") or {}).get("of") or 0) for e in rounds] or [0])
    kinds = [_round_kind(e) for e in rounds]
    ran = [_ran_of(e) for e, k in zip(rounds, kinds) if k == "part"]
    bits = [(f"{n} of {of} rounds" if of > n else f"{n} round{'' if n == 1 else 's'}"), f"{kinds.count('done')} ran through"]
    for st, word in (("part", f"done ({sum(a for a, _ in ran)} of {sum(b for _, b in ran)} ran)"), ("failed", "couldn't run through"),
                     ("stopped", "stopped at a step that failed its limit"), ("cancelled", "cancelled"), ("live", "in progress")):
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


# -- a series at a glance: each step down, each level across --------------------------------------------------------------
TABLE_ROUNDS = 5                # rounds side by side on one page; more go on further pages, the steps named again
COULDNT, MUTED_GREY, AMBER = "couldn't run", "0.4", "#8A5200"


def _figure(rec: dict) -> tuple:
    """A run's figure for the series table, (what it is, the figure): the one its limit grades (the worse channel's, as
    the verdict takes it: THD+N, S/N against its reference, the response's deviation, …), worked out the same way for a
    step that isn't graded; a level sweep to a distortion stop that isn't graded, the output where it reached 1 % THD+N
    (the lower channel's); a measurement with no limit of its own, its summary's lead ("Maximum output at 1 % THD+N",
    "8.96 W / 8.96 W")."""
    m, r = rec["meas"], rec.get("results") or {}
    v = rec.get("verdict") if (rec.get("verdict") or {}).get("values") else None
    if v is None and m == "tvl" and r.get("drive"):
        unit = (r.get("drive") or {}).get("unit")
        outs = [((r.get("channels") or {}).get(c) or {}).get("outAt", {}).get("1") for c in str(r.get("channelsPlayed") or "LR")]
        outs = [x for x in outs if x is not None]
        if outs:
            return "Output at 1 % THD+N", (W.power if unit == "W" else W.volts)(min(outs))
    if v is None and m in ST.SCHEMA["limits"]:
        try:
            v = E.verdict(m, r, {m: 0.0})                  # the figure its limit would grade, with no limit to grade it
        except Exception:                              # noqa: BLE001  (a result from before a field existed)
            v = None
    if v and v.get("unsure") and m in ST.SCHEMA["limits"]:
        # a channel its limit couldn't grade (IMD, Crosstalk: its range straddles the limit) has no value in the verdict,
        # and the worse of the rest is no run's worst ('< −131 dB' where L→R is only known to be under −124): the figure
        # is the one the limit would grade with no limit to grade it, every channel's reading as it reads
        try:
            v = E.verdict(m, r, {m: 0.0}) or v
        except Exception:                              # noqa: BLE001  (a result from before a field existed)
            pass
    if v and v.get("values"):
        vals = {c: float(x) for c, x in v["values"].items() if x is not None}
        if vals:
            c = (min if v.get("atLeast") else max)(vals, key=vals.get)
            x, unit = vals[c], "dB" if v.get("atLeast") else UNITS.get(m, "dB")
            # a channel whose value is only what its worst is at least (the verdict's lowerBound: a crosstalk or IMD
            # sweep failed on that edge) makes the run's worst at least the larger value: the figure chosen is that edge,
            # or a plain figure of the other channel's (the edge's channel may be higher still)
            lb = v.get("lowerBound") or {}
            sc = r.get("channels") or {}
            plain = (len((v.get("shown") or {}).get(c) or [x]) == 1 and not (m == "xtalk" and ((sc.get(c) or {}).get("worst") is None
                                                                                            or (sc.get(c) or {}).get("worstIsBound"))))
            least = not v.get("atLeast") and (bool(lb.get(c)) or (plain and any(lb.get(k) for k in vals)))
            if m in TOLERANCE:
                text = f"±{W.fixed(x, 3)} dB"
            elif least:
                # before the bound's '<': a lower edge said as '< −126 dB' claimed the leak under a level it is over
                text = _shown_num(x, unit, False, None, True)
            elif m == "xtalk" and (((r.get("channels") or {}).get(c) or {}).get("worst") is None
                                   or ((r.get("channels") or {}).get(c) or {}).get("worstIsBound")):
                # under the noise there, or an uncounted tone's bound: a bound, in whole dB rounded up (outward)
                text = f"< {W.fixed(math.ceil(x - 1e-9), 0)} {unit}"
            elif m == "xtalk" and (((r.get("directions") or {}).get({"L": "LR", "R": "RL"}.get(c)) or {}).get("worst") or {}).get("dp") == 0:
                text = f"{W.fixed(x, 0)} {unit}"           # a reading near its floor, whole dB as the summary prints it
            else:
                text = _shown_num(x, unit, False, (v.get("shown") or {}).get(c), bool((v.get("lowerBound") or {}).get(c)))
            if any(k not in vals for k in v.get("unsure") or {}):
                text = f"{c} {text}"                   # a channel with nothing to give even so (TD+N not given): the figure is this one's
            what = str(v.get("metric") or "") + (f", {v['qualifier']}" if v.get("qualifier") else "")     # its band, weighting, detector
            return what, W.minus(text)
    lead = W.minus(str(r.get("summary") or "").split(" · ")[0].strip())
    what, _, fig = lead.partition(": ")
    return (what, fig) if re.search(r"\d", fig) else ("", lead or "—")       # "No level change …: was the load swapped?" stays whole


def _had_limit(rec: dict) -> bool:
    """Whether a run had anything to be graded against: its measurement's own limit, or a rule or curve for it, in the
    settings it was taken with (a reading under the noise gives no verdict even so)."""
    s = rec.get("settings") or {}
    more = s.get("moreLimits") or {}
    return ((s.get("limits") or {}).get(rec["meas"]) is not None or any(r.get("meas") == rec["meas"] for r in more.get("rules") or [])
            or bool((more.get("curves") or {}).get(rec["meas"])))


def _tight(text: str) -> str:
    """Words drawn in a narrow column, kept together where a break would part them: a number and its unit, a sign and
    its number, round and its number ("8.96 W", "< 0.000296 %", "round 1")."""
    text = re.sub(r"([<>≤≥±]) (?=[\d−-])", "\\1\u00a0", text)
    text = re.sub(r"(\d) (?=[A-Za-zµΩ%°])", "\\1\u00a0", text)
    return re.sub(r"\b(round|step) (?=\d)", "\\1\u00a0", text)


def _row_name(names: List[tuple]) -> str:
    """A step's name across the rounds, [(name, the words of each level that changes from round to round)]: the same
    in each, or with the level's words put as "each level" ("Gain and distortion at each level")."""
    names = [(n, ws) for n, ws in names if n]
    if not names:
        return ""
    plain = {n for n, _ in names}
    if len(plain) == 1:
        return names[0][0]
    marked = set()
    for n, ws in names:
        for w in sorted((w for w in ws if w), key=len, reverse=True):
            n = n.replace(w, "\x00")
        marked.add(n)
    if len(marked) == 1 and "\x00" in next(iter(marked)):
        return next(iter(marked)).replace("\x00", "each level")
    return names[0][0]


def _outcome_short(e: dict) -> str:
    """How a round went, in a few words for a column's head: ran through, done, 6 of 8 ran, couldn't run, stopped at a
    step that failed its limit, cancelled, in progress."""
    if e.get("live"):
        return "in progress"
    st = str(e.get("state") or "")
    bad = _couldnt_steps(e)
    if st == "done" and bad:
        own = [x for x in e.get("steps") or [] if isinstance(x, dict) and x.get("state") != "once"]
        return f"done, {sum(1 for x in own if x.get('state') in ('done', 'cancelled'))} of {len(own)} ran"
    words = STATE_WORDS.get(st, st)
    return words + (f", {len(bad)} step{'' if len(bad) == 1 else 's'} {COULDNT}" if bad and st != "failed" else "")


def _cell_grade(g: dict, margin_db: float) -> str:
    """A run's grade in a series table's cell, saying where it came from when that isn't the figure the cell shows (its
    own limit's): "FAIL (the limit curve)" for a run whose own limit passed, "FAIL (also Gain)" for one that failed
    both, "MARGINAL (the limit curve, 83 % used)"."""
    word = {"pass": "PASS", "marginal": "MARGINAL", "fail": "FAIL"}[g["grade"]]
    part = E.partly_graded({"pass": g["grade"] != "fail", "values": g.get("values"), "unsure": g.get("unsure")})
    if part:                                           # a pass on the graded channel alone (IMD, Crosstalk): never the run's
        word += f" on {part[0]}, {' and '.join(part[1])} not judged"
    if g["grade"] == "fail" and g.get("failed"):
        own_failed = g.get("byDb") is not None and g["byDb"] < 0
        return f"{word} ({'also ' if own_failed else ''}{', '.join(g['failed'])})"
    if g["grade"] == "marginal" and g.get("curveUsed") is not None and g["curveUsed"] > TOLERANCE_USED:
        own_close = _close(g.get("used"), bool(g.get("tight")), g.get("byDb"), None, margin_db)
        near = "".join(f", {x} inside its margin" for x in g.get("inMargin") or [])
        return f"{word} ({'also ' if own_close else ''}the limit curve, {100 * g['curveUsed']:.0f} % used{near})"
    if g["grade"] == "marginal" and g.get("inMargin"):               # a limit on a reading passed inside its own margin
        own_close = _close(g.get("used"), bool(g.get("tight")), g.get("byDb"), None, margin_db)
        return f"{word} ({'also ' if own_close else ''}{', '.join(x + ' inside its margin' for x in g['inMargin'])})"
    return word


def _once_words(st: dict, i: int, by_index: dict, going: bool) -> str:
    """Where a step that doesn't follow the level ran, as the other rounds' cells say it, from the round its entry names
    (`round`: the round that ran it, or kept it as couldn't run): "ran once, in round 1", "ran once, after the rounds",
    "couldn't run, in round 1" (it never ran), "runs once, after the rounds" (a series still going that hasn't reached
    it)."""
    r_ = st.get("round")
    where = "after the rounds" if st.get("after") else f"in round {int(r_) + 1}" if isinstance(r_, int) else "in another round"
    there = by_index.get(r_) if isinstance(r_, int) else None
    steps = (there or {}).get("steps") or []
    own = steps[i] if i < len(steps) and isinstance(steps[i], dict) else {}
    if own.get("state") == "failed":
        return f"{COULDNT}, {where}"
    if own.get("state") not in ("done", "cancelled") and going and (there is None or there.get("live")):
        return f"runs once, {where}"
    return f"ran once, {where}"


def _series_table(b: dict, records: dict, margin: float) -> dict:
    """A series as a table: each step of the recipe down, each round (its level) across, and in each cell the step's
    figure and grade there, or where it ran instead (a step that doesn't follow the level runs once), or that it
    couldn't run (with why, under the table) or wasn't run. records: {(recipe run, step index): run record}, every run
    of the series still in the project, those this report doesn't print too.
    {rounds: [{id, round, level, outcome, partial}], rows: [{step, name, figure, cells: [{kind, text, grade, mark, where,
    runId}]}], notes: [{col, text}]}; mark: the grade's word (pass, marginal, fail) where the cell is graded; where: a
    step run once after the rounds, said under its figure; col: the round's column a note is for."""
    rounds = b["rounds"]
    n = max([len(e.get("steps") or []) for e in rounds] + [k[1] + 1 for k in records if k[0] in {e.get("id") for e in rounds}] + [0])
    levels = [dict(e.get("levels") or {}) for e in rounds]
    moving = [k for k in {k for lv in levels for k in lv} if len({str(lv.get(k) or "") for lv in levels}) > 1]
    cols = [{"id": e.get("id"), "round": int((e.get("series") or {}).get("index") or 0) + 1, "level": _round_level(e),
             "outcome": _outcome_short(e), "partial": _partial(e)} for e in rounds]
    by_index = {int((e.get("series") or {}).get("index") or 0): e for e in rounds}
    going = any(e.get("live") for e in rounds)
    rows, notes = [], []
    for i in range(n):
        names, metrics, cells = [], [], []
        for k, e in enumerate(rounds):
            steps = e.get("steps") or []
            st = steps[i] if i < len(steps) and isinstance(steps[i], dict) else {}
            rec = records.get((e.get("id"), i))
            name = st.get("name") or ((rec or {}).get("recipe") or {}).get("stepName") or ""
            names.append((name, [str(levels[k].get(x) or "") for x in moving]))
            state = st.get("state") or ("done" if rec is not None else "pending" if e.get("live") else "not run")
            cell = {"kind": state, "text": "", "grade": "", "mark": None, "where": "", "runId": st.get("runId") or (rec or {}).get("id")}
            if state in ("done", "cancelled") and rec is not None:
                what, fig = _figure(rec)
                metrics.append(what)
                g = grade(rec["meas"], rec.get("verdict"), margin) if state == "done" else None
                cell.update(kind="ran", text=fig, mark=g["grade"] if g else None,
                            grade=("cancelled part-way" if state == "cancelled" else _cell_grade(g, margin) if g else
                                   "Limit checking disabled" if st.get("graded") is False else
                                   "not judged" if st.get("ungraded") else       # (0.52.0, G4) a limit that could not judge it
                                   "" if _had_limit(rec) else "no limit"))     # a limit, and nothing it could read: no grade
                if st.get("after"):                    # run once after the last round: not at this round's level
                    cell["where"] = "once, after the rounds"
            elif state in ("done", "cancelled"):           # it ran, but its run is no longer in the project: the step kept pass or fail alone
                cell.update(kind="gone", text="ran; its run was removed since", grade={True: "PASS or MARGINAL", False: "FAIL"}.get(st.get("pass"), ""))
            elif state == "failed":
                cell.update(kind="couldnt", text=COULDNT)
                notes.append({"col": k, "text": f"Round {cols[k]['round']} ({cols[k]['level'] or e.get('id')}), step {i + 1}"
                              + (f", {name}" if name else "") + f": {W.minus(str(st.get('why') or 'no reason saved')).rstrip('.')}."})
            elif state == "once":
                cell.update(kind="once", text=_once_words(st, i, by_index, going))
            elif state == "pending":
                cell.update(kind="pending", text="not yet run")
            else:
                cell.update(kind="not run", text="not run")
            cells.append(cell)
        shown = [x for x in metrics if x]
        plain = {re.sub(r" against [^,]*", "", x) for x in shown}          # "S/N against 0 dBV, A-weighted" in one round, −6.02 dBV in the next
        figure = shown[0] if len(set(shown)) == 1 else next(iter(plain)) if len(plain) == 1 else ""
        rows.append({"step": i + 1, "name": _row_name(names) or f"Step {i + 1}", "figure": figure, "cells": cells})
    return {"rounds": cols, "rows": rows, "notes": notes}


_CSV_ASCII = str.maketrans({"\u2212": "-", "\u2013": "-", "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"'})


def _write_series_csv(path: Path, tables: List[tuple]) -> None:
    """series_summary.csv: each series of the report as its table (each step down; each round across, its reading,
    grade and run), its rounds with how each went, and why a step couldn't run. Its signs are plain ASCII, as each run's
    CSV beside it writes them ("-111.8 dB", "20-20k"), so a spreadsheet reads them whatever it takes the file's encoding
    to be."""
    import csv

    class Plain:                                       # every cell's typographic minus, dash and quotes as ASCII
        def __init__(self, w):
            self.w = w

        def writerow(self, row, typed=()):            # (and no figure beginning with "+": readings.csv_text; a step's
            self.w.writerow([x if isinstance(x, str) and x in typed else       # name as typed)
                             RD.csv_text(x.translate(_CSV_ASCII)) if isinstance(x, str) else x for x in row])
    from . import readings as RD
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = Plain(csv.writer(f))
        for k, (head, t) in enumerate(tables):
            if k:
                w.writerow([])
            w.writerow(["series", head])
            w.writerow(["each cell", "the step's figure (the worse channel's, as its limit grades it; else its main reading) and its grade"])
            w.writerow([])
            w.writerow(["step", "name", "figure"] + [f"round {c['round']}, {c['level'] or c['id']}: {x}" for c in t["rounds"] for x in ("reading", "grade", "run")])
            for row in t["rows"]:
                w.writerow([row["step"], row["name"], row["figure"]] + [v for cell in row["cells"] for v in (cell["text"], cell["grade"], cell["runId"] or "")],
                           typed=(row["name"],))
            w.writerow([])
            w.writerow(["round", "level", "recipe run", "outcome"])          # (a column a program reads: its name kept)
            for c in t["rounds"]:
                w.writerow([c["round"], c["level"], c["id"], c["outcome"]])
            if t["notes"]:
                w.writerow([])
                w.writerow([COULDNT])
                for note in t["notes"]:
                    w.writerow([note["text"]])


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


def _series_records(ctl, blocks: List[dict], recs: List[dict]) -> dict:
    """Every run of the report's series still in the project, those it doesn't print too, by (recipe run, step index):
    what their tables are made from (the lock held)."""
    out: dict = {}
    have = {r["id"]: r for r in recs}
    present = {r["id"] for r in ctl.session.runs}       # a run in the trash is left out, as from the report itself
    for b in blocks:
        if b["kind"] != "series":
            continue
        qs = {e.get("id") for e in b["rounds"]}
        ids = [r["id"] for r in ctl.session.runs if isinstance(r.get("recipe"), dict) and r["recipe"].get("run") in qs]
        ids += [st.get("runId") for e in b["rounds"] for st in (e.get("steps") or []) if isinstance(st, dict) and st.get("runId")]
        for rid in dict.fromkeys(ids):                 # in the order made: a nested sweep's last value last, the step's run
            if rid not in present:
                continue
            try:
                rec = have.get(rid) or ctl.session.run_record(rid)
            except KeyError:
                continue
            ref = _ref(rec)
            if ref is not None and ref.get("run") in qs and ref.get("step") is not None:
                out[(ref["run"], int(ref["step"]))] = rec
    return out


def _scoped(ctl, rr: List[dict], recipe_run: Optional[str], series: Optional[str]) -> List[str]:
    """The runs of one recipe run (recipeRun) or of a series (series: its rounds' job), those still in the project, in
    the order they were made."""
    if recipe_run is not None:
        e = next((x for x in rr if x.get("id") == recipe_run), None)
        if e is None:
            raise ApiError(404, "no_such_recipe_run", f"No sequence run {recipe_run} in this project: GET /api/v1/recipe-runs lists them.")
        wanted, what = [e], recipe_run
    else:
        groups = [g for g in _series_groups(rr) if g[0].get("job") == series]
        if len(groups) > 1:
            raise ApiError(409, "ambiguous_series", f"{series} names {len(groups)} series in this project (its job id was used again "
                           "after a restart, before ids were saved across launches): report one of their sequence runs with recipeRun ("
                           + "; ".join(", ".join(e["id"] for e in g) for g in groups) + ").")
        if not groups:
            single = [x.get("id") for x in rr if x.get("job") == series]
            if single:                                 # the job of a recipe run on its own: not taken for a series
                raise ApiError(404, "no_such_series", f"{series} is not a run at every level in turn: it ran the sequence run "
                               f"{', '.join(single)} on its own. Report it with recipeRun \"{single[-1]}\".")
            raise ApiError(404, "no_such_series", f"No series {series} in this project: a series is named by its sequence runs' job "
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
                           f"{'has saved no runs yet' if wanted[0].get('live') else 'saved no runs'}: {_outcome_sentence(wanted[0])}.")
        raise ApiError(409, "nothing_to_report", f"{what[0].upper()}{what[1:]} "
                       f"{'has saved no runs yet' if any(x.get('live') for x in wanted) else 'saved no runs'}: {_series_count(wanted)}.")
    return out


def make_report(ctl, fmt: str = "both", run_ids: Optional[List[str]] = None, scope: Optional[str] = None,
                sections: Optional[dict] = None, theme: str = "light", title: Optional[str] = None, views=None,
                margin_db: Optional[float] = None, recipe_run: Optional[str] = None, series: Optional[str] = None,
                analysis: Optional[str] = None, tones: Optional[str] = None, stimulus=None,
                selection: Optional[dict] = None) -> dict:
    """The runs: those listed (run_ids), a scope (on show, the latest of each measurement, every run), one recipe run's
    (recipe_run, its q id) or a series' (series: the job id its rounds were kept under); one way only. analysis: "now"
    (the default for runs listed or a scope: each run as the window shows it, analysed again with the analysis settings,
    view and limits in force) or "measured" (as each run was made and graded; always so for a recipe run or a series,
    whose steps were graded against their recipe's own limits). tones: how a run that played several tones has its
    spectrum drawn (TONES: "default", the default tone with the others' figures in a table under it; "shown", the
    tone on show, `stimulus` naming it as the window does, a tone or {measurement: tone}; "every", one graph per tone);
    its CSV holds every tone's points whatever this is. selection: {measurement: what the window's graph drew} ({runId,
    view, analysis, stimulus, kept, fitted, channels}): for the run it names, its mode under "now", its graph's view
    under views "shown" and its tone under tones "shown", taken whole, never resolved again here."""
    if tones is not None and tones not in TONES:
        raise ApiError(400, "bad_request", f"tones is one of {', '.join(TONES)}.")
    if fmt not in ("pdf", "csv", "both"):
        raise ApiError(400, "bad_format", "format is pdf, csv or both")
    named = [k for k, v in (("runIds", run_ids), ("scope", scope), ("recipeRun", recipe_run), ("series", series)) if v is not None]
    if len(named) > 1:
        raise ApiError(400, "bad_request", f"Name the runs to report one way: {' or '.join(named)}, not more than one.")
    if scope is not None and scope not in SCOPES:
        raise ApiError(400, "bad_scope", "scope is shown, latest or all (one sequence run: recipeRun; a series: series)")
    if recipe_run is not None and (not isinstance(recipe_run, str) or not recipe_run.strip()):
        raise ApiError(400, "bad_request", "recipeRun is a sequence run's id, such as \"q0003\" (GET /api/v1/recipe-runs lists them).")
    if series is not None and (not isinstance(series, str) or not series.strip()):
        raise ApiError(400, "bad_request", "series is the job id a run at every level in turn saved its rounds under, such as \"j0004\" "
                       "(a sequence run's job).")
    if theme not in ("light", "bw"):
        raise ApiError(400, "bad_theme", "theme is light or bw")
    if analysis is not None and analysis not in ANALYSES:
        raise ApiError(400, "bad_analysis", 'analysis is "now" (as the window shows each run) or "measured" (as each run was made).')
    if analysis == "now" and (recipe_run is not None or series is not None):
        raise ApiError(400, "bad_analysis", "A sequence run's or a series' report gives its runs as measured: each step's results and verdict "
                       'as it was measured. Leave analysis out, or give "measured".')
    how = analysis or ("measured" if recipe_run is not None or series is not None else "now")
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
    if selection is not None and (not isinstance(selection, dict) or not all(isinstance(v, dict) for v in selection.values())):
        raise ApiError(400, "bad_request", "selection is {measurement: {runId, view, analysis, stimulus, kept, fitted, channels}}.")
    sel_of = lambda rec: (lambda x: x if x.get("runId") == rec["id"] else None)((selection or {}).get(rec["meas"]) or {})  # noqa: E731
    with ctl.lock:
        ctl._need_no_recipe(kind="export")
        ctl._need_project("make a report")
        rr = ctl._recipe_runs_listed(copy.deepcopy(ctl.session.data.get("recipeRuns") or []))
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
        made = _dt.datetime.now()
        for rec in recs:                               # every run's spectrogram drawn as the window draws it now
            _drawn_as_shown(ctl, rec, sel_of(rec))
        again = _as_now(ctl, recs, made, sel_of) if how == "now" else []
        if how == "measured":
            for rec in recs:
                rec["analysis"], rec["_mode"] = _as_measured(rec), "as measured"
        run_views = {rec["id"]: _views_for(rec["meas"], rec["settings"], views, rec.get("results")) for rec in recs}
        for rec in recs:                               # the view the window shows of the run on show (not the view it was measured with)
            sel = sel_of(rec)
            vid = plots.view_id(rec["meas"], rec.get("results"), sel.get("view")) if sel else None
            if vid and how == "now" and views in (None, "", "shown"):
                run_views[rec["id"]] = [vid]
        tone_mode = tones or "default"
        blocks = _blocks(recs, rr, one_round=recipe_run is not None)
        labels = {b["group"]: _level_label(ctl, b["rounds"][0]) for b in blocks if b["kind"] == "series"}
        records = _series_records(ctl, blocks, recs)
        entry_of = {e.get("id"): e for e in rr}
        session = dict(ctl.settings["session"])        # the project's name and notes: the devices are the runs' own
        session["devices"] = _devices(recs)
        analyzer_line = _analyzer_line(recs, ctl)
        log = list(ctl.session.data.get("log", []))[-120:]
        # from the whole log, the older logs (log.old*.jsonl) as well: a Continue's line may be older than these, and
        # moved out of the project file before a hookup line repeating its name (as store._project_logins reads them)
        logins = _logins(list(ctl.session.archived_log()) + list(ctl.session.data.get("log", [])))
        base = ctl.session.reports_dir() / _dt.datetime.now().strftime("%Y-%m-%d_%H%M%S")
        out_dir, k = base, 2
        while out_dir.exists():                        # two reports in the same second: never write over the first
            out_dir, k = base.with_name(f"{base.name}-{k}"), k + 1
        out_dir.mkdir(parents=True)
        sess = ctl.session
        ctl.reports_writing += 1                       # the project stays open until the report and its log line are written
        ctl._bump()                                    # (the window says so: the state's closeRefused)
    try:
        for rec in recs:                               # fetched outside the lock: the window goes on
            if "_shown" in rec:
                _as_shown(ctl, rec, made)
        for rec in again:                              # analysed outside the lock, as an overlay is
            _analyse_again(ctl, rec, made)
        typed = ctl.typed_words()
        views_of = {rec["id"]: _page_of(ctl, rec, how, typed) for rec in recs}      # each run's page as the window draws it
        run_tones = {rec["id"]: _tones_of(ctl, rec, tone_mode, stimulus, sel_of(rec), (views_of[rec["id"]].get("page") or RPG_none).p)
                     for rec in recs}
        for rec in recs:
            run_views[rec["id"]] = _drawn_views(rec, run_views[rec["id"]], views_of[rec["id"]])
        files, pages, grades = _write_report(fmt, out_dir, recs, blocks, records, labels, entry_of, margin, sec, theme, title,
                                             session, analyzer_line, log, run_views, how, made, logins=logins,
                                             tones={k: v for k, v in run_tones.items() if v}, pages_of=views_of)
        with ctl.lock:
            sess.log("report", f"Report: {', '.join(Path(f).name for f in files)}", dir=str(out_dir))
    finally:
        with ctl.lock:
            ctl.reports_writing -= 1
            ctl._bump()
    return {"dir": str(out_dir), "files": files, "runs": [r["id"] for r in recs], "recipeRuns": _recipe_runs_in(blocks),
            "pages": pages, "grades": grades, "analysis": how, "tones": tone_mode,
            # (the view each run's graphs and its CSV's series are taken from: named for a CSV alone too)
            "views": run_views}


def _drawn_views(rec: dict, views: List[str], view: dict) -> List[str]:
    """The views a run's graph draws, as the window draws them: the DAC check page's Graph setting "Checks" draws nothing
    there and the page's first view is shown in its place (its presentation's), so the report does the same."""
    if rec["meas"] != "dac" or "checks" not in views:
        return views
    pg = view.get("page")
    first = next((x.get("id") for x in ((pg.p if pg is not None else {}).get("views") or [])
                  if x.get("id") in plots.views_of("dac", rec.get("results"))), None)
    out = [first if x == "checks" else x for x in views] if first else [x for x in views if x != "checks"]
    return list(dict.fromkeys(x for x in out if x)) or views


class RPG_none:                                       # (a run with no page: no presentation to read)
    p: dict = {}


def _page_of(ctl, rec: dict, how: str, typed=()) -> dict:
    """A run's page as the window draws it (app.runpage.page), from its presentation made as the window makes it
    (Controller.present_of): its figures and verdict as the report gives them (as measured or analysed again), graded
    with the limits it is shown with. A verdict not in force (limits off) is neither shown nor counted, as the report
    grades. A run whose presentation cannot be made says so in its run line's place, its stored summary beside it."""
    from . import runpage as RPG
    if not LM.in_force(rec.get("verdict"), (rec.get("settings") or {}).get("limits")):
        rec["verdict"] = None
    mode = rec.get("_mode") or "as measured"
    limits = None if how == "now" and mode != "as measured" else (rec.get("settings") or {}).get("limits")
    if rec.get("_gradedAgainst") == "today":          # (regraded on its page: today's limits, those the report took)
        limits = copy.deepcopy((rec.get("_limits") or {}).get("limits"))
    try:
        pres = ctl.present_of(rec, mode, limits)
    except Exception as e:                             # noqa: BLE001  (a record its page cannot present: said, not hidden)
        pres, why = None, f"{type(e).__name__}: {e}"
    else:
        why = "" if pres is not None else "no presentation for this run"
    view = RPG.page(rec["meas"], rec, pres, typed)
    if pres is None:
        view["notices"] = [{"level": "warn", "mark": "!", "text": f"This run's page could not be drawn from its record ({why}): "
                            f"its stored summary is given in its place."}] + view["notices"]
        view["runLine"] = view["runLine"] + (" · " + W.minus(str((rec.get("results") or {}).get("summary") or "")) if (rec.get("results") or {}).get("summary") else "")
    return view


def _tones_of(ctl, rec: dict, mode: str, stimulus, sel: Optional[dict] = None, pres: Optional[dict] = None) -> Optional[dict]:
    """How a run's spectrum is drawn at its tones ({draw: [stimulus for plots.draw], others: [lines]}), for a run that
    played several (a DAC's Level & distortion), under the mode its figures were resolved in; the tone on show, where
    the window's selection names this run, as the window drew it (sel); None for any other."""
    from . import present as PR
    res = rec.get("results")
    if not (plots.is_generic(res) and rec["meas"] in PR.PAGES) or rec["meas"] in PR.TONELESS:
        return None                                # (a sweep's graph draws its own series: no tone of a part to draw)
    stims = PR.dac_stimuli(res)
    pres = pres if pres else (PR.present(rec["meas"], {"results": res}) or {})     # (the run's page's, made once)
    spec = next((v for v in pres.get("views") or [] if v["id"] == "spectrum"), None) or {}
    analysis = rec.get("_mode") or "as measured"
    gv = plots.generic_view(rec["meas"], res, plots.view_id(rec["meas"], res, sel.get("view")) or "spectrum") if sel else None
    if sel and gv not in ("spectrum", "spectrum-near", "spectrum-log", "density"):
        return {"draw": [], "others": []}           # a view of no one tone (Checks, Clock): no tone drawn, no "on show" section
    kept, fitted = (bool(sel.get("kept")), bool(sel.get("fitted"))) if sel else (False, False)
    shown = {}
    for x in stims:                                # each tone as the screen's view draws it: kept or raw, fitted lines
        st = ctl.picture_stimulus(rec["meas"], rec["id"], res, x["id"], analysis, fitted, kept)
        if sel:
            st["view"] = gv
        shown[x["id"]] = st
    if mode == "shown" and sel and sel.get("stimulus") in shown:
        return {"draw": [shown[sel["stimulus"]]], "others": []}
    drawable = [x for x in stims if (shown.get(x["id"]) or {}).get("spectrum") or (spec.get("per") or {}).get(x["id"], "none") != "none"]
    if not drawable:
        return None
    default = next((x for x in drawable if x.get("default")), drawable[0])
    asked = stimulus.get(rec["meas"]) if isinstance(stimulus, dict) else stimulus
    if mode == "shown" and asked is not None and asked not in [x["id"] for x in stims]:
        if not isinstance(stimulus, dict):            # a tone named for the report: one this run must have
            raise ApiError(400, "bad_stimulus", f"Run {rec['id']} has no tone {asked!r}: one of {', '.join(x['id'] for x in stims)}.")
        asked = None                                  # the window's tone of another run on screen: this run's default
    if mode == "default":
        pick = [default]
    elif mode == "shown":
        pick = [x for x in drawable if x["id"] == asked] or [default]
    else:
        pick = drawable
    others = []
    if mode == "default":
        for x in stims:
            if x["id"] == default["id"]:
                continue
            figs = [f for f in pres.get("figures") or [] if f.get("stimulus") == x["id"]]
            words = []
            for f in figs:                             # each figure whole: its text, then its standing and reason
                per = f.get("per") or {}

                def said(p):
                    q = "; ".join(w for w in ((p.get("standing") if p.get("standing") not in (None, "measured") else ""), p.get("why") or "") if w)
                    return (p.get("text") or "—") + (f" ({q})" if q else "")
                words.append(f["name"] + " " + " / ".join(f"{c} {said(p)}" if c != "LR" else said(p) for c, p in per.items()))
            others.append(f"{x['name']}: " + ("; ".join(words) if words else "no figure of its own in this run"))
    return {"draw": [shown[x["id"]] for x in pick if shown.get(x["id"])], "others": others}


from .readings import device_words as _device_words   # noqa: E402  (a run's device under test, in words)
from .readings import origin_words as _origin_words   # noqa: E402  (where an imported run came from, in words)

_DEVICE_KEYS = ("dut", "device", "model", "serial", "tubes", "operator")


def _devices(recs: List[dict]) -> List[dict]:
    """The reported runs' own devices (each run's settings.session), in run order, each once."""
    out, seen = [], set()
    for rec in recs:
        sess = (rec.get("settings") or {}).get("session") or {}
        d = {k: sess.get(k) for k in _DEVICE_KEYS}
        key = (_device_words(d), str(d.get("operator") or ""))
        if key not in seen:
            seen.add(key)
            out.append(d)
    return out


def _write_report(fmt, out_dir, recs, blocks, records, labels, entry_of, margin, sec, theme, title, session, analyzer_line,
                  log, run_views, how, made, logins=(), tones=None, pages_of=None):
    """The report's files written into out_dir: (files, pages, grades). logins: _logins of the whole project log;
    pages_of: each run's page as the window draws it (_page_of), its words the report's and the CSV's."""
    pages_of = pages_of or {}
    for rec in list(recs) + list(records.values()):    # a verdict not in force (graded with limits off) is neither shown nor counted
        if not LM.in_force(rec.get("verdict"), (rec.get("settings") or {}).get("limits")):
            rec["verdict"] = None
    grades = []
    for rec in recs:
        g = grade(rec["meas"], rec.get("verdict"), margin)
        if g is not None:
            # (which verdict it is: the one saved with the run, or a recalculation's against today's limits)
            grades.append(dict(g, runId=rec["id"], measurement=rec["meas"],
                               basis="recalculated" if rec.get("_mode") == "analysed again" else rec.get("_gradedAgainst") or "saved"))
        else:
            nj = _not_judged_of(rec)
            if nj:
                rec["_notJudged"] = nj                 # (0.52.0, G4) not judged, with its cause, in its lines too
    tables = {b["group"]: _series_table(b, records, margin) for b in blocks if b["kind"] == "series"}
    heads = {b["group"]: f"{_series_title(b['rounds'], labels[b['group']])} · {b['rounds'][0].get('job')}" for b in blocks if b["kind"] == "series"}
    files, pages = [], 0
    if fmt in ("csv", "both"):
        for rec in recs:
            drawn = ((tones or {}).get(rec["id"]) or {}).get("draw") or []
            p = out_dir / f"{rec['id']}_{rec['meas']}.csv"
            # a run of several tones: the tone its graph was drawn at follows the whole run's points
            write_csv(p, rec["meas"], rec, entry_of.get((_ref(rec) or {}).get("run")), drawn[0] if len(drawn) == 1 else None,
                      view=pages_of.get(rec["id"]))
            files.append(str(p))
        if tables:                                     # each series of the report as its table: each step down, each level across
            p = out_dir / "series_summary.csv"
            _write_series_csv(p, [(heads[g], t) for g, t in tables.items()])
            files.append(str(p))
    if fmt in ("pdf", "both"):
        p = out_dir / "report.pdf"
        job = {"recs": recs, "sec": sec, "theme": theme, "title": title, "session": session, "analyzer": analyzer_line,
               "analysis": ("Figures and verdicts as the window shows each run: each run's page says whether as measured or "
                            "analysed again" if how == "now" else
                            "Figures and verdicts: as each run was measured, with the analysis settings and limits of its time"),
               "log": log, "logins": logins, "views": run_views, "grades": grades, "margin": margin, "blocks": blocks, "labels": labels, "tables": tables,
               "tones": tones or {}, "pages": pages_of}
        toc = _write(_Book(None, True), job, None) if sec["contents"] else []      # a first pass for the page numbers
        with PdfPages(p) as pdf:
            book = _Book(pdf, False)
            _write(book, job, toc)
            pages = book.pages
        files.append(str(p))
    return files, pages, grades


def _as_measured(rec: dict, why: str = "") -> str:
    return as_measured_words(rec.get("created"), why)


def _drawn_as_shown(ctl, rec: dict, sel: Optional[dict]) -> None:
    """(the lock held) What a run's graph is drawn with beside its own settings, whatever mode it is reported in: the
    look of its page's spectrogram as the window has it now (`_look`), and the channels the window shows where its
    selection names this run (`_channels`; a report a program asks for without one: both)."""
    rec["_look"] = plots.look_of(ctl.settings, rec["meas"])
    rec["_channels"] = sel.get("channels") if isinstance(sel, dict) and isinstance(sel.get("channels"), str) else None


def _as_now(ctl, recs: List[dict], made, sel_of=lambda rec: None) -> List[dict]:
    """Each run as the window shows it (the lock held), its mode resolved once: a page built on `present` shows its run
    on show as measured or analysed again (the window's selection says which, else the page's mode); every other run
    is analysed again. As measured: its stored results, graded as kept or, the limits changed since, with today's, and
    said so. Analysed again: its settings the analysis settings, view and limits in force (Controller._analysis_settings),
    analysed after (returned, for _analyse_again), whether or not it is on show: never the controller's held result."""
    from . import present as PR
    again = []
    for rec in recs:
        m, rid = rec["meas"], rec["id"]
        sel = sel_of(rec) or {}
        mode = "analysed again"
        if m in PR.PAGES:
            mode = sel.get("analysis") if sel.get("analysis") in PR.MODES else (
                ctl._mode_of(m, rid) if ctl.current.get(m) == rid else "as measured")     # (0.44.0: as the window shows it opened)
        rec["_mode"] = mode
        kept = rec.get("settings")
        # (the limits it is graded with, taken once with its settings: a change made while the report is made never
        # grades it against newer limits beside older settings)
        rec["_limits"] = {"limits": copy.deepcopy(ctl._limits_now()), "moreLimits": copy.deepcopy(ctl.settings.get("moreLimits")),
                          "marginal": ctl._marginal_on(rid)}
        if mode == "as measured":                      # (its results fetched after, the lock released: _as_shown)
            rec["_shown"] = {"limits": {k: copy.deepcopy(ctl.settings.get(k)) for k in ("limits", "moreLimits")},
                             # (0.52.0, G4) regraded against today's limits on its page: the report carries that verdict
                             "regraded": ctl.current.get(m) == rid and ctl._shown_regraded(m, rid)}
            try:
                rec["_shown"]["again"] = ctl._analysis_settings(m, rid)
            except Exception:                          # noqa: BLE001  (settings an older run's kept no longer fit)
                rec["_shown"]["again"] = kept
            continue
        try:
            rec["settings"] = ctl._analysis_settings(m, rid)
        except Exception as e:                         # noqa: BLE001  (a run from an older version the settings no longer fit)
            rec["settings"], rec["analysis"], rec["_mode"] = kept, _as_measured(rec, f"its settings couldn't be brought up to date: {e}"), "as measured"
            continue
        rec["_kept"] = {"settings": kept, "results": rec.get("results"), "verdict": rec.get("verdict")}
        rec["analysis"] = _as_now_words(made)
        again.append(rec)
    return again


_as_now_words = as_now_words


def _as_shown(ctl, rec: dict, made) -> None:
    """A run the window shows as measured (_as_now marked it), its results fetched with the lock released: its stored
    results and the verdict saved with it (0.44.0: a regrade against today's limits is the window's alone, never the
    report's), with its own settings and limits; a record kept without results analysed for the report, and said so."""
    shown = rec.pop("_shown")
    m, rid, kept = rec["meas"], rec["id"], rec.get("settings")
    got = _fetched(ctl, rid, "measured")
    if got.get("noResults"):                           # (a report asked for: a run that kept none is analysed for it)
        got = _fetched(ctl, rid, "now")
    if got.get("analysis") != "as measured":           # a record kept without results: analysed again, and said so
        rec["results"], rec["verdict"], rec["_mode"] = got["results"], got["verdict"], "analysed again"
        rec["settings"], rec["analysis"] = shown["again"], _as_now_words(made)
        return
    rec["results"] = copy.deepcopy(got["results"])
    rec["verdict"] = copy.deepcopy(rec.get("verdict"))  # (as kept, with its own settings and the limits it was graded with)
    rec["settings"] = kept
    rec["analysis"] = as_shown_measured_words(rec.get("created"), made, False)
    if shown.get("regraded"):
        # (0.52.0, G4) the window shows it regraded against today's limits: the report gives that verdict, and says so
        rec["verdict"], rec["_gradedAgainst"] = _regraded(rec, rec["results"]), "today"


def _regraded(rec: dict, results: dict) -> Optional[dict]:
    """A run's verdict against the limits the report took with its settings (_as_now's `_limits`)."""
    from .controller import _graded
    lim = rec.get("_limits") or {}
    # (a run cut short is told by its record's own field, whatever its results' words: the fix round, S8)
    return _graded(rec["meas"], results, lim.get("limits") or {}, lim.get("moreLimits"), marginal=lim.get("marginal", True),
                   incomplete=rec.get("incomplete"))


def _fetched(ctl, rid: str, analysis: str) -> dict:
    """run_results, a run deleted while the report is made said plainly (409 run_gone), never a traceback."""
    try:
        return ctl.run_results(rid, analysis)
    except ApiError as e:
        if e.code == "no_such_run":
            raise ApiError(409, "run_gone", f"Run {rid} was deleted while the report was made: nothing was written. "
                                            "Ask again for the runs there are now.")
        raise


def _analyse_again(ctl, rec: dict, made) -> None:
    """A run not on show analysed again with the settings _as_now gave it and graded against the limits in force, as
    the window shows a run opened or laid over its graph (Controller.run_results); one that can't be is reported as
    measured, and says why."""
    kept = rec.pop("_kept")
    try:
        got = _fetched(ctl, rec["id"], "now")
        rec["results"], rec["verdict"] = got["results"], _regraded(rec, got["results"])     # (the limits taken with its settings)
    except ApiError as e:
        if e.code == "run_gone":
            raise
        rec.update(kept)
        rec["analysis"], rec["_mode"] = _as_measured(rec, f"it couldn't be recalculated: {e.message}"), "as measured"
    except Exception as e:                             # noqa: BLE001  (its recording unreadable, or an analysis that fails now)
        rec.update(kept)
        rec["analysis"], rec["_mode"] = _as_measured(rec, f"it couldn't be recalculated: {getattr(e, 'message', None) or e}"), "as measured"


def _num(v: float, unit: str, tolerance: bool = False) -> str:
    """A figure as the report says it, with its unit: dB to one decimal (a tolerance's deviation to three), a percentage
    or a voltage to three significant figures; the minus sign the window prints."""
    if v is None:
        return "—"
    v = float(v)
    if unit in ("dB", "dBV", "dBu", "dBr"):
        return f"{W.fixed(v, 3 if tolerance else 1)} {unit}"
    return f"{W.sig(v)} {unit}".rstrip()


def _by_at_least(verdict: dict) -> bool:
    """Whether a failed verdict's margin is only a lower bound: any graded channel's value is only what its reading is
    at least (the verdict's lowerBound: an IMD sweep's worst given where some steps' TD+N isn't), so that channel may be
    worse than the worst figure given (L known at −50 dB, R at least −55 dB: R's may be over L's), and it fails by at
    least that."""
    vals, least = verdict.get("values") or {}, verdict.get("lowerBound") or {}
    up = verdict.get("upperBound") or {}
    if vals and up and verdict.get("pass") and not verdict.get("atLeast"):
        # a crosstalk pass on a bound (the worst under it, upperBound) at the worse channel: it passes by at least that
        return bool(up.get(max(vals, key=vals.get)))
    if not vals or not least or verdict.get("atLeast") or verdict.get("pass"):
        return False
    return any(least.get(c) for c in vals)


def _shown_num(v: float, unit: str, tolerance: bool = False, shown: Optional[list] = None, at_least: bool = False) -> str:
    """A verdict's value as _num says it, or, where the verdict gives the reading as shown (an IMD with products under
    the noise: engine.imd_shown), that: one figure, or the seen sum to the top, the top rounded up as the readings
    round it ("−113.9 to −110.5 dB"), never the top alone as a bare figure; at_least: the value is only a lower bound on
    the reading (the verdict's lowerBound), said so ("at least −60.4 dB")."""
    if at_least:
        return "at least " + _num(v, unit, tolerance)
    if not shown or shown[0] is None:
        return _num(v, unit, tolerance)
    if len(shown) == 1:
        return _num(shown[0], unit, tolerance)
    return f"{W.fixed(shown[0], 1)} to {_num(math.ceil(float(shown[1]) * 10 - 1e-9) / 10, unit)}"


def _limit_num(lim: float, unit: str) -> str:
    """A limit as typed, with its unit: −40 dB, 0.5 dB, 95 dB, 10 %, 0.1 V."""
    return f"{W.sig(float(lim), 4)} {unit}".rstrip()


def _part_words(v: Optional[dict]) -> str:
    """After a PASS that covers some channels only (IMD, Crosstalk: engine.partly_graded): ' on L, R not graded'; else ''."""
    part = E.partly_graded(v)
    return f" on {part[0]}, {' and '.join(part[1])} not judged" if part else ""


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


def _grade_line(g: dict, head: Optional[str] = None, margin_db: float = MARGIN_DB) -> str:
    """A run graded against its limit, in a line; head: a recipe's step's name, said before its measurement. A pass that
    would have read marginal says why it doesn't (a tight tolerance, a step that grades pass or fail only)."""
    word = {"pass": "PASS", "marginal": "MARGINAL", "fail": "FAIL"}[g["grade"]]
    part = E.partly_graded({"pass": g["grade"] != "fail", "values": g.get("values"), "unsure": g.get("unsure")})
    if part:                                           # a pass on the graded channel alone: said so, and why the other isn't
        word += f" on {part[0]}"
    what = ST.TITLES[g["measurement"]] if head is None else f"{head} ({ST.TITLES[g['measurement']]})"
    if g.get("limit") is None or not g.get("values"):
        own = f"{g['metric']}: {g.get('morePassed', 0)} of {g.get('more', 0)} pass" if g.get("more") else str(g.get("metric") or "")
        by = ""
    else:
        tol = g["measurement"] in TOLERANCE
        unit = g["unit"]
        # a crosstalk bound (upperBound) as the readings give it, '<' in whole dB rounded up: never a bare figure
        def said(c, v):
            if (g.get("upperBound") or {}).get(c):
                # (0.52.0, G4) to the decimals its reading has: Crosstalk's whole dB, IMD's tenth, rounded up
                dp = 0 if g["measurement"] == "xtalk" else 1
                return f"< {W.fixed(math.ceil(float(v) * 10 ** dp - 1e-9) / 10 ** dp, dp)}"
            text = _shown_num(v, unit, tol, (g.get('shown') or {}).get(c), bool((g.get('lowerBound') or {}).get(c))).rsplit(' ', 1)[0]
            if len((g.get("shown") or {}).get(c) or [v]) == 1 and not (g.get("lowerBound") or {}).get(c) and unit in ("dB", "dBV", "dBu", "dBr"):
                # (0.52.0) a figure its one decimal would print onto its limit: with the decimals that show its side
                near = LM.side_text(float(v), float(g["limit"]), 3 if tol else 1)
                text = near or text
            return text
        vals = " / ".join(f"{c} " + said(c, v) for c, v in sorted(g["values"].items()))
        lim = _limit_num(g["limit"], unit)
        own = f"{g['metric']} {vals} {unit}, limit " + ("±" if tol else "") + lim + (", at least" if g.get("atLeast") else "")
        if g.get("used") is not None and g["grade"] != "fail":
            by = f"{100 * g['used']:.0f} % of the tolerance used"
        else:
            by = (f"by {'at least ' if g.get('byAtLeast') else ''}{abs(g['byDb']):.1f} dB"
                  if g.get("byDb") is not None and abs(g["byDb"]) < 200 else "")
    if g.get("curveUsed") is not None and g["grade"] != "fail":       # a response's limit curve, as a tolerance about the reference
        cu = f"{100 * g['curveUsed']:.0f} % of the limit curve's tolerance used"
        by = f"{by}; {cu}" if by else cu
    why = []                                           # a pass that would have read marginal, and why it doesn't
    if g["grade"] == "pass" and g.get("tight") and (g.get("used") or 0) > TOLERANCE_USED:
        why.append(f"a tolerance under ±{LM.TOLERANCE_FLOOR:g} dB isn't graded marginal")
    if g["grade"] == "pass" and g.get("marginalOff") and _close(g.get("used"), bool(g.get("tight")), g.get("byDb"), g.get("curveUsed"), margin_db):
        why.append("its sequence step grades pass or fail only")
    failed = [_failed_words(x, g) for x in g.get("failed") or []]
    more = (" (failed: " + ", ".join(failed) + ")") if failed else ""
    kept = "" if g.get("limit") is None or not g.get("values") else (       # the room its own limit kept, where it passed
        f"{100 * g['used']:.0f} % of its own tolerance used" if g.get("used") is not None else
        f"its own limit passed by {abs(g['byDb']):.1f} dB" if g.get("byDb") is not None and abs(g["byDb"]) < 200 else "its own limit passed")
    if g["grade"] == "fail" and failed and not (g.get("byDb") is not None and g["byDb"] < 0):
        # its own limit passed (or it has none): the grade says what failed, then the room its own limit kept
        by, more = ", ".join(failed) + (f"; {kept}" if kept else ""), ""
    near = [f"{x} inside its margin" for x in g.get("inMargin") or []] if g["grade"] == "marginal" else []
    if near and not _close(g.get("used"), bool(g.get("tight")), g.get("byDb"), g.get("curveUsed"), margin_db):
        # marginal for a limit on a reading passed inside its own margin (F7), its own limit with room: the grade says
        # which, as a fail by a rule does, then the room its own limit kept
        by, near = ", ".join(near) + (f"; {kept}" if kept else ""), []
    passes = g["grade"] == "marginal" and by.startswith("by")
    by = (('passes ' + by) if passes else by) + "".join(f"; also {x}" for x in near)
    # a step inside the limit curve's span with no THD+N figure was not graded: said, so a pass isn't read as covering it
    ug = g.get("curveUngraded") or []
    skip = f" (limit curve not judged at {', '.join(W.hz(h) for h in ug)}: no THD+N reading there)" if ug else ""
    return W.minus(f"{g['runId']} · {what} · {own} · {word}{':' if by and not by.startswith(('by', 'passes by')) else ''} "
                   f"{by}").rstrip() + (f" ({'; '.join(why)})" if why else "") + more + skip + W.minus(
        "".join(f" ({g['unsure'][c]})" for c in part[1]) if part else "") + _basis_words(g)


# (0.52.0, G4) which limits a verdict in the report was graded against, said on its line as the window and the CSV say it
BASIS = {"saved": "graded against the limits saved with the run", "today": "graded against today's limits",
         "recalculated": "graded against today's limits"}


def _basis_of(rec: dict) -> str:
    return "recalculated" if rec.get("_mode") == "analysed again" else rec.get("_gradedAgainst") or "saved"


def _not_judged_line(rec: dict, head: Optional[str] = None) -> str:
    """(0.52.0, G4) A run not judged, in a line as a graded one is: its run, its measurement, Not judged and the cause,
    and which limits."""
    what = ST.TITLES[rec["meas"]] if head is None else f"{head} ({ST.TITLES[rec['meas']]})"
    return W.minus(f"{rec['id']} · {what} · Not judged: {rec['_notJudged']}") + _basis_words({"basis": _basis_of(rec)})


def _basis_words(g: dict) -> str:
    return f" · {BASIS[g['basis']]}" if g.get("basis") in BASIS else ""


def _not_judged_of(rec: dict) -> Optional[str]:
    """(0.52.0, G4) A run with no verdict because a limit in force could not judge a channel: the cause, in the words the
    window's line says it with ("THD+N has no figure on R."); None for any other run. Worked out against the limits its
    verdict would be graded with: today's where it is graded against them (analysed again, regraded on its page), else
    those saved with the run, as the window does."""
    from .controller import _cut_short
    from . import present as PR
    res = rec.get("results")
    if rec.get("verdict") is not None or not isinstance(res, dict) or _cut_short(res, rec.get("incomplete")):
        return None
    if rec.get("_mode") == "analysed again" or rec.get("_gradedAgainst") == "today":
        lim, more = (rec.get("_limits") or {}).get("limits"), (rec.get("_limits") or {}).get("moreLimits")
    else:
        lim, more = (rec.get("settings") or {}).get("limits"), (rec.get("settings") or {}).get("moreLimits")
    if not (lim or {}).get("on"):
        return None
    try:
        why = LM.ungraded(rec["meas"], res, lim, more)
    except Exception:                                  # noqa: BLE001  (a record too old to grade: nothing said of it)
        return None
    return " ".join(PR.plain_why(str(x)) for x in (why or {}).values()) or None


def _failed_words(what: str, g: dict) -> str:
    """What failed a run, as its grade line names it: a rule by its reading ("Gain"); the limit curve with how far outside
    it went and where, the worse channel's ("the limit curve by 0.80 dB at 20 kHz"); a curve the run didn't reach the ends
    of with the span it covered ("the limit curve, not read in full: covered 533 Hz to 4.78 kHz of 20 Hz to 20 kHz")."""
    if what == CURVE_PART and g.get("curveCovered"):
        cc = g["curveCovered"]
        return (f"{what}: covered {W.hz(cc['from'])} to {W.hz(cc['to'])}"
                + (f" of {W.hz(cc['curveFrom'])} to {W.hz(cc['curveTo'])}" if cc.get("curveFrom") is not None else ""))
    if what == "the limit curve" and g.get("curveBy") is not None and g["curveBy"] < 0:
        return f"the limit curve by {W.fixed(abs(g['curveBy']), 2)} dB" + (f" at {W.hz(g['curveAt'])}" if g.get("curveAt") is not None else "")
    return what


def _answers_text(rec: dict) -> str:
    """What was typed at a recipe's step, kept with the run: 'Mains volts: 230 V'."""
    a = rec.get("answers") or {}
    return "; ".join(f"{k}: {v}" for k, v in a.items() if str(v).strip())


def _write(book, job: dict, toc_in: Optional[list]) -> list:
    """Lay the report out into the book. Returns its contents: [(what, the page it starts on)]."""
    recs, sec, theme, title, session = job["recs"], job["sec"], job["theme"], job["title"], job["session"]
    pages_of = job.get("pages") or {}
    toc, lines = [], []
    blocks, labels = job["blocks"], job["labels"]
    devs = session.get("devices")
    if devs is None:                                   # no runs' own: the project's, as it stands
        devs = [{k: session.get(k) for k in _DEVICE_KEYS}]
    kinds = list(dict.fromkeys(_device_words(d) or "—" for d in devs))
    ops = list(dict.fromkeys(str(d.get("operator") or "").strip() for d in devs if str(d.get("operator") or "").strip()))
    made = f"Report made {_dt.datetime.now().strftime('%d %b %Y %H:%M')} by Timbrescope {APP_VERSION}"
    # a report of one run of its own: no page of its own for the cover and a summary of one line; the report's lines
    # head the run's first page, which carries what the window's first screen carries
    single = (len(recs) == 1 and all(b["kind"] == "run" for b in blocks) and not sec["contents"] and not (sec["log"] and job["log"])
              and (sec["cover"] or sec["summary"] or sec["grades"])
              and any(sec[k] for k in ("graph", "harmonics", "readings", "checks", "settings", "notes", "record")))    # (else its summary page)
    report_head = None
    if single:
        report_head = [title, f"Project: {session.get('name', '')} · Device under test: " + (kinds[0] if len(kinds) == 1 else "several: " + "; ".join(kinds))
                + " · Operator: " + ("; ".join(ops) or "—") + f" · Notes: {session.get('notes') or '—'}",
                job["analyzer"].lstrip("*") + f" · {made}"] if sec["cover"] else [title]
        if sec["grades"] and job["grades"]:
            report_head.append("Against the limits: " + _grade_line(job["grades"][0], None, job["margin"]))
        elif sec["grades"] and recs[0].get("_notJudged"):
            report_head.append("Against the limits: " + _not_judged_line(recs[0]))
    elif sec["cover"]:
        lines += [f"**Project: {session.get('name', '')}",
                  "Device under test: " + (kinds[0] if len(kinds) == 1 else "several: " + "; ".join(kinds)),
                  "Operator: " + ("; ".join(ops) or "—"), f"Notes: {session.get('notes') or '—'}", None,
                  job["analyzer"], made, job["analysis"], None]
    elif sec["summary"] or sec["grades"]:              # what the figures and verdicts are, with them
        lines += [job["analysis"], None]
    if sec["summary"] and not single:
        passed = sum(1 for r in recs if r.get("verdict") and r["verdict"]["pass"])
        failed = sum(1 for r in recs if r.get("verdict") and not r["verdict"]["pass"])
        lines.append(f"**Runs: {len(recs)}" + (f" · {passed} pass, {failed} fail" if passed or failed else ""))
        kept = _recipe_runs_in(blocks)
        if kept:                                       # counted as the Recipes page counts them: each round a recipe run
            going = any(e.get("live") for b in blocks for e in (b["rounds"] if b["kind"] == "series" else
                                                                [b["entry"]] if b["kind"] == "recipe" else []))
            lines.append(f"Sequence runs: {len(kept)}" + ("" if not going else ", still in progress" if len(kept) == 1 else ", one of them still in progress"))

        def run_line(rec, pad=""):
            v = rec.get("verdict")
            verdict = ((f" · Not judged: {rec['_notJudged']}" + _basis_words({"basis": _basis_of(rec)})) if rec.get("_notJudged") else "") \
                if v is None else (" · PASS" if v["pass"] else " · FAIL") + _part_words(v) + f" ({_verdict_words(rec['meas'], v)})" \
                + (" · recalculated, against today's limits" if rec.get("_mode") == "analysed again" else
                   " · graded against today's limits" if rec.get("_gradedAgainst") == "today" else "")
            head = _run_title(rec)
            what = head if _ref(rec) is None else f"{head} ({ST.TITLES[rec['meas']]})"
            origin = _origin_words(rec)
            pv = pages_of.get(rec["id"]) or {}
            said = pv.get("headline") or W.minus(str(rec["results"].get("summary", "")))     # the run's lines as the history strip names them
            flags = [f"{f['mark']} {f['text']}" for f in pv.get("flags") or []] if pv else \
                ["⚠ " + f["text"] for f in E.ranked_flags(E.shown_flags(rec.get("flags"), rec.get("results"), rec.get("flagsMore")))[:2]]
            return (f"{pad}{_run_name(rec, head)} · {what} · {rec['created'].replace('T', ' ')} · {said}{verdict}"
                    + (f" · imported from {origin}" if origin else "") + "".join(" · " + f for f in flags))
        for b in blocks:                               # the recipe runs, then the runs not from a recipe, together
            if b["kind"] == "run":
                continue
            if b["kind"] == "series":
                lines.append(f"**{_series_title(b['rounds'], labels[b['group']])} · {b['rounds'][0].get('job')}: {_series_count(b['rounds'])}")
                if _skipped(b["rounds"]):
                    lines.append("   " + _skipped(b["rounds"]))
                for e in b["rounds"]:              # every round, one that couldn't run with its reason
                    lines.append(f"   {_round_words(e)[0].upper()}{_round_words(e)[1:]}" + (f" · at {_round_level(e)}" if _round_level(e) else "")
                                 + f" · {e.get('id')}: {_mark(e)}{_outcome(e)}")
                    lines += [run_line(rec, "         ") for rec in b["recs"].get(e.get("id"), [])]
            else:
                e = b["entry"]
                lines.append(f"**{_recipe_title(e)} · {e.get('id')}: {_mark(e)}{_outcome(e)}")
                lines += [run_line(rec, "      ") for rec in b["recs"]]
        loose = [b["rec"] for b in blocks if b["kind"] == "run"]
        if loose and kept:
            lines.append("**Runs not from a sequence")
        lines += [run_line(rec) for rec in loose]
        lines.append(None)
    unjudged = [r for r in recs if r.get("_notJudged")]
    if sec["grades"] and not job["grades"] and unjudged and not single:
        lines.append(f"**Against the limits: {len(unjudged)} not judged")
        lines += [_not_judged_line(r, _run_title(r) if _ref(r) is not None else None) for r in unjudged]
    if sec["grades"] and job["grades"] and not single:
        gs = job["grades"]
        heads = {r["id"]: _run_title(r) for r in recs if _ref(r) is not None}
        tally = {k: sum(1 for g in gs if g["grade"] == k) for k in ("pass", "marginal", "fail")}
        again = sum(1 for g in gs if g.get("basis") == "recalculated")
        said = "" if not again else (f" ({again} of them recalculated against today's limits, the rest as saved with each run)"
                                     if again < len(gs) else " (recalculated against today's limits)")
        lines.append(f"**Against the limits: {tally['pass']} pass, {tally['marginal']} marginal, {tally['fail']} fail"
                     + (f", {len(unjudged)} not judged" if unjudged else "") + f"{said}"
                     f"  (marginal: passes by less than {job['margin']:g} dB, uses more than three quarters of a ± tolerance or of a "
                     f"response's limit curve, or passes a limit on a reading inside its own margin; a tolerance under "
                     f"±{LM.TOLERANCE_FLOOR:g} dB and a step graded pass or fail only are never marginal)")
        lines += [_grade_line(g, heads.get(g["runId"]), job["margin"]) for g in sorted(gs, key=lambda g: (g["grade"] != "fail", g["grade"] != "marginal",
                                                                                             g["byDb"] if g["byDb"] is not None else 999))]   # the worst first
        lines += [_not_judged_line(r, heads.get(r["id"])) for r in unjudged]
    per_run = any(sec[k] for k in ("graph", "harmonics", "readings", "checks", "settings", "notes", "record"))
    groups = {}
    for rec in recs:
        groups.setdefault(rec["meas"], []).append(rec)
    together = [(m, rs) for m, rs in groups.items() if len(rs) > 1] if sec["combined"] else []

    def run_entry(rec):
        return f"{_run_title(rec)} · {_run_name(rec, _run_title(rec))}"
    # the report's parts in order, each (its line in the contents, what draws it): a series' page of rounds, then each
    # round's runs, the first headed by its recipe run; a recipe run's runs, the first headed by it; a run of its own
    parts: list = []
    for b in blocks:
        if b["kind"] == "series":
            head = f"{_series_title(b['rounds'], labels[b['group']])} · {b['rounds'][0].get('job')}"
            if sec["summary"] and b["group"] in job.get("tables", {}):         # the series at a glance, before its rounds
                parts.append((f"{head}: each step at each level", ("table", b, head)))
            if not per_run:
                continue
            parts.append((head, ("series", b, head)))
            for e in b["rounds"]:
                rs = b["recs"].get(e.get("id"), [])
                for k, rec in enumerate(rs):
                    if k == 0:
                        parts.append((f"  {_round_words(e)[0].upper()}{_round_words(e)[1:]}" + (f" · at {_round_level(e)}" if _round_level(e) else "")
                                      + f" · {e.get('id')}", None))
                    parts.append(("    " + run_entry(rec), ("run", rec, _band(e) if k == 0 else None, e)))
        elif not per_run:
            continue
        elif b["kind"] == "run":
            parts.append((run_entry(b["rec"]), ("run", b["rec"], None, None)))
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
        if draw[0] == "table":
            _series_table_pages(book, job["tables"][draw[1]["group"]], draw[2], theme)
        elif draw[0] == "series":
            _series_page(book, draw[1], draw[2])
        else:
            rec = draw[1]
            _run_pages(book, rec, sec, theme, job["views"][rec["id"]], draw[2], draw[3], (job.get("tones") or {}).get(rec["id"]),
                       pages_of.get(rec["id"]), report_head)
    for m, rs in together:
        toc.append((f"{ST.TITLES[m]}: {len(rs)} runs together", book.pages + 1))
        _together_page(book, m, rs, theme, pages_of)
        _side_by_side_pages(book, m, rs, pages_of)    # the newest of them as a table, reading by reading, with what changed
    if sec["log"] and job["log"]:
        toc.append(("Project log", book.pages + 1))
        _text_page(book, [_log_line(e, job.get("logins", ())) for e in job["log"]], "Project log")
    return toc


# What the program itself writes into the project log that belongs to this computer, left out of a report's log page
# (the log itself keeps it): the name this computer's user signs in under, taken for a Continue that named no one
# (Controller._continued_by), and the folders of files written (exports, recordings, test files). The program's own rule.
_LOGIN_CONTINUE = re.compile(r"^Continued by .+? \(this computer's user: (.*?)\): ")
_LOGIN_WHO = re.compile(r"^Continued by (.+?) \(this computer's user: ")
# a path's folders: from a "/", "~/" or drive letter that starts a word or follows a quote or bracket, each folder's
# name up to its "/" (no ": ", ", " or quote in it, and not ending in a space, so the words of a sentence after a path
# are never taken for its folders); the name after the last "/" is kept
_ABS_PATH = re.compile(r"(?<![^\s'\"“‘(\[])(?:~?/|[A-Za-z]:[\\/])"
                       r"(?:(?:[^/\\\n:,'\"“”‘’]|[:,](?! ))*[^/\\\s:,'\"“”‘’][/\\])+")


def _logins(entries: Any) -> List[str]:
    """The sign-in names Continues that named no one were recorded under, as the project log's own lines say
    (Controller.continue_job's "Continued by <name> (this computer's user: ...)"), longest first."""
    names = {m.group(1) for e in entries or [] for m in [_LOGIN_WHO.match(str((e or {}).get("text", "")))] if m}
    return sorted(names, key=len, reverse=True)


def _log_line(e: dict, logins: Any = ()) -> str:
    """A project log entry as the report prints it: its time, kind and text, with the sign-in name a Continue that
    named no one was recorded under (`logins`, _logins: also where a recipe's hookup line repeats it, "confirmed by
    Continue (<name>)"), and the folders of the paths the program wrote, left out. What the person typed (a Continue's
    answer, after "Noted: ") is printed as typed."""
    text = str(e.get("text", ""))
    head, sep, typed = text.partition(" Noted: ") if text.startswith("Continued by ") else (text, "", "")
    head = _LOGIN_CONTINUE.sub(lambda m: f"Continued by this computer's user (its sign-in name left out of the report; "
                                         f"{m.group(1)}): ", head)
    for who in logins:
        head = head.replace(f"({who})", "(this computer's user)")
    head = _ABS_PATH.sub("…/", head)
    head = _SH.saved_log(head)                         # (a line an earlier version wrote: "saved" for what was "kept", its form whole)
    return f"{e.get('at', '').replace('T', ' ')[:16]} · {_SH.log_kind(e.get('kind', ''))}: {head}{sep}{typed}"


def _page_title(fig, text: str) -> None:
    """A page's title over a fixed layout (more views, harmonics): one line at 14 pt, or wrapped smaller when a step's
    long name needs two, so it never runs off the page or into the graph under it."""
    size = 14 if len(_wrap(text, RIGHT - LEFT, 14, "bold")) == 1 else 11
    _put(fig, LEFT, 0.95, _wrap(text, RIGHT - LEFT, size, "bold"), size, weight="bold")


def _band(e: dict) -> List[str]:
    """The heading a recipe run's first run page carries above the run's own title: the recipe, its round and level, then
    the recipe run's id, start and how it ended."""
    when = str(e.get("started") or "").replace("T", " ")[:16]
    return [_recipe_title(e), " · ".join(x for x in (e.get("id"), f"started {when}" if when else "", _mark(e) + _outcome(e)) if x)]


def _series_page(book, b: dict, head: str) -> None:
    """A series' own page: how it went, and every round with its outcome, a round that couldn't run with its reason, and
    the runs of each in this report."""
    lines = [f"**{_series_count(b['rounds'])}"] + ([_skipped(b["rounds"])] if _skipped(b["rounds"]) else []) + [None]
    for e in b["rounds"]:
        lines.append(f"**{_round_words(e)[0].upper()}{_round_words(e)[1:]}" + (f" · at {_round_level(e)}" if _round_level(e) else "")
                     + f" · {e.get('id')}")
        when = str(e.get("started") or "").replace("T", " ")[:16]
        lines.append((f"Started {when}: " if when else "") + _mark(e) + _outcome(e))
        rs = b["recs"].get(e.get("id"), [])
        if rs:
            lines.append("In this report: " + ", ".join(f"{_run_title(r)} ({r['id']})" for r in rs))
        elif e.get("state") != "failed" and any(st.get("runId") for st in e.get("steps") or []):
            lines.append("Its runs aren't in this report.")
        lines.append(None)
    _text_page(book, lines, head)


def _table_title(fig, text: str) -> float:
    """A table page's title, as _page_title draws it; returns the y under it."""
    size = 14 if len(_wrap(text, RIGHT - LEFT, 14, "bold")) == 1 else 11
    lines = _wrap(text, RIGHT - LEFT, size, "bold")
    _put(fig, LEFT, 0.95, lines, size, weight="bold")
    return 0.95 - _line_h(size) * len(lines) - 0.02


def _series_table_pages(book, t: dict, head: str, theme: str) -> None:
    """A series' table, on a page of its own (more if it needs them): each step down, each round across, headed by its
    level, its round and recipe run and how it went; in each cell the step's figure there and its grade, or where it
    ran instead, or that it couldn't run, with why under the band of rounds that holds it. TABLE_ROUNDS rounds to a
    page; more go on the next, the steps named again. Every name and cell wrapped to its column as drawn."""
    x0, x1 = LEFT, RIGHT
    title = f"{head}: each step at each level"
    colour = theme != "bw"
    hs, cs, ns, ms = 7.5, 8.0, 8.0, 7.0               # head, cell, step name, its figure's name
    pitch, gap = 0.006, 0.01
    bands = [t["rounds"][k:k + TABLE_ROUNDS] for k in range(0, len(t["rounds"]), TABLE_ROUNDS)] or [[]]
    once = any(c["kind"] == "once" for row in t["rows"] for c in row["cells"])
    intro = _wrap("Each cell: the step's figure there (the worse channel's, as its limit grades it; a step with no limit, its "
                  "main reading) and its grade."
                  + (" A step that doesn't follow the level runs once in the series: the other rounds say where." if once else "")
                  + ((" Why a step couldn't run is under the table" + (" that holds its round." if len(bands) > 1 else ".")) if t["notes"] else ""),
                  x1 - x0, 8.5)
    first_page = True
    for bi, band in enumerate(bands):
        k0 = bi * TABLE_ROUNDS
        said = [x["text"] for x in t["notes"] if k0 <= x["col"] < k0 + len(band)]     # why, under the band that holds the round
        name_w = 0.34 if len(band) <= 3 else 0.25 if len(band) == 4 else 0.24      # four rounds: "ran once, in round 1" on a line
        cw = (x1 - x0 - name_w) / max(1, len(band))
        lefts = [x0 + name_w + j * cw for j in range(len(band))]

        def head_cells(c):
            return ([(ln, "bold", "0") for ln in _wrap(c["level"] or c["id"], cw - gap, hs, "bold")]
                    + [(ln, "normal", "0.3") for ln in _wrap(f"round {c['round']} · {c['id']}", cw - gap, hs)]
                    + [(ln, "normal", AMBER if (colour and c["partial"]) else "0.3")
                       for ln in _wrap(("⚠ " if c["partial"] else "") + c["outcome"], cw - gap, hs)])
        heads = [head_cells(c) for c in band]
        head_n = max([len(h) for h in heads] + [1])
        r = 0
        while first_page or r < len(t["rows"]):
            fig = plt.figure(figsize=(PAGE_W, PAGE_H))
            more = ("" if len(bands) == 1 else f" (round {band[0]['round']})" if len(band) == 1 else
                    f" (rounds {band[0]['round']} to {band[-1]['round']})") if r == 0 else " (continued)"
            y = _table_title(fig, title + more)
            if first_page:
                y = _put(fig, x0, y, intro, 8.5) - 0.006
            first_page = False
            fig.text(x0, y, "Step", fontsize=hs, weight="bold")
            for j, h in enumerate(heads):
                yy = y
                for ln, wt, col in h:
                    fig.text(lefts[j], yy, ln, fontsize=hs, weight=wt, color=col, parse_math=False)
                    yy -= _line_h(hs)
            y -= _line_h(hs) * head_n + 0.004
            fig.add_artist(plt.Line2D([x0, x1], [y + 0.009, y + 0.009], linewidth=0.6, color="0.55", transform=fig.transFigure))
            top = r
            while r < len(t["rows"]):
                row = t["rows"][r]
                label = _wrap(_tight(f"{row['step']}. {row['name']}"), name_w - gap, ns, indent="    ")
                sub = _wrap(_tight(row["figure"]), name_w - gap, ms) if row["figure"] else []
                cells = []
                for j, c in enumerate(row["cells"][k0:k0 + len(band)]):
                    muted = c["kind"] in ("once", "not run", "pending", "gone")
                    tcol = (AMBER if colour else "0") if c["kind"] == "couldnt" else (MUTED_GREY if muted else "0")
                    lines = [(ln, "normal", tcol) for ln in _wrap(("⚠ " if c["kind"] == "couldnt" else "") + _tight(c["text"]), cw - gap, cs)]
                    if c["grade"]:                 # a grade bold, coloured by its word; the step's kept pass, a non-grade: muted
                        mark = c.get("mark")
                        gcol = (plots.THEMES["light"]["fail"] if colour and mark == "fail" else AMBER if colour and mark == "marginal" else
                                "0" if mark else MUTED_GREY)
                        gw = "bold" if mark else "normal"
                        lines += [(ln, gw, gcol) for ln in _wrap(_tight(c["grade"]), cw - gap, cs, gw)]
                    if c.get("where"):
                        lines += [(ln, "normal", MUTED_GREY) for ln in _wrap(_tight(c["where"]), cw - gap, cs)]
                    cells.append(lines)
                n = max([len(label) + len(sub)] + [len(c) for c in cells])
                h = _line_h(cs) * n + pitch
                if y - h < BOTTOM + 0.01 and r > top:          # on the next page (a row longer than a page is drawn as it is)
                    break
                yy = _put(fig, x0, y, label, ns)
                _put(fig, x0, yy, sub, ms, color="0.35")
                for j, lines in enumerate(cells):
                    yy = y
                    for ln, wt, col in lines:
                        fig.text(lefts[j], yy, ln, fontsize=cs, weight=wt, color=col, parse_math=False)
                        yy -= _line_h(cs)
                y -= h
                fig.add_artist(plt.Line2D([x0, x1], [y + _line_h(cs) - 0.002, y + _line_h(cs) - 0.002], linewidth=0.3, color="0.8",
                                          transform=fig.transFigure))
                r += 1
            if r >= len(t["rows"]) and said:
                notes = [ln for x in [f"{COULDNT[0].upper()}{COULDNT[1:]}:"] + said for ln in _wrap(x, x1 - x0, 8, indent="   ")]
                y -= 0.01
                fresh = False
                while notes:                           # why each step couldn't run, under the table, over a page if need be
                    room = max(0, int((y - BOTTOM) / _line_h(8)))
                    if room == 0 and not fresh:        # (a new page only after a line was drawn: a fresh one takes the next)
                        book.save(fig)
                        fig = plt.figure(figsize=(PAGE_W, PAGE_H))
                        y = _table_title(fig, title + " (continued)")
                        fresh = True
                        continue
                    room = max(room, 1)
                    y = _put(fig, x0, y, notes[:room], 8)
                    notes, fresh = notes[room:], False
            book.save(fig)


BRAND_W = 0.13                                      # the Timbrescope mark above a graph's top right corner, as a share of the page
TITLE_SIZE = 8.5                                    # a graph's title in a report, wrapped to the frame


def _graph(book, fig, box, m, r, s, view, theme, notes, stimulus=None, said=None, pres=None, channels=None) -> None:
    """One view of a run in a box of the page; a view with nothing to draw says so rather than stopping the report. Its
    head as the window's graph head has it (_graph_head): the view's name, then what is drawn against what; wrapped
    inside the frame, clear of the mark above its right corner; its words (axes, legend) the run's page's (said:
    app.shown's), a level signed, the left channel's trace named before the right's."""
    if book.dry:
        return
    ax = fig.add_axes(box)
    plots.brand(fig, theme, x=box[0] + box[2], y=box[1] + box[3] + 0.004, anchor="right", size=7.0)      # above the graph's top right corner
    drawn = False
    try:
        plots.draw(ax, m, r, s, view, theme, notes, stimulus, channels if stimulus is None else None)
        plots.window_axes([ax])                        # each axis ticked and labelled as the window's graph labels it
        if said is not None:
            plots.words_drawn(ax, said)
        drawn = True
    except Exception as e:                             # noqa: BLE001  (a view this run has no data for)
        ax.clear()
        ax.set_axis_off()
        ax.text(0.5, 0.5, f"{plots.view_label(m, view) or view}: nothing to draw for this run ({type(e).__name__})",
                ha="center", va="center", fontsize=9, transform=ax.transAxes)
    title = ax.get_title(loc="left")
    from . import figs as FG
    if drawn:                                          # (its name a line, what is drawn the line under it, as the window's head)
        name, caption = _graph_head(m, r, s, view, pres, ax, title)
        if said is not None:
            name, caption = said(name), said(caption)
        lines = (_wrap(FG.signed_levels(name), box[2] - BRAND_W, TITLE_SIZE)[:2] +
                 (_wrap(FG.signed_levels(caption), box[2] - BRAND_W, TITLE_SIZE) if caption else []))[:3]
        ax.set_title("\n".join(lines), fontsize=TITLE_SIZE, loc="left", color=ax.title.get_color())
    elif title:
        lines = _wrap(FG.signed_levels(title), box[2] - BRAND_W, TITLE_SIZE)[:3]
        ax.set_title("\n".join(lines), fontsize=TITLE_SIZE, loc="left", color=ax.title.get_color())


def _graph_head(m: str, r: dict, s: dict, view: str, pres, ax, drawn_title: str) -> tuple:
    """(the view's name, the line under it) as the window's graph head says them: the name its presentation gives the
    view ("Clock per block", "Crosstalk at −20 dBFS, through the low-pass"), else the page's own name of it; then what
    is drawn: a spectrum's unit per bin, its frequency axis and window, a response's reference, else the quantity
    against what it is drawn, and what the painter said of this run (its tone, what its trace is)."""
    gv = plots.generic_view(m, r, view) if plots.is_generic(r) else None
    named = next((x.get("name") for x in ((pres or {}).get("views") or []) if x.get("id") in (view, gv)), None)
    label = plots.view_label(m, view) or (view or "").replace("-", " ")
    name = named or (label[:1].upper() + label[1:]) or ST.TITLES[m]
    rest = drawn_title or ""
    for lead in (ST.TITLES[m] + " · ", ST.TITLES[m]):
        if rest.startswith(lead):
            rest = rest[len(lead):]
    words = [w.strip() for w in rest.split(" · ") if w.strip()]
    if named and plots.is_generic(r) and words and not re.match(r"[−-]?\d", words[0]):
        words = words[1:]                              # (the painter's own name of the view: the window's name stands for it)
    words = [w for w in words if w.lower() not in (label.lower(), name.lower(), (view or "").lower())]
    x, y = ax.get_xlabel(), ax.get_ylabel()
    g = (s or {}).get(m) or {}
    low = lambda t: t[:1].lower() + t[1:] if re.match(r"[A-Z][a-z]{2,}\b", t) else t      # noqa: E731  ("Frequency (Hz)": "frequency (Hz)"; "Hz" kept)
    if plots.is_generic(r) and view and view.startswith("spectrum") and words and "raw capture" in words[0]:
        tone = words[0].split(",")[0]                  # (a converter's tone: its spectrum as the window heads it)
        words = [tone]
        what = f"{y or 'dBFS'} per bin, the raw capture drawn for display (the readings come from the analysis) · " \
            + ("log" if ax.get_xscale() == "log" else "linear") + " frequency"
    elif not plots.is_generic(r) and m in ("thd", "noise") and view in ("spectrum", "bands"):
        unit = y or "dBV"
        sp = ((r.get("graph") or {}).get("spectrum") or {})
        what = (f"{unit} per bin · {'linear' if sp.get('lin') else 'log'} frequency · {TM.choice_label('thd', 'win', g.get('win') or 'Hann')} window"
                + (f" · {r['averages']} averages" if (r.get("averages") or 0) > 1 else "")) if view == "spectrum" else \
            f"{unit} in each band · log frequency"
        eg = float(g.get("extGain") or 0.0)
        if eg and unit != "dBV":
            what += f" · less {eg:g} dB DUT gain"
    elif not plots.is_generic(r) and m == "fr" and view in ("gain", "bode"):
        rel = g.get("norm") == "1 kHz"
        what = ("dB relative to " + W.hz(float(g.get("normHz") or 1000.0)) if rel else "dB against the generator") + " · log frequency" \
            + (f" · 1/{g['smooth']}-octave smoothing" if str(g.get("smooth") or "None") not in ("None", "") else "")
    else:
        what = (f"{y} vs {low(x)}" if x and y else y or x) + (" · log frequency" if ax.get_xscale() == "log" and "Hz" in x else "")
    return name, " · ".join([w for w in words if w] + ([what] if what else []))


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


def _file_name(v: str) -> str:
    """A file's name without its folders, whichever system's separators name them: a report is made to be shared, and
    a path on this computer is left out of it as from a setup or recipe written out to share. The program's own rule."""
    return re.split(r"[\\/]", v.strip().rstrip("\\/"))[-1]


def _settings_text(rec: dict, m: str) -> str:
    if plots.is_generic(rec.get("results")):
        return _dac_settings_text(rec, m)
    s = rec["settings"]
    g = s.get(m, {})
    seen = dict({k: f.default for k, f in ST.SCHEMA[m].items()}, **g)      # (which apply: a group not kept, its defaults)
    keys = [k for k, f in ST.SCHEMA[m].items() if f.kind in ("run", "analysis") and (f.relevant is None or f.relevant(seen))]
    win = as_window(m, g)

    def said(k):                                        # Units and External gain: which readings they apply to
        if win and k == "units" and win[0] != "dBV":
            return f" (the readings marked “in {win[0]}” only)"
        if win and k == "extGain" and win[1]:
            return " (taken off only the readings marked input-referred; the rest are at the analyzer’s inputs)"
        if win and k == "extGain" and g.get("extGain"):
            return " (taken off no reading: it falls out of dBr against the left channel’s level)"
        return ""
    inf = {x["key"]: x for x in ST.inferred_said(m, s)}    # (what its record did not hold, as it was made: inferred)

    def value(k):                                       # the Generator's file by its name, not where it lies on this computer
        v = inf[k]["value"] if k in inf else g.get(k)
        return _file_name(v) if (m, k) == ("gen", "file") and isinstance(v, str) and v.strip() else v
    setting = ", ".join(f"{ST.SCHEMA[m][k].label} {_setting_words(ST.SCHEMA[m][k], value(k))}"
                        f"{' (' + ST.INFERRED_WORD + ')' if k in inf else ''}{said(k)}" for k in keys)
    w = ST.wiring(s["path"])
    from . import reanalyse as RA                      # (a condition it was measured under this version no longer has)
    under = RA.measured_under(m, s, rec.get("results"))
    return f"Wiring: outputs {w['out']}, inputs {w['in']}, channels {w['channels']}.  Settings: " + setting \
        + "".join(", " + x for x in under) + "."


def _dac_settings_text(rec: dict, m: str) -> str:
    """A digital run's settings at the foot of its page: the inputs' wiring (the analyzer's outputs play nothing), the
    dac group's run and analysis settings that apply, and the measurement's own group for a DAC-only one (for a
    DAC-capable one, what its digital run reads of it: ST.DAC_GROUP_READS), as [AES17 5.5.1] asks every setting that
    can affect a result to be stated [design 11.1]. An analogue page's own settings (its FFT size, window, level) are
    not what a digital run was read with, so they are left out."""
    s = rec["settings"]
    groups = (["dac"] if m == "dac" else [m, "dac"]) if m in ST.DAC_ONLY else [m, "dac"] if m in ST.DAC_GROUP_READS else ["dac"]
    # a setting the run holds but did not act on (the wait for the input to settle on a run through test files that
    # did not wait: ST.not_used_by) is not said as how the run was made
    unused = set(ST.not_used_by(m, s, rec.get("results")))
    said = []
    for grp in groups:
        g = s.get(grp) or {}
        # a DAC-capable page's own group: only what its digital run reads of it (the tones stepped, how long it ran)
        only = ST.DAC_GROUP_READS.get(grp) if grp == m and m in ST.DAC_CAPABLE else None
        for k, f in (ST.SCHEMA.get(grp) or {}).items():
            if f.kind not in ("run", "analysis") or (only is not None and k not in only):
                continue
            try:
                if f.relevant is not None and not f.relevant(g):
                    continue
            except (KeyError, TypeError):              # settings kept before the group had what the rule reads
                pass
            if k in g and (grp, k) not in unused:
                said.append(f"{f.label} {_setting_words(f, g.get(k))}")
    w = ST.wiring(s["path"])
    return f"Wiring: inputs {w['in']}; the analyzer's outputs play nothing.  Settings: " + ", ".join(said) + "."


def _check_lines(r: dict, above: bool = True, version: Any = None) -> List[str]:
    """The checks under a run's readings. A digital run's procedures' checks are rows of its readings table (each a short
    sentence, what fell short a row of its own: app.dacviews), and a reading's standing is said in its row: with the
    readings printed above (above), those are left out here; every other check of the run in the page's words (a
    procedure's check with its own result and reason, one this version does not know as an older run kept it, its
    reason not recorded). An analogue run's checks as they were."""
    if not plots.is_generic(r):
        from dac import names as NM                    # (a line taken out with what made it: kept in the record, unread)
        return [("✓ " if c["level"] == "ok" else "! ") + c["text"] for c in NM.without_retired_checks(r.get("meas"), r).get("checks", [])]
    from dac import names as NM
    from dac import text as _T
    copies = NM.procedure_copies(r)
    out = []
    for c in r.get("checks") or []:
        cid, text = NM.run_check_id(c), str(c.get("text") or "")
        word = c.get("outcome") or {"bad": "failed", "warn": "cannot tell", "ok": "confirmed"}.get(c.get("level"), "noted")
        k = copies.get(_T.minus(text)) if cid is None else None
        if above and (k is not None or cid == "reading.limited"):
            continue                               # said above: a procedure's own check, or a reading's standing
        if k is not None:
            d = NM.describe_for(NM.family(k.get("name"))[0], k.get("word"), k.get("reason"), k.get("reasons"), version)
        elif cid == "reading.limited":
            m = NM.RUN_WARNINGS[0][0].search(text)
            st = m.group("st") if m else ""
            d = NM.describe(NM.RUN_CHECKS.get(cid), word, c.get("reason") or (
                "analyzer-limited" if st == "limited by the analyzer" else "signal-limited" if st else None))
        elif cid is None:
            d = NM.describe_for(None, word, NM.NOT_RECORDED if NM.predates_reasons(version) else None, None, version)
        else:
            d = NM.describe(NM.RUN_CHECKS.get(cid), word, c.get("reason") or NM.RUN_REASONS.get(cid))
        out.append(f"{d['mark']} {d['word']}: {NM.said_words(text)}")
    return out


# -- a run's pages, as its page in the window: the run line, its flags and notices, the cards, the checks a line each and
# the first graph on the first page; then the other graphs, every reading and the steps, the checks' evidence, and the
# record of the setup. Every table aligned: a heading over its column, figures to the right, words wrapped in theirs.
TABLE_SIZE = 7.6                                    # a table's words, and the smallest a wide table is drawn at
TABLE_MIN = 6.0
TABLE_GAP = 0.012                                    # between two columns, as a share of the page's width
ROW_PITCH = 0.0035                                   # the room between two rows of a table
AMBER_BW = "0"


class _Flow:
    """A run's pages laid out top to bottom: text, tables and graphs each where the last ended, a new page (titled
    "(continued)") where the next does not fit. Every line is wrapped to the room it has as drawn."""

    def __init__(self, book, title: str):
        self.book, self.title, self.fig, self.y = book, title, None, 0.0
        self.width = RIGHT - LEFT
        self.rules: list = []                          # the light rules between a page's rows, drawn as one
        self.pending: list = []                        # headings kept back till what follows them is laid out
        self.pres = None                               # the run's presentation, for its views' names
        self.held, self.fresh = 0.0, 0.86
        self.drawn = False                             # (something of the flow's own drawn on this page: a new page is
                                                       # made only after one, so no turn of a layout makes pages without end)

    def _rules_drawn(self) -> None:
        if self.rules and self.fig is not None and not self.book.dry:
            from matplotlib.collections import LineCollection
            self.fig.add_artist(LineCollection(self.rules, linewidths=0.25, colors="0.82", transform=self.fig.transFigure))
        self.rules = []

    def page(self, title: Optional[str] = None) -> None:
        if self.fig is not None:
            self._rules_drawn()
            self.book.save(self.fig)
        self.fig = plt.figure(figsize=(PAGE_W, PAGE_H))
        t = title if title is not None else (self.title if self.title.endswith("(continued)") else self.title + " (continued)")
        size = 14 if title is not None else 11
        self.y = _put(self.fig, LEFT, 0.955, _wrap(t, self.width, size, "bold"), size, weight="bold") + _line_h(size) - 0.026
        self.drawn = False

    def room(self, h: float) -> None:
        """Room for h below the last line: on a new page where this one hasn't it."""
        if self.fig is None or (self.y - h < BOTTOM and self.drawn):
            self.page()                                # (a page with nothing of the flow's on it: what comes is drawn there)

    def gap(self, h: float) -> None:
        self.y -= h

    def lines(self, texts: List[str], size: float = 8.5, color: str = "0", weight: str = "normal", style: str = "normal",
              indent: str = "   ", keep: int = 1, held: float = 0.0) -> None:
        """Lines of words, each wrapped; a line breaks over a page only where it must (keep: the first lines kept with
        the next; held: room kept for what must follow them on the same page)."""
        step = _line_h(size)
        self._flush(step * 2)
        for k, t in enumerate(texts):
            parts = _wrap(t, self.width, size, weight, style, indent=indent)
            self.room(step * min(len(parts) + (keep if k == 0 else 0), 6) + (held if k == 0 else 0.0))
            for ln in parts:
                self.room(step)
                if not self.book.dry:
                    self.fig.text(LEFT, self.y, ln, fontsize=size, color=color, weight=weight, style=style, parse_math=False)
                self.y -= step
                self.drawn = True
        self.held = 0.0

    def heading(self, text: str, size: float = 11.0) -> None:
        """A heading, kept back until what follows it is laid out: it is never left at a page's foot (_flush)."""
        self.pending.append((text, size))

    def _flush(self, need: float = 0.0) -> None:
        """The headings kept back, drawn with room for `need` under them on the same page."""
        if not self.pending:
            return
        hs = [(_wrap(t, self.width, sz, "bold"), sz) for t, sz in self.pending]
        tall = sum(0.01 + len(ls) * _line_h(sz) for ls, sz in hs)
        self.room(tall + need)
        for ls, sz in hs:
            self.gap(0.008)
            self.y = _put(self.fig, LEFT, self.y, ls, sz, weight="bold") if not self.book.dry else self.y - len(ls) * _line_h(sz)
            self.gap(0.002)
        self.pending = []
        self.drawn = True

    def graph(self, rec, view, theme, notes, stimulus, h: float, said=None) -> None:
        self._flush(h + 0.06)
        self.room(h + 0.06)
        box = [LEFT + 0.02, self.y - h - 0.044, RIGHT - LEFT - 0.02, h]       # (room above it for a head of three lines)
        _graph(self.book, self.fig, box, rec["meas"], rec["results"], plots.with_look(rec["meas"], rec["settings"], rec.get("_look")), view, theme,
               notes, stimulus, said, self.pres, rec.get("_channels"))
        self.y -= h + 0.084
        self.drawn = True

    def save(self) -> None:
        if self.fig is not None:
            self._rules_drawn()
            self.book.save(self.fig)
            self.fig = None

    # -- an aligned table ---------------------------------------------------------------------------------------------
    def table(self, t: dict, theme: str = "light") -> None:
        """A table of the run's page (app.runpage): its title, the words above it, the head over its columns (and the
        groups over the head), a row a record; figures set to the right in their column, words to the left and wrapped
        in theirs; a cell across columns where it is one figure of both channels; never wider than the page (a table of
        more columns than the page holds is split, its first column again in each part); a heading over it, its title
        and its head kept on one page with its first rows; a row kept whole on one page where it fits one, the head
        drawn again at the top of the next; a row taller than a page goes on over the next, marked; every turn of the
        layout goes on."""
        head, rows = list(t.get("head") or []), [r for r in (t.get("rows") or []) if r]
        n = max([len(head)] + [_cells_n(r) for r in rows] + [1])
        head = head + [""] * (n - len(head))
        lay = _table_layout(head, rows, set(t.get("numeric") or []), self.width) if (head or rows) else None
        if lay is not None and n > 2 and not t.get("_split") and sum(lay["widths"]) + TABLE_GAP * (n - 1) > self.width + 1e-6:
            return self._table_split(t, head, rows, n, theme)
        lh0 = _line_h(lay["size"]) if lay else _line_h(TABLE_SIZE)
        title = t.get("title") if t.get("title") and not t.get("hideTitle") and (not head or t["title"] != head[0]) else ""
        first = 2 * ROW_PITCH + lh0 * sum(                 # (the first rows' tallest cells, each wrapped to its column)
            max([len(_wrap(c, sum(lay["widths"][a:b]) + TABLE_GAP * (b - a - 1), lay["size"])) for c, a, b in _row_cells(r, n)] + [1])
            for r in rows[:2]) if lay else 0.0
        need = (_line_h(9.0) + 0.004 if title else 0) + len(t.get("before") or []) * _line_h(7.8) + 3 * lh0 + first
        self._flush(min(need, 0.4))
        self.room(min(need, 0.4))
        if title:
            self.gap(0.004)
            self.lines([title], 9.0, weight="bold", keep=3)
        if t.get("before"):
            self.lines(t["before"], 7.8, color="0.25")
        if not rows:                                   # (no record: the head is not drawn alone)
            if t.get("after"):
                self.lines(t["after"], 7.8, color="0.25")
            return
        size, widths, numeric = lay["size"], lay["widths"], lay["numeric"]
        lefts = [LEFT]
        for w in widths[:-1]:
            lefts.append(lefts[-1] + w + TABLE_GAP)
        lh = _line_h(size)
        tops = _top_cells(t.get("top") or [], n)
        laid_rows = []
        for r in rows:
            cells = _row_cells(r, n)
            laid = []
            for c, a, b in cells:
                w = sum(widths[a:b]) + TABLE_GAP * (b - a - 1)
                one_line = b - a == 1 and a in numeric
                ls = _wrap(c, w, size) if not one_line or _width(c, size) > w else [c]
                laid.append((ls, a, b, w))
            laid_rows.append((cells, laid, max([len(x[0]) for x in laid] + [1])))

        def head_height():
            hs = [_wrap(h, widths[i], size, "bold") if h else [] for i, h in enumerate(head)]
            top_lines = [(_wrap(g, sum(widths[a:b]) + TABLE_GAP * (b - a - 1), size, "bold"), a, b) for g, a, b in tops if g]
            th = (max([len(x[0]) for x in top_lines] + [0]) * lh + (0.004 if top_lines else 0)) + max([len(x) for x in hs] + [1]) * lh
            return hs, top_lines, th

        def draw_head(next_h: float):
            hs, top_lines, th = head_height()
            self.room(th + min(next_h, 0.5) + 0.004)  # (a head never alone at a page's foot: with its next row)
            y = self.y
            if top_lines:
                for ls, a, b in top_lines:
                    right = a in numeric and all(i in numeric for i in range(a, b))
                    x = lefts[b - 1] + widths[b - 1] if right else lefts[a]
                    self._cell(ls, x, y, size, "bold", "right" if right else "left")
                    if not self.book.dry and b - a > 1:
                        yl = y - lh * (len(ls) - 1) - 0.004
                        self.fig.add_artist(plt.Line2D([lefts[a], lefts[b - 1] + widths[b - 1]], [yl, yl], linewidth=0.4, color="0.6",
                                                       transform=self.fig.transFigure))
                y -= max(len(x[0]) for x in top_lines) * lh + 0.004
            for i, ls in enumerate(hs):
                self._cell(ls, lefts[i] + widths[i] if i in numeric else lefts[i], y, size, "bold", "right" if i in numeric else "left")
            y -= max([len(x) for x in hs] + [1]) * lh
            if not self.book.dry:
                yr = y + lh - 0.0025
                self.fig.add_artist(plt.Line2D([LEFT, lefts[-1] + widths[-1]], [yr, yr], linewidth=0.6, color="0.45", transform=self.fig.transFigure))
            self.y = y - 0.0015
            self.fresh = 0.929 - th - 0.0015            # (the room a page of its own gives under its title and this head)
        two = sum(x[2] for x in laid_rows[:2]) * lh + 2 * ROW_PITCH
        draw_head(two)
        for cells, laid, n_lines in laid_rows:
            h = n_lines * lh + ROW_PITCH
            if self.y - h < BOTTOM and (h <= self.fresh - BOTTOM or self.y - BOTTOM < 6 * lh) and self.drawn:
                self.page()                            # (a row kept whole on the next page, where one page can hold it)
                draw_head(h)
            across = n > 1 and len(cells) == 1 and cells[0][2] - cells[0][1] == n
            start = 0
            while start < n_lines:                     # (a row taller than a page goes on over the next, marked so)
                cont = 1 if start else 0               # (a line of its own saying so, never run into the next column)
                room = int((self.y - BOTTOM - ROW_PITCH) / lh) - cont
                if room <= 0 and self.y < self.fresh - lh and self.drawn:
                    self.page()                        # (only after something was drawn: a fresh page draws the next line
                    draw_head(lh)                      # anyway, cut to it, whatever the reckoning says)
                    continue
                take = min(max(room, 1), n_lines - start)          # (at least one line a turn, whatever the room)
                y = self.y
                for k_, (ls, a, b, w) in enumerate(laid):
                    part = (["(continued)"] if cont and k_ == 0 else [""] * cont if cont else []) + ls[start:start + take]
                    if across:
                        sub = bool(ls) and ls[0].startswith("    ")
                        self._cell(part, LEFT, y, size, "normal" if sub else "bold", "left", color="0.3" if sub else "0")
                    elif a in numeric and b - a == 1:
                        self._cell(part, lefts[a] + widths[a], y, size, "normal", "right")
                    elif b - a > 1 and a in numeric and t.get("kind") in ("figures", "cards"):
                        self._cell(part, lefts[a] + w / 2, y, size, "normal", "center")     # (one figure of both channels, set alike)
                    else:
                        self._cell(part, lefts[a], y, size, "normal", "left")
                self.y = y - (take + cont) * lh - ROW_PITCH
                self.drawn = True
                start += take
                if start < n_lines:
                    self.page()
                    draw_head(lh * 2)
            yr = self.y + lh - 0.002
            self.rules.append([(LEFT, yr), (lefts[-1] + widths[-1], yr)])
        if t.get("after"):
            self.gap(0.002)
            self.lines(t["after"], 7.5, color="0.25")
        self.gap(0.008)

    def _table_split(self, t: dict, head: List[str], rows: list, n: int, theme: str) -> None:
        """A table of more columns than the page holds at the smallest size: drawn in parts, each its first column and as
        many of the others as fit, the parts named by their columns. A part never cuts a group of the head (its name
        over each part's columns again) nor a cell across columns: every cell stays under its own head."""
        size = TABLE_MIN
        avail = self.width
        w0 = max([_width(head[0], size, "bold")] + [_width(_cell_text(_row_cells(r, n)[0][0]), size) for r in rows[:200]] + [0.06])
        w0 = min(w0, 0.25 * avail)
        tops = _top_cells(t.get("top") or [], n)
        tie = list(range(n))                           # (each column's unit: the first column of what must stay with it)
        for a, b in [(a, b) for _, a, b in tops] + [(a, b) for r in rows if not (len(r) == 1 and n > 1)
                                                    for _, a, b in _row_cells(r, n) if b - a > 1]:
            for i in range(max(a, 1), b):
                tie[i] = tie[max(a, 1)]
        units: list = []
        for i in range(1, n):
            if units and tie[i] == tie[units[-1][0]]:
                units[-1].append(i)
            else:
                units.append([i])
        colw = [max([_width(head[i], size, "bold") if head[i] else 0.0, 0.05]
                    + [_width(c, size) for r in rows[:200] for c, a, b in _row_cells(r, n) if a == i and b == i + 1]) for i in range(n)]
        parts, cur, used = [], [], w0
        for u in units:
            wu = sum(colw[i] for i in u) + TABLE_GAP * len(u)
            if cur and used + wu > avail:
                parts.append(cur)
                cur, used = [], w0
            cur += u
            used += wu
        if cur:
            parts.append(cur)

        def part_row(r, keep):
            if len(r) == 1 and n > 1:                  # (a row of one cell: a line across every part)
                return r
            out, at = [], 0
            for c in r:                                # (each cell where it stands, a cell across columns kept across them)
                k_ = int(c.get("span") or 1) if isinstance(c, dict) else 1
                cols = [i for i in range(at, min(n, at + k_)) if i in keep]
                at += k_
                if cols:
                    out.append(dict(c, span=len(cols)) if isinstance(c, dict) else c)
            return out
        for k, cols in enumerate(parts):
            keep = [0] + cols
            sub = dict(t, head=[head[i] for i in keep], top=self._top_of(tops, keep) if tops else [],
                       numeric=[keep.index(i) for i in (t.get("numeric") or []) if i in keep],
                       rows=[part_row(r, keep) for r in rows],
                       title=(t.get("title") or "") + f" (columns {cols[0] + 1} to {cols[-1] + 1} of {n})", hideTitle=False,
                       before=t.get("before") if k == 0 else [], after=t.get("after") if k == len(parts) - 1 else [], _split=True)
            self.table(sub, theme)                     # (a part is not split again: what one group needs, it is given)

    @staticmethod
    def _top_of(tops: list, keep: List[int]) -> list:
        """The head's groups over a part's columns, in order: each group's name over its columns in the part, a blank
        group over a column under none."""
        out = []
        for i in keep:
            g = next(((name, a) for name, a, b in tops if a <= i < b), None)
            key = ("", i) if g is None else g
            if out and out[-1][2] == key and key[0] != "":
                out[-1][1] += 1
            else:
                out.append([key[0], 1, key])
        return [[name, k] for name, k, _ in out]

    def _cell(self, lines: List[str], x: float, y: float, size: float, weight: str, ha: str, color: str = "0") -> None:
        if self.book.dry:
            return
        for k, ln in enumerate(lines):
            self.fig.text(x, y - k * _line_h(size), ln, fontsize=size, weight=weight, ha=ha, color=color, parse_math=False)


def _cell_text(c) -> str:
    return c.get("text", "") if isinstance(c, dict) else ("" if c is None else str(c))


def _cells_n(r) -> int:
    return sum(int(c.get("span") or 1) if isinstance(c, dict) else 1 for c in r)


def _row_cells(r, n: int) -> List[tuple]:
    """A row's cells as (words, first column, past the last): a row of one cell a line across the table."""
    if len(r) == 1 and not isinstance(r[0], dict):
        return [(_cell_text(r[0]), 0, n)]
    out, at = [], 0
    for c in r:
        k = int(c.get("span") or 1) if isinstance(c, dict) else 1
        out.append((_cell_text(c), at, min(n, at + k)))
        at += k
    if at < n and out:                                 # (a short row: its last cell to the table's edge)
        txt, a, _ = out[-1]
        out[-1] = (txt, a, n) if len(r) == 1 else out[-1]
    return out


def _top_cells(top, n: int) -> List[tuple]:
    out, at = [], 0
    for g in top or []:
        k = max(1, int(g[1]) if len(g) > 1 else 1)
        if at >= n:                                    # (groups past the table's columns: none drawn)
            break
        out.append((str(g[0] or ""), at, min(n, at + k)))
        at += k
    return out


_FIG_TEXT = re.compile(r"^[<>≤≥~]?\s?[−+\-]?\d")


def _is_fig_text(t: str) -> bool:
    from . import runpage as RPG
    return RPG.is_figure(t.strip()) or bool(_FIG_TEXT.match(t.strip())) or t.strip() in ("—", "–")


def _table_layout(head: List[str], rows: list, numeric: set, width: float) -> dict:
    """Each column's width and the size the table is drawn at: a column of figures as wide as its widest figure (never
    parted from its unit); a column of words its longest cell where there is room, else a share of what is left, never
    narrower than its longest word; the names' column given what is left over; a cell across columns (one figure of both
    channels) given the room its words need; the whole never wider than the page, a table too wide at TABLE_SIZE drawn
    smaller, down to TABLE_MIN."""
    n = len(head)
    numeric = {i for i in numeric if 0 < i < n}
    size = TABLE_SIZE
    while True:
        avail = width - TABLE_GAP * (n - 1)
        word_min = [0.0] * n
        longest = [0.0] * n
        spans = []
        for i, h in enumerate(head):
            if h:
                word_min[i] = max(_width(w, size, "bold") for w in h.split(" ") if w) if i not in numeric else _width(h, size, "bold")
        for r in rows:
            for c, a, b in _row_cells(r, n):
                if not c:
                    continue
                if b - a != 1:
                    if a > 0:
                        spans.append((a, b, _width(c, size), max(_width(w, size) for w in c.split(" ") if w) if c.strip() else 0.0))
                    continue
                if a in numeric:
                    word_min[a] = max(word_min[a], _width(c, size))
                else:
                    longest[a] = max(longest[a], _width(c, size))
                    word_min[a] = max(word_min[a], max(_width(w, size) for w in _words_of(c) if w) if c.strip() else 0.0)
        for i in numeric:                              # (a long figure with its words wraps past a quarter of the page)
            word_min[i] = min(max(word_min[i], 0.06), 0.25 * avail)
            longest[i] = word_min[i]
        need = sum(word_min)
        if need <= avail or size <= TABLE_MIN:
            break
        size = max(TABLE_MIN, round(size - 0.4, 2))
    widths = list(word_min)
    words = [i for i in range(n) if i not in numeric]
    fixed = sum(word_min[i] for i in numeric)
    left = avail - fixed
    if fixed > avail:                                  # (more figures than the page holds: each column a share, figures wrap)
        k = avail / fixed
        widths = [w * k if i in numeric else 0.0 for i, w in enumerate(widths)]
        left = 0.0
    if words:
        want = {i: max(word_min[i], min(longest[i], 0.55 * avail)) for i in words}
        if sum(want.values()) <= left:
            for i in words:
                widths[i] = want[i]
            widths[max(words, key=lambda i: (want[i], -i))] += left - sum(want.values())    # (the room left to the widest words)
        else:
            lo, hi = 0.0, max(want.values())
            for _ in range(40):                        # the level each wide column of words is brought down to
                mid = (lo + hi) / 2
                if sum(max(word_min[i], min(want[i], mid)) for i in words) > left:
                    hi = mid
                else:
                    lo = mid
            for i in words:
                widths[i] = max(word_min[i], min(want[i], lo))
    elif numeric and left > 0:                         # (figures only: the room to the first column)
        widths[0] += left
    for a, b, full, word in spans:                     # a cell across columns given the room its words need
        have = sum(widths[a:b]) + TABLE_GAP * (b - a - 1)
        want_w = max(word, min(full, 0.45 * avail))
        if have < want_w and words and words[0] < a:      # (the names' column keeps room for its names)
            give = min(want_w - have, widths[words[0]] - max(word_min[words[0]], min(longest[words[0]], 0.3 * avail)))
            if give > 0:
                widths[words[0]] -= give
                for i in range(a, b):
                    widths[i] += give / (b - a)
    over = sum(widths) - avail
    if over > 1e-9:                                    # (longest words wider than the page: the widest columns give way)
        for i in sorted(range(n), key=lambda i: -widths[i]):
            cut = min(over, max(0.0, widths[i] - 0.04))
            widths[i] -= cut
            over -= cut
            if over <= 1e-9:
                break
    return {"size": size, "widths": widths, "numeric": numeric}


# the label settings of a converter run the record of the setup gives (since 0.29.0): how the computer is earthed, and
# the filter, mode and firmware the DAC shows, typed (a person's words, never worded or split)
DAC_LABELS_SAID = ("computer", "shownFilter", "shownMode", "shownFirmware")
DAC_LABELS_TYPED = ("shownFilter", "shownMode", "shownFirmware")


def _dac_label_parts(rec: dict) -> List[List[str]]:
    """[label, value] of each of DAC_LABELS_SAID the run's own settings hold, a typed one as typed ("not entered"
    where empty)."""
    g = (rec.get("settings") or {}).get("dac") or {}
    out = []
    for k in DAC_LABELS_SAID:
        if k not in g:
            continue
        v = g.get(k)
        if k in DAC_LABELS_TYPED:
            out.append([_label("dac", k), TM.Typed(str(v)) if str(v or "").strip() else "not entered"])
        else:
            out.append([_label("dac", k), _value("dac", k, v)])
    return out


def _settings_rows(rec: dict, m: str) -> List[List[str]]:
    """The run's wiring and settings, a row each, as _settings_text says them."""
    text = _settings_text(rec, m)
    wiring, _, rest = text.partition(".  Settings: ")
    rows = [["Wiring", wiring.replace("Wiring: ", "", 1).rstrip(".")]]
    for part in _setting_parts(rec, m):
        rows.append(part)
    from . import reanalyse as RA                      # (a condition it was measured under this version no longer has)
    under = [] if plots.is_generic(rec.get("results")) else RA.measured_under(m, rec.get("settings"), rec.get("results"))
    if under:
        rows.append(["When measured", ", ".join(x.replace(" when measured", "") for x in under)])
    return rows


# a row of the settings panel (app/ui/js/panels.js): R.inp/pick(group, key, label, ...), the group a word or a name
# (`meas`: the page's own, whichever it is), the options a list in place or a list named before
_PANEL_CALL = re.compile(r"R\.(\w+)\(\s*(?:'(\w+)'|\w+),\s*'(\w+)',\s*'((?:[^'\\]|\\.)*)'(?:,\s*(\[|\w+))?")
_PANEL_LIST = re.compile(r"const (\w+) = \[")
_PANEL_OPT = re.compile(r"\{\s*v:\s*(?:'((?:[^'\\]|\\.)*)'|(-?[\d.]+|true|false)),\s*label:\s*'((?:[^'\\]|\\.)*)'")


def _js_list(js: str, at: int) -> str:
    """The text of a JavaScript list from just after its opening bracket to its closing one."""
    depth, i = 1, at
    while i < len(js) and depth:
        depth += {"[": 1, "]": -1}.get(js[i], 0)
        i += 1
    return js[at:i]


@functools.lru_cache(maxsize=1)
def _panel() -> tuple:
    """({(group, key): label}, {(group, key): {stored value: its words}}) as the settings panel shows them; a row whose
    group is the page's own (`meas`) is under ("*", key)."""
    try:
        js = (Path(__file__).resolve().parent / "ui" / "js" / "panels.js").read_text(encoding="utf-8")
    except OSError:
        return {}, {}
    lists = {m.group(1): _js_list(js, m.end()) for m in _PANEL_LIST.finditer(js)}
    labels: dict = {}
    opts: dict = {}
    for m in _PANEL_CALL.finditer(js):
        g, k, lab = m.group(2) or "*", m.group(3), m.group(4).replace("\\'", "'")
        labels.setdefault((g, k), set()).add(lab)
        if m.group(1) == "pick" and m.group(5):
            body = _js_list(js, m.end()) if m.group(5) == "[" else lists.get(m.group(5), "")
            o = opts.setdefault((g, k), {})
            for x in _PANEL_OPT.finditer(body):
                v = x.group(1) if x.group(1) is not None else {"true": "True", "false": "False"}.get(x.group(2), x.group(2))
                o.setdefault(v.replace("\\'", "'"), x.group(3).replace("\\'", "'").rstrip("…"))     # ("Custom" opens a box: "Custom")
    return labels, {gk: o for gk, o in opts.items() if o}


@functools.lru_cache(maxsize=1)
def _panel_labels() -> dict:
    """{(group, key): label}: each setting by the name the settings panel gives it, where it gives one name; a name
    that only reads beside the row before it ("to H") or that drops the words a table needs to tell it apart ("Level"
    for "Test file: level") is left to the setting's own label."""
    out = {}
    for (g, k), labs in _panel()[0].items():
        if len(labs) != 1:
            continue
        lab = next(iter(labs))
        for grp in ([g] if g != "*" else [x for x in ST.SCHEMA if k in ST.SCHEMA[x]]):
            f = (ST.SCHEMA.get(grp) or {}).get(k)
            if f is None or (grp, k) in out and g == "*":
                continue
            own = str(f.label)
            if not lab[:1].isupper() or (own.lower().endswith(lab.lower()) and own.lower() != lab.lower()):
                continue
            out[(grp, k)] = lab
    return out


def _panel_options() -> dict:
    return _panel()[1]


def _label(g: str, k: str) -> str:
    """A setting's name as the settings panel shows it (_panel_labels), else its own label."""
    return _panel_labels().get((g, k)) or ST.SCHEMA[g][k].label


def _value(g: str, k: str, v) -> str:
    """A setting's value in words: nought where its own label says what nought means ("(0: not stated)"), those words."""
    f = ST.SCHEMA[g][k]
    m = re.search(r"\(0: ([^)]+)\)", str(f.label))
    if m and isinstance(v, (int, float)) and not isinstance(v, bool) and v == 0:
        return m.group(1)
    opts = _panel_options().get((g, k)) or _panel_options().get(("*", k)) or {}
    key = (str(int(v)) if isinstance(v, float) and v == int(v) else str(v)) if v is not None else ""
    if key in opts:                                    # (the option as the settings panel names it)
        return opts[key]
    if f.choices and TM.choice_label(g, k, key) != key:
        return TM.choice_label(g, k, key)              # (the choice by the list of names' name for it)
    return _setting_words(f, v)


def _setting_parts(rec: dict, m: str) -> List[List[str]]:
    """[label, value] of each setting _settings_text names (the same settings, each by the name the settings panel gives
    it)."""
    if plots.is_generic(rec.get("results")):
        s = rec["settings"]
        groups = (["dac"] if m == "dac" else [m, "dac"]) if m in ST.DAC_ONLY else [m, "dac"] if m in ST.DAC_GROUP_READS else ["dac"]
        unused = set(ST.not_used_by(m, s, rec.get("results")))     # (as _dac_settings_text: not how the run was made)
        out = []
        for grp in groups:
            g = ST.as_route_reads(m, grp, s.get(grp) or {}, s)        # (a digital sweep's tones whatever tvf.source holds)
            only = ST.DAC_GROUP_READS.get(grp) if grp == m and m in ST.DAC_CAPABLE else None
            for k, f in (ST.SCHEMA.get(grp) or {}).items():
                if f.kind not in ("run", "analysis") or (only is not None and k not in only):
                    continue
                try:
                    if f.relevant is not None and not f.relevant(g):
                        continue
                except (KeyError, TypeError):
                    pass
                if k in g and (grp, k) not in unused:
                    out.append([_label(grp, k), _value(grp, k, g.get(k))])
        return out + _dac_label_parts(rec)
    s = rec["settings"]
    g = s.get(m, {})
    seen = dict({k: f.default for k, f in ST.SCHEMA[m].items()}, **g)      # (which apply: a group not kept, its defaults)
    keys = [k for k, f in ST.SCHEMA[m].items() if f.kind in ("run", "analysis") and (f.relevant is None or f.relevant(seen))]
    win = as_window(m, g)
    inf = {x["key"]: x for x in ST.inferred_said(m, s)}    # (what its record did not hold, as it was made: inferred)
    out = []
    for k in keys:
        if k in inf:
            out.append([_label(m, k), inf[k]["said"]])
            continue
        v = g.get(k)
        if (m, k) == ("gen", "file") and isinstance(v, str) and v.strip():
            v = _file_name(v)
        said = ""                                      # (where the gain is taken off, as the cards say beside their figures)
        if win and k == "extGain" and win[1]:
            said = " (taken off the readings referred to the device’s input; the rest are at the analyzer’s inputs)"
        elif win and k == "extGain" and g.get("extGain"):
            said = " (taken off no reading: it falls out of dBr against the left channel’s level)"
        out.append([_label(m, k), _value(m, k, v) + said])
    return out


def _setup_table(rec: dict, m: str, pg) -> dict:
    """The record of the setup, a row each: how the figures were made, the device under test, where the run came from,
    what was typed at its step, the level it was set at, the analyzer, the wiring and every setting it was read with."""
    from . import runpage as RPG
    s = rec.get("settings") or {}
    a = rec.get("analyzer") or {}
    rows = [["Figures", (rec.get("analysis") or "").rstrip(".")],
            ["Device under test", _device_words(s.get("session") or {}) or "—"]]
    if drive_line(rec.get("results") or {}):
        rows.append(["Level set", drive_line(rec["results"])])
    if a:
        from .readings import _describe_analyzer
        rows.append(["Analyzer", _describe_analyzer(a)])
    rows += _settings_rows(rec, m)
    rows = [[k, v if TM.is_typed(v) else W.minus(v)] for k, v in rows if v]      # (typed words as typed)
    return RPG.table("The record of the setup", ["Setting", "As the run was made"], rows, numeric=[], kind="setup")


def _run_pages(book, rec: dict, sec: dict, theme: str, views: List[str], band: Optional[List[str]] = None,
               entry: Optional[dict] = None, tones: Optional[dict] = None, view: Optional[dict] = None,
               head: Optional[List[str]] = None) -> None:
    """A run's pages, as its page in the window (view: app.runpage.page of the run): its title (a recipe's step: the
    step's name, its measurement and its place in its recipe run; the first run of a recipe run headed by it, `band`;
    a report of this run alone, the report's own lines above it, `head`); then, as the window's first screen: the run
    line, its flags, its note, its notices, the DAC check page's verdict and table, the cards, what was not measured,
    the checks a line each and the first graph. Then the other views, every reading and the steps, the checks'
    evidence, the DAC as the run played it, and the record of the setup. Nothing said twice; no part left empty."""
    m, r = rec["meas"], rec["results"]
    v = view or {}
    title = _run_title(rec)
    name = f"{title} · {_run_name(rec, title)}"
    fl = _Flow(book, f"{title} · {rec['id']}")
    fl.pres = v["page"].p if v.get("page") is not None else None
    fl.fig = plt.figure(figsize=(PAGE_W, PAGE_H))
    fl.y = 0.955
    width = fl.width
    if head:                                           # the report's own lines, where it is of this run alone
        fl.y = _put(fl.fig, LEFT, fl.y, _wrap(head[0], width, 15, "bold"), 15, weight="bold") + _line_h(15) - 0.024
        for h in head[1:]:
            fl.lines([h], 8, color="0.3")
        if not book.dry:
            yr = fl.y + _line_h(8) - 0.006
            fl.fig.add_artist(plt.Line2D([LEFT, RIGHT], [yr, yr], linewidth=0.6, color="0.55", transform=fl.fig.transFigure))
        fl.gap(0.02)
    if band:                                           # the recipe run this run begins: its heading, a rule under it
        fl.y = _put(fl.fig, LEFT, fl.y, _wrap(band[0], width, 11, "bold"), 11, weight="bold")
        fl.y = _put(fl.fig, LEFT, fl.y, _wrap(band[1], width, 8.5), 8.5, color=AMBER if (theme != "bw" and entry is not None and _partial(entry)) else "0.3")
        rule = fl.y + _line_h(8.5) - 0.012
        if not book.dry:
            fl.fig.add_artist(plt.Line2D([LEFT, RIGHT], [rule, rule], linewidth=0.6, color="0.55", transform=fl.fig.transFigure))
        fl.y = rule - 0.03
    fl.y = _put(fl.fig, LEFT, fl.y, _wrap(name, width, 14, "bold"), 14, weight="bold") + _line_h(14) - 0.024
    ref = _ref(rec)
    line = v.get("runLine") or W.minus(rec["created"].replace("T", " ") + " · " + str(r.get("summary") or ""))
    if ref is not None:                                # the measurement, and where the run sits in its recipe run
        place = f"step {int(ref.get('step') or 0) + 1} of “{ref.get('name') or ref.get('id')}”"
        if ref.get("pass") is not None:
            of = ((entry or {}).get("series") or {}).get("of")
            place += f", round {int(ref['pass']) + 1}" + (f" of {of}" if of else "") + (f" at {ref['level']}" if ref.get("level") else "")
        line = f"{ST.TITLES[m]} · {place} ({ref['run']}) · " + line
    fl.lines([line], 8.5, indent="")
    if _answers_text(rec):                             # what was typed at the recipe's step, kept with the run
        fl.lines(["Typed at the step: " + _answers_text(rec)], 8.5)
    if _origin_words(rec):                             # measured in another project: which, and its number there
        fl.lines(["Imported from " + _origin_words(rec) + " (measured there)"], 8.5)
    heads = [x["text"] for x in v.get("notices") or []]
    for f in v.get("flags") or []:
        if any(h.startswith(f["text"]) for h in heads):
            continue                                   # (a flag is the head of its notice: the notice says it whole)
        fl.lines([f"{f['mark']} {f['text']}"], 8.5, color=(plots.THEMES["light"]["fail"] if f.get("level") == "bad" else AMBER) if theme != "bw" else "0",
                 indent="  ")
    if sec["notes"] and rec.get("note"):
        fl.lines(["Note: " + str(rec["note"])], 8.5, style="italic")
    notes = rec.get("annotations") if sec["notes"] else None
    fl.gap(0.006)

    def notices():
        for x in v.get("notices") or []:
            fl.lines([f"{x['mark']} {x['text']}"], 8.3, color=(plots.THEMES["light"]["fail"] if x.get("level") == "bad" else AMBER) if theme != "bw" else "0",
                     indent="    ")
        if v.get("notices"):
            fl.gap(0.006)
    if not v.get("summary"):
        notices()
    if sec["checks"] and v.get("summary"):             # (the DAC check page: its verdict and table first, as the window's)
        fl.table(v["summary"], theme)
    if v.get("pageNote"):
        fl.lines([v["pageNote"]], 8, color="0.3")
    if sec["readings"] and (v.get("cards") or {}).get("rows"):
        fl.table(v["cards"], theme)
    if v.get("summary"):                               # (and its other notices after the cards, as the window's)
        notices()
    if sec["readings"] and v.get("missing"):
        fl.lines(v["missing"], 8)
        fl.gap(0.006)
    if sec["checks"] and not v.get("summary") and v.get("checksLine"):
        fl.lines([v["checksLine"]], 8.5, weight="bold", keep=2)
        fl.lines(v.get("checks") or [], 7.8, indent="      ")
        fl.gap(0.008)
    drawn = list(tones["draw"]) if tones else []
    first = drawn[0] if drawn else None                # the tone every graph of the run is drawn at (one per tone: more)
    more = [(vw, first) for vw in views[1:]] if sec["graph"] else []
    if sec["graph"] and len(drawn) > 1:                # every tone: the first view again at each of the others
        more = [(views[0], d) for d in drawn[1:]] + more
    said = v["page"].w.shown if v.get("page") is not None else None
    if sec["graph"]:
        h = min(0.33, max(0.22, fl.y - BOTTOM - 0.08))
        fl.graph(rec, views[0], theme, notes, first, h, said)
        if tones and tones.get("others") and not sec["readings"]:      # (the other tones' figures: All results has them)
            fl.lines(["The other tones, not drawn:"] + tones["others"], 7.8)
    for vw, st in more:                                # the other views, two to a page
        fl.graph(rec, vw, theme, notes, st, 0.34, said)
    # the section "The full record" adds the full record's tables and the confirmed checks' evidence to the run's pages,
    # whatever else is chosen; "readings" and "checks" give the rest of them
    full = bool(sec.get("record"))
    every = [t for t in v.get("every") or [] if (full and t.get("full")) or (sec["readings"] and not t.get("full"))]
    left = sec["readings"] and not full and [t for t in v.get("every") or [] if t.get("full")]
    left_ev = sec["checks"] and not full and [t for t in v.get("evidence") or [] if t.get("full")]
    if every or left or left_ev:
        fl.heading("All results")
        for t in every:
            if t.get("group") and t.get("group") != "All results" and t is not every[0]:
                fl.heading(t["group"], 10)
            fl.table(t, theme)
        if left or left_ev:                            # (said only where something was left out)
            n = v.get("readings") or 0
            what = " and ".join(x for x in ((f"its {n} reading{'' if n == 1 else 's'} procedure by procedure" if left else ""),
                                             ("the evidence of its confirmed checks" if left_ev else "")) if x)
            fl.lines([f"The run's full record, {what}, is not in this report: it is in the run's CSV (a report made with its "
                      "CSV writes the CSV beside it), and a report made with the section “The full record” gives it here."],
                     8, color="0.3")
            fl.gap(0.006)
    evidence = [t for t in v.get("evidence") or [] if (full and t.get("full")) or (sec["checks"] and not t.get("full"))]
    if evidence:
        fl.heading("The checks' evidence")
        for t in evidence:
            fl.table(t, theme)
    if v.get("played"):
        fl.heading(v["played"]["title"])
        fl.table(dict(v["played"], title=""), theme)
    if sec["settings"]:
        fl.heading("The record of the setup")
        fl.table(dict(_setup_table(rec, m, v.get("page")), title=""), theme)
    fl.save()
    if sec["harmonics"]:
        _harmonics_page(book, rec, theme, f"{title} · {rec['id']}")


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


def _side_by_side_pages(book, m: str, recs: List[dict], pages_of: Optional[dict] = None) -> None:
    """The newest runs of one measurement (three at most) side by side: every reading, a column a channel a run, and
    what changed from the first to the last of them (two runs) or the spread (three). As the window's own table, each
    name and cell in the page's words (compare.shown_table, the newest run's page's). Each cell and name is wrapped to
    its column as drawn, so nothing overprints its neighbour or runs off the page."""
    from . import compare as CP
    shown = recs[-3:]
    if len(shown) < 2:
        return
    pv = (pages_of or {}).get(shown[-1]["id"]) or {}
    t = CP.shown_table(CP.table(m, shown), pv["page"].w if pv.get("page") is not None else None)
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
        name = _wrap(row.get("shown") or row["reading"], name_w - gap, 7)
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
    pending = None
    while first or k < len(rows):
        fig = plt.figure(figsize=(PAGE_W, PAGE_H))
        fig.text(x0, 0.95, f"{ST.TITLES[m]}: {n} runs side by side" + ("" if first else " (continued)"), fontsize=14, weight="bold")
        y = _put(fig, x0, 0.928, intro, 8.5) + _line_h(8.5) - 0.033
        fig.text(x0, y, "Result", fontsize=7.5, weight="bold")
        for col, lines in head_cells:
            _put(fig, edges[col] - 0.004, y, lines, 6.5, _line_h(6.5), weight="bold", ha="right")
        y -= _line_h(6.5) * (head_n - 1)
        first = False
        top = k
        while k < len(rows):
            name, cells, lines_n = pending if pending is not None else lay(rows[k])
            pending = None
            h = pitch + extra * (lines_n - 1)
            if y - h < BOTTOM and k > top:
                pending = (name, cells, lines_n)
                break
            fits = max(1, int((y - pitch - BOTTOM) / extra) + 1)        # (a row taller than the page: what fits, the rest next)
            take = min(lines_n, fits)
            y -= pitch
            _put(fig, x0, y, name[:take], 7, extra)
            for col, lines, weight in cells:
                _put(fig, edges[col] - 0.004, y, lines[:take], size, extra, ha="right", weight=weight)
            y -= extra * (take - 1)
            if take < lines_n:                         # (it goes on, marked, at the top of the next page: always shorter than it was)
                mark = ["(continued)"] if take > 1 else []
                pending = (mark + name[take:], [(c, ls[take:], wt) for c, ls, wt in cells], lines_n - take + len(mark))
                break
            k += 1
        book.save(fig)


def _together_page(book, m: str, recs: List[dict], theme: str, pages_of: Optional[dict] = None) -> None:
    """The report's runs of one measurement on one chart: the newest drawn as itself, up to four before it laid on it."""
    shown = recs[-5:]
    main, earlier = shown[-1], shown[:-1][::-1]
    fig = plt.figure(figsize=(PAGE_W, PAGE_H))
    fig.text(0.08, 0.95, f"{ST.TITLES[m]}: {len(recs)} runs together", fontsize=14, weight="bold")

    from . import reanalyse as RA

    def under(r) -> str:                               # (a condition a run was measured under that this version no longer has)
        return "".join(" · " + w for w in RA.measured_under(m, r.get("settings"), r.get("results")))

    def lab(r) -> str:
        return _run_label(r) + under(r)

    def say(drawn, left):
        """The sentence over the graph: only the runs drawn are said to be laid on it, each cut at the graph's edges
        said to be (the dry pass draws nothing, and names them all, the room the sentence takes)."""
        line = f"Drawn as itself: {lab(main)}." + (" Laid on it: " + ", ".join(drawn) + "." if drawn else "")
        line += (" Not laid on it: " + "; ".join(f"{lab} ({why})" for lab, why in left) + "." if left else "")
        return _wrap(line + (f" The newest five of {len(recs)}." if len(recs) > 5 else ""), RIGHT - LEFT, 8.5)
    if book.dry:
        _put(fig, 0.08, 0.925, say([lab(r) for r in earlier], []), 8.5)
    else:
        ax = fig.add_axes([0.1, 0.47, 0.85, 0.40])
        drawn, left = [], []
        try:
            view = plots.default_view(m, main["settings"])
            plots.draw(ax, m, main["results"], plots.with_look(m, main["settings"], main.get("_look")), view, theme, channels=main.get("_channels"))
            # (each drawn with the external gain of its own run, never the newest's: its levels were read through its own)
            done = plots.draw_overlays(ax, m, [(_run_name(r) + under(r), r["results"], ((r.get("settings") or {}).get(m) or {}).get("extGain"))
                                               for r in earlier], main["settings"], view, theme, main=main["results"])
            plots.window_axes([ax])                    # each declared axis ticked as the window ticks its kind
            for r, (_, ok, why) in zip(earlier, done):
                (drawn.append(lab(r) + (f" ({why})" if why else "")) if ok else left.append((lab(r), why)))
            if ax.get_legend_handles_labels()[1]:
                ax.legend(loc="best", fontsize=7, frameon=False)
            title = ax.get_title(loc="left")
            if title:
                ax.set_title("\n".join(_wrap(title, 0.85 - BRAND_W, TITLE_SIZE)), fontsize=TITLE_SIZE, loc="left", color=ax.title.get_color())
        except Exception as e:                         # noqa: BLE001
            ax.clear()
            ax.set_axis_off()
            ax.text(0.5, 0.5, f"These runs can't be drawn together ({type(e).__name__})", ha="center", va="center", fontsize=9, transform=ax.transAxes)
            drawn, left = [], []
        lines = say(drawn, left)
        _put(fig, 0.08, 0.925, lines, 8.5)
        drop = max(0, len(lines) - 2) * _line_h(8.5)    # a longer sentence (runs left out, and why) takes the graph's top
        ax.set_position([0.1, 0.47, 0.85, 0.40 - drop])
        plots.brand(fig, theme, x=0.95, y=0.874 - drop, anchor="right", size=7.0)
    y = 0.42
    cols = (0.08, 0.34, 0.52)

    def head(f, yy):
        for x, hd in zip(cols, ("Run", "Measured", "Result")):
            f.text(x, yy, hd, fontsize=9, weight="bold")
    head(fig, y)
    pitch, extra = 0.02, _line_h(8.5)
    for rec in recs[::-1]:                             # every one the heading counts: the list goes on over the page
        v = rec.get("verdict")
        a = _wrap(lab(rec), cols[1] - cols[0] - 0.01, 8.5)
        said = ((pages_of or {}).get(rec["id"]) or {}).get("headline") or W.minus(str(rec["results"].get("summary", "")))
        c = _wrap(said + (" · Not judged" if v is None and rec.get("_notJudged") else "" if v is None else
                          (" · PASS" if v["pass"] else " · FAIL") + _part_words(v)), RIGHT - cols[2], 8.5)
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
