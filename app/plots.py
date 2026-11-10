"""Graphs drawn on the server (matplotlib), for the API's PNGs and the PDF report. The window draws its own."""
from __future__ import annotations

import io
import math
from typing import Optional

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt                               # noqa: E402
import numpy as np                                            # noqa: E402

from . import settings as ST                                  # noqa: E402

THEMES = {
    "light": {"bg": "#FFFFFF", "grid": "#E3E6EB", "major": "#C9CFD8", "text": "#12151B", "muted": "#5D6574", "L": "#1B64D8", "R": "#C8741C", "limit": "#4A5160", "fail": "#D2392B"},
    "dark": {"bg": "#171A20", "grid": "#23272F", "major": "#343A46", "text": "#E8EAEE", "muted": "#8B929F", "L": "#5AA8FF", "R": "#F2A541", "limit": "#A6ACB8", "fail": "#FF6B5D"},
}
VIEWS = {"thd": ("spectrum", "waveform", "residual"), "noise": ("spectrum", "waveform"), "fr": ("gain", "phase", "gd"),
         "tvf": ("thdn", "level", "gain", "phase", "snr", "harmonics"), "tvl": ("thdn", "output", "gain"),
         "zout": ("impedance", "df", "phase", "rx"), "wave": ("period", "rise", "fall"), "imd": ("imd",), "xtalk": ("xtalk",), "imp": ("impedance", "phase", "rx")}


def default_view(m: str, settings: dict) -> str:
    if m in ("thd", "noise"):
        return settings[m]["view"].lower()
    if m == "fr":
        return {"Gain": "gain", "Phase": "phase", "Group delay": "gd"}[settings["fr"]["view"]]
    if m == "tvf":
        return {"THD+N": "thdn", "Level": "level", "Gain": "gain", "Phase": "phase", "SNR": "snr", "Harmonics": "harmonics"}[settings["tvf"]["show"]]
    if m in ("imd", "xtalk"):
        return m
    if m == "imp":
        return {"Impedance": "impedance", "Phase": "phase", "R and X": "rx"}[settings["imp"]["view"]]
    if m == "wave":
        return {"One period": "period", "Rising edge": "rise", "Falling edge": "fall"}[settings["wave"]["view"]]
    if m == "zout":
        return {"Impedance": "impedance", "Damping factor": "df", "Phase": "phase", "R and X": "rx"}[settings["zout"]["show"]]
    return {"THD+N": "thdn", "Output level": "output", "Gain": "gain"}[settings["tvl"]["show"]]


def _style(ax, t):
    ax.set_facecolor(t["bg"])
    for sp in ax.spines.values():
        sp.set_color(t["major"])
    ax.tick_params(colors=t["muted"], labelsize=8)
    ax.xaxis.label.set_color(t["muted"])
    ax.yaxis.label.set_color(t["muted"])
    ax.title.set_color(t["text"])
    ax.grid(True, which="major", color=t["major"], linewidth=0.6)
    ax.grid(True, which="minor", color=t["grid"], linewidth=0.4)


def _freq_axis(ax, lo, hi):
    ax.set_xscale("log")
    ax.set_xlim(lo, hi)
    ticks = [t for t in (10, 20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000, 50000) if lo <= t <= hi]
    ax.set_xticks(ticks)
    ax.set_xticklabels([f"{t // 1000}k" if t >= 1000 else str(t) for t in ticks])
    ax.set_xlabel("Hz")


def draw(ax, m: str, results: dict, settings: dict, view: Optional[str] = None, theme: str = "light") -> str:
    """Draw one measurement's graph on `ax`; returns the view drawn."""
    t = THEMES.get(theme, THEMES["light"])
    view = view or default_view(m, settings)
    if view not in VIEWS[m]:
        raise ValueError(f"view for {m} is one of {', '.join(VIEWS[m])}")
    _style(ax, t)
    lim = settings["limits"]
    show_lim = lim.get("on", True)
    title = ST.TITLES[m]
    g = results.get("graph") or {}
    if m in ("thd", "noise") and view == "spectrum":
        sp = g["spectrum"]
        n = sp["cols"]
        f = sp["fmin"] * (sp["fmax"] / sp["fmin"]) ** ((np.arange(n) + 0.5) / n)
        for c in "RL":
            ax.plot(f, np.array(sp[c + "mx"]) / 10, color=t[c], linewidth=0.7, label="IN " + c)
        top = 10 if m == "thd" else max(-90, math.ceil(max(max(sp["Lmx"]), max(sp["Rmx"])) / 100) * 10 + 10)
        ax.set_ylim(top - (190 if m == "thd" else 90), top)
        _freq_axis(ax, sp["fmin"], sp["fmax"])
        ax.set_ylabel("dBV")
        if m == "thd" and settings["thd"]["markers"] == "On":
            L = results["channels"]["L"]
            for h in L["harmonics"][:4]:
                if h["dbv"] is not None:
                    ax.annotate(f"H{h['n']}", (h["hz"], h["dbv"]), textcoords="offset points", xytext=(0, 6), ha="center",
                                fontsize=7, color=t["muted"])
        title += " · spectrum"
    elif view == "residual" and g["waveform"].get("rL") is not None:
        w = g["waveform"]
        peak = max(max(abs(v) for v in w["r" + c]) for c in "LR") or 1e-9
        scale, unit = (1e3, "mV") if peak >= 1e-3 else (1e6, "µV")
        for c in "RL":
            y = np.array(w["r" + c]) * scale
            ax.plot(np.arange(len(y)) * w["dt"] * 1000, y, color=t[c], linewidth=0.8, label="IN " + c)
        ax.set_xlabel("ms, from the fundamental's rising zero crossing")
        ax.set_ylabel(unit)
        title += " · residual: the signal less its fundamental"
    elif m in ("thd", "noise"):
        w = g["waveform"]
        scale = 1.0 if m == "thd" else 1e6
        for c in "RL":
            y = np.array(w[c]) * scale
            ax.plot(np.arange(len(y)) * w["dt"] * 1000, y, color=t[c], linewidth=0.8, label="IN " + c)
        ax.set_xlabel("ms" + (", from the fundamental's rising zero crossing" if w.get("trigger") else ""))
        ax.set_ylabel("V" if m == "thd" else "µV")
        title += " · waveform"
    elif m == "fr":
        key = {"gain": "gain", "phase": "phase", "gd": "gd"}[view]
        rel = settings["fr"]["ref"] == "Right input" and "rel" in g
        series = [("rel", t["L"], "IN L over IN R")] if rel else [("R", t["R"], "IN R"), ("L", t["L"], "IN L")]
        for k, col, lab in series:
            s = g.get(k)
            if s and s["f"]:
                ax.plot(s["f"], s[key], color=col, linewidth=1.4 if results.get("method") != "Stepped" else 1.0,
                        marker="o" if results.get("method") == "Stepped" else None, markersize=3, label=lab)
        fs = results.get("fs", 48000)
        _freq_axis(ax, 10, min(24000, fs / 2))
        ax.set_ylabel({"gain": "dB", "phase": "degrees", "gd": "µs"}[view])
        if view == "gain" and show_lim and not rel and settings["fr"]["norm"] == "1 kHz":
            for sgn in (1, -1):
                ax.hlines(sgn * lim["fr"], 20, 20000, colors=t["limit"], linestyles="dashed", linewidth=1)
            span = max(0.25, lim["fr"] * 2.5)
            ax.set_ylim(-span, span)
        title += " · " + {"gain": "gain", "phase": "phase", "gd": "group delay"}[view]
    elif m == "tvf":
        steps = results["steps"]
        f = [st["f"] for st in steps]
        key, dash, unit = {"thdn": ("thdn", "thd", "dB"), "level": ("level", None, "dBV"), "gain": ("gain", None, "dB"),
                           "phase": ("phase", None, "degrees"), "snr": ("snr", None, "dB"), "harmonics": ("h0", "h1", "dBc")}[view]
        for c in "RL":
            rows = [st for st in steps if st[c] is not None]
            if not rows:
                continue
            def val(st, k):
                if k in ("h0", "h1"):
                    h = st[c]["h"]
                    i = int(k[1])
                    return h[i] if len(h) > i else None
                return st[c][k]
            ys = [val(st, key) for st in rows]
            ax.plot([st["f"] for st in rows], [np.nan if v is None else v for v in ys], color=t[c], marker="o", markersize=3, linewidth=1.3, label="IN " + c)
            if dash:
                yd = [val(st, dash) for st in rows]
                ax.plot([st["f"] for st in rows], [np.nan if v is None else v for v in yd], color=t[c], linestyle="dashed", linewidth=1)
        _freq_axis(ax, min(f) / 1.2, max(f) * 1.2)
        ax.set_ylabel(unit)
        if view == "thdn" and show_lim:
            ax.hlines(lim["tvf"], min(f), max(f), colors=t["limit"], linestyles="dashed", linewidth=1)
        title = "Stepped frequency sweep · " + {"thdn": "THD+N (solid) and THD (dashed)", "level": "level", "gain": "gain",
                                                "phase": "phase", "snr": "SNR", "harmonics": "H2 (solid) and H3 (dashed)"}[view]
    elif m == "imp":
        g = results["graph"]
        f = g["f"]
        if view == "rx":
            ax.plot(f, g["r"], color=t["L"], linewidth=1.4, label="R")
            ax.plot(f, g["x"], color=t["L"], linestyle="dashed", linewidth=1, label="X")
        else:
            ax.plot(f, g["mag"] if view == "impedance" else g["phase"], color=t["L"], linewidth=1.4, label=results.get("part") or "Z")
        _freq_axis(ax, min(f) / 1.1, max(f) * 1.1)
        if view == "impedance":
            ax.set_yscale("log")
        ax.set_ylabel({"impedance": "Ω", "phase": "degrees", "rx": "Ω"}[view])
        title = f"Impedance of {results.get('part') or 'the part'} through {results['rs']:g} Ω"
    elif m == "xtalk":
        D = results["directions"]
        for d, c, lbl in (("LR", "L", "L→R"), ("RL", "R", "R→L")):
            f = D[d]["f"]
            ax.plot(f, [np.nan if v is None else v for v in D[d]["db"]], color=t[c], marker="o", markersize=3, linewidth=1.3, label=lbl)
            ax.plot(f, [np.nan if v is None else v for v in D[d]["floor"]], color=t[c], linestyle="dotted", linewidth=0.8)
        f = D["LR"]["f"] or [20, 20000]
        _freq_axis(ax, min(f) / 1.15, max(f) * 1.15)
        ax.set_ylabel("dB")
        title = "Crosstalk against frequency (dotted: the floor)"
    elif m == "imd" and results.get("mode") == "Single" and (results.get("graph") or {}).get("spectrum"):
        sp = results["graph"]["spectrum"]
        n = sp["cols"]
        f = [sp["fmin"] * (sp["fmax"] / sp["fmin"]) ** ((i + 0.5) / n) for i in range(n)]
        for c in "RL":
            ax.plot(f, np.array(sp[c + "mx"]) / 10, color=t[c], linewidth=0.7, label="IN " + c)
        _freq_axis(ax, sp["fmin"], sp["fmax"])
        ax.set_ylabel("dBV")
        title = f"Intermodulation, {results['std']} · spectrum"
    elif m == "imd":
        d = results.get("drive")
        key = ("watts" if d["unit"] == "W" else "volts") if d else None
        for c in "RL":
            rows = [st for st in results["steps"] if st[c] is not None and st[c]["imd"] is not None]
            if rows:
                xs = [st[c][key] for st in rows] if d else [st["dbv"] for st in rows]
                ax.plot(xs, [st[c]["imd"] for st in rows], color=t[c], marker="o", markersize=3, linewidth=1.3, label="IN " + c)
        if d:
            ax.set_xscale("log")
        ax.set_xlabel((("W" if d["unit"] == "W" else "V") + " at the output") if d else "dBV at the device")
        ax.set_ylabel("dB")
        title = f"Intermodulation, {results['std']}, against level"
    elif m == "wave":
        g = results["graph"]
        on = [c for c in "LR" if g.get(c)]
        if view == "period" or not (g.get("edges") or {}).get(view):
            M, T = g["points"], g["T"]
            tt = np.arange(M) * T / M * 1e6
            ref = np.array(g["stim"], dtype=float)
            if on:
                ys = np.array(g[on[0]], dtype=float)
                ref = ref * (np.ptp(ys) / np.ptp(ref) if np.ptp(ref) > 0 else 1.0)
            traces = {c: np.array(g[c], dtype=float) for c in on}
        else:                                          # an edge, at full resolution, the stimulus already scaled
            e = g["edges"][view]
            ref = np.array(e["stim"], dtype=float)
            tt = e["t0Us"] + np.arange(len(ref)) * e["dtUs"]
            traces = {c: np.array(e[c], dtype=float) for c in on if e.get(c)}
        ax.plot(tt, ref, color=t["limit"], linestyle="dashed", linewidth=1, label="stimulus, scaled")
        for c in "RL":
            if c in traces:
                ax.plot(tt, traces[c], color=t[c], linewidth=1.4, label="OUT " + c)
        ax.set_xlabel("µs")
        ax.set_ylabel("V")
        title = f"{results['shape']} {results['freq']:.0f} Hz · " + {"period": "one period, averaged", "rise": "rising edge",
                                                                       "fall": "falling edge"}[view]
    elif m == "zout":
        g = results["graph"]
        f = g["f"]
        for c in "RL":
            d = g.get(c)
            if not d:
                continue
            if view == "impedance":
                ax.plot(f, d["mag"], color=t[c], marker="o", markersize=3, linewidth=1.3, label="OUT " + c)
            elif view == "df":
                ax.plot(f, d["df"], color=t[c], marker="o", markersize=3, linewidth=1.3, label="OUT " + c)
            elif view == "phase":
                ax.plot(f, d["phase"], color=t[c], marker="o", markersize=3, linewidth=1.3, label="OUT " + c)
            else:
                ax.plot(f, d["r"], color=t[c], marker="o", markersize=3, linewidth=1.3, label="R, OUT " + c)
                ax.plot(f, d["x"], color=t[c], linestyle="dashed", linewidth=1, label="X, OUT " + c)
        _freq_axis(ax, min(f) / 1.15, max(f) * 1.15)
        if view in ("impedance", "df"):
            ax.set_yscale("log")
        ax.set_ylabel({"impedance": "Ω", "df": f"against {results['nominal']:g} Ω", "phase": "degrees", "rx": "Ω"}[view])
        loads = " and ".join("open" if r <= 0 else f"{r:g} Ω" for r in results["loads"])
        title = "Output impedance · " + {"impedance": "|Z|", "df": "damping factor", "phase": "phase of Z",
                                         "rx": "R (solid) and X (dashed)"}[view] + f" · from {loads}"
    else:  # tvl
        steps = results["steps"]
        d = results.get("drive")
        by_out = bool(d) and view != "output"           # set at the output: THD+N and gain against watts or volts out
        key = ("watts" if d["unit"] == "W" else "volts") if d else None
        for c in "RL":
            rows = [st for st in steps if st[c] is not None]
            if not rows:
                continue
            x = [st[c][key] for st in rows] if by_out else [st["dbv"] for st in rows]
            if view == "thdn":
                ax.plot(x, [st[c]["thdn"] for st in rows], color=t[c], marker="o", markersize=3, linewidth=1.3, label="IN " + c)
                ax.plot(x, [np.nan if st[c]["thd"] is None else st[c]["thd"] for st in rows], color=t[c], linestyle="dashed", linewidth=1)
            elif view == "output":
                ax.plot(x, [st[c]["level"] for st in rows], color=t[c], marker="o", markersize=3, linewidth=1.3, label="IN " + c)
            else:
                ax.plot(x, [st[c]["gain"] for st in rows], color=t[c], marker="o", markersize=3, linewidth=1.3, label="IN " + c)
        xs = [st["dbv"] for st in steps]
        if view == "output":
            ax.plot([min(xs), max(xs)], [min(xs), max(xs)], color=t["limit"], linestyle="dashed", linewidth=1)
        if by_out:
            ax.set_xscale("log")
            xo = [st[c][key] for st in steps for c in "LR" if st[c] is not None and st[c][key]]
            if view == "thdn" and show_lim and xo:
                ax.hlines(lim["tvl"], min(xo), max(xo), colors=t["limit"], linestyles="dashed", linewidth=1)
            ax.set_xlabel(f"watts into {d['loadOhms']:g} Ω" if d["unit"] == "W" else "volts RMS at the output")
        elif view == "thdn" and show_lim:
            ax.hlines(lim["tvl"], -20, max(xs), colors=t["limit"], linestyles="dashed", linewidth=1)
        if not by_out:
            ax.set_xlabel("dBV at the device")
        ax.set_ylabel({"thdn": "dB", "output": "dBV", "gain": "dB"}[view])
        title = "Stepped level sweep · " + {"thdn": "THD+N (solid) and THD (dashed)", "output": "output level", "gain": "gain"}[view]
    leg = ax.legend(loc="upper right" if m in ("thd", "noise") else "best", fontsize=8, frameon=False)
    for txt in leg.get_texts():
        txt.set_color(t["muted"])
    ax.set_title(title, fontsize=10, loc="left")
    return view


def render_png(m: str, results: dict, settings: dict, view: Optional[str] = None, width: int = 1200, height: int = 520,
               theme: str = "light") -> bytes:
    width, height = max(300, min(int(width), 4000)), max(200, min(int(height), 3000))
    t = THEMES.get(theme, THEMES["light"])
    fig = plt.figure(figsize=(width / 150, height / 150), dpi=150, facecolor=t["bg"])
    try:
        ax = fig.add_subplot(111)
        draw(ax, m, results, settings, view, theme)
        fig.tight_layout()
        buf = io.BytesIO()
        fig.savefig(buf, format="png", facecolor=t["bg"])
        return buf.getvalue()
    finally:
        plt.close(fig)
