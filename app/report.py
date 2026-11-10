"""Reports: CSV (one file per run, every reading and graph point) and PDF (a cover page, then a page per run with its
graph, readings, settings and verdict), written to the session's reports folder."""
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
from .readings import readings_rows, write_csv                            # noqa: E402,F401


def _text_page(pdf, lines, title):
    fig = plt.figure(figsize=(8.27, 11.69))
    fig.text(0.08, 0.94, title, fontsize=16, weight="bold")
    y = 0.90
    for ln in lines:
        if ln is None:
            y -= 0.012
            continue
        bold = ln.startswith("**")
        for part in textwrap.wrap(ln.strip("*"), 98, subsequent_indent="      ") or [""]:
            fig.text(0.08, y, part, fontsize=9.5, weight="bold" if bold else "normal")
            y -= 0.022
        if y < 0.06:
            break
    pdf.savefig(fig)
    plt.close(fig)


def make_report(ctl, fmt: str = "both", run_ids: Optional[List[str]] = None) -> dict:
    if fmt not in ("pdf", "csv", "both"):
        raise ApiError(400, "bad_format", "format is pdf, csv or both")
    with ctl.lock:
        ids = run_ids or [ctl.current[m] for m in ST.MEASUREMENTS if ctl.current[m]]
        if not ids:
            raise ApiError(409, "nothing_to_report", "No runs to report: run a measurement first.")
        recs = []
        for rid in ids:
            try:
                recs.append(ctl.session.run_record(rid))
            except KeyError:
                raise ApiError(404, "no_such_run", f"No run {rid}.")
        session = dict(ctl.settings["session"])
        status = ctl.status()
        cal_loaded = ctl.qa is not None and ctl.qa.calibration is not None
        out_dir = ctl.session.reports_dir() / _dt.datetime.now().strftime("%Y-%m-%d_%H%M%S")
    out_dir.mkdir(parents=True, exist_ok=True)
    files = []
    if fmt in ("csv", "both"):
        for rec in recs:
            p = out_dir / f"{rec['id']}_{rec['meas']}.csv"
            write_csv(p, rec["meas"], rec)
            files.append(str(p))
    if fmt in ("pdf", "both"):
        p = out_dir / "report.pdf"
        with PdfPages(p) as pdf:
            lines = [f"**Session: {session.get('name', '')}",
                     "Device under test: " + ("none (loopback check)" if session.get("dut") == "none" else
                                              ", ".join(x for x in (session.get("device"), session.get("model"), session.get("serial"), session.get("tubes")) if x)),
                     f"Operator: {session.get('operator') or '—'}", f"Notes: {session.get('notes') or '—'}", None,
                     f"**Analyzer: {'simulated QA403 (demo)' if status.get('demo') else 'QuantAsylum QA403 ' + str(status.get('serial', ''))}"
                     + (f", {status.get('rate', 0) // 1000} kHz" if status.get("rate") else "") + (", calibration loaded" if cal_loaded else ""),
                     f"Report made {_dt.datetime.now().strftime('%d %b %Y %H:%M')} by mac-qa403 {APP_VERSION}", None, "**Runs"]
            for rec in recs:
                v = rec.get("verdict")
                verdict = "" if v is None else ("  PASS" if v["pass"] else "  FAIL") + f" ({v['metric']} limit {v['limit']:g})"
                lines.append(f"{rec['id']}  {ST.TITLES[rec['meas']]}  {rec['created'].replace('T', ' ')}  ·  {rec['results'].get('summary', '')}{verdict}")
            _text_page(pdf, lines, "QA403 measurement report")
            for rec in recs:
                m, r, s = rec["meas"], rec["results"], rec["settings"]
                fig = plt.figure(figsize=(8.27, 11.69))
                fig.text(0.08, 0.95, f"{ST.TITLES[m]}  ·  {rec['id']}", fontsize=14, weight="bold")
                v = rec.get("verdict")
                sub = rec["created"].replace("T", " ") + "  ·  " + r.get("summary", "")
                if v is not None:
                    sub += "  ·  " + ("PASS" if v["pass"] else "FAIL") + f" ({v['metric']} ≤ {v['limit']:g})"
                fig.text(0.08, 0.925, sub, fontsize=9)
                ax = fig.add_axes([0.1, 0.55, 0.85, 0.33])
                plots.draw(ax, m, r, s, None, "light")
                y = 0.49
                fig.text(0.08, y, "Reading", fontsize=9, weight="bold")
                fig.text(0.55, y, "L", fontsize=9, weight="bold")
                fig.text(0.75, y, "R", fontsize=9, weight="bold")
                for row in readings_rows(m, r)[:16]:
                    y -= 0.019
                    fig.text(0.08, y, row[0], fontsize=8.5)
                    fig.text(0.55, y, row[1], fontsize=8.5)
                    fig.text(0.75, y, row[2], fontsize=8.5)
                y -= 0.03
                for chk in r.get("checks", [])[:3]:
                    fig.text(0.08, y, ("✓ " if chk["level"] == "ok" else "! ") + chk["text"][:120], fontsize=8)
                    y -= 0.018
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
        files.append(str(p))
    with ctl.lock:
        ctl.session.log("report", f"Report: {', '.join(Path(f).name for f in files)}", dir=str(out_dir))
    return {"dir": str(out_dir), "files": files}
