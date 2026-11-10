"""Reports: CSV (one file per run, every reading and graph point) and PDF (a cover page, then a page per run with its
graph, readings, settings and verdict), written to the session's reports folder."""
from __future__ import annotations

import csv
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


def _fmt(v, dp=2, unit=""):
    if v is None:
        return "—"
    if isinstance(v, (int, float)):
        return f"{v:.{dp}f}{(' ' + unit) if unit else ''}"
    return str(v)


def readings_rows(m: str, r: dict) -> List[List[str]]:
    """The run's readings as rows of [reading, L, R]."""
    ch = r.get("channels") or {}
    rows = []
    def both(label, key, dp=3, unit=""):
        rows.append([label] + [_fmt((ch.get(c) or {}).get(key), dp, unit) for c in "LR"])
    if m == "thd":
        both("Level", "level", 3, "dBV"); both("Fundamental", "fundamental", 3, "dBV"); both("Gain", "gain", 4, "dB")
        both("THD", "thd", 1, "dB"); both("THD+N", "thdn", 1, "dB"); both("SNR", "snr", 1, "dB"); both("Phase", "phase", 3, "°")
        if r.get("match"):
            rows.append(["Channel match, R−L", _fmt(r["match"]["db"], 4, "dB"), _fmt(r["match"]["deg"], 3, "°")])
        if r.get("crosstalk"):
            rows.append(["Crosstalk L→R / R→L", _fmt(r["crosstalk"]["LR"], 1, "dB"), _fmt(r["crosstalk"]["RL"], 1, "dB")])
    elif m == "noise":
        both("Noise (band, weighting)", "rms", 2, "dBV"); both("Unweighted", "unweighted", 2, "dBV"); both("A-weighted", "a", 2, "dBV")
        both("C-weighted", "c", 2, "dBV"); both("DC", "dc_mv", 3, "mV"); both("SNR", "snr", 1, "dB")
        for rng, v in (r.get("floors") or {}).items():
            rows.append([f"Floor on +{rng} dBV", _fmt(v["L"], 2, "dBV"), _fmt(v["R"], 2, "dBV")])
    elif m == "fr":
        both("Gain at 1 kHz", "gain1k", 4, "dB"); both("Flatness, low", "flatMin", 4, "dB"); both("Flatness, high", "flatMax", 4, "dB")
        both("Phase at 20 Hz", "phase20", 3, "°"); both("Phase at 20 kHz", "phase20k", 3, "°"); both("Group delay at 20 Hz", "gd20us", 1, "µs")
        both("Delay", "delayMs", 4, "ms")
    elif m == "tvf":
        both("Worst THD+N", "worstThdn", 1, "dB"); both("  at", "worstAt", 1, "Hz"); both("Best THD+N", "bestThdn", 1, "dB")
        both("Gain, lowest", "gainMin", 4, "dB"); both("Gain, highest", "gainMax", 4, "dB")
        both("Phase, first step", "phaseFirst", 3, "°"); both("Phase, last step", "phaseLast", 3, "°")
    elif m == "tvl":
        both("Worst THD+N, −20 to 0 dBV", "worstTopThdn", 1, "dB"); both("Gain, largest departure", "gainDeparture", 4, "dB")
        for lv in ("0", "-10", "-20", "-40"):
            rows.append([f"THD+N at {lv} dBV"] + [_fmt(((ch.get(c) or {}).get("thdnAt") or {}).get(lv, {}).get("thdn"), 1, "dB") for c in "LR"])
    return rows


def write_csv(path: Path, m: str, rec: dict) -> None:
    r = rec["results"]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["run", rec["id"], ST.TITLES[m], rec["created"]])
        w.writerow([])
        w.writerow(["reading", "L", "R"])
        w.writerows(readings_rows(m, r))
        w.writerow([])
        if m in ("tvf", "tvl"):
            w.writerow(["step", "set", "frequency Hz", "level at device dBV", "input range"] +
                       [f"{c} {k}" for c in "LR" for k in ("level dBV", "gain dB", "phase deg", "THD dB", "THD+N dB", "SNR dB")])
            for i, st in enumerate(r["steps"], 1):
                row = [i, st["set"], st["f"], st["dbv"], st["inputRange"]]
                for c in "LR":
                    d = st[c] or {}
                    row += [d.get("level"), d.get("gain"), d.get("phase"), d.get("thd"), d.get("thdn"), d.get("snr")]
                w.writerow(row)
        elif m == "fr":
            g = r["graph"]
            w.writerow(["frequency Hz", "L gain dB", "L phase deg", "L group delay us", "R gain dB", "R phase deg", "R group delay us"])
            for i, fq in enumerate(g["L"]["f"]):
                w.writerow([fq] + [g[c][k][i] if i < len(g[c][k]) else "" for c in "LR" for k in ("gain", "phase", "gd")])
        else:
            sp = r["graph"]["spectrum"]
            n = sp["cols"]
            w.writerow(["column centre Hz", "L max dBV", "L min dBV", "R max dBV", "R min dBV"])
            for i in range(n):
                fq = sp["fmin"] * (sp["fmax"] / sp["fmin"]) ** ((i + 0.5) / n)
                w.writerow([round(fq, 3), sp["Lmx"][i] / 10, sp["Lmn"][i] / 10, sp["Rmx"][i] / 10, sp["Rmn"][i] / 10])
            if m == "thd":
                w.writerow([])
                w.writerow(["harmonic", "Hz", "L dBc", "R dBc"])
                for hl, hr in zip(r["channels"]["L"]["harmonics"], r["channels"]["R"]["harmonics"]):
                    w.writerow([f"H{hl['n']}", hl["hz"], hl["dbc"], hr["dbc"]])


def _text_page(pdf, lines, title):
    fig = plt.figure(figsize=(8.27, 11.69))
    fig.text(0.08, 0.94, title, fontsize=16, weight="bold")
    y = 0.90
    for ln in lines:
        if ln is None:
            y -= 0.012
            continue
        bold = ln.startswith("**")
        fig.text(0.08, y, ln.strip("*"), fontsize=9.5, weight="bold" if bold else "normal")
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
                fig.text(0.08, max(y - 0.01, 0.06), f"Wiring: outputs {w['out']}, inputs {w['in']}, channels {w['channels']}.  Settings: " + setting[:600],
                         fontsize=7, wrap=True)
                pdf.savefig(fig)
                plt.close(fig)
        files.append(str(p))
    with ctl.lock:
        ctl.session.log("report", f"Report: {', '.join(Path(f).name for f in files)}", dir=str(out_dir))
    return {"dir": str(out_dir), "files": files}
