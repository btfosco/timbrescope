"""Reports: CSV (one file per run, every reading and graph point) and PDF, written to the session's reports folder.
The PDF is built from sections: a cover (the session, the analyzer), a summary of the runs and their verdicts, the
results graded against their limits, a contents page, a page per run (its graph, readings, checks, settings and note,
each optional; readings that don't fit continue on a page of their own; further views of the run two to a page; a
harmonics chart and table), the runs of a measurement together on one chart, and the project's log; in colour or black
and white. Pages are numbered; the contents page gets its numbers from a first pass that lays the report out without
drawing it."""
from __future__ import annotations

import math
import re
import textwrap
import datetime as _dt
from pathlib import Path
from typing import List, Optional

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt                                            # noqa: E402
from matplotlib.backends.backend_pdf import PdfPages                       # noqa: E402

from . import APP_VERSION                                                  # noqa: E402
from . import plots                                                        # noqa: E402
from . import settings as ST                                               # noqa: E402
from .controller import ApiError                                           # noqa: E402
from .readings import analyzer_line as _analyzer_line, drive_line, readings_rows, write_csv   # noqa: E402,F401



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


def _text_page(book, lines, title):
    """Lines of text (None: a gap; "**": bold; a pair: the second at the right margin), continuing on further pages
    as needed."""
    fig, y = None, 0.0
    for ln in list(lines) + ["\x00end"]:
        if fig is None or y < 0.06 or ln == "\x00end":
            if fig is not None:
                book.save(fig)
            if ln == "\x00end":
                break
            fig = plt.figure(figsize=(8.27, 11.69))
            fig.text(0.08, 0.94, title, fontsize=16, weight="bold")
            title = title if title.endswith("(continued)") else title + " (continued)"
            y = 0.90
        if ln is None:
            y -= 0.012
            continue
        if isinstance(ln, tuple):
            fig.text(0.08, y, str(ln[0])[:92], fontsize=9.5)
            fig.text(0.92, y, str(ln[1]), fontsize=9.5, ha="right")
            y -= 0.022
            continue
        bold = ln.startswith("**")
        for part in textwrap.wrap(ln.strip("*"), 98, subsequent_indent="      ") or [""]:
            fig.text(0.08, y, part, fontsize=9.5, weight="bold" if bold else "normal")
            y -= 0.022


SECTIONS = ("cover", "summary", "grades", "contents", "graph", "harmonics", "readings", "checks", "settings", "notes", "combined", "log")
DEFAULT_SECTIONS = {k: k not in ("log", "contents", "harmonics", "combined") for k in SECTIONS}
SCOPES = ("shown", "latest", "all")
MARGIN_DB = 3.0                 # a result that passes by less than this is marginal
RATIO = ("fr", "wave", "pop", "wf")   # limits that are a tolerance, a percentage or a voltage: compared as a ratio
UNITS = {"thd": "dB", "fr": "dB", "noise": "dBV", "tvf": "dB", "tvl": "dB", "imd": "dB", "xtalk": "dB", "wave": "%", "pop": "V", "wf": "%"}


DB_OF_DB = ("fr",)              # a limit that is itself in dB (a +/- tolerance): the room is the difference, not a ratio of ratios


def grade(meas: str, verdict: Optional[dict], margin_db: float = MARGIN_DB) -> Optional[dict]:
    """A verdict graded: pass, marginal (passes, but by less than the margin) or fail, from the verdict's own pass
    (which counts the limits on readings and the limit curve too), and by how much: dB of room against the page's
    own limit (the worse channel; a percentage or a voltage compared with its limit as a ratio; a +/- dB tolerance as
    the dB left), None where the page has no own limit. Rules and curves that failed are listed."""
    if not verdict:
        return None
    unit = UNITS.get(meas, "dB")
    failed = [x.get("reading") or x.get("metric") or "a reading" for x in (verdict.get("more") or []) if x.get("ok") is False]
    curve = verdict.get("curve")
    if curve is not None and not curve.get("pass"):
        failed.append("the limit curve")
    by = None
    lim = verdict.get("limit")
    if verdict.get("values") and lim is not None:
        lim = float(lim)
        worst = max(float(v) for v in verdict["values"].values())
        if meas in DB_OF_DB:
            by = lim - worst                              # dB of tolerance left (not 20 log of a ratio of dBs)
        elif meas in RATIO:
            by = 200.0 if worst <= 0 else (-200.0 if lim <= 0 else 20 * math.log10(lim / worst))
        else:
            by = lim - worst
        by = max(-200.0, min(200.0, by))
    passed = bool(verdict["pass"]) if "pass" in verdict else (by is None or by >= 0)
    grade_ = "fail" if not passed else "marginal" if (by is not None and by < margin_db) else "pass"
    return {"grade": grade_, "byDb": None if by is None else round(by, 2), "metric": verdict.get("metric"),
            "limit": lim, "unit": unit, "values": dict(verdict.get("values") or {}), "failed": failed,
            "more": sum(1 for x in (verdict.get("more") or []) if x.get("ok") is not None),
            "morePassed": sum(1 for x in (verdict.get("more") or []) if x.get("ok"))}


def _pick(ctl, run_ids, scope) -> List[str]:
    """The runs a report covers: as listed, or those on show, the latest of each measurement, or every run."""
    if run_ids:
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


def _run_name(rec: dict) -> str:
    """A run as a report names it: its id, with its own name, its load and its place in a nested sweep, if any."""
    bits = [rec["id"]]
    if rec.get("name"):
        bits.append("“" + str(rec["name"]) + "”")
    if rec.get("load"):
        bits.append(f"{rec['load']:g} Ω")
    if rec.get("nest"):
        bits.append(str(rec["nest"].get("label", "")))
    return " · ".join(b for b in bits if b)


def make_report(ctl, fmt: str = "both", run_ids: Optional[List[str]] = None, scope: Optional[str] = None,
                sections: Optional[dict] = None, theme: str = "light", title: Optional[str] = None, views=None,
                margin_db: Optional[float] = None) -> dict:
    if fmt not in ("pdf", "csv", "both"):
        raise ApiError(400, "bad_format", "format is pdf, csv or both")
    if scope is not None and scope not in SCOPES:
        raise ApiError(400, "bad_scope", "scope is shown, latest or all")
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
    with ctl.lock:
        ctl._need_project("make a report")
        ids = _pick(ctl, run_ids, scope or "shown")
        if not ids:
            raise ApiError(409, "nothing_to_report", "No runs to report: run a measurement first.")
        recs = []
        for rid in ids:
            try:
                recs.append(ctl.session.run_record(rid))
            except KeyError:
                raise ApiError(404, "no_such_run", f"No run {rid}.")
        run_views = {rec["id"]: _views_for(rec["meas"], rec["settings"], views) for rec in recs}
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
            write_csv(p, rec["meas"], rec)
            files.append(str(p))
    if fmt in ("pdf", "both"):
        p = out_dir / "report.pdf"
        job = {"recs": recs, "sec": sec, "theme": theme, "title": title, "session": session, "analyzer": analyzer_line,
               "log": log, "views": run_views, "grades": grades, "margin": margin}
        toc = _write(_Book(None, True), job, None) if sec["contents"] else []      # a first pass for the page numbers
        with PdfPages(p) as pdf:
            book = _Book(pdf, False)
            _write(book, job, toc)
            pages = book.pages
        files.append(str(p))
    with ctl.lock:
        ctl.session.log("report", f"Report: {', '.join(Path(f).name for f in files)}", dir=str(out_dir))
    return {"dir": str(out_dir), "files": files, "runs": [r["id"] for r in recs], "pages": pages, "grades": grades,
            "views": run_views}


def _grade_line(g: dict) -> str:
    word = {"pass": "PASS", "marginal": "MARGINAL", "fail": "FAIL"}[g["grade"]]
    if g.get("limit") is None or not g.get("values"):
        own = f"{g['metric']}: {g.get('morePassed', 0)} of {g.get('more', 0)} pass"
        by = ""
    else:
        vals = " / ".join(f"{c} {v:.4g}" for c, v in sorted(g["values"].items()))
        own = f"{g['metric']} {vals} {g['unit']}, limit {g['limit']:g} {g['unit']}"
        by = f"by {abs(g['byDb']):.1f} dB" if g.get("byDb") is not None and abs(g["byDb"]) < 200 else ""
    more = ("  (failed: " + ", ".join(g["failed"]) + ")") if g.get("failed") else ""
    return (f"{g['runId']}  {ST.TITLES[g['measurement']]}  ·  {own}  ·  {word} {('passes ' + by) if g['grade'] == 'marginal' else by}").rstrip() + more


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
    if sec["summary"]:
        passed = sum(1 for r in recs if r.get("verdict") and r["verdict"]["pass"])
        failed = sum(1 for r in recs if r.get("verdict") and not r["verdict"]["pass"])
        lines.append(f"**Runs: {len(recs)}" + (f" · {passed} pass, {failed} fail" if passed or failed else ""))
        for rec in recs:
            v = rec.get("verdict")
            verdict = "" if v is None else ("  PASS" if v["pass"] else "  FAIL") + (f" ({v['metric']} limit {v['limit']:g})" if v.get("limit") is not None else f" ({v['metric']})")
            lines.append(f"{_run_name(rec)}  {ST.TITLES[rec['meas']]}  {rec['created'].replace('T', ' ')}  ·  {rec['results'].get('summary', '')}{verdict}"
                         + ("".join("  ⚠ " + f["text"] for f in rec["flags"][:2]) if rec.get("flags") else ""))
        lines.append(None)
    if sec["grades"] and job["grades"]:
        gs = job["grades"]
        tally = {k: sum(1 for g in gs if g["grade"] == k) for k in ("pass", "marginal", "fail")}
        lines.append(f"**Against the limits: {tally['pass']} pass, {tally['marginal']} marginal, {tally['fail']} fail"
                     f"  (marginal: passes by less than {job['margin']:g} dB)")
        lines += [_grade_line(g) for g in sorted(gs, key=lambda g: (g["grade"] != "fail", g["byDb"] if g["byDb"] is not None else 999))]   # the worst first
    if lines:
        toc.append(("Summary" if sec["summary"] or sec["grades"] else "Cover", book.pages + 1))
        _text_page(book, lines, title)
    per_run = any(sec[k] for k in ("graph", "harmonics", "readings", "checks", "settings", "notes"))
    groups = {}
    for rec in recs:
        groups.setdefault(rec["meas"], []).append(rec)
    together = [(m, rs) for m, rs in groups.items() if len(rs) > 1] if sec["combined"] else []
    if sec["contents"]:
        n = (len(recs) if per_run else 0) + len(together) + (1 if sec["log"] and job["log"] else 0) + len(toc)
        if toc_in is None:
            _text_page(book, ["."] * n, "Contents")                 # the first pass: as many lines, to count its pages
        else:
            _text_page(book, [(what, str(page)) for what, page in toc_in], "Contents")
    for rec in recs:
        if per_run:
            toc.append((f"{ST.TITLES[rec['meas']]}  ·  {_run_name(rec)}", book.pages + 1))
            _run_pages(book, rec, sec, theme, job["views"][rec["id"]])
    for m, rs in together:
        toc.append((f"{ST.TITLES[m]}: {len(rs)} runs together", book.pages + 1))
        _together_page(book, m, rs, theme)
        _side_by_side_pages(book, m, rs)              # the newest of them as a table, reading by reading, with what changed
    if sec["log"] and job["log"]:
        toc.append(("Project log", book.pages + 1))
        _text_page(book, [f"{e.get('at', '').replace('T', ' ')[:16]}  {e.get('kind', '')}: {e.get('text', '')}" for e in job["log"]],
                   "Project log")
    return toc


def _graph(book, fig, box, m, r, s, view, theme, notes) -> None:
    """One view of a run in a box of the page; a view with nothing to draw says so rather than stopping the report."""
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


def _run_pages(book, rec: dict, sec: dict, theme: str, views: List[str]) -> None:
    """A run's pages: its title, then whichever of graph, readings, checks, settings and note were chosen; further
    views two to a page; its harmonics as a chart and a table; readings that didn't fit."""
    m, r, s = rec["meas"], rec["results"], rec["settings"]
    fig = plt.figure(figsize=(8.27, 11.69))
    fig.text(0.08, 0.95, f"{ST.TITLES[m]}  ·  {_run_name(rec)}", fontsize=14, weight="bold")
    v = rec.get("verdict")
    sub = rec["created"].replace("T", " ") + "  ·  " + r.get("summary", "")
    if v is not None:
        sub += "  ·  " + ("PASS" if v["pass"] else "FAIL") + (f" ({v['metric']} ≤ {v['limit']:g})" if v.get("limit") is not None else f" ({v['metric']})")
    fig.text(0.08, 0.925, sub, fontsize=9)
    y = 0.905
    if drive_line(r):
        fig.text(0.08, y, drive_line(r)[:150], fontsize=8)
        y -= 0.018
    if sec["notes"] and rec.get("note"):
        for part in textwrap.wrap("Note: " + str(rec["note"]), 120)[:4]:
            fig.text(0.08, y, part, fontsize=8.5, style="italic")
            y -= 0.016
    notes = rec.get("annotations") if sec["notes"] else None
    if sec["graph"]:
        _graph(book, fig, [0.1, y - 0.37, 0.85, 0.33], m, r, s, views[0], theme, notes)
        y -= 0.42
    rest = []
    if sec["readings"]:
        rows = readings_rows(m, r)
        fit = max(4, int((y - 0.2) / 0.019))
        y -= 0.01
        fig.text(0.08, y, "Reading", fontsize=9, weight="bold")
        fig.text(0.55, y, "L", fontsize=9, weight="bold")
        fig.text(0.75, y, "R", fontsize=9, weight="bold")
        for row in rows[:fit]:
            y -= 0.019
            fig.text(0.08, y, row[0], fontsize=8.5)
            fig.text(0.55, y, row[1], fontsize=8.5)
            fig.text(0.75, y, row[2], fontsize=8.5)
        rest = rows[fit:]
    if sec["checks"]:
        y -= 0.03
        for chk in r.get("checks", [])[:3]:
            fig.text(0.08, y, ("✓ " if chk["level"] == "ok" else "! ") + chk["text"][:120], fontsize=8)
            y -= 0.018
    if sec["settings"]:
        g = s.get(m, {})
        keys = [k for k, f in ST.SCHEMA[m].items() if f.kind in ("run", "analysis") and (f.relevant is None or f.relevant(g))]
        setting = ", ".join(f"{ST.SCHEMA[m][k].label}: {g.get(k)}" for k in keys)
        w = ST.wiring(s["path"])
        foot = textwrap.wrap(f"Wiring: outputs {w['out']}, inputs {w['in']}, channels {w['channels']}.  Settings: " + setting[:900], 138)
        y = max(y - 0.01, 0.05 + 0.013 * len(foot))
        for part in foot:
            fig.text(0.08, y, part, fontsize=7)
            y -= 0.013
    book.save(fig)
    name = f"{ST.TITLES[m]}  ·  {rec['id']}"
    more = views[1:] if sec["graph"] else []
    for k in range(0, len(more), 2):                   # further views of the run, two to a page
        fig = plt.figure(figsize=(8.27, 11.69))
        fig.text(0.08, 0.95, name + ": more views", fontsize=14, weight="bold")
        for j, view in enumerate(more[k:k + 2]):
            _graph(book, fig, [0.1, 0.53 - 0.44 * j, 0.85, 0.36], m, r, s, view, theme, notes)
        book.save(fig)
    if sec["harmonics"]:
        _harmonics_page(book, rec, theme, name)
    if rest:                                           # readings that didn't fit: on a page of their own
        _text_page(book, [f"{a}    L {b}    R {c}" for a, b, c in rest], name + ": more readings")


def _harmonics_page(book, rec: dict, theme: str, name: str) -> None:
    """A run's harmonics (Level & distortion, the generator page): bars against the tone, and the table under them."""
    ch = rec["results"].get("channels") or {}
    hl, hr = (ch.get("L") or {}).get("harmonics") or [], (ch.get("R") or {}).get("harmonics") or []
    orders = sorted({h["n"] for h in hl + hr})
    if not orders:
        return
    by = {c: {h["n"]: h for h in hs} for c, hs in (("L", hl), ("R", hr))}
    fig = plt.figure(figsize=(8.27, 11.69))
    fig.text(0.08, 0.95, name + ": harmonics", fontsize=14, weight="bold")
    if not book.dry:
        t = plots.THEMES.get(theme, plots.THEMES["light"])
        ax = fig.add_axes([0.1, 0.62, 0.85, 0.28])
        vals = [by[c].get(n, {}).get("dbc") for c in "LR" for n in orders]
        low = min([v for v in vals if v is not None] or [-120.0])
        base = 10 * math.floor((low - 6) / 10)
        for k, c in enumerate("LR"):
            xs = [i + (k - 0.5) * 0.38 for i, n in enumerate(orders) if by[c].get(n, {}).get("dbc") is not None]
            hs = [by[c][n]["dbc"] - base for n in orders if by[c].get(n, {}).get("dbc") is not None]
            if xs:
                ax.bar(xs, hs, width=0.36, bottom=base, color=t.get(c, "0.3" if c == "L" else "0.6"), label="IN " + c,
                       hatch="//" if theme == "bw" and c == "R" else None, edgecolor=t.get("text", "black") if theme == "bw" else None, linewidth=0.4)
        ax.set_xticks(range(len(orders)))
        ax.set_xticklabels([f"H{n}" for n in orders], fontsize=7)
        ax.set_ylabel("dBc", fontsize=8)
        ax.set_ylim(base, max(0.0, max([v for v in vals if v is not None] or [0.0]) + 6))
        ax.tick_params(labelsize=7)
        ax.grid(True, axis="y", linewidth=0.3, alpha=0.5)
        if ax.get_legend_handles_labels()[1]:
            ax.legend(fontsize=7, frameon=False, loc="upper right")
        ax.set_title("Harmonics against the tone; a bar missing: under the noise", fontsize=8, loc="left")
    y = 0.57
    cols = (0.08, 0.17, 0.30, 0.42, 0.54, 0.66, 0.78, 0.88)
    for x, hd in zip(cols, ("Harmonic", "Hz", "L dBc", "L dBV", "L phase", "R dBc", "R dBV", "R phase")):
        fig.text(x, y, hd, fontsize=8.5, weight="bold")

    def cell(h, k, fmt):
        v = (h or {}).get(k)
        return "—" if v is None or (k == "dbv" and (h or {}).get("dbc") is None) else fmt.format(v)
    for n in orders[:26]:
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
    what changed from the first to the last of them (two runs) or the spread (three). As the window's own table."""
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

    def fit(cell) -> str:                                  # three runs across: a cell keeps its figure and drops what is in brackets
        cell = str(cell or "—")
        return re.sub(r"\s*\(.*\)$", "", cell) if n > 2 and len(cell) > 13 else cell
    cw = (x1 - x0 - name_w) / (2 * n + 2 * wide)
    edges, x = [], x0 + name_w                             # each column's right edge, in order: L runs, L change, R runs, R change
    for _ in "LR":
        for i in range(n + 1):
            x += cw * (wide if i == n else 1.0)
            edges.append(x)
    per_page = 58
    for start in range(0, max(len(rows), 1), per_page):
        fig = plt.figure(figsize=(8.27, 11.69))
        fig.text(x0, 0.95, f"{ST.TITLES[m]}: {n} runs side by side" + (" (continued)" if start else ""), fontsize=14, weight="bold")
        fig.text(x0, 0.928, "Left to right: " + ", ".join(r["id"] if str(r["label"]).startswith(r["id"]) else f"{r['label']} ({r['id']})" for r in t["runs"])
                 + (". The last columns: the second less the first." if n == 2 else ". The last columns: the most less the least."), fontsize=8.5, wrap=True)
        y = 0.895
        fig.text(x0, y, "Reading", fontsize=7.5, weight="bold")
        for ci, chan in enumerate("LR"):
            for i, r in enumerate(t["runs"]):
                fig.text(edges[ci * (n + 1) + i] - 0.004, y, f"{chan} · {r['label'] if len(str(r['label'])) <= 12 else r['id']}", fontsize=6.5, weight="bold", ha="right")
            fig.text(edges[ci * (n + 1) + n] - 0.004, y, f"{chan} · {what}", fontsize=6.5, weight="bold", ha="right")
        for row in rows[start:start + per_page]:
            y -= 0.0148
            fig.text(x0, y, row["reading"][:44], fontsize=7)
            for ci, chan in enumerate("LR"):
                for i, cell in enumerate(row[chan]):
                    fig.text(edges[ci * (n + 1) + i] - 0.004, y, fit(cell)[:20], fontsize=size, ha="right")
                fig.text(edges[ci * (n + 1) + n] - 0.004, y, fit(row["delta" + chan])[:26], fontsize=size, ha="right", weight="bold")
        book.save(fig)


def _together_page(book, m: str, recs: List[dict], theme: str) -> None:
    """The report's runs of one measurement on one chart: the newest drawn as itself, up to four before it laid on it."""
    shown = recs[-5:]
    main, earlier = shown[-1], shown[:-1][::-1]
    fig = plt.figure(figsize=(8.27, 11.69))
    fig.text(0.08, 0.95, f"{ST.TITLES[m]}: {len(recs)} runs together", fontsize=14, weight="bold")
    fig.text(0.08, 0.925, f"Drawn as itself: {_run_name(main)}. Laid on it: " + ", ".join(_run_name(r) for r in earlier)
             + (f". The newest five of {len(recs)}." if len(recs) > 5 else "."), fontsize=8.5, wrap=True)
    if not book.dry:
        ax = fig.add_axes([0.1, 0.47, 0.85, 0.42])
        plots.brand(fig, theme, x=0.95, y=0.894, anchor="right", size=7.0)
        try:
            view = plots.default_view(m, main["settings"])
            plots.draw(ax, m, main["results"], main["settings"], view, theme)
            plots.draw_overlays(ax, m, [(_run_name(r), r["results"]) for r in earlier], main["settings"], view, theme)
            if ax.get_legend_handles_labels()[1]:
                ax.legend(loc="best", fontsize=7, frameon=False)
        except Exception as e:                         # noqa: BLE001
            ax.clear()
            ax.set_axis_off()
            ax.text(0.5, 0.5, f"These runs can't be drawn together ({type(e).__name__})", ha="center", va="center", fontsize=9, transform=ax.transAxes)
    y = 0.42
    fig.text(0.08, y, "Run", fontsize=9, weight="bold")
    fig.text(0.34, y, "Measured", fontsize=9, weight="bold")
    fig.text(0.52, y, "Result", fontsize=9, weight="bold")
    for rec in recs[-18:][::-1]:
        y -= 0.02
        v = rec.get("verdict")
        fig.text(0.08, y, _run_name(rec)[:34], fontsize=8.5)
        fig.text(0.34, y, rec["created"].replace("T", " ")[:16], fontsize=8.5)
        fig.text(0.52, y, (rec["results"].get("summary", "") + ("" if v is None else "  PASS" if v["pass"] else "  FAIL"))[:70], fontsize=8.5)
    book.save(fig)
