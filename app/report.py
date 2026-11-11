"""Reports: CSV (one file per run, every reading and graph point) and PDF, written to the session's reports folder.
The PDF is built from sections: a cover (the session, the analyzer), a summary of the runs and their verdicts, a page
per run (its graph, readings, checks, settings and note, each optional; readings that don't fit continue on a page of
their own), and the project's log; in colour or black and white."""
from __future__ import annotations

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



def _text_page(pdf, lines, title):
    """Lines of text (None: a gap; "**": bold), continuing on further pages as needed."""
    fig, y = None, 0.0
    for ln in list(lines) + ["\x00end"]:
        if fig is None or y < 0.06 or ln == "\x00end":
            if fig is not None:
                pdf.savefig(fig)
                plt.close(fig)
            if ln == "\x00end":
                break
            fig = plt.figure(figsize=(8.27, 11.69))
            fig.text(0.08, 0.94, title, fontsize=16, weight="bold")
            title = title if title.endswith("(continued)") else title + " (continued)"
            y = 0.90
        if ln is None:
            y -= 0.012
            continue
        bold = ln.startswith("**")
        for part in textwrap.wrap(ln.strip("*"), 98, subsequent_indent="      ") or [""]:
            fig.text(0.08, y, part, fontsize=9.5, weight="bold" if bold else "normal")
            y -= 0.022


SECTIONS = ("cover", "summary", "graph", "readings", "checks", "settings", "notes", "log")
DEFAULT_SECTIONS = {k: k != "log" for k in SECTIONS}
SCOPES = ("shown", "latest", "all")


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


def make_report(ctl, fmt: str = "both", run_ids: Optional[List[str]] = None, scope: Optional[str] = None,
                sections: Optional[dict] = None, theme: str = "light", title: Optional[str] = None) -> dict:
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
        session = dict(ctl.settings["session"])
        analyzer_line = _analyzer_line(recs, ctl)
        log = list(ctl.session.data.get("log", []))[-120:]
        base = ctl.session.reports_dir() / _dt.datetime.now().strftime("%Y-%m-%d_%H%M%S")
        out_dir, k = base, 2
        while out_dir.exists():                        # two reports in the same second: never write over the first
            out_dir, k = base.with_name(f"{base.name}-{k}"), k + 1
        out_dir.mkdir(parents=True)
    files = []
    if fmt in ("csv", "both"):
        for rec in recs:
            p = out_dir / f"{rec['id']}_{rec['meas']}.csv"
            write_csv(p, rec["meas"], rec)
            files.append(str(p))
    if fmt in ("pdf", "both"):
        p = out_dir / "report.pdf"
        with PdfPages(p) as pdf:
            lines = []
            if sec["cover"]:
                lines += [f"**Session: {session.get('name', '')}",
                          "Device under test: " + ("none (loopback check)" if session.get("dut") == "none" else
                                                   ", ".join(x for x in (session.get("device"), session.get("model"), session.get("serial"), session.get("tubes")) if x)),
                          f"Operator: {session.get('operator') or '—'}", f"Notes: {session.get('notes') or '—'}", None,
                          analyzer_line,
                          f"Report made {_dt.datetime.now().strftime('%d %b %Y %H:%M')} by mac-qa403 {APP_VERSION}", None]
            if sec["summary"]:
                passed = sum(1 for r in recs if r.get("verdict") and r["verdict"]["pass"])
                failed = sum(1 for r in recs if r.get("verdict") and not r["verdict"]["pass"])
                lines.append(f"**Runs: {len(recs)}" + (f" · {passed} pass, {failed} fail" if passed or failed else ""))
                for rec in recs:
                    v = rec.get("verdict")
                    verdict = "" if v is None else ("  PASS" if v["pass"] else "  FAIL") + f" ({v['metric']} limit {v['limit']:g})"
                    lines.append(f"{rec['id']}  {ST.TITLES[rec['meas']]}  {rec['created'].replace('T', ' ')}  ·  {rec['results'].get('summary', '')}{verdict}")
            if lines:
                _text_page(pdf, lines, title)
            for rec in recs:
                if any(sec[k] for k in ("graph", "readings", "checks", "settings", "notes")):
                    _run_page(pdf, rec, sec, theme)
            if sec["log"] and log:
                _text_page(pdf, [f"{e.get('at', '').replace('T', ' ')[:16]}  {e.get('kind', '')}: {e.get('text', '')}" for e in log],
                           "Project log")
        files.append(str(p))
    with ctl.lock:
        ctl.session.log("report", f"Report: {', '.join(Path(f).name for f in files)}", dir=str(out_dir))
    return {"dir": str(out_dir), "files": files, "runs": [r["id"] for r in recs]}


def _run_page(pdf, rec: dict, sec: dict, theme: str) -> None:
    """A run's page: its title, then whichever of graph, readings, checks, settings and note were chosen."""
    m, r, s = rec["meas"], rec["results"], rec["settings"]
    fig = plt.figure(figsize=(8.27, 11.69))
    fig.text(0.08, 0.95, f"{ST.TITLES[m]}  ·  {rec['id']}", fontsize=14, weight="bold")
    v = rec.get("verdict")
    sub = rec["created"].replace("T", " ") + "  ·  " + r.get("summary", "")
    if v is not None:
        sub += "  ·  " + ("PASS" if v["pass"] else "FAIL") + f" ({v['metric']} ≤ {v['limit']:g})"
    fig.text(0.08, 0.925, sub, fontsize=9)
    y = 0.905
    if drive_line(r):
        fig.text(0.08, y, drive_line(r)[:150], fontsize=8)
        y -= 0.018
    if sec["notes"] and rec.get("note"):
        for part in textwrap.wrap("Note: " + str(rec["note"]), 120)[:4]:
            fig.text(0.08, y, part, fontsize=8.5, style="italic")
            y -= 0.016
    if sec["graph"]:
        ax = fig.add_axes([0.1, y - 0.37, 0.85, 0.33])
        plots.draw(ax, m, r, s, None, theme, rec.get("annotations") if sec["notes"] else None)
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
        y = max(y - 0.01, 0.04 + 0.013 * len(foot))
        for part in foot:
            fig.text(0.08, y, part, fontsize=7)
            y -= 0.013
    pdf.savefig(fig)
    plt.close(fig)
    if rest:                                           # readings that didn't fit: on a page of their own
        _text_page(pdf, [f"{a}    L {b}    R {c}" for a, b, c in rest], f"{ST.TITLES[m]}  ·  {rec['id']}: more readings")
