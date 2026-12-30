"""Graphs drawn on the server (matplotlib), for the API's PNGs and the PDF report. The window draws its own."""
from __future__ import annotations

import io
import math
import re
from typing import List, Optional, Tuple

import matplotlib
import matplotlib.ticker
matplotlib.use("Agg")
import matplotlib.pyplot as plt                               # noqa: E402
import numpy as np                                            # noqa: E402

from . import settings as ST                                  # noqa: E402
from . import words as W                                      # noqa: E402

THEMES = {
    "light": {"bg": "#FFFFFF", "grid": "#E3E6EB", "major": "#C9CFD8", "text": "#12151B", "muted": "#5D6574", "L": "#1B64D8", "R": "#C8741C", "limit": "#4A5160", "fail": "#D2392B"},
    "dark": {"bg": "#171A20", "grid": "#23272F", "major": "#343A46", "text": "#E8EAEE", "muted": "#8B929F", "L": "#5AA8FF", "R": "#F2A541", "limit": "#A6ACB8", "fail": "#FF6B5D"},
    # for a photocopier: everything black or grey; the right channel's lines are dashed instead of coloured
    "bw": {"bg": "#FFFFFF", "grid": "#E6E6E6", "major": "#BDBDBD", "text": "#000000", "muted": "#444444", "L": "#000000", "R": "#4D4D4D", "limit": "#000000", "fail": "#000000"},
}
# A spectrogram's colours, low to high, for each choice of its colour map (settings.SG_COLOURS), and grey for a picture
# without colour (the window's Monochrome, the black-and-white export); the window holds the same stops and the same
# rules for the channel drawn, the columns resolved and the span of levels (graph.js SG_COLOURS, sgRgb, sgSpan, sgPlan),
# and tests/test_spectrogram_colours.py feeds both the same cases. Rainbow: many clearly different colours, violet
# through blue, green and yellow to red; violet to yellow: even steps of lightness, readable without telling red from green.
SG_COLOURS = {"Rainbow": ((48, 18, 110), (36, 60, 215), (0, 140, 240), (0, 190, 170), (60, 200, 60), (190, 220, 20), (255, 200, 0),
                          (255, 120, 0), (215, 25, 28)),
              "Violet to yellow": ((68, 1, 84), (59, 82, 139), (33, 145, 140), (94, 201, 98), (253, 231, 37))}
SG_GREY = ((24, 24, 24), (236, 236, 236))
SG_ENDS = {"Rainbow": ("violet", "red"), "Violet to yellow": ("dark violet", "yellow"), "grey": ("dark grey", "light grey")}


def sg_rgb(t: float, name: str) -> Tuple[int, int, int]:
    """The colour of a level a fraction t of the way up the span (0 the bottom, 1 the top): below the span the lowest
    colour, above it the highest, nothing left blank; "grey" the picture without colour; a colour map not known is the
    rainbow."""
    stops = SG_GREY if name == "grey" else SG_COLOURS.get(name) or SG_COLOURS["Rainbow"]
    t = min(1.0, max(0.0, t if t is not None and math.isfinite(t) else 0.0)) * (len(stops) - 1)
    i = min(len(stops) - 2, int(math.floor(t)))
    f = t - i
    return tuple(int(math.floor(stops[i][j] + f * (stops[i + 1][j] - stops[i][j]) + 0.5)) for j in range(3))


def _sg_num(v) -> Optional[float]:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def sg_span(peak: Optional[float], g: dict) -> Tuple[float, float]:
    """The levels a spectrogram's colours span (lo, hi), from the page's settings g: the top the loudest resolved cell
    rounded up to 10 dB (Peak, and a typed top that is empty or not a number), or the level typed (Typed), held within
    SG_TOP_MIN to the cells' top; the bottom the range below it (one that is not a positive number: the schema's
    default), never under the cells' floor: the colours never stand for levels no cell can hold."""
    rng = _sg_num(g.get("sgRange"))
    if rng is None or not rng > 0:
        rng = float(ST.SCHEMA["thd"]["sgRange"].default)
    hi = _sg_num(g.get("sgTopLevel")) if g.get("sgTop") == "Typed" else None
    if hi is None:
        hi = float(math.ceil(peak / 10.0) * 10) if peak is not None and math.isfinite(peak) else ST.SG_TOP_MIN
    hi = min(max(hi, ST.SG_TOP_MIN), ST.SG_CELL_MAX)
    return max(hi - rng, ST.SG_CELL_MIN), hi


def sg_lowest_hz(sg: dict) -> float:
    """The lowest frequency a spectrogram resolves: SG_MIN_BINS of its FFT's bins (frames of `frame` points; Noise &
    hum's whole blocks of `block` seconds); 0 where neither is kept."""
    frame, block = _sg_num(sg.get("frame")), _sg_num(sg.get("block"))
    bin_hz = 2.0 * float(sg["fmax"]) / frame if frame else 1.0 / block if block else 0.0
    return ST.SG_MIN_BINS * bin_hz


def sg_plan(sg: dict, g: dict, shown: str = "LR") -> dict:
    """What a spectrogram draws, one rule with the window's (graph.js sgPlan): the channel (IN L where shown and kept,
    else IN R; none where neither), the first column resolved (the columns centred under sg_lowest_hz are drawn empty and
    read by nothing), the loudest resolved cell and the span of levels. {"channel": None, "why": ...} where nothing is
    drawn."""
    import base64
    shown = str(shown if shown is not None else "LR")
    if not sg.get("L") and not sg.get("R"):
        return {"channel": None, "why": "This spectrogram holds neither channel"}
    if "L" not in shown and "R" not in shown:
        return {"channel": None, "why": "Both channels are hidden: show IN L or IN R"}
    c = "L" if "L" in shown and sg.get("L") else "R" if "R" in shown and sg.get("R") else None
    if c is None:
        off = "L" if "L" in shown else "R"
        return {"channel": None, "why": f"IN {off} was not saved in this spectrogram: show IN {'R' if off == 'L' else 'L'}"}
    rows, cols = int(sg["rows"]), int(sg["cols"])
    grid = np.frombuffer(base64.b64decode(sg[c]), dtype=np.uint8).reshape(rows, cols).astype(float) - float(sg["offset"])
    centre = float(sg["fmin"]) * (float(sg["fmax"]) / float(sg["fmin"])) ** ((np.arange(cols) + 0.5) / cols)
    lowest = sg_lowest_hz(sg)
    first = int(np.count_nonzero(centre < lowest))
    peak = float(grid[:, first:].max()) if first < cols else None
    lo, hi = sg_span(peak, g)
    return {"channel": c, "grid": grid, "first": first, "lowestHz": lowest, "peak": peak, "lo": lo, "hi": hi}


SG_LOOK = ("sgColours", "sgRange", "sgTop", "sgTopLevel", "sgAxes")       # the look of a page's spectrogram (view settings)


def look_of(settings: dict, m: str) -> dict:
    """The look of page m's spectrogram as the settings hold it: {m: {key: value}}, {} for a page without one."""
    g = (settings or {}).get(m) or {}
    return {m: {k: g[k] for k in SG_LOOK if k in g}} if any(k in g for k in SG_LOOK) else {}


def with_look(m: str, settings: dict, look: Optional[dict]) -> dict:
    """A run's settings, to draw it, with the look of its page's spectrogram taken from `look` (look_of the settings in
    force: as the window draws it today), the run's own settings left as they are."""
    if not look or not (look.get(m)):
        return settings
    return dict(settings, **{m: dict((settings or {}).get(m) or {}, **look[m])})


def sg_cmap(name: str):
    """The colour map as matplotlib takes it: 256 steps of sg_rgb."""
    from matplotlib.colors import ListedColormap
    return ListedColormap([tuple(v / 255.0 for v in sg_rgb(i / 255.0, name)) for i in range(256)], name="sg-" + name)


FR_VIEWS = {"Gain": "gain", "Phase": "phase", "Bode": "bode", "Group delay": "gd", "Phase delay": "pd", "Impulse": "impulse", "Step": "step",
            "Harmonics": "harmonics", "Nyquist": "nyquist", "Nichols": "nichols", "Coherence": "coherence", "Spectrogram": "spectrogram"}
VIEWS = {"thd": ("spectrum", "bands", "waveform", "residual", "xy", "transfer", "envelope", "spectrogram"), "gen": ("spectrum", "bands", "waveform", "residual", "xy", "transfer", "envelope", "spectrogram", "recovery"), "noise": ("spectrum", "bands", "waveform", "hum", "spectrogram", "envelope"), "fr": tuple(FR_VIEWS.values()),
         "tvf": ("thdn", "level", "gain", "phase", "snr", "harmonics", "evenodd", "thdnorm", "hnorm"),
         "tvl": ("thdn", "output", "gain", "harmonics", "evenodd", "noisemod", "linearity", "noise"),
         "zout": ("impedance", "df", "phase", "rx", "spk"), "wave": ("period", "rise", "fall"), "imd": ("imd", "mtdist"), "xtalk": ("xtalk",), "imp": ("impedance", "phase", "rx"), "maxout": ("search", "burst"), "wf": ("deviation", "spectrum"), "trend": ("level", "thdn", "thd", "hz", "dc", "balance"), "cmrr": ("cmrr",), "pop": ("pop", "whole")}


# Each measurement's views, by the label its view (or show) setting uses: "" for a page with one view.
VIEW_MAP = {"thd": {"Spectrum": "spectrum", "Bands": "bands", "Waveform": "waveform", "Residual": "residual", "X–Y": "xy", "Transfer": "transfer",
                    "Envelope": "envelope", "Spectrogram": "spectrogram"},
            "gen": {"Spectrum": "spectrum", "Bands": "bands", "Waveform": "waveform", "Residual": "residual", "X–Y": "xy", "Transfer": "transfer",
                    "Envelope": "envelope", "Spectrogram": "spectrogram", "Recovery": "recovery"},
            "noise": {"Spectrum": "spectrum", "Bands": "bands", "Waveform": "waveform", "Hum": "hum", "Spectrogram": "spectrogram", "Envelope": "envelope"},
            "fr": FR_VIEWS,
            "tvf": {"THD+N": "thdn", "Level": "level", "Gain": "gain", "Phase": "phase", "SNR": "snr", "Harmonics": "harmonics",
                    "Even and odd": "evenodd", "THD, normalised": "thdnorm", "Harmonics, normalised": "hnorm"},
            "tvl": {"THD+N": "thdn", "Output level": "output", "Gain": "gain", "Harmonics": "harmonics", "Even and odd": "evenodd",
                    "Noise modulation": "noisemod", "Linearity": "linearity", "Noise": "noise"},
            "imd": {"": "imd", "Spectrum": "imd", "Distortion against frequency": "mtdist"}, "xtalk": {"": "xtalk"}, "cmrr": {"": "cmrr"}, "maxout": {"Search": "search", "Burst waveform": "burst"},
            "pop": {"The pop": "pop", "Whole recording": "whole"},
            "wf": {"Deviation": "deviation", "Spectrum": "spectrum"},
            "trend": {"Level": "level", "THD+N": "thdn", "THD": "thd", "Frequency": "hz", "DC": "dc", "Balance": "balance"},
            "imp": {"Impedance": "impedance", "Phase": "phase", "R and X": "rx"},
            "wave": {"One period": "period", "Rising edge": "rise", "Falling edge": "fall"},
            "zout": {"Impedance": "impedance", "Damping factor": "df", "Phase": "phase", "R and X": "rx", "Into a loudspeaker": "spk"}}
# The DAC's own measurements [design 12.4]: their views are the generic result's, by name (app.dacviews draws them)
DAC_VIEW_MAP = {"dac": {"Checks": "checks", "Levels": "levels", "Compression": "compression", "Spectrum": "spectrum",
                        "Clock": "clock"},
                "nmod": {"Signal modulation": "sigmod", "Noise modulation": "noisemod"},
                "oob": {"Spectrum": "spectrum", "Images": "images", "Filter": "filter", "Impulse": "impulse", "Peaks": "peaks"},
                "lowlevel": {"Waveform": "waveform", "Staircase": "staircase", "Offsets": "offsets", "Autocorrelation": "autocorr",
                             "Spectrum": "spectrum"},
                "jtest": {"Spectrum": "spectrum", "Sidebands": "sidebands", "Skirt": "skirt"},
                "impulse": {"Envelope": "envelope", "Envelope, linear time": "envelopeLinear", "Impulse": "impulseResponse",
                            "Step": "stepResponse"}}
VIEW_MAP.update(DAC_VIEW_MAP)
VIEWS.update({m: tuple(table.values()) for m, table in DAC_VIEW_MAP.items()})


def view_setting(m: str, settings: dict) -> str:
    """The label the run's view (or show) setting holds: "" for a page with one view."""
    g = settings.get(m) or {}
    if m == "imd":            # a second view only for a multitone at one level; the spectrum keeps "", as notes made before have it
        mt = g.get("std") == "Multitone" and g.get("mode") == "Single" and g.get("view") == "Distortion against frequency"
        return "Distortion against frequency" if mt else ""
    return str(g.get("view") or g.get("show") or "") if m not in ("xtalk", "cmrr") else ""


def view_id(m: str, results, view) -> Optional[str]:
    """A view as one spelling, its id: a view of the run's own by name ("waveform", "density"), the page's label put
    through VIEW_MAP ("Waveform" is "waveform"); None for one it doesn't have."""
    if not view:
        return None
    have = views_of(m, results)
    return view if view in have else VIEW_MAP[m].get(str(view)) if VIEW_MAP[m].get(str(view)) in have else None


def default_view(m: str, settings: dict) -> str:
    """The plot view the run's settings show: the first for an empty label. A label with no plot here is an error, never
    another graph drawn in its place."""
    table = VIEW_MAP[m]
    label = view_setting(m, settings)
    if not label or ST.retired_choice(m, "view", label):          # (a view taken out since: the page's first)
        return next(iter(table.values()))
    if label not in table:
        raise ValueError(f"{m} has no plot for the view {label!r}: " + ", ".join(k for k in table if k) + ".")
    return table[label]


def view_label(m: str, view: str) -> str:
    """The setting's label for a plot view (annotations are kept by label, as the window names views)."""
    return next((label for label, key in VIEW_MAP[m].items() if key == view), "")


def tvl_axis(results: dict, choice: Optional[str]) -> str:
    """What a level sweep is drawn against: "gen" (dBV at the device), "dbv" (dBV out), "V" or "W" (log). As set: the
    way its levels were set. Watts without a load fall back to volts."""
    d = results.get("drive")
    x = {"Generator level": "gen", "Output level": "dbv", "Output volts": "V", "Output watts": "W"}.get(choice or "") or (d["unit"] if d else "gen")
    return "V" if x == "W" and not results.get("loadOhms") else x


DIST_VIEWS = ("thdn", "harmonics", "evenodd", "thdnorm", "hnorm")


def _pct_axis(ax):
    """The dB scale labelled in percent: a log axis, a decade every 20 dB, lines at 1, 2 and 5 (pct_ticks)."""
    lo, hi = sorted(ax.get_ylim())
    declare(ax.yaxis, "pct")
    _set_ticks(ax.yaxis, *_kind_ticks("pct", lo, hi))
    _pct_words(ax.yaxis, hi - lo)
    ax.set_ylabel("%")


def _imd_tops(ax, steps: list, c: str, x_of, color) -> None:
    """An IMD curve's steps whose products under the noise can add 0.5 dB or more (imdMax, as the readings give a range):
    the line drawn is the products seen, the least each can be; beside it, faint, the most each can be (imdMax, else the
    figure). Nothing where no step is such a range."""
    def ranged(x):
        return x and x.get("imd") is not None and x.get("imdMax") is not None and x["imdMax"] - x["imd"] >= 0.5
    if not any(ranged(st.get(c)) for st in steps):
        return
    pts = [(x_of(st), st[c]["imdMax"] if st[c].get("imdMax") is not None else st[c]["imd"]) for st in steps
           if st.get(c) and (st[c].get("imdMax") is not None or st[c].get("imd") is not None)]
    pts = [p for p in pts if p[0] is not None]
    if pts:
        ax.plot([p[0] for p in pts], [p[1] for p in pts], color=color, linestyle="-.", linewidth=0.9, alpha=0.5,
                label=f"IN {c}, the most with products under the noise")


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
    """A log frequency axis from lo to hi, ticked as the window ticks it (log_ticks)."""
    ax.set_xscale("log")
    ax.set_xlim(lo, hi)
    declare(ax.xaxis, "logfreq")
    _set_ticks(ax.xaxis, *_kind_ticks("logfreq", lo, hi))
    ax.set_xlabel("Hz")

# -- the axes as the window labels them ---------------------------------------------------------------------------------
# One rule per axis kind, the window's own (graph.js niceStep, linAxis, logAxis, pctAxis: tests/test_axes_alike.py runs
# both for the same ranges and holds them alike): a picture, the API's plot and a report's graph tick and label each
# axis where and as the window does for the same range, never matplotlib's own (no powers of ten).

def _js_num(x: float) -> str:
    """A number as JavaScript's String() writes it: a whole number without a point, else the shortest round trip."""
    if x == int(x) and abs(x) < 1e21:
        return str(int(x))
    if 1e-6 <= abs(x) < 1e21:                         # no exponent, as JavaScript writes these
        from decimal import Decimal
        return format(Decimal(repr(float(x))), "f")
    return repr(float(x))


def _fixed(v: float, dp: int) -> str:
    """QA.m: v to dp places, the minus sign the window prints, never "−0"."""
    t = f"{v:.{dp}f}"
    if re.fullmatch(r"-0(\.0*)?", t):
        t = t[1:]
    return ("\u2212" + t[1:]) if t.startswith("-") else t


def nice_step(span: float, n: int = 6, unit: Optional[float] = None) -> float:
    """graph.js niceStep: the spacing for about n ticks over span, 1, 2, 2.5 or 5 times a power of ten."""
    raw = max(span, 1e-12) / (n or 6)
    p = 10 ** math.floor(math.log10(raw))

    def whole(s):
        return not (unit and unit > 0) or (s >= unit * (1 - 1e-9) and abs(s / unit - round(s / unit)) < 1e-6)
    for k in (1, 2, 2.5, 5, 10):
        if k * p >= raw * (1 - 1e-9) and whole(k * p):
            return k * p
    return max(1, math.ceil(raw / unit - 1e-9)) * unit if unit and unit > 0 else 10 * p


def _dp_of(step: float) -> int:
    dp = 0
    while dp < 6 and abs(math.floor(step * 10 ** dp + 0.5) - step * 10 ** dp) > 1e-6:
        dp += 1
    return dp


def lin_ticks(lo: float, hi: float, step: Optional[float] = None) -> List[Tuple[float, str, bool]]:
    """graph.js linAxis: (value, label, major) at every whole step from lo to hi, each labelled to the step's places."""
    step = step or nice_step(hi - lo)
    dp = _dp_of(step)
    out = []
    k = math.ceil(lo / step - 1e-9)
    while k * step <= hi + step * 1e-6:
        v = k * step
        out.append((v, _fixed(0.0 if abs(v) < step * 1e-6 else v, dp), True))
        k += 1
    return out


def log_ticks(lo: float, hi: float) -> List[Tuple[float, str, bool]]:
    """graph.js logAxis: a line at 1 to 9 times each power of ten from lo to hi, those at 1, 2 and 5 major and labelled
    (1k, 2k, 5k from a thousand up), the rest a minor line with no label."""
    out = []
    d = 10 ** math.floor(math.log10(lo))
    while d <= hi * 1.001:
        for k in range(1, 10):
            f = float(f"{k * d:.6g}")
            if f < lo * 0.999 or f > hi * 1.001:
                continue
            major = k in (1, 2, 5)
            out.append((f, (_js_num(f / 1000) + "k" if f >= 1000 else _js_num(f)) if major else "", major))
        d *= 10
    return out


def pct_ticks(lo_db: float, hi_db: float) -> List[Tuple[float, str, bool]]:
    """graph.js pctAxis: distortion in percent on its dB scale, a line at 1, 2 and 5 times each power of ten (a decade
    every 20 dB), each labelled where the span is 70 dB or less, else the decades only; (dB, label, major)."""
    out = []
    d = math.floor(lo_db / 20) * 20
    while d <= hi_db + 1e-9:
        for i, o in enumerate((0, 6.0206, 13.9794)):
            v = d + o
            if lo_db - 1e-9 <= v <= hi_db + 1e-9:
                out.append((v, _js_num(float(f"{100 * 10 ** (v / 20):.2g}")) if i == 0 or hi_db - lo_db <= 70 else "", True))
        d += 20
    return out


# The kinds of axis a painter declares (declare): each ticked by its kind's rule, the window's for that kind, over the
# range drawn; an axis no painter declared keeps the ticks its painter gave it
AXIS_KINDS = ("logfreq", "linfreq", "pct", "degrees")


def declare(axis, kind: str) -> None:
    """A painter's word on what an axis is: one of AXIS_KINDS (window_axes ticks it so, and nothing else)."""
    assert kind in AXIS_KINDS, kind
    axis._timbrescope_kind = kind


def _hz_label(v: float) -> str:
    """graph.js hzFmt on a linear frequency axis: 5k from a thousand up."""
    return (_js_num(v / 1000) + "k") if abs(v) >= 1000 else _js_num(v)


def _kind_ticks(kind: str, lo: float, hi: float) -> Tuple[list, list]:
    """(major [(value, words)], minor [value]) of an axis of `kind` from lo to hi, as the window ticks that kind."""
    if kind == "logfreq":
        t = log_ticks(lo, hi)
        return [(v, lab) for v, lab, mj in t if mj], [v for v, _, mj in t if not mj]
    if kind == "linfreq":                      # graph.js: linAxis(fmin, fmax, niceStep(span, 10), hzFmt)
        step = nice_step(hi - lo, 10)
        return [(v, _hz_label(v)) for v, _, _ in lin_ticks(lo, hi, step)], []
    if kind == "pct":                          # the dB scale labelled in percent (graph.js pctAxis)
        return [(v, lab) for v, lab, _ in pct_ticks(lo, hi)], []
    # degrees: a whole turn and more every 45°, else the window's step, each signed and with its sign of degrees
    step = 45.0 if hi - lo >= 270 else nice_step(hi - lo)
    dp = _dp_of(step)
    return [(v, (("+" if v > 0 else "") + _fixed(v, dp) if abs(v) > 1e-9 else _fixed(0.0, dp)) + "°")
            for v, _, _ in lin_ticks(lo, hi, step)], []


def _pct_words(axis, span: float) -> None:
    """A percentage on its dB scale says each line by its value (pct_ticks' words: every line where the span is 70 dB
    or less, else the decades), so the words follow the value wherever it is asked."""
    from matplotlib.ticker import FuncFormatter

    def say(v, _pos=None):
        decade = abs(v / 20 - round(v / 20)) < 1e-6
        return _js_num(float(f"{100 * 10 ** (v / 20):.2g}")) if decade or span <= 70 else ""
    axis.set_major_formatter(FuncFormatter(say))


def _set_ticks(axis, major: list, minor: list) -> None:
    from matplotlib.ticker import FixedLocator, FixedFormatter, NullLocator
    axis.set_major_locator(FixedLocator([v for v, _ in major]))
    axis.set_major_formatter(FixedFormatter([lab for _, lab in major]))
    axis.set_minor_locator(FixedLocator(minor) if minor else NullLocator())
    axis.set_minor_formatter(FixedFormatter([]))


class _SignedTicks(matplotlib.ticker.Formatter):
    """An axis of levels (dBV, dBu, dBFS, ...): each tick's figure with its sign, as the window's graph writes it
    (graph.js tickText, app.figs.signed); the painter's own formatter makes the figure."""

    def __init__(self, base):
        self.base = base

    def __call__(self, x, pos=None):
        return _signed_tick(self.base(x, pos))

    def format_ticks(self, values):
        return [_signed_tick(t) for t in self.base.format_ticks(values)]

    def set_axis(self, axis):
        super().set_axis(axis)
        self.base.set_axis(axis)

    def set_locs(self, locs):
        self.base.set_locs(locs)


def _signed_tick(t) -> str:
    from . import figs as FG
    t = str(t)
    return FG.signed(t) if t.strip() else t


def words_drawn(ax, said=None) -> None:
    """The words a graph draws, as the window says them: its title, its axes' names, its legend and its notes through
    `said` (a run's page's words, app.shown), every level in them with its sign (app.figs); an axis of levels ticked with
    signed figures. The drawing itself is unchanged."""
    from . import figs as FG

    def fix(t):
        if t is None:
            return
        old = t.get_text()
        if old and not old.startswith("$"):
            new = FG.signed_levels(said(old) if said else old)
            new = re.sub(r"(\([LR]\)) \1$", r"\1", new)          # (a channel named twice at a legend entry's end: once)
            if new != old:
                t.set_text(new)
    for a in [ax] + list(ax.get_shared_x_axes().get_siblings(ax)):
        if a.get_label() == MARK_LABEL:
            continue
        for t in (a.title, a._left_title, a._right_title, a.xaxis.label, a.yaxis.label):
            fix(t)
        for t in a.texts:
            fix(t)
        leg = a.get_legend()
        if leg is not None:
            for t in leg.get_texts():
                fix(t)
            _left_first(a, leg)
        for axis in (a.xaxis, a.yaxis):
            f = axis.get_major_formatter()
            if isinstance(f, matplotlib.ticker.ScalarFormatter):
                f.set_useOffset(False)                 # (each tick its whole figure, never an offset written apart, "1e−6")
                f.set_scientific(False)
            if FG.is_level(_axis_unit(axis.label.get_text())) and not isinstance(f, _SignedTicks):
                axis.set_major_formatter(_SignedTicks(f))


_CHANNEL = re.compile(r"\bIN ([LR])\b|\(([LR])\)$|^([LR])→|OUT ([LR])$")


def _left_first(ax, leg) -> None:
    """The legend's entries as the window lists them: each left channel's trace before the right's, the rest as drawn."""
    try:
        handles, labels = leg.legend_handles, [t.get_text() for t in leg.get_texts()]
    except AttributeError:
        return
    if len(handles) != len(labels) or len(labels) < 2:
        return

    base = lambda t: re.sub(r"\b[LR]\b", "", t) if _CHANNEL.search(t) else t      # noqa: E731  (a trace's name less its channels)

    def key(i):
        m = _CHANNEL.search(labels[i])
        ch = next((g for g in (m.groups() if m else ()) if g), "")       # (the first channel it names: "L→R" is the left's)
        first = next(j for j in range(len(labels)) if base(labels[j]) == base(labels[i]))
        return (first, 0 if ch == "L" else 1 if ch == "R" else 0, i)
    order = sorted(range(len(labels)), key=key)
    if order == list(range(len(labels))):
        return
    props = {"loc": getattr(leg, "_loc", "best"), "fontsize": leg.get_texts()[0].get_fontsize(), "frameon": leg.get_frame_on(),
             "ncol": getattr(leg, "_ncols", 1)}
    colors = [t.get_color() for t in leg.get_texts()]
    new = ax.legend([handles[i] for i in order], [labels[i] for i in order], **props)
    for t, i in zip(new.get_texts(), order):
        t.set_color(colors[i])


def window_axes(axes) -> None:
    """Each axis a painter declared (declare), on these axes and their twins, ticked by its kind's rule over the range
    drawn: the window's rule for that kind. An axis the window's own ticks were put on (window_ticks), and one no
    painter declared, is left as it is. Then the words they draw as the window says them (words_drawn: a level signed)."""
    seen = []
    for a0 in axes:
        for ax in [a0] + list(a0.get_shared_x_axes().get_siblings(a0)):
            if ax in seen or ax.get_label() == MARK_LABEL or not ax.axison:
                continue
            seen.append(ax)
            for axis, lim in ((ax.xaxis, ax.get_xlim()), (ax.yaxis, ax.get_ylim())):
                kind = getattr(axis, "_timbrescope_kind", None)
                lo, hi = sorted(lim)
                if kind is None or getattr(axis, "_timbrescope_window", False) or not hi > lo or (kind == "logfreq" and lo <= 0):
                    continue
                _set_ticks(axis, *_kind_ticks(kind, lo, hi))
                if kind == "pct":
                    _pct_words(axis, hi - lo)
                (ax.set_xlim if axis is ax.xaxis else ax.set_ylim)(*lim)
    for a0 in axes:
        words_drawn(a0)


def _axis_unit(label: str) -> str:
    """An axis label's unit: the first of its comma-separated parts that begins with a unit ("IN L, mV" says mV, "dBV
    at the output" dBV, "% of its peak" %), else what its head names in brackets ("Level (dBFS)"), else the first word
    of its head ("DF, against 8 Ω" says DF)."""
    parts = [x.strip() for x in str(label or "").split(",")]
    for part in parts:
        if part and part.split(" ", 1)[0] in _UNIT_WORDS:
            return part.split(" ", 1)[0]
    head = parts[0] if parts else ""
    m = re.fullmatch(r"[^()]*\(([^()]+)\)", head)
    if m:
        return m.group(1).strip()
    return head.split(" ", 1)[0] if head else ""


# the units an axis label can begin with, as the window and the pictures write them
_UNIT_WORDS = ("Hz", "dB", "dBV", "dBu", "dBr", "dBW", "dBFS", "dBc", "V", "mV", "µV", "W", "mW", "Ω", "%", "ms", "µs", "s",
               "seconds", "minutes", "degrees", "ppm")


def window_ticks(ax, axes: Optional[dict]) -> dict:
    """The window's own axes put on a picture of the same view (axes: {x, y: {lo, hi, unit, words, ticks [[value,
    words]], zoomed}} in the plot's data coordinates, QA.graph.pictureAxes): each axis whose unit is the picture's own,
    or one of its dimension (mV onto V), takes the window's ticks, words and all (an unlabelled tick a minor line), and
    its unit's words; its range is the window's where the window is zoomed, else the window's widened to hold what the
    painter drew (its room for a legend and limit lines). An axis whose units can't be compared is left as its painter
    drew it. Returns the range applied, as a zoom."""
    out = {}
    for k, axis in (("x", ax.xaxis), ("y", ax.yaxis)):
        a = (axes or {}).get(k)
        if not isinstance(a, dict) or not isinstance(a.get("ticks"), list):
            continue
        mine = ax.get_xlabel() if k == "x" else ax.get_ylabel()
        unit = _axis_unit(str(a.get("unit") or ""))
        f = 1.0 if unit == _axis_unit(mine) else _scale(unit, _axis_unit(mine))
        try:
            lo, hi = float(a["lo"]) * f, float(a["hi"]) * f
        except (TypeError, ValueError, KeyError):
            continue
        if f is None or not (math.isfinite(lo) and math.isfinite(hi) and hi > lo):
            continue
        if (ax.get_xscale() if k == "x" else ax.get_yscale()) == "log" and lo <= 0:
            continue
        ticks = [(float(v) * f, str(w)) for v, w in a["ticks"] if isinstance(v, (int, float)) and math.isfinite(v)]
        if not a.get("zoomed"):                      # unzoomed: the painter's own room kept too
            own = sorted(ax.get_xlim() if k == "x" else ax.get_ylim())
            lo, hi = min(lo, own[0]), max(hi, own[1])
        _set_ticks(axis, [(v, w) for v, w in ticks if w], [v for v, w in ticks if not w])
        axis._timbrescope_window = True
        (ax.set_xlim if k == "x" else ax.set_ylim)(lo, hi)
        words = str(a.get("words") or "")
        if words and _axis_unit(words) != _axis_unit(mine):   # the unit as the window says it (its ticks' words are in it)
            if _unit_key(mine) == _axis_unit(mine):          # a label that is its unit, and words after it: the unit replaced
                (ax.set_xlabel if k == "x" else ax.set_ylabel)(words + mine[len(_unit_key(mine)):])
            else:                                            # else the window's own words for the axis
                (ax.set_xlabel if k == "x" else ax.set_ylabel)(words)
        out[k + "0"], out[k + "1"] = lo, hi
    return out


def _volts_scale(peak: float):
    """A waveform's units by its largest |v|, as the window's graph picks them (graph.js waveModel): V from 0.5 V, mV
    from 0.5 mV, else µV. The same run gets the same units in both, so a zoom box or note made in the window lands
    where it was made."""
    return (1.0, "V") if peak >= 0.5 else (1e3, "mV") if peak >= 5e-4 else (1e6, "µV")


def _draw_spectrogram(ax, t, m: str, results: dict, settings: dict, theme: str, channels: Optional[str] = None) -> str:
    """A spectrogram as the window draws it under the page's settings (sg_plan, the window's rule): the channel shown,
    its colour map (grey for the photocopier), the span of levels, which way round its axes are, the columns the FFT
    size doesn't resolve left empty, and a colour bar with its dBV figures. Returns the title's words for it."""
    g = settings.get(m) or {}
    graph = results.get("graph") or {}
    sg = graph.get("spectrogram")
    plan = sg_plan(sg, g, "LR" if channels is None else channels) if sg else None
    if not sg or plan["channel"] is None:
        if sg:
            why = plan["why"]
        elif m == "fr":
            why = ("Needs the log sweep" if results.get("method") != "Chirp" else
                   "This run saved no recording of its inputs to work a spectrogram from" if "spectrogram" in graph else
                   "This run was made by a version that worked out no spectrogram: recalculate it")
        else:
            why = "Needs 4 averages or more" if m == "noise" else "Needs a run (not a block from continuous mode) of two frames or more"
        ax.set_xticks([])
        ax.set_yticks([])
        ax.text(0.5, 0.5, why, transform=ax.transAxes, ha="center", va="center", color=t["muted"])
        return " · spectrogram"
    c, grid, first, lo, hi = plan["channel"], plan["grid"], plan["first"], plan["lo"], plan["hi"]
    cells = np.ma.masked_where(np.broadcast_to(np.arange(sg["cols"]) < first, grid.shape), grid)     # not resolved: empty
    fe = sg["fmin"] * (sg["fmax"] / sg["fmin"]) ** (np.arange(sg["cols"] + 1) / sg["cols"])
    te = np.arange(sg["rows"] + 1) * sg["dt"]
    name = "grey" if theme == "bw" else g.get("sgColours") if g.get("sgColours") in SG_COLOURS else "Rainbow"
    cmap = sg_cmap(name)
    across = g.get("sgAxes", "Time across") != "Frequency across"
    if across:
        mesh = ax.pcolormesh(te, fe, cells.T, cmap=cmap, vmin=lo, vmax=hi, shading="flat")
        ax.set_yscale("log")
        ax.set_ylim(sg["fmin"], sg["fmax"])
        declare(ax.yaxis, "logfreq")
        _set_ticks(ax.yaxis, *_kind_ticks("logfreq", sg["fmin"], sg["fmax"]))
        ax.set_ylabel("Hz")
        ax.set_xlabel("seconds")
    else:
        mesh = ax.pcolormesh(fe, te, cells, cmap=cmap, vmin=lo, vmax=hi, shading="flat")
        _freq_axis(ax, sg["fmin"], sg["fmax"])
        ax.set_ylabel("seconds")
    mesh.set_zorder(2)                                 # the image over the grid, as the window draws it
    ax.set_axisbelow(True)
    bar = ax.figure.colorbar(mesh, ax=ax, pad=0.015, fraction=0.04)
    bar.set_label("dBV", color=t["muted"])
    bar.ax.tick_params(colors=t["muted"], labelsize=8)
    bar.outline.set_edgecolor(t["major"])
    ends = SG_ENDS[name]
    words = (f" · spectrogram, {'left' if c == 'L' else 'right'} channel (dBV per bin, {W.minus(f'{lo:g}')} dBV {ends[0]} to "
             f"{W.minus(f'{hi:g}')} dBV {ends[1]})")
    if first:
        words += f", below {round(plan['lowestHz']):g} Hz not resolved"
    if sg.get("frameMs"):
        words += f", frames of {W.sig(sg['frameMs'])} ms every {W.sig(sg['hopMs'])} ms"
    return words


def draw(ax, m: str, results: dict, settings: dict, view: Optional[str] = None, theme: str = "light",
         annotations: Optional[list] = None, stimulus: Optional[dict] = None, channels: Optional[str] = None) -> str:
    """Draw one measurement's graph on `ax`, with the run's annotations made on this view; returns the view drawn.
    stimulus: for a digital run that played several tones, the one drawn ({id, name, spectrum?, fitted?}: see
    _draw_generic). channels: the inputs the window shows ("LR", "L", "R", ""), for a view that draws one of them (the
    spectrogram); None: both."""
    if is_generic(results):                        # a digital run: the generic result's own views [design 12.4]
        return _draw_generic(ax, m, results, settings, view, theme, annotations, stimulus)
    if m == "gen":                                 # the generator's page shows what came back as Level & distortion does
        from . import gen as _gen
        view = view or default_view("gen", settings)
        if view == "recovery":
            t = THEMES.get(theme, THEMES["light"])
            _style(ax, t)
            ax.set_title(_draw_recovery(ax, t, results), color=t["text"], fontsize=10, loc="left")
            return view
        return draw(ax, "thd", results, _gen.as_thd(settings), view, theme, annotations, channels=channels)
    t = THEMES.get(theme, THEMES["light"])
    view = view or default_view(m, settings)
    if view not in VIEWS[m]:
        raise ValueError(f"view for {m} is one of {', '.join(VIEWS[m])}")
    legend_top = False                                 # the legend in one row at the top, clear of limit lines drawn near it
    _style(ax, t)
    lim = settings["limits"]
    show_lim = lim.get("on", True)
    title = ST.TITLES[m]
    g = results.get("graph") or {}
    if m == "noise" and view == "hum":
        w = g.get("mains")
        if not w:
            ax.text(0.5, 0.5, "This run was made before the hum graph: run it again", transform=ax.transAxes, ha="center", va="center", color=t["muted"], fontsize=9)
        else:
            peak = max(max(abs(v) for v in w[c]) for c in "LR") or 1e-9
            scale, unit = _volts_scale(peak)
            for c in "RL":
                y = np.array(w[c]) * scale
                ax.plot(np.arange(len(y)) * w["dt"] * 1000, y, color=t[c], linewidth=1.0, label="IN " + c)
            ax.axhline(0, color=t["major"], linewidth=0.6)
            ax.set_xlabel("ms, two cycles of the mains" + (f", found at {w['hz']:.3f} Hz" if w.get("locked") else ""))
            ax.set_ylabel(unit)
            if unit == "degrees":
                declare(ax.yaxis, "degrees")
        title += " · the hum by itself" + ("" if (w or {}).get("locked") else " (no hum to lock to: the noise, averaged)")
    elif m == "thd" and view == "transfer":
        tr = g.get("transfer") or {"x": []}
        if not tr["x"]:
            ax.text(0.5, 0.5, "The transfer curve needs a tone whose frequency is known", transform=ax.transAxes, ha="center", va="center", color=t["muted"], fontsize=9)
        vals = [abs(v) for c in "LR" if tr.get(c) for h in ("up", "down") for v in tr[c][h] if v is not None]
        k, unit = (1e4, "ppm of the peak") if (max(vals) if vals else 0) < 0.05 else (1.0, "% of the peak")
        for c in "RL":
            if tr.get(c):
                for h, style in (("down", "dashed"), ("up", "solid")):
                    ax.plot(tr["x"], [np.nan if v is None else v * k for v in tr[c][h]], color=t[c], linewidth=1.0, linestyle=style,
                            label=f"IN {c}, {'going up' if h == 'up' else 'coming down'}")
        ax.axhline(0, color=t["major"], linewidth=0.6)
        ax.set_xlim(-100, 100)
        ax.set_xlabel("% of the tone’s peak")             # the window's words for this axis
        ax.set_ylabel(unit)
        if unit == "degrees":
            declare(ax.yaxis, "degrees")
        title += " · transfer curve: departure from a straight line"
    elif m == "zout" and view == "spk":
        if not results.get("speaker"):
            ax.text(0.5, 0.5, "This needs a loudspeaker chosen under Readings: it is worked out from the run", transform=ax.transAxes, ha="center", va="center", color=t["muted"], fontsize=9)
        f = g["f"]
        for c in "RL":
            if results.get("speaker") and g.get(c) and g[c].get("spk"):
                ax.plot(f, [math.nan if v is None else v for v in g[c]["spk"]], color=t[c], marker="o", markersize=3, linewidth=1.3, label="OUT " + c)
        ax.axhline(0, color=t["major"], linewidth=0.6)
        _freq_axis(ax, min(f) / 1.15, max(f) * 1.15)
        ax.set_ylabel("dB against " + W.hz((results.get("speaker") or {}).get("refHz") or 1000.0))
        title = "Output impedance · the response into " + ((results.get("speaker") or {}).get("name") or "a loudspeaker") + " (worked out, nothing connected)"
    elif m in ("noise", "thd", "fr") and view == "spectrogram":
        title += _draw_spectrogram(ax, t, m, results, settings, theme, channels)
    elif m in ("thd", "noise") and view == "bands":
        b = g.get("bands") or {"f": []}
        off, unit = unit_off(m, results, settings)    # in the page's units, less the external gain, as the window's trace
        if not b["f"]:
            ax.text(0.5, 0.5, "No band holds an FFT bin: a larger FFT", transform=ax.transAxes, ha="center", va="center", color=t["muted"])
        else:
            vals = [v + off for c in "LR" for v in b[c] if v is not None]
            bot = math.floor((min(vals) - 6) / 10) * 10
            lo, hi = np.log(np.array(b["lo"])), np.log(np.array(b["hi"]))
            for j, c in enumerate("LR"):
                x0 = np.exp(lo + j * (hi - lo) / 2)
                x1 = np.exp(lo + (j + 1) * (hi - lo) / 2)
                ax.bar(x0, [np.nan if v is None else v + off - bot for v in b[c]], width=(x1 - x0) * 0.9, bottom=bot, align="edge", color=t[c],
                       label="IN " + c, hatch="//" if theme == "bw" and c == "R" else None)
            _freq_axis(ax, b["lo"][0], b["hi"][-1])
            ax.set_ylim(bot, math.ceil((max(vals) + 3) / 10) * 10)
        ax.set_ylabel(unit)
        title += " · " + ("octave" if b.get("perOctave") == 1 else f"1/{b.get('perOctave', 3)}-octave") + " bands"
    elif m in ("thd", "noise") and view == "spectrum":
        sp = g["spectrum"]
        n = sp["cols"]
        off, unit = unit_off(m, results, settings)    # in the page's units, less the external gain, as the window's trace
        lin = bool(sp.get("lin"))                      # the columns are evenly spaced in hertz, not in octaves
        f = (sp["fmin"] + (sp["fmax"] - sp["fmin"]) * (np.arange(n) + 0.5) / n if lin
             else sp["fmin"] * (sp["fmax"] / sp["fmin"]) ** ((np.arange(n) + 0.5) / n))
        for c in "RL":
            ax.plot(f, np.array(sp[c + "mx"]) / 10 + off, color=t[c], linewidth=0.7, label="IN " + c)
        # to the data: a 50 W fundamental at +26 dBV was off the top of a fixed +10 dBV axis
        top = max(10 if m == "thd" else -90, math.ceil((max(max(sp["Lmx"]), max(sp["Rmx"])) / 10 + off) / 10) * 10 + 10)
        ax.set_ylim(top - (190 if m == "thd" else 90), top)
        if lin:
            ax.set_xlim(sp["fmin"], sp["fmax"])
            declare(ax.xaxis, "linfreq")                # 5k from a thousand up, the window's step
            ax.set_xlabel("Hz, linear")
        else:
            _freq_axis(ax, sp["fmin"], sp["fmax"])
        ax.set_ylabel(unit)
        if m == "thd" and settings["thd"]["markers"] == "On":
            L = results["channels"]["L"]
            for h in L["harmonics"][:4]:
                if h["dbv"] is not None:
                    ax.annotate(f"H{h['n']}", (h["hz"], h["dbv"] + off), textcoords="offset points", xytext=(0, 6), ha="center",
                                fontsize=7, color=t["muted"])
        title += " · spectrum"
    elif view == "envelope" and g.get("envelope"):
        e = g["envelope"]
        long = e["ms"] > 2000
        for c in "RL":
            tt = (e["t0"] + np.arange(len(e[c])) * e["dt"]) * (1 if long else 1000)
            ax.plot(tt, e[c], color=t[c], linewidth=1.0, label="IN " + c)
        ax.set_xlabel("seconds" if long else "ms")
        ax.set_ylabel("dBV")
        title += f" · envelope: the level over {W.sig(e['winMs'])} ms windows"
    elif view == "residual" and g["waveform"].get("rL") is not None:
        w = g["waveform"]
        peak = max(max(abs(v) for v in w["r" + c]) for c in "LR") or 1e-9
        scale, unit = _volts_scale(peak)
        for c in "RL":
            y = np.array(w["r" + c]) * scale
            ax.plot(np.arange(len(y)) * w["dt"] * 1000, y, color=t[c], linewidth=0.8, label="IN " + c)
        ax.set_xlabel("ms, from the fundamental's rising zero crossing")
        ax.set_ylabel(unit)
        if unit == "degrees":
            declare(ax.yaxis, "degrees")
        title += " · residual: the signal less its fundamental"
    elif m == "thd" and view == "xy":
        w = g["waveform"]
        ax.plot(w["L"], w["R"], color=t["L"], linewidth=0.8)
        ax.set_aspect("equal", adjustable="datalim")
        ax.set_xlabel("IN L, V")
        ax.set_ylabel("IN R, V")
        title += " · X–Y: the right input vs the left"
    elif m in ("thd", "noise"):
        w = g["waveform"]
        scale, unit = _volts_scale(max(max((abs(v) for v in w[c]), default=0.0) for c in "LR"))
        pre = float(w.get("preMs") or 0.0)
        for c in "RL":
            y = np.array(w[c]) * scale
            ax.plot(np.arange(len(y)) * w["dt"] * 1000 - pre, y, color=t[c], linewidth=0.8, label="IN " + c)
        tk = (w.get("trig") or {}).get("kind")
        ax.set_xlabel("ms" + (", from the fundamental's rising zero crossing" if w.get("trigger") else
                              f", from the {tk.lower()} crossing of {w['trig']['level']:g} V on IN {w['trig']['ch']}" if tk in ("Rising", "Falling") and w["trig"]["found"] else ""))
        ax.set_ylabel(unit)
        if unit == "degrees":
            declare(ax.yaxis, "degrees")
        title += " · waveform"
    elif m == "fr" and results.get("nothingRead") and view in ("gain", "phase", "bode", "gd", "pd", "harmonics", "nyquist", "nichols", "coherence"):
        # no point of the response was kept: no drawing, and why in its place (the time views keep the impulse response)
        ax.set_yticks([])
        ax.set_xticks([])
        ax.text(0.5, 0.5, results["nothingRead"] + ".", transform=ax.transAxes, ha="center", va="center", color=t["muted"], fontsize=9, wrap=True)
        title += " · " + {v: k for k, v in FR_VIEWS.items()}.get(view, view).lower()
    elif m == "fr" and view == "bode":
        # gain against the left scale, solid; phase against a second scale on the right, dashed
        lp = bool(results.get("loop") and g.get("loop"))
        # the channels that played only (as the window's graph): an input the generator didn't play into has no response
        src = g["loop"] if lp else {"L": g["rel"]} if settings["fr"]["ref"] == "Right input" and "rel" in g else {c: g[c] for c in "RL" if g.get(c) and c in (results.get("channelsPlayed") or "LR") + ("R" if results.get("reference") == "Right input" else "")}
        ax2 = ax.twinx()
        for c, d in src.items():
            if d and d["f"]:
                ax.plot(d["f"], d["gain"], color=t[c], linewidth=1.4, label=((results["loop"].get(c) or {}).get("label", c) if lp else "IN " + c))
                ax2.plot(d["f"], d["phase"], color=t[c], linewidth=1.0, linestyle="dashed")
        f = next((d["f"] for d in src.values() if d and d["f"]), [10, 20000])
        _freq_axis(ax, max(f[0], 10 if not lp else f[0]), f[-1])            # to the sweep's last point
        ax.set_ylabel("dB (solid)")
        ax2.set_ylabel("degrees (dashed)", color=t["muted"])
        ax2.tick_params(colors=t["muted"], labelsize=8)
        for sp in ax2.spines.values():
            sp.set_color(t["major"])
        if lp:
            ax.axhline(0, color=t["fail"], linewidth=0.8, linestyle="dashed")
        title += " · Bode" + (", loop gain" if lp else "")
    elif m == "fr" and view in ("impulse", "step", "harmonics", "nyquist", "nichols", "coherence") or (
            m == "fr" and view in ("gain", "phase") and results.get("loop") and g.get("loop")):
        title += _draw_fr_more(ax, t, results, g, view)
    elif m == "fr":
        key = {"gain": "gain", "phase": "phase", "gd": "gd", "pd": "pd"}[view]
        rel = settings["fr"]["ref"] == "Right input" and "rel" in g
        series = [("rel", t["L"], "IN L over IN R")] if rel else [(c, t[c], "IN " + c) for c in "RL" if c in (results.get("channelsPlayed") or "LR") + ("R" if results.get("reference") == "Right input" else "")]
        for k, col, lab in series:
            s = g.get(k)
            if s and s["f"]:
                ax.plot(s["f"], s[key], color=col, linewidth=1.4 if results.get("method") != "Stepped" else 1.0,
                        marker="o" if results.get("method") == "Stepped" else None, markersize=3, label=lab)
        fs = results.get("fs", 48000)
        last = max((s["f"][-1] for k, _, _ in series for s in [g.get(k)] if s and s["f"]), default=min(24000, fs / 2))
        _freq_axis(ax, 10, last)                                            # to the sweep's last point (the headline may point above 20 kHz)
        ax.set_ylabel({"gain": "dB", "phase": "degrees", "gd": "µs", "pd": "µs"}[view])
        if view == "phase":
            declare(ax.yaxis, "degrees")
        if view == "gain" and show_lim and not rel and settings["fr"]["norm"] == "1 kHz":
            for sgn in (1, -1):
                ax.hlines(sgn * lim["fr"], 20, 20000, colors=t["limit"], linestyles="dashed", linewidth=1)
            # the axis follows the data, the limit lines kept in view: +/-2.5 x the limit cut a -4 dB response off
            vals = [v for k, _, _ in series for s in [g.get(k)] if s and s["f"] for v, fq in zip(s[key], s["f"]) if v is not None and fq >= 10]
            lo_v = min(min(vals, default=0.0), -lim["fr"])
            hi_v = max(max(vals, default=0.0), lim["fr"])
            pad = max(0.05, 0.1 * (hi_v - lo_v))
            # a band above the upper limit line, clear of it and of the trace, where the legend goes (in one row)
            ax.set_ylim(lo_v - pad, hi_v + pad + 0.22 * (hi_v - lo_v + 2 * pad))
            legend_top = True
        title += " · " + {"gain": "gain", "phase": "phase", "gd": "group delay", "pd": "phase delay"}[view]
    elif m == "tvf":
        steps = results["steps"]
        f = [st["f"] for st in steps]
        key, dash, unit = {"thdn": ("thdn", "thd", "dB"), "level": ("level", None, "dBV"), "gain": ("gain", None, "dB"),
                           "phase": ("phase", None, "degrees"), "snr": ("snr", None, "dB"), "harmonics": ("h0", "h1", "dBc"),
                           "thdnorm": ("thdNorm", "thd", "dB"), "evenodd": ("even", "odd", "dB"), "hnorm": ("hn0", "hn1", "dBc")}[view]
        for c in "RL":
            rows = [st for st in steps if st[c] is not None]
            if not rows:
                continue
            def val(st, k):
                if k in ("h0", "h1", "hn0", "hn1"):
                    h = st[c].get("hNorm" if k.startswith("hn") else "h") or []
                    i = int(k[-1])
                    return h[i] if len(h) > i else None
                return st[c].get(k)
            ys = [val(st, key) for st in rows]
            ax.plot([st["f"] for st in rows], [np.nan if v is None else v for v in ys], color=t[c], marker="o", markersize=3, linewidth=1.3, label="IN " + c)
            if dash:
                yd = [val(st, dash) for st in rows]
                ax.plot([st["f"] for st in rows], [np.nan if v is None else v for v in yd], color=t[c], linestyle="dashed", linewidth=1)
            if view == "thdnorm" and any("thdNormSweep" in st[c] for st in rows):
                # from the harmonics that stand clear for the whole sweep: what Worst THD, normalised reads
                ax.plot([st["f"] for st in rows], [np.nan if st[c].get("thdNormSweep") is None else st[c]["thdNormSweep"] for st in rows],
                        color=t[c], linestyle="dotted", linewidth=1.2)
            if view in ("thdnorm", "hnorm"):
                # a step with a harmonic on a mains multiple where hum was read, left out of the normalised figures: ringed
                hum = [(st["f"], y) for st, y in zip(rows, ys) if st[c].get("hMains") and y is not None]
                if hum:
                    ax.plot([p[0] for p in hum], [p[1] for p in hum], linestyle="none", marker="o", markersize=7, markerfacecolor="none",
                            markeredgecolor=t[c], markeredgewidth=1.1)
            if view == "thdn" and any(st[c].get("floor") is not None for st in rows):
                ax.plot([st["f"] for st in rows], [np.nan if st[c].get("floor") is None else st[c]["floor"] for st in rows],
                        color=t["muted"], linestyle="dotted", linewidth=1)
        _freq_axis(ax, min(f) / 1.2, max(f) * 1.2)
        ax.set_ylabel(unit)
        if unit == "degrees":
            declare(ax.yaxis, "degrees")
        if view == "thdn" and show_lim:
            ax.hlines(lim["tvf"], min(f), max(f), colors=t["limit"], linestyles="dashed", linewidth=1)
        title = "Stepped frequency sweep · " + {"thdn": "THD+N (solid), THD (dashed)" + (", noise floor (dotted)" if results.get("floors") else ""), "level": "level", "gain": "gain",
                                                "phase": "phase", "snr": "SNR", "harmonics": "H2 (solid) and H3 (dashed)",
                                                "thdnorm": ("THD normalised (solid), whole sweep (dotted), as measured (dashed)" if any("thdNormSweep" in (st[c] or {}) for st in steps for c in "LR")
                                                           else "THD normalised to the response (solid), as measured (dashed)"),
                                                "evenodd": "even harmonics (solid) and odd (dashed)",
                                                "hnorm": "H2 (solid) and H3 (dashed), normalised to the response"}[view]
        if view in ("thdnorm", "hnorm") and any((st.get(c) or {}).get("hMains") for st in steps for c in "LR"):
            ax.plot([], [], linestyle="none", marker="o", markersize=7, markerfacecolor="none", markeredgecolor=t["muted"],
                    label="ringed: a harmonic on the mains left out, hum read there")
        ext = results.get("outside")
        if ext:                                        # no generator: each tone's level against the reference tone, and no phase
            ref = W.hz(float((ext.get("ref") or {}).get("hz") or 1000.0))
            if view == "gain":
                title = f"Stepped frequency sweep · response vs frequency, re the tone at {ref}"
                ax.set_ylabel(f"dB against {ref}")
            elif view == "phase":
                ax.text(0.5, 0.5, "An outside source has no phase: the analyzer played nothing to measure against", transform=ax.transAxes,
                        ha="center", va="center", color=t["muted"], fontsize=9)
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
        if view == "phase":
            declare(ax.yaxis, "degrees")
        title = f"Impedance of {results.get('part') or 'the part'} through {results['rs']:g} Ω"
    elif m == "pop":
        if view == "whole":
            tt = np.arange(g["n"]) * g["dt"]
            for c in "RL":
                ax.fill_between(tt, g[c]["min"], g[c]["max"], color=t[c], alpha=0.8, linewidth=0.5, label="IN " + c)
            ax.set_xlabel("seconds")
        else:
            z = g["zoom"]
            for c in "RL":
                ax.plot((z["t0"] + np.arange(len(z[c])) * z["dt"] - z["peakS"]) * 1000, z[c], color=t[c], linewidth=0.9, label="IN " + c)
            ax.set_xlabel("ms from the largest peak")
        if show_lim:
            for sgn in (1, -1):
                ax.axhline(sgn * lim["pop"], color=t["limit"], linestyle="dashed", linewidth=1)
        ax.set_ylabel("V")
        title = "Switching transients · " + ("the whole recording" if view == "whole" else "the pop")
    elif m == "wf":
        for c in "RL":
            if not g.get(c):
                continue
            if view == "spectrum":
                ax.plot(g[c]["spectrum"]["f"], g[c]["spectrum"]["pct"], color=t[c], linewidth=1.2, label="IN " + c)
            else:
                tt = np.arange(len(g[c]["weighted"])) * g[c]["dt"]
                ax.plot(tt, g[c]["unweighted"], color=t[c], linewidth=0.6, alpha=0.35)
                ax.plot(tt, g[c]["weighted"], color=t[c], linewidth=1.2, label="IN " + c)
        if view == "spectrum":
            _freq_axis(ax, 0.2, 200.0)
            ax.set_ylabel("% peak")
        else:
            ax.set_xlabel("seconds")
            ax.set_ylabel("%")
            if show_lim:
                for sgn in (1, -1):
                    ax.axhline(sgn * lim["wf"], color=t["limit"], linestyle="dashed", linewidth=1)
        title = "Wow & flutter · " + ("the speed’s spectrum" if view == "spectrum" else "the speed’s departure, weighted (solid) and unweighted (faint)")
    elif m == "cmrr":
        f = g["f"] or [20, 20000]
        for c in "RL":
            if g.get(c):
                ax.plot(f, [np.nan if v is None else v for v in g[c]["cmrr"]], color=t[c], marker="o", markersize=3, linewidth=1.3, label="IN " + c)
                ax.plot(f, [np.nan if v is None else v for v in g[c]["floor"]], color=t[c], linestyle="dotted", linewidth=0.8)
        _freq_axis(ax, min(f) / 1.15, max(f) * 1.15)
        ax.set_ylabel("dB")
        title = "Common-mode rejection vs frequency (dotted: the most the floor lets it read)"
    elif m == "trend":
        tt = np.array(g["t"])
        hand = results.get("hand")
        mins = not hand and tt[-1] > 300
        k = 1000.0 if view == "dc" else 1.0
        order = np.argsort(tt) if hand else np.arange(len(tt))          # typed in any order: drawn in the order of their places
        xs = tt[order] / (60 if mins else 1)
        marks = dict(marker="o", markersize=3) if hand or len(tt) <= 120 else {}
        if view == "balance":
            y = np.array([np.nan if v is None else v for v in (g.get("balance") or [None] * len(tt))], dtype=float)[order]
            ax.plot(xs, y, color=t["text"], linewidth=1.2, label="R − L", **marks)
            ax.axhline(0, color=t["major"], linewidth=0.6)
        else:
            for c in "RL":
                y = np.array([np.nan if v is None else v * k for v in g[c][view]], dtype=float)[order]
                if not all(np.isnan(y)):
                    ax.plot(xs, y, color=t[c], linewidth=1.2, label="IN " + c, **marks)
        if hand and not hand.get("numeric"):
            ax.set_xticks(list(tt))
            ax.set_xticklabels([str(x)[:14] for x in hand["labels"]], rotation=30 if len(tt) > 6 else 0, ha="right" if len(tt) > 6 else "center")
        ax.set_xlabel((hand["what"] if hand.get("numeric") else "reading, as named") if hand else "minutes" if mins else "seconds")
        ax.set_ylabel({"level": "dBV", "thdn": "dB", "thd": "dB", "hz": "Hz", "dc": "mV", "balance": "dB, right less left"}[view])
        if view == "hz":
            ax.ticklabel_format(axis="y", useOffset=False)
        title = ("Readings by hand · " if hand else "Data logging · ") + {
            "level": "level", "thdn": "THD+N", "thd": "THD", "hz": "frequency of the largest tone", "dc": "DC", "balance": "balance"}[view]
    elif m == "maxout" and view == "burst":
        wv = (results.get("burst") or {}).get("waveform")
        if not wv:
            ax.text(0.5, 0.5, "The burst waveform needs the Burst mode", transform=ax.transAxes, ha="center", va="center", color=t["muted"])
        else:
            for c in "RL":
                if wv.get(c):
                    ax.plot((wv["t0"] + np.arange(len(wv[c])) * wv["dt"]) * 1000, wv[c], color=t[c], linewidth=0.8, label="IN " + c)
            ax.set_xlabel("ms from the start of the burst")
            ax.set_ylabel("V")
        title = "Maximum output · the burst as it came back"
    elif m == "maxout" and results.get("mode") == "Across frequency":
        for c in "RL":
            pts = [(p["f"], p[c]["dbv"], p[c]["reached"]) for p in results["points"] if p.get(c) and p[c].get("dbv") is not None]
            if pts:
                ax.plot([p[0] for p in pts], [p[1] if p[2] else np.nan for p in pts], color=t[c], marker="o", markersize=3, linewidth=1.3, label="IN " + c)
                ax.plot([p[0] for p in pts if not p[2]], [p[1] for p in pts if not p[2]], color=t[c], marker="^", markersize=4, linestyle="none")
        f = [p["f"] for p in results["points"]] or [20, 20000]
        _freq_axis(ax, min(f) / 1.15, max(f) * 1.15)
        ax.set_ylabel("dBV at the output")
        title = f"Maximum output at {results['target']:g} % {results['metric']} vs frequency (triangles: not reached)"
    elif m == "maxout":
        key = "thdn" if results["metric"] == "THD+N" else "thd"
        for c in "RL":
            rows = sorted([st for st in results["steps"] if st.get(c) and st[c].get(key) is not None], key=lambda st: st[c]["level"])
            if rows:
                ax.plot([st[c]["level"] for st in rows], [st[c][key] for st in rows], color=t[c], marker="o", markersize=3, linewidth=1.3, label="IN " + c)
        ax.axhline(results["targetDb"], color=t["limit"], linestyle="dashed", linewidth=1)
        ax.set_xlabel("dBV at the output")
        ax.set_ylabel("dB")
        title = f"Maximum output · the search for {results['target']:g} % {results['metric']} at {W.hz(results['freq'])}"
    elif m == "xtalk":
        D = results["directions"]
        for d, c, lbl in (("LR", "L", "L→R"), ("RL", "R", "R→L")):
            f = D[d]["f"]
            ax.plot(f, [np.nan if v is None else v for v in D[d]["db"]], color=t[c], marker="o", markersize=3, linewidth=1.3, label=lbl)
            ax.plot(f, [np.nan if v is None else v for v in D[d]["floor"]], color=t[c], linestyle="dotted", linewidth=0.8)
        f = D["LR"]["f"] or [20, 20000]
        _freq_axis(ax, min(f) / 1.15, max(f) * 1.15)
        ax.set_ylabel("dB")
        title = "Crosstalk vs frequency (dotted: the floor)"
    elif m == "imd" and view == "mtdist":
        # against the tones' total, each stretch between two tones; or (imd.mtRef "Each tone") each tone's band against it
        per = (settings.get("imd") or {}).get("mtRef") == "Each tone"
        segs = {c: ((results.get("channels") or {}).get(c) or {}).get("bands" if per else "segments") for c in "LR"}
        if not any(segs.values()):
            ax.text(0.5, 0.5, "Distortion vs frequency is worked out from a multitone at one level: run one", transform=ax.transAxes,
                    ha="center", va="center", color=t["muted"], fontsize=9)
        else:
            for c in "RL":
                s = segs[c]
                if not s:
                    continue
                f = [x["hz"] for x in s]

                def ys(k):
                    return [np.nan if x[k] is None else x[k] for x in s]
                ax.plot(f, ys("noise"), color=t[c], linestyle="dotted", linewidth=1, alpha=0.55)
                if per:
                    ax.plot(f, ys("tdn"), color=t[c], linewidth=0.9, alpha=0.6)
                ax.plot(f, ys("odd"), color=t[c], linestyle=(0, (2, 3)), linewidth=0.9)
                ax.plot(f, ys("even"), color=t[c], linestyle=(0, (5, 4)), linewidth=1.1)
                ax.plot(f, ys("td"), color=t[c], marker="o", markersize=3, linewidth=1.5, label="IN " + c)
            s = next(v for v in segs.values() if v)
            _freq_axis(ax, s[0]["lo"] / 1.1, s[-1]["hi"] * 1.1)
            # the line styles' key in the legend, beside the channels: a title holding it ran off a narrow picture
            ax.plot([], [], color=t["muted"], linestyle=(0, (5, 4)), linewidth=1.1, label="even orders")
            ax.plot([], [], color=t["muted"], linestyle=(0, (2, 3)), linewidth=0.9, label="odd orders")
            ax.plot([], [], color=t["muted"], linestyle="dotted", linewidth=1, alpha=0.55, label="the noise")
            if per:
                ax.plot([], [], color=t["muted"], linewidth=0.9, alpha=0.6,
                        label="all but the tones" + (" (IEC 60268-21)" if results.get("humInTdn") is not False else ", hum left out"))
            lo, hi = ax.get_ylim()
            ax.set_ylim(lo - 0.3 * (hi - lo), hi)        # room for the legend in a row along the bottom
        ax.set_ylabel("dB against the tone in each band" if per else "dB against the tones")
        title = "Multitone distortion vs frequency"
    elif m == "imd" and results.get("mode") == "Single" and (results.get("graph") or {}).get("spectrum"):
        sp = results["graph"]["spectrum"]
        n = sp["cols"]
        f = [sp["fmin"] * (sp["fmax"] / sp["fmin"]) ** ((i + 0.5) / n) for i in range(n)]
        for c in "RL":
            ax.plot(f, np.array(sp[c + "mx"]) / 10, color=t[c], linewidth=0.7, label="IN " + c)
        _freq_axis(ax, sp["fmin"], sp["fmax"])
        ax.set_ylabel("dBV")
        title = f"IMD, {results['std']} · spectrum"
    elif m == "imd" and results.get("mode") == "Frequency":
        for c in "RL":
            rows = [st for st in results["steps"] if st[c] is not None and st[c]["imd"] is not None]
            if rows:
                ax.plot([st["f"] for st in rows], [st[c]["imd"] for st in rows], color=t[c], marker="o", markersize=3, linewidth=1.3, label="IN " + c)
                _imd_tops(ax, results["steps"], c, lambda st: st["f"], t[c])
                if any(st[c].get("floorOff") is not None for st in rows):
                    ax.plot([st["f"] for st in rows], [np.nan if st[c].get("floorOff") is None else st[c]["floorOff"] for st in rows],
                            color=t["muted"], linestyle="dotted", linewidth=1)
        f = [st["f"] for st in results["steps"]]
        _freq_axis(ax, min(f) / 1.15, max(f) * 1.15)
        ax.set_ylabel("dB")
        title = f"{results['std']} IMD vs frequency"
    elif m == "imd":
        d = results.get("drive")
        key = ("watts" if d["unit"] == "W" else "volts") if d else None
        for c in "RL":
            rows = [st for st in results["steps"] if st[c] is not None and st[c]["imd"] is not None]
            if rows:
                xs = [st[c][key] for st in rows] if d else [st["dbv"] for st in rows]
                ax.plot(xs, [st[c]["imd"] for st in rows], color=t[c], marker="o", markersize=3, linewidth=1.3, label="IN " + c)
                _imd_tops(ax, results["steps"], c, (lambda st: st[c][key]) if d else (lambda st: st["dbv"]), t[c])
                if any(st[c].get("floorOff") is not None for st in rows):
                    ax.plot(xs, [np.nan if st[c].get("floorOff") is None else st[c]["floorOff"] for st in rows], color=t["muted"],
                            linestyle="dotted", linewidth=1)
        if d:
            ax.set_xscale("log")
        ax.set_xlabel(((("W" if d["unit"] == "W" else "V") + " at the output") if d else "dBV at the device") + ", peak as a sine")
        ax.set_ylabel("dB")
        title = f"{results['std']} IMD vs level"
    elif m == "wave":
        g = results["graph"]
        on = [c for c in "LR" if g.get(c)]
        if view == "period" or not (g.get("edges") or {}).get(view):
            M, T = g["points"], g["T"]
            tt = np.arange(M) * T / M * 1e6
            ref = np.array(g["stim"], dtype=float)
            if on:
                ys = np.array(g[on[0]], dtype=float)
                # by the flat tops' gain, as the edges are (a run kept before it was sent: by the peak to peak)
                ref = ref * (g["stimScale"] if g.get("stimScale") else np.ptp(ys) / np.ptp(ref) if np.ptp(ref) > 0 else 1.0)
            traces = {c: np.array(g[c], dtype=float) for c in on}
        else:                                          # an edge, at full resolution, the stimulus already scaled
            e = g["edges"][view]
            ref = np.array(e["stim"], dtype=float)
            tt = e["t0Us"] + np.arange(len(ref)) * e["dtUs"]
            traces = {c: np.array(e[c], dtype=float) for c in on if e.get(c)}
        # ms when the period (or the edge's span) is 5000 µs or more, else µs, as the window's graph (graph.js sqModel)
        span = T * 1e6 if view == "period" or not (g.get("edges") or {}).get(view) else e["dtUs"] * len(ref)
        tu = "ms" if span >= 5000 else "µs"
        if tu == "ms":
            tt = tt / 1000.0
        ax.plot(tt, ref, color=t["limit"], linestyle="dashed", linewidth=1, label="stimulus, scaled")
        for c in "RL":
            if c in traces:
                ax.plot(tt, traces[c], color=t[c], linewidth=1.4, label="OUT " + c)
        ax.set_xlabel(tu)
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
                ax.plot(f, [np.nan if v is None else v for v in d["mag"]], color=t[c], marker="o", markersize=3, linewidth=1.3, label="OUT " + c)
            elif view == "df":
                ax.plot(f, [np.nan if v is None else v for v in d["df"]], color=t[c], marker="o", markersize=3, linewidth=1.3, label="OUT " + c)
            elif view == "phase":
                ax.plot(f, d["phase"], color=t[c], marker="o", markersize=3, linewidth=1.3, label="OUT " + c)
            else:
                ax.plot(f, d["r"], color=t[c], marker="o", markersize=3, linewidth=1.3, label="R, OUT " + c)
                ax.plot(f, d["x"], color=t[c], linestyle="dashed", linewidth=1, label="X, OUT " + c)
        _freq_axis(ax, min(f) / 1.15, max(f) * 1.15)
        drawn = [v for c in "LR" if g.get(c) for v in (g[c].get("mag" if view == "impedance" else "df") or []) if v is not None and np.isfinite(v) and v > 0]
        if view in ("impedance", "df") and drawn:        # a log scale needs something above zero (an input's run has no damping factor)
            ax.set_yscale("log")
        ax.set_ylabel({"impedance": "Ω", "df": f"DF, against {results['nominal']:g} Ω", "phase": "degrees", "rx": "Ω"}[view])
        if view == "phase":
            declare(ax.yaxis, "degrees")
        loads = " and ".join("open" if r <= 0 else f"{r:g} Ω" for r in results["loads"])
        if results.get("side") == "input":
            if view == "df":
                ax.text(0.5, 0.5, "Damping factor belongs to an output: this run measured the input's impedance", transform=ax.transAxes,
                        ha="center", va="center", color=t["muted"], fontsize=9)
            title = "Input impedance · " + {"impedance": "|Z|", "df": "damping factor", "phase": "phase of Z", "rx": "R (solid) and X (dashed)"}[view] \
                + f" · through {results['rsTotal']:g} Ω in series"
        else:
            title = "Output impedance · " + {"impedance": "|Z|", "df": "damping factor", "phase": "phase of Z",
                                             "rx": "R (solid) and X (dashed)"}[view] + f" · from {loads}"
    elif m == "tvl" and view == "noisemod":
        nm = results.get("noiseMod") or {}
        f = nm.get("f") or []
        lv = nm.get("levels") or []
        for c in "RL":
            ch = nm.get(c)
            if not ch:
                continue
            k = len(ch["bands"])
            for i, row in enumerate(ch["bands"]):
                if row is None:
                    continue
                ax.plot(f, [np.nan if v is None else v for v in row], color=t[c], linewidth=1.0, alpha=0.3 + 0.7 * (i + 1) / max(k, 1),
                        linestyle="solid" if c == "L" else (0, (4, 2)), label=("IN " + c) if i == k - 1 else None)
        _freq_axis(ax, 16.0, 25000.0)
        ax.set_ylabel("dBV in each third octave")
        title = "Stepped level sweep · noise modulation: the noise by band at each level (" + (f"{min(lv):g} to {max(lv):g} dBV, fainter quieter)" if lv else "")
    else:  # tvl
        steps = results["steps"]
        d = results.get("drive")
        xm = tvl_axis(results, (settings.get("tvl") or {}).get("xAxis")) if view != "output" else "gen"
        by_out = xm != "gen"                            # against what each channel put out: dBV, or volts or watts (log)
        # Distortion in dBV: THD+N and THD as levels, the tone's level added (the window's THD+N view does the same)
        abs_dist = view == "thdn" and (settings.get("tvl") or {}).get("dist") == "dBV"
        lvl = lambda o, k: None if o.get(k) is None or o.get("fundamental") is None else o["fundamental"] + o[k]  # noqa: E731
        nan = lambda v: np.nan if v is None else v      # noqa: E731
        key = {"W": "watts", "V": "volts", "dbv": "level"}.get(xm)
        for c in "RL":
            rows = [st for st in steps if st[c] is not None]
            if not rows:
                continue
            x = [st[c][key] for st in rows] if by_out else [st["dbv"] for st in rows]
            if abs_dist:
                ax.plot(x, [nan(lvl(st[c], "thdn")) for st in rows], color=t[c], marker="o", markersize=3, linewidth=1.3, label="IN " + c)
                ax.plot(x, [nan(lvl(st[c], "thd")) for st in rows], color=t[c], linestyle="dashed", linewidth=1)
                if any(st[c].get("floorLevel") is not None for st in rows):
                    ax.plot(x, [nan(st[c].get("floorLevel")) for st in rows], color=t["muted"], linestyle="dotted", linewidth=1)
            elif view == "thdn":
                ax.plot(x, [st[c]["thdn"] for st in rows], color=t[c], marker="o", markersize=3, linewidth=1.3, label="IN " + c)
                ax.plot(x, [np.nan if st[c]["thd"] is None else st[c]["thd"] for st in rows], color=t[c], linestyle="dashed", linewidth=1)
                if any(st[c].get("floor") is not None for st in rows):
                    ax.plot(x, [np.nan if st[c].get("floor") is None else st[c]["floor"] for st in rows], color=t["muted"],
                            linestyle="dotted", linewidth=1)
            elif view == "output":                     # the tone alone, as the window draws it (the level where there is none)
                ax.plot(x, [nan(st[c].get("fundamental", st[c]["level"])) for st in rows], color=t[c], marker="o", markersize=3,
                        linewidth=1.3, label="IN " + c)
            elif view == "linearity":
                ax.plot(x, [nan(st[c].get("linDev")) for st in rows], color=t[c], marker="o", markersize=3, linewidth=1.3, label="IN " + c)
            elif view == "noise":                      # the noise with the tone playing, as a level, beside the floor
                ax.plot(x, [nan(lvl(st[c], "noise")) for st in rows], color=t[c], marker="o", markersize=3, linewidth=1.3, label="IN " + c)
                if any(st[c].get("floorLevel") is not None for st in rows):
                    ax.plot(x, [nan(st[c].get("floorLevel")) for st in rows], color=t["muted"], linestyle="dotted", linewidth=1)
            elif view == "evenodd":
                for k, style in (("even", "solid"), ("odd", "dashed")):
                    ax.plot(x, [np.nan if st[c].get(k) is None else st[c][k] for st in rows], color=t[c], marker="o" if k == "even" else None,
                            markersize=3, linewidth=1.3 if k == "even" else 1, linestyle=style, label="IN " + c if k == "even" else None)
            elif view == "harmonics":
                for k, style in ((0, "solid"), (1, "dashed")):
                    ax.plot(x, [st[c]["h"][k] if st[c].get("h") and len(st[c]["h"]) > k and st[c]["h"][k] is not None else np.nan
                                for st in rows], color=t[c], marker="o" if k == 0 else None, markersize=3, linewidth=1.3 if k == 0 else 1,
                            linestyle=style, label="IN " + c if k == 0 else None)
            else:
                ax.plot(x, [st[c]["gain"] for st in rows], color=t[c], marker="o", markersize=3, linewidth=1.3, label="IN " + c)
        xs = [st["dbv"] for st in steps]
        if view == "output":                            # slope 1 through each channel's gain where the sweep is cleanest
            for c in "RL":
                g0 = ((results.get("channels") or {}).get(c) or {}).get("gainRef")
                r0 = next((st for st in steps if st[c] is not None), None)
                if g0 is None and r0 is not None and r0[c].get("level") is not None:
                    g0 = r0[c]["level"] - r0["dbv"]
                if g0 is not None:
                    ax.plot([min(xs), max(xs)], [min(xs) + g0, max(xs) + g0], color=t[c], linestyle="dashed", linewidth=1)
        elif view == "linearity":
            ax.axhline(0.0, color=t["muted"], linewidth=0.8)
        if by_out:
            if xm != "dbv":
                ax.set_xscale("log")
            xo = [st[c][key] for st in steps for c in "LR" if st[c] is not None and st[c][key] is not None]
            if view == "thdn" and show_lim and xo and not abs_dist:
                ax.hlines(lim["tvl"], min(xo), max(xo), colors=t["limit"], linestyles="dashed", linewidth=1)
            ax.set_xlabel(f"watts into {results['loadOhms']:g} Ω" if xm == "W" else "volts RMS at the output" if xm == "V"
                          else "dBV at the output")
        elif view == "thdn" and show_lim and not abs_dist:     # the limit is in dB against the tone: not on a dBV axis
            ax.hlines(lim["tvl"], -20, max(xs), colors=t["limit"], linestyles="dashed", linewidth=1)
        if not by_out:
            ax.set_xlabel("dBV at the device")
        ax.set_ylabel("dBV" if abs_dist else {"thdn": "dB", "output": "dBV", "gain": "dB", "harmonics": "dBc", "evenodd": "dB",
                                               "linearity": "dB", "noise": "dBV"}[view])
        title = "Stepped level sweep · " + ("THD+N and THD (dashed) as levels" if abs_dist else {
            "thdn": "THD+N (solid) and THD (dashed)", "output": "output level, the tone alone (dashed: slope 1)",
            "gain": "gain", "harmonics": "H2 (solid) and H3 (dashed)", "evenodd": "even harmonics (solid) and odd (dashed)",
            "linearity": "departure from a straight line", "noise": "noise with the tone playing (dotted: the floor)"}[view])
    if (settings.get(m) or {}).get("dist") == "%" and ((m in ("tvf", "tvl") and view in DIST_VIEWS)
                                                       or (m == "imd" and results.get("mode") in ("Sweep", "Frequency"))):
        _pct_axis(ax)
    if theme == "bw":                                  # the right channel dashed, the left solid: no colour needed
        for ln in ax.get_lines():
            if str(ln.get_color()).upper() == t["R"].upper() and ln.get_linestyle() == "-":
                ln.set_linestyle((0, (4, 2)))
    # (a spectrogram's notes are kept as frequency and time, x the frequency: drawn time across, each turned round)
    _annotate(ax, t, m, view, annotations, turned=view == "spectrogram" and (settings.get(m) or {}).get("sgAxes", "Time across") != "Frequency across")
    if ax.get_legend_handles_labels()[0]:              # a view with nothing to show says so instead of a legend
        row = m == "imd" and view == "mtdist"
        leg = ax.legend(loc="lower center" if row else "upper right" if m in ("thd", "noise") or legend_top else "best", fontsize=8, frameon=False,
                        ncol=5 if row else len(ax.get_legend_handles_labels()[0]) if legend_top else 1)
        for txt in leg.get_texts():
            txt.set_color(t["muted"])
    # a condition the run was measured under that this version no longer has (a gate, a mass on the cone), as the window
    # says it (reanalyse.measured_under): the PNG's title, and the report's graph head made from it
    from . import reanalyse as RA
    title += "".join(" · " + w for w in RA.measured_under(m, settings, results))
    ax.set_title(title, color=t["text"], fontsize=10, loc="left")
    return view


def unit_off(m: str, results: dict, settings: dict) -> Tuple[float, str]:
    """(dB added to a dBV level, its unit) of a spectrum or bands drawn as the window draws them (graph.js spectrumModel
    and bandsModel, QA.unitOff): in the page's Display units, less the external gain the run is drawn with (its
    settings'); in V, and in W where the run names no load, dBV with nothing taken off; dBr against the left channel's
    level takes no gain off (both sides of the ratio lose it)."""
    g = settings.get(m) or {}
    units = str(g.get("units") or "dBV")
    try:
        eg = float(g.get("extGain") or 0.0)
    except (TypeError, ValueError):
        eg = 0.0
    lo = results.get("loadOhms")
    sess = settings.get("session") or {}
    load = float(lo) if isinstance(lo, (int, float)) and lo > 0 else 0.0 if "loadOhms" in results and lo is None else \
        (float(sess.get("load") or 0.0) if sess.get("dut") == "device" else 0.0)
    if units == "V" or (units == "W" and load <= 0):
        return 0.0, "dBV"
    if units == "dBu":
        return 2.2185 - eg, "dBu"
    if units == "W":
        return -10 * math.log10(load) - eg, "dBW"
    if units == "dBr":
        if g.get("dbrRef") == "Typed" or m == "noise":
            return -float(g.get("dbrVal") or 0.0) - eg, "dBr"
        ref = ((results.get("channels") or {}).get("L") or {}).get("level")
        return -(float(ref) if isinstance(ref, (int, float)) and math.isfinite(ref) else 0.0), "dBr"
    return -eg, units if units in ("dBV",) else "dBV"


def note_place(view: Optional[str], part: Optional[str]) -> str:
    """A note's place on a DAC run's page drawn tone by tone (the window's QA.noteView, the same rule): the view and the
    tone, "spectrum:t60", "density:t1", "checks"; the spectrum one place whether drawn from the raw capture or from
    what the run kept (its near and log views among it)."""
    v = str(view or "spectrum")
    fam = "spectrum" if v == "kept" or v.startswith("spectrum") else v
    return fam + (f":{part}" if part and fam in ("spectrum", "density") else "")


def older_places(m: str, results, place: str) -> set:
    """The places an earlier version kept a note under on a DAC run's page (one of the page's view labels: Spectrum,
    Bands, …), for the view and tone `place` names: each label whose graph was that view (its own where the run has
    it, else the run's first), on every tone (the window's QA.noteHere, the same rule)."""
    fam = place.split(":")[0]
    out = set()
    for label in VIEW_MAP[m]:
        if not label:
            continue
        drew = generic_view(m, results, VIEW_MAP[m][label]) or ""
        if (("spectrum" if drew.startswith("spectrum") else drew) == fam):
            out.add(label)
    return out


def _annotate(ax, t, m: str, view: str, annotations: Optional[list], places: Optional[set] = None, turned: bool = False) -> None:
    """The run's annotations made on this view, numbered as the window numbers them: by view, in order. places: the
    places a note of this graph is kept under (note_place's, and a spectrum's plain label before it), else the view's
    label."""
    label = places or {view_label(m, view)}
    k = 0
    for a in annotations or []:
        if a.get("view", "") not in label:
            continue
        if turned:
            a = dict(a, x=a.get("y"), y=a.get("x"), **({"x2": a.get("y2"), "y2": a.get("x2")} if a.get("x2") is not None else {}))
        k += 1                                         # numbered as the window numbers them: by view, in order
        if a.get("x2") is not None and a.get("y2") is not None:
            from matplotlib.patches import Rectangle
            x0, x1 = sorted((float(a["x"]), float(a["x2"])))
            y0, y1 = sorted((float(a["y"]), float(a["y2"])))
            ax.add_patch(Rectangle((x0, y0), x1 - x0, y1 - y0, fill=False, ec=t["muted"], lw=0.8, linestyle=(0, (4, 2)), zorder=4))
            ax.annotate(f"{k}. " + str(a.get("text", ""))[:200], (x0, y1), xytext=(3, 3), textcoords="offset points", fontsize=7.5, color=t["text"],
                        bbox={"boxstyle": "round,pad=0.25", "fc": t["bg"], "ec": t["muted"], "lw": 0.5})
            continue
        ax.annotate(f"{k}. " + str(a.get("text", ""))[:200], (float(a["x"]), float(a["y"])), xytext=(10, 12), textcoords="offset points",
                    fontsize=7.5, color=t["text"], arrowprops={"arrowstyle": "-", "color": t["muted"], "lw": 0.7},
                    bbox={"boxstyle": "round,pad=0.25", "fc": t["bg"], "ec": t["muted"], "lw": 0.5})


def is_generic(results) -> bool:
    """Whether a result is a digital run's generic one [design 12.4, 11.1]: app.dacviews draws it."""
    return isinstance(results, dict) and results.get("generic") == "dac"


def generic_view(m: str, results: dict, view: str) -> Optional[str]:
    """The generic result's view that the page's view `view` shows [design 12.4, 12.7]: the view of that name where the
    result has it; for a DAC-capable measurement's own views (Level & distortion's Bands, ...) the result's first view;
    None for a DAC-only measurement's view the run holds nothing for (its procedures weren't asked, or aren't built)."""
    from . import dacviews
    have = dacviews.views(results)
    if view in have:
        return view
    if m in ST.DAC_CAPABLE and have:
        return have[0]
    return None


def views_of(m: str, results) -> List[str]:
    """The views a run of `m` can be drawn in: the page's (VIEWS[m]), and for a digital run's generic result every view
    of its own as well, by its own name (spectrum-near, thdn-frequency, ...), so none of them is out of reach when the
    page's views all stand for others of them."""
    out = list(VIEWS[m])
    if is_generic(results):
        from . import dacviews
        out += [v for v in dacviews.views(results) if v not in out]
    return out


GENERIC_EMPTY = "Nothing to draw in this view for this run"


REDUCED_NOTE = "remainder floor and fitted lines (the raw capture was not saved)"


def _draw_display(ax, t, m: str, results: dict, stimulus: dict, theme: str = "light", title: str = "spectrum") -> None:
    """One tone of a digital run drawn from its raw capture for display (app.dacdisplay's columns, dBFS), as the
    analogue spectrum is drawn (its theme, the right channel dashed in black and white, its legend); its fitted tones
    as stems over it where asked (stimulus["fitted"])."""
    _style(ax, t)
    sp = stimulus["spectrum"]
    n = sp["cols"]
    lin = bool(sp.get("lin"))
    f = (sp["fmin"] + (sp["fmax"] - sp["fmin"]) * (np.arange(n) + 0.5) / n if lin
         else sp["fmin"] * (sp["fmax"] / sp["fmin"]) ** ((np.arange(n) + 0.5) / n))
    chans = [c for c in "RL" if c in str(stimulus.get("channels") or "LR")] or list("RL")
    for c in chans:
        ax.plot(f, np.array(sp[c + "mx"]) / 10, color=t[c], linewidth=0.7, label="IN " + c)
    top = math.ceil(max(max(sp[c + "mx"]) for c in chans) / 100) * 10 + 10
    ax.set_ylim(top - 190, top)
    if lin:
        ax.set_xlim(sp["fmin"], sp["fmax"])
        declare(ax.xaxis, "linfreq")                    # 5k from a thousand up, the window's step
        ax.set_xlabel("Hz, linear")
    else:
        _freq_axis(ax, sp["fmin"], sp["fmax"])
    ax.set_ylabel(sp.get("unit") or "dBFS")
    if stimulus.get("fitted"):
        from . import dacviews
        codes = list((((results.get("dac") or {}).get("record") or {}).get("testLevels") or {}))
        for s in (((results.get("graph") or {}).get("views") or {}).get("spectrum") or {}).get("series") or []:
            if s.get("kind") == "stem" and dacviews.of_part(s.get("key"), stimulus.get("id"), codes) and \
                    (s.get("channel") not in ("L", "R") or s.get("channel") in chans):
                xs = [x for x, y in zip(s.get("x") or [], s.get("y") or []) if x is not None and y is not None]
                ys = [y for x, y in zip(s.get("x") or [], s.get("y") or []) if x is not None and y is not None]
                if xs:
                    ax.vlines(xs, top - 190, ys, colors=t.get(s.get("channel"), t["L"]), linewidth=0.9, linestyles="dashed")
    if theme == "bw":                                  # the right channel dashed, the left solid: no colour needed
        for ln in ax.get_lines():
            if str(ln.get_color()).upper() == t["R"].upper() and ln.get_linestyle() == "-":
                ln.set_linestyle((0, (4, 2)))
    if ax.get_legend_handles_labels()[0]:
        leg = ax.legend(loc="upper right", fontsize=8, frameon=False)
        for txt in leg.get_texts():
            txt.set_color(t["muted"])
    ax.set_title(f"{ST.TITLES[m]} · {title} · {stimulus.get('name') or ''}, drawn from the raw capture"
                 + (" · fitted tones as stems" if stimulus.get("fitted") else ""), color=t["text"], fontsize=10, loc="left")


def _draw_generic(ax, m: str, results: dict, settings: dict, view: Optional[str], theme: str,
                  annotations: Optional[list], stimulus: Optional[dict] = None) -> str:
    """A digital run's graph: the generic result's view drawn by app.dacviews (whose title it keeps), the dac page's
    Checks as the path checks in words, and a view the run holds nothing for said so, with the views it has. Returns
    the view drawn, as draw() does. The path checks' four words are [design 6]'s. stimulus {id, name, spectrum?,
    fitted?}: a run that played several tones drawn at one: its spectrum from the raw capture where `spectrum` holds
    it (a display), else what the run kept of that tone, named so; the other views' series of that tone only."""
    from . import dacviews
    t = THEMES.get(theme, THEMES["light"])
    view = view or default_view(m, settings)
    # (0.50.0) the IMD page's three tones drawn from their capture, in the view Three-tone spectrum, though no product
    # was saved as a stem in it
    three = bool(stimulus and stimulus.get("three") and stimulus.get("spectrum") and view == "three")
    if view not in views_of(m, results) and not three:
        raise ValueError(f"view for {m} is one of {', '.join(views_of(m, results))}")
    gv = generic_view(m, results, view)
    if three:
        _draw_display(ax, t, m, results, stimulus, theme, title="Three-tone spectrum")
    elif stimulus and stimulus.get("sweepLevel") and gv is not None:
        # a DAC sweep at one level: that level's series, the channels on show
        dacviews.draw(ax, results, gv, theme, note=str(stimulus.get("name") or ""), channels=stimulus.get("channels"),
                      level=None if stimulus.get("id") is None else str(stimulus.get("id")))
    elif stimulus and gv in ("spectrum", "spectrum-near", "spectrum-log") and stimulus.get("spectrum"):
        _draw_display(ax, t, m, results, stimulus, theme)
    elif gv is not None and stimulus:
        spec = gv.startswith("spectrum")
        kept = "remainder floor and fitted lines, as the run saved them" if stimulus.get("kept") else REDUCED_NOTE
        dacviews.draw(ax, results, gv, theme, part=stimulus.get("id") if spec or gv == "density" else None,
                      note=(stimulus.get("name") or "") + (", " + kept if spec else "") if spec or gv == "density" else "",
                      channels=stimulus.get("channels"))
    elif gv is not None:
        dacviews.draw(ax, results, gv, theme)
    elif view == "checks":
        _draw_dac_checks(ax, t, results)
    else:
        _style(ax, t)
        table = (results.get("graph") or {}).get("views") or {}
        have = [str((table.get(v) or {}).get("title") or view_label(m, v) or v) for v in dacviews.views(results)]
        why = GENERIC_EMPTY + (": it draws " + ", ".join(have) if have else "")
        ax.text(0.5, 0.5, why, transform=ax.transAxes, ha="center", va="center", color=t["muted"], fontsize=9, wrap=True)
        ax.set_xticks([])
        ax.set_yticks([])
        ax.set_title(f"{ST.TITLES[m]} · {view_label(m, view) or view}", color=t["text"], fontsize=10, loc="left")
    if stimulus:                                       # one tone: its notes by their place, and a spectrum's kept before it
        place = note_place(stimulus.get("view") or gv or view, stimulus.get("id"))
        _annotate(ax, t, m, view, annotations, {place} | older_places(m, results, place))
    elif view in VIEWS[m]:                            # notes are kept by the page's view label: a view of the result's own has none
        _annotate(ax, t, m, view, annotations)
    return view


CHECK_LINES = 14                                       # the path checks drawn as words: at most this many lines


def _draw_dac_checks(ax, t, results: dict) -> None:
    """The path checks of a digital run as words on the plot (the dac page's Checks view): each check's name and word,
    then what was seen, shortened to a line."""
    import textwrap
    _style(ax, t)
    ax.grid(False)
    ax.set_xticks([])
    ax.set_yticks([])
    paths = [p for p in ((results.get("dac") or {}).get("paths") or []) if isinstance(p, dict)]
    lines = []
    for p in paths:
        name = str(p.get("name") or "check")
        lines.append((f"{name[:1].upper() + name[1:]}: {p.get('word') or ''}", t["text"]))
        detail = W.minus(str(p.get("detail") or ""))
        if detail:
            lines.append(("    " + textwrap.shorten(detail, 110, placeholder=" ..."), t["muted"]))
    if not lines:
        lines = [("No path checks in this run", t["muted"])]
    if len(lines) > CHECK_LINES:
        lines = lines[:CHECK_LINES - 1] + [(f"and {len(lines) - CHECK_LINES + 1} more lines: see the readings", t["muted"])]
    for i, (text, colour) in enumerate(lines):
        ax.text(0.02, 0.95 - i * (0.9 / CHECK_LINES), text, transform=ax.transAxes, ha="left", va="top", color=colour, fontsize=8)
    ax.set_title("The path checks", color=t["text"], fontsize=10, loc="left")


def _loop_said(v: dict) -> str:
    """A loop's phase margins in the caption's words, with each side's cause where it has none."""
    if W.loop_untold(v):
        return W.loop_withheld(v)

    def pm(s):
        if W.loop_withheld(v, s, "pm"):
            return "not given (" + W.loop_withheld(v, s, "pm") + ")"
        if s.get("pm") is not None:
            return f"{W.MINUS if s['pm'] < 0 else ''}{abs(s['pm']):.{W.loop_places(s['pm'], 0) if s['pm'] < 0 else 0}f}°"
        if s.get("pmAtMost") is not None:
            most = W.loop_at_most(s["pmAtMost"])
            return f"{most}° or less" if most else W.LOOP_BEYOND
        return "no crossover (gain under 0 dB)" if s.get("endDb") is not None and s["endDb"] < 0 else "beyond the sweep"
    return f"PM {pm(v.get('hf') or {})} above, {pm(v.get('lf') or {})} below" if v.get("above") is not False else "never above 0 dB"


def _loop_label(v: dict, lab: str) -> str:
    """A loop's trace in the legend, with how its inversion was decided (a run saved before that was given: its name alone)."""
    how = W.LOOP_HOW.get(v.get("inversionFrom") or "")
    if not how or W.loop_untold(v):
        return lab
    return f"{lab}, {'inversion taken out' if v.get('inverted') else 'no inversion'} ({how})"


def _draw_fr_more(ax, t, results: dict, g: dict, view: str) -> str:
    """The log sweep's time views and harmonics, and a loop gain's Bode, Nyquist and Nichols plots. Returns the title's
    tail; a view whose data the run doesn't hold says so on the plot."""
    def missing(why):
        ax.text(0.5, 0.5, why, transform=ax.transAxes, ha="center", va="center", color=t["muted"], fontsize=9)
        return " · " + view
    if view in ("impulse", "step"):
        ir = g.get("ir") or {}
        if not ir:
            return missing("Needs the log sweep: the stepped method has no impulse response")
        span = 3.0 if view == "step" else 1.5
        for c in "RL":
            d = ir.get(c)
            if not d:
                continue
            y = d["step" if view == "step" else "h"]
            x = d["t0Ms"] + np.arange(len(y)) * d["dtMs"]
            keep = x <= span
            ax.plot(x[keep], np.array(y, dtype=float)[keep], color=t[c], linewidth=1.3, label="IN " + c)
        if view == "step":
            ax.axhline(1.0, color=t["muted"], linewidth=0.8, linestyle="dashed")
        ax.set_xlabel("ms")
        ax.set_ylabel("× settled" if view == "step" else "× peak")
        return " · step response" if view == "step" else " · impulse response"
    if view == "coherence":
        lines = [(c, g.get(c)) for c in "RL" if (g.get(c) or {}).get("coh") and c in (results.get("channelsPlayed") or "LR")]   # as the window draws it
        if not lines:
            return missing("Needs the noise method")
        for c, d in lines:
            ax.plot(d["f"], d["coh"], color=t[c], linewidth=1.3, label="IN " + c)
        _freq_axis(ax, lines[0][1]["f"][0], lines[0][1]["f"][-1])
        ax.set_ylim(0, 1.05)
        ax.set_ylabel("coherence, γ²")
        return " · coherence: how much of the output the noise explains"
    if view == "harmonics":
        hm = g.get("harm") or {}
        if not hm:
            return missing("Needs the log sweep: the stepped method reads harmonics tone by tone")
        lo, hi = None, None
        # nothing above the sweep's noise: no traces, so no legend for them, and a note in their place
        empty = not any(v is not None for d in hm.values() if d for key in ("thd", "h2", "h3") for v in (d.get(key) or []))
        for c in "RL":
            d = hm.get(c)
            if not d or not d.get("f"):
                continue
            f = d["f"]
            lo, hi = f[0] if lo is None else min(lo, f[0]), f[-1] if hi is None else max(hi, f[-1])
            for key, style, w in (() if empty else (("thd", "solid", 1.5), ("h2", "dashed", 1.0), ("h3", "dotted", 1.0))):
                ax.plot(f, [np.nan if v is None else v for v in d[key]], color=t[c], linestyle=style, linewidth=w,
                        label=f"IN {c} {key.upper()}" if key != "thd" else f"IN {c} THD")
        if lo:
            _freq_axis(ax, lo, hi)
        ax.set_ylabel("dB against the fundamental")
        if empty:
            ax.set_yticks([])
            ax.text(0.5, 0.5, "THD, H2 and H3 all below the sweep's noise: nothing stands above it to draw",
                    transform=ax.transAxes, ha="center", va="center", color=t["muted"], fontsize=9)
            return " · harmonics from the sweep"
        return " · harmonics from the sweep (solid THD, dashed H2, dotted H3)"
    lp, gl = results.get("loop") or {}, g.get("loop") or {}
    plain = not gl and view in ("nyquist", "nichols") and bool(g.get("plane"))     # the response itself, not a loop's gain
    if plain:
        gl, lp = g["plane"], {c: {"label": d.get("label", c)} for c, d in g["plane"].items()}
    if not gl:
        return missing("Turn on Loop gain under Analysis")
    for c, d in gl.items():
        lab = _loop_label(lp.get(c) or {}, (lp.get(c) or {}).get("label", c))
        a = 10 ** (np.array(d["gain"], dtype=float) / 20)
        p = np.radians(np.array(d["phase"], dtype=float))
        if view == "nyquist":
            ax.plot(a * np.cos(p), a * np.sin(p), color=t[c], linewidth=1.4, label=lab)
        elif view == "nichols":
            ax.plot(d["phase"], d["gain"], color=t[c], linewidth=1.4, label=lab)
        else:
            ax.plot(d["f"], d["gain" if view == "gain" else "phase"], color=t[c], linewidth=1.4, label=lab)
    if view == "nyquist":
        th = np.linspace(0, 2 * np.pi, 181)
        ax.plot(np.cos(th), np.sin(th), color=t["muted"], linewidth=0.8, linestyle="dashed")
        if not plain:
            ax.plot([-1], [0], marker="+", markersize=12, color=t["fail"], markeredgewidth=2)
        big = max(2.0, 1.1 * max(10 ** (max(d["gain"]) / 20) for d in gl.values())) if plain else 2.2
        ax.set_xlim(-big * 1.4, big * 1.4)
        ax.set_ylim(-big, big)
        ax.set_aspect("equal", adjustable="datalim")
        ax.set_xlabel("real")
        ax.set_ylabel("imaginary")
        tail = " · Nyquist: −1 is where the loop oscillates" if not plain else " · Nyquist: the response in the complex plane"
    elif view == "nichols":
        for x in (() if plain else (-180, 180)):
            ax.plot([x], [0], marker="+", markersize=12, color=t["fail"], markeredgewidth=2)
        ax.axhline(0, color=t["muted"], linewidth=0.8, linestyle="dashed")
        lo = min(min(d["gain"]) for d in gl.values())
        ax.set_ylim(max(lo, -40) - 3, max(max(d["gain"]) for d in gl.values()) + 5)
        ax.set_xlabel("degrees")
        ax.set_ylabel("dB")
        tail = " · Nichols: ±180°, 0 dB is where the loop oscillates" if not plain else " · Nichols: gain vs phase"
    else:
        f = next(iter(gl.values()))["f"]
        _freq_axis(ax, f[0], f[-1])
        if view == "gain":
            ax.axhline(0, color=t["fail"], linewidth=0.8, linestyle="dashed")
            ax.set_ylabel("dB")
        else:
            for y in (-180, 180):
                ax.axhline(y, color=t["fail"], linewidth=0.8, linestyle="dashed")
            out = [v.get("label", c) for c, v in lp.items() if v.get("inverted")]       # only where it was
            ax.set_ylabel("degrees" + ("" if not out else ", the inversion taken out" if len(out) == len(lp) else f", the inversion taken out of {', '.join(out)}"))
        tail = " · loop gain" + (", phase" if view == "phase" else "")
    marg = []
    for c, v in lp.items():
        if not plain:
            marg.append(f"{v.get('label', c)}: {_loop_said(v)}")
    said = "; ".join(marg)
    return tail + (("\n" if len(said) > 60 else " · ") + said if said else "")       # (a line of its own where one line would be cut)


OVERLAY_DASHES = ((0, (6, 3)), (0, (1.5, 2)), (0, (6, 2, 1.5, 2)), (0, (3.5, 1.5)))
OVERLAY_COLOURS = {"light": ("#7A4FD6", "#128C80", "#B8326F", "#4E8A1A"), "dark": ("#B48CFF", "#3CC6B6", "#E86FA6", "#9BD35A"),
                   "bw": ("#000000", "#333333", "#555555", "#777777")}


# an axis label's unit (the text before its first comma) as (dimension, factor to that dimension's base): an overlay
# drawn in another of these is converted into the main run's; one in a unit not listed must match the main's exactly
_UNIT_SCALE = {"V": ("V", 1.0), "mV": ("V", 1e-3), "µV": ("V", 1e-6), "s": ("s", 1.0), "seconds": ("s", 1.0), "ms": ("s", 1e-3),
               "µs": ("s", 1e-6), "minutes": ("s", 60.0), "% of the peak": ("pk", 1e-2), "ppm of the peak": ("pk", 1e-6)}
_TVL_AXIS_LABEL = {"gen": "Generator level", "dbv": "Output level", "V": "Output volts", "W": "Output watts"}


def _unit_key(label: str) -> str:
    """An axis label's head: 'ms, two cycles of the mains, found at 60.000 Hz' -> 'ms'."""
    return str(label or "").split(",")[0].strip()


def _scale(from_label: str, to_label: str) -> Optional[float]:
    """The factor taking a value on an axis labelled from_label onto one labelled to_label: 1 for the same unit, the
    ratio for two of one dimension (mV onto µV: 1000), None when they can't be compared."""
    a, b = _unit_key(from_label), _unit_key(to_label)
    if a == b:
        return 1.0
    if a in _UNIT_SCALE and b in _UNIT_SCALE and _UNIT_SCALE[a][0] == _UNIT_SCALE[b][0]:
        return _UNIT_SCALE[a][1] / _UNIT_SCALE[b][1]
    return None


def _pct(p: float) -> str:
    """A share for a note: '0.4 %', '12 %', 'under 0.1 %'."""
    return "under 0.1 %" if 0 < p < 0.1 else f"{p:.1g} %" if p < 1 else f"{min(p, 99.0) if p < 100 else 100:.0f} %"


def _strokes_within(xs, ys, xl, yl, xlog: bool, ylog: bool) -> int:
    """How many of a line's strokes (from one finite point to the next, straight as drawn on the axes' scales) pass
    through the box xl × yl: a sparse run, a stepped sweep's, can cross a zoom between two points with none inside."""
    def t(v, lim, log):
        v, lo, hi = np.asarray(v, dtype=float), min(lim), max(lim)
        if log:
            with np.errstate(divide="ignore", invalid="ignore"):
                v = np.where(v > 0, np.log10(np.where(v > 0, v, 1.0)), np.nan)
            lo, hi = (np.log10(lo) if lo > 0 else -np.inf), (np.log10(hi) if hi > 0 else -np.inf)
        return v, lo, hi
    x, x0, x1 = t(xs, xl, xlog)
    y, y0, y1 = t(ys, yl, ylog)
    if len(x) < 2:
        return 0
    ax_, ay_, bx, by = x[:-1], y[:-1], x[1:], y[1:]
    ok = np.isfinite(ax_) & np.isfinite(ay_) & np.isfinite(bx) & np.isfinite(by)
    lo_t, hi_t = np.zeros(len(ax_)), np.ones(len(ax_))      # Liang–Barsky: the part of each stroke within the box
    with np.errstate(divide="ignore", invalid="ignore"):
        for p, q in ((-(bx - ax_), ax_ - x0), (bx - ax_, x1 - ax_), (-(by - ay_), ay_ - y0), (by - ay_, y1 - ay_)):
            par = p == 0
            ok &= ~(par & (q < 0))
            r = np.where(par, 0.0, q / np.where(par, 1.0, p))
            lo_t = np.where(~par & (p < 0), np.maximum(lo_t, r), lo_t)
            hi_t = np.where(~par & (p > 0), np.minimum(hi_t, r), hi_t)
    return int((ok & (lo_t <= hi_t)).sum())


def draw_overlays(ax, m: str, overlays: list, settings: dict, view: Optional[str], theme: str,
                  main: Optional[dict] = None, own: Optional[tuple] = None, stimulus: Optional[dict] = None) -> list:
    """Earlier runs laid on the graph just drawn: [(label, results)] or [(label, results, external gain)], at most four,
    each drawn with the external gain of its own run where given (the window's QA.ovGain), else the main run's; a DAC
    sweep's at the channels on show (stimulus: a sweepLevel one). Each is drawn off-screen as the
    run itself would be (a level sweep against the main run's x quantity: main, the main run's results), converted
    into the main graph's units (mV onto µV, minutes onto seconds, % onto ppm) and its lines copied over in the
    overlay's own colour and dashes (the left channel the stronger line). A run whose axes can't be put in the main's
    (another kind of run, another x quantity, a view with no lines) is left out. The axes stay the main run's: a run
    none of which falls across them, or most of which (where it falls across them) is above or below them, can't be
    read there and is left out too; one partly outside is drawn, cut at the edges, and said to be. own: the main run's
    scales as drawn before a zoom, (xlim, ylim): a run is then judged against the span of both, so a zoom in cuts an
    overlay no more than it cuts the main run (drawn, and not said to be cut), and a zoom out can hold one the main
    run's own scales cut; any of it within the zoom is still needed, and the shares said are those within the zoom.
    Returns [(label, drawn, why)]: why says what kept a run off, or, drawn, that it is cut at the edges (else empty)."""
    cols = OVERLAY_COLOURS.get(theme, OVERLAY_COLOURS["light"])
    xl, yl = ax.get_xlim(), ax.get_ylim()
    jx, jy = xl, yl                                    # the span judged: the zoom's and the main run's own scales'
    if own is not None:
        jx = (min(min(xl), min(own[0])), max(max(xl), max(own[0])))
        jy = (min(min(yl), min(own[1])), max(max(yl), max(own[1])))
    s2 = settings
    if m == "tvl" and main is not None:
        xm = "gen" if view == "output" else tvl_axis(main, (settings.get("tvl") or {}).get("xAxis"))
        s2 = dict(settings, tvl=dict(settings.get("tvl") or {}, xAxis=_TVL_AXIS_LABEL[xm]))
    out = []
    for k, ov in enumerate(overlays[:4]):
        label, res = ov[0], ov[1]
        s3 = s2
        if len(ov) > 2 and ov[2] is not None and m in s2:      # (drawn with the external gain of its own run, as the window)
            s3 = dict(s2, **{m: dict(s2.get(m) or {}, extGain=float(ov[2]))})
        fig2 = plt.figure(figsize=(4, 3))
        try:
            ax2 = fig2.add_subplot(111)
            try:
                if stimulus is not None and stimulus.get("sweepLevel"):
                    draw(ax2, m, res, s3, view, theme, None, dict(stimulus))   # (a DAC sweep: the channels on show alone)
                else:
                    draw(ax2, m, res, s3, view, theme)
            except Exception as e:                     # noqa: BLE001
                out.append((label, False, f"it can't be drawn in this view ({type(e).__name__})"))
                continue
            kx, ky = _scale(ax2.get_xlabel(), ax.get_xlabel()), _scale(ax2.get_ylabel(), ax.get_ylabel())
            if kx is None or ax2.get_xscale() != ax.get_xscale():
                out.append((label, False, f"drawn against {ax2.get_xlabel() or 'nothing'} where this graph is against {ax.get_xlabel() or 'nothing'}"))
                continue
            if ky is None or ax2.get_yscale() != ax.get_yscale():
                out.append((label, False, f"in {ax2.get_ylabel() or 'no unit'} where this graph is in {ax.get_ylabel() or 'no unit'}"))
                continue
            first, mine, n_in, n_all, j_in, j_across, strokes = True, [], 0, 0, 0, 0, 0
            for ln in ax2.lines:
                lab = str(ln.get_label() or "")
                if lab.startswith("_") or lab == "stimulus, scaled":
                    continue
                try:
                    x, y = np.asarray(ln.get_xdata(), dtype=float), np.asarray(ln.get_ydata(), dtype=float)
                except (TypeError, ValueError):
                    continue
                if not len(x) or not len(y):          # (a legend's key drawn with no data: the multitone view's)
                    continue
                right = lab.startswith("IN R") or lab.startswith("R→") or lab.endswith("OUT R")
                mine += ax.plot(x * kx, y * ky, color=cols[k % 4], linestyle=OVERLAY_DASHES[k % 4], linewidth=0.8 if right else 1.1,
                                alpha=0.55 if right else 1.0, label=(f"{label}" if first else None), zorder=1.5)
                first = False
                if len(x) == len(y):                   # how much of it the main run's scales hold
                    xs, ys = x * kx, y * ky
                    fin = np.isfinite(xs) & np.isfinite(ys)
                    across = fin & (xs >= min(xl)) & (xs <= max(xl))
                    n_all += int(fin.sum())
                    n_in += int((across & (ys >= min(yl)) & (ys <= max(yl))).sum())
                    j_ac = fin & (xs >= min(jx)) & (xs <= max(jx))
                    j_across += int(j_ac.sum())
                    j_in += int((j_ac & (ys >= min(jy)) & (ys <= max(jy))).sum())
                    strokes += _strokes_within(xs, ys, xl, yl, ax.get_xscale() == "log", ax.get_yscale() == "log")
            if first:
                out.append((label, False, "this view has no lines to lay on"))
            elif n_all and (not strokes or j_in < j_across / 2):
                for ln in mine:                        # not a stroke of it within the scales drawn, or most off them
                    ln.remove()
                out.append((label, False, "none of it falls within this graph's scales" if not n_in and not strokes else
                            "only its line between two points crosses this graph's scales" if not n_in else
                            f"only {_pct(100.0 * n_in / n_all)} of it falls within this graph's scales"))
            else:
                out.append((label, True, f"cut at this graph's edges, {_pct(100.0 * (n_all - n_in) / n_all)} of it outside"
                            if n_in < n_all and j_in < n_all else ""))
        finally:
            plt.close(fig2)
    ax.set_xlim(xl)
    ax.set_ylim(yl)
    return out


def _draw_recovery(ax, t, results: dict) -> str:
    """Overload recovery: the tone's level, a cycle at a time, against where the quiet tone settles, across one burst period."""
    rv = results.get("recovery")
    if not rv:
        ax.text(0.5, 0.5, "Recovery needs a burst with a quieter tone between bursts", transform=ax.transAxes, ha="center", va="center",
                color=t["muted"], fontsize=9)
        return "Signal generator · recovery after the burst"
    g = rv["graph"]
    for c in "RL":
        if g.get(c):
            ax.plot(g["ms"], g[c]["env"], color=t[c], linewidth=1.2, label="IN " + c)
    for y in (-1.0, 1.0):
        ax.plot([rv["onMs"], rv["periodMs"]], [y, y], color=t["limit"], linewidth=0.7, linestyle="dashed")
    ax.axvline(rv["onMs"], color=t["major"], linewidth=0.7, linestyle="dotted")
    ax.set_xlim(0, rv["periodMs"])
    ax.set_xlabel("ms from the burst's start")
    ax.set_ylabel("dB against the settled quiet tone")
    ax.legend(loc="best", fontsize=7, frameon=False)
    return "Signal generator · recovery after the burst" + ("" if rv.get("overloaded") else " (the quiet tone slow to return)" if rv.get("slowReturn") else " (not overloaded)")


BRAND_BLUE = "#1B64D8"             # the logo's square, as on the app's icon
BRAND_TRACE = [(5, 18), (7.4, 18), (9.2, 10.5), (11.6, 22), (14.2, 6), (16.6, 20), (18.6, 14.5), (23, 14.5)]     # the logo's trace, in its 28-unit square, y down
BRAND_FONTS = ["Helvetica Neue", "Helvetica", "Arial", "DejaVu Sans"]


def brand(fig, theme: str = "light", x: float = 0.0, y: float = 0.0, anchor: str = "left", size: float = 8.5):
    """The maker's mark on a graph that leaves the app: the logo and the name beside it, Timbre heavy and scope light,
    with its left (or, anchor "right", its right) end at x and its bottom at y, in fractions of the figure, drawn above
    whatever is under it with no box (a saved picture's inside its plot, under the legend: mark_in_plot; a report's in
    its margin). size: the name's height in points; the logo stands a little taller. Returns the mark's axes."""
    from matplotlib.font_manager import FontProperties
    from matplotlib.patches import FancyBboxPatch
    from matplotlib.textpath import TextPath
    t = THEMES.get(theme, THEMES["light"])
    heavy, light = FontProperties(family=BRAND_FONTS, weight="bold"), FontProperties(family=BRAND_FONTS, weight="normal")    # (a light face at this size prints too thin)
    w1 = TextPath((0, 0), "Timbre", size=size, prop=heavy).get_extents().width
    w2 = TextPath((0, 0), "scope", size=size, prop=light).get_extents().width
    logo, gap = size * 1.5, size * 0.5
    width, height = logo + gap + w1 + size * 0.06 + w2 + 1.0, logo
    fw, fh = fig.get_size_inches()
    wf, hf = width / (72 * fw), height / (72 * fh)
    ax = fig.add_axes([x - wf if anchor == "right" else x, y, wf, hf], zorder=10)
    ax.set_xlim(0, width)
    ax.set_ylim(0, height)
    ax.set_axis_off()
    ax.patch.set_alpha(0)
    square = BRAND_BLUE if theme != "bw" else "#000000"
    ax.add_patch(FancyBboxPatch((0, 0), logo, logo, boxstyle=f"round,pad=0,rounding_size={logo * 0.25}", facecolor=square, edgecolor="none"))
    k = logo / 28.0
    ax.plot([px * k for px, _ in BRAND_TRACE], [logo - py * k for _, py in BRAND_TRACE], color="#FFFFFF", linewidth=max(0.6, logo * 0.065),
            solid_joinstyle="round", solid_capstyle="round")
    base = (logo - size * 0.72) / 2                     # the name's baseline: its capitals centred on the logo
    ax.text(logo + gap, base, "Timbre", fontproperties=heavy, fontsize=size, color=t["text"], va="baseline", ha="left")
    ax.text(logo + gap + w1 + size * 0.06, base, "scope", fontproperties=light, fontsize=size, color=t["text"], va="baseline", ha="left")
    ax.set_label(MARK_LABEL)
    return ax


MARK_LABEL = "the maker's mark"
# the views whose plot is an image the name could not be read over: the mark stays in the margin there
MARK_IN_MARGIN = ("spectrogram",)
MARK_TYPICAL = ("IN L", "IN R")


def _channel_of(label: str) -> Optional[str]:
    """The input or output a trace's label names (IN L, OUT R, "IN L, coming down", "… (R)"), else None."""
    m = re.match(r"^(?:IN|OUT) ([LR])\b", str(label)) or re.search(r"\(([LR])\)$", str(label))
    return m.group(1) if m else None


def _hide_channels(ax, keep: str) -> None:
    """A channel not in `keep` taken off the picture, its traces and its legend's entries, as the window hides it."""
    gone = [ln for ln in ax.get_lines() if _channel_of(ln.get_label()) not in (None,) and _channel_of(ln.get_label()) not in keep]
    for ln in gone:
        ln.remove()
    leg = ax.get_legend()
    if gone and leg is not None:
        loc, size = leg._loc, leg.prop.get_size()
        colour = leg.get_texts()[0].get_color() if leg.get_texts() else None
        hs, labs = ax.get_legend_handles_labels()
        leg.remove()
        if hs:
            for txt in ax.legend(hs, labs, loc=loc, fontsize=size, frameon=False).get_texts():
                if colour is not None:
                    txt.set_color(colour)


def writes_words(ax) -> bool:
    """Whether a view writes words in its plot area (a DAC run's checks drawn as text, a view with nothing to draw saying
    why): the mark then stays in the margin, never over them. A note on the graph is not such words."""
    from matplotlib.text import Annotation
    return any(not isinstance(tx, Annotation) and str(tx.get_text()).strip() for tx in ax.texts)                     # the legend a mark with none beside it is sized by


def _entries_box(leg, renderer):
    """The legend's entries as drawn (each handle and label), one box in display pixels."""
    from matplotlib.transforms import Bbox
    parts = [h.get_window_extent(renderer) for h in getattr(leg, "legend_handles", None) or getattr(leg, "legendHandles", [])]
    parts += [t.get_window_extent(renderer) for t in leg.get_texts()]
    parts = [b for b in parts if b.width > 0 or b.height > 0]
    return Bbox.union(parts) if parts else leg.get_window_extent(renderer)


def mark_in_plot(fig, ax, theme: str = "light"):
    """The maker's mark inside the plot, as an Audio Precision graph carries its own: directly below the legend, its left
    edge on the entries' left edge, as wide as the entries (handles and labels as drawn), the name no smaller than the
    tick labels and the mark no taller than one and a half of the legend's rows; above the legend where there is no
    room below it; with no legend, in the corner the legend would have had (the upper left), sized as beside a typical
    two-entry legend. Inside the axes, clear of the legend, the title and the axis labels. Returns the mark's axes, or
    None where it fits neither below nor above the legend (the caller puts it in the margin)."""
    fig.canvas.draw()
    r = fig.canvas.get_renderer()
    dpi = fig.dpi
    leg = ax.get_legend()
    typical = leg is None
    if typical:                                        # the legend it would have had, measured and taken away again
        hs = [ax.plot([], [], label=n)[0] for n in MARK_TYPICAL]
        leg = ax.legend(handles=hs, loc="upper left", fontsize=8, frameon=False)
        fig.canvas.draw()
    box = _entries_box(leg, r)
    row = max(t.get_window_extent(r).height for t in leg.get_texts()) if leg.get_texts() else 8 * dpi / 72
    pad = leg.borderaxespad * leg._fontsize * dpi / 72
    lb = None if typical else leg.get_window_extent(r)
    if typical:
        leg.remove()
        for h in hs:
            h.remove()
    per_pt = _brand_px(10.0) / 10.0 * dpi / 150       # the mark's width in pixels for each point of the name's size
    tick = max([t.get_fontsize() for t in ax.get_xticklabels() + ax.get_yticklabels()] or [7.0])
    # as wide as the entries; the name no smaller than the tick labels, the mark (the logo 1.5 times the name) no
    # taller than one and a half rows
    size = max(tick, min(box.width / per_pt, row * 72 / dpi))
    w, h = per_pt * size, 1.5 * size * dpi / 72
    a = ax.get_window_extent(r)
    gap = max(2.0, 0.25 * row)
    if lb is not None and (lb.x0 < a.x0 - 1 or lb.x1 > a.x1 + 1 or lb.y0 < a.y0 - 1 or lb.y1 > a.y1 + 1):
        lb = None                                     # a legend set outside the plot: the mark takes the legend's corner
    if lb is None:                                    # the legend's corner: the upper left, inside the plot
        x, y = a.x0 + pad, a.y1 - pad - h
    else:
        x, y = box.x0, min(lb.y0, box.y0) - gap - h
        if y < a.y0 + pad:
            y = max(lb.y1, box.y1) + gap              # no room under it: above it
            if y + h > a.y1 - 1:                      # nor above: in the margin, never over the legend's entries
                return None
    right = box.x1 if lb is not None and box.x1 + box.x0 > a.x1 + a.x0 else a.x1 - 1   # a legend at the right: its inset
    x = min(max(x, a.x0 + 1), right - w)
    y = min(max(y, a.y0 + 1), a.y1 - h - 1)           # inside the plot, whatever is there: clear of the axes' words
    W, H = fig.get_size_inches() * dpi
    mark = brand(fig, theme, x=x / W, y=y / H, anchor="left", size=size)
    over = mark.get_window_extent(r).x1 - right        # as drawn: never past the right edge it keeps
    if over > 0:
        p = mark.get_position()
        mark.set_position([p.x0 - over / W, p.y0, p.width, p.height])
    return mark


STAMP_PT = 6.5                                     # the PNG's bottom line, in points
STAMP_ROW = STAMP_PT * 1.25 * 150 / 72               # a row of it, in pixels at 150 dpi


def _names(labels: list) -> str:
    """'r0001', 'r0001 and r0002', 'r0001, r0002 and r0003'."""
    return labels[0] if len(labels) == 1 else ", ".join(labels[:-1]) + " and " + labels[-1]


def _overlay_notes(done: list) -> list:
    """What a picture says along its bottom of draw_overlays' [(label, drawn, why)]: the runs not laid on, those with one
    reason together ('not laid on: r0001 and r0002, why'), and each drawn run cut at the edges."""
    left = {}
    for lab, ok, why in done:
        if not ok:
            left.setdefault(why, []).append(lab)
    out = ["not laid on: " + "; ".join(f"{_names(labs)}, {why}" for why, labs in left.items())] if left else []
    return out + [f"{lab} {why}" for lab, ok, why in done if ok and why]


def _text_px(text: str, size: float, prop=None) -> float:
    """The width of a line of text as drawn at size points, in pixels at 150 dpi."""
    from matplotlib.backends.backend_agg import RendererAgg
    from matplotlib.font_manager import FontProperties
    if not text.strip():
        return 0.0
    fp = (prop or FontProperties()).copy()
    fp.set_size(size)
    return RendererAgg(100, 100, 150).get_text_width_height_descent(text, fp, ismath=False)[0]


def _wrap_px(text: str, size: float, room: float) -> list:
    """Text broken at spaces into lines no wider than room pixels (a word wider than that alone on its line)."""
    out, cur = [], ""
    for word in str(text).split():
        cand = (cur + " " + word) if cur else word
        if cur and _text_px(cand, size) > room:
            out.append(cur)
            cur = word
        else:
            cur = cand
    return out + ([cur] if cur else [])


def _fit_px(line: str, size: float, room: float) -> str:
    """The last line of a note that has run out of room: what fits of it, ending '…'."""
    while line and _text_px(line + " …", size) > room:
        line = line.rsplit(" ", 1)[0] if " " in line else line[:-1]
    return line + " …"


def _brand_px(size: float) -> float:
    """How far the maker's mark reaches from its left end, in pixels at 150 dpi, as brand() draws it at size."""
    from matplotlib.font_manager import FontProperties
    from matplotlib.textpath import TextPath
    w1 = TextPath((0, 0), "Timbre", size=size, prop=FontProperties(family=BRAND_FONTS, weight="bold")).get_extents().width
    w2 = _text_px("scope", size, FontProperties(family=BRAND_FONTS, weight="normal"))
    return (size * 1.5 + size * 0.5 + w1 + size * 0.06) * 150 / 72 + w2


def render_png(m: str, results: dict, settings: dict, view: Optional[str] = None, width: int = 1200, height: int = 520,
               theme: str = "light", annotations: Optional[list] = None, overlays: Optional[list] = None,
               zoom: Optional[dict] = None, title: Optional[str] = None, stamp=None,
               overlays_out: Optional[list] = None, stimulus: Optional[dict] = None, axes: Optional[dict] = None,
               channels: Optional[str] = None) -> bytes:
    """overlays: [(label, results)] of earlier runs to lay on it; zoom: {x0, x1, y0, y1} in the axes' own units (any
    missing: as drawn); title: instead of the graph's own; stamp: a line along the bottom (date, run, project), or a
    function of the overlays' labels that were drawn giving that line. An overlay that can't be drawn in this graph's
    units and x quantity, or under half of which (where it falls across the x scale) lies within its scales (with a
    zoom, the span of the zoomed and the main run's own scales: a zoom in cuts an overlay as it cuts the main run, a
    zoom out can hold more of it; some of it must still lie within the zoom), is left out of the legend and named along the
    bottom (one cut at the edges is named there too), wrapped clear of the mark; overlays_out, a list, is given
    draw_overlays' [(label, drawn, why)]; axes: the window's axes for the same view (window_ticks), their range then the
    picture's in place of a zoom."""
    t = THEMES.get(theme, THEMES["light"])
    fig = picture(m, results, settings, view, width, height, theme, annotations, overlays, zoom, title, stamp,
                  overlays_out, stimulus, axes, channels)
    try:
        buf = io.BytesIO()
        fig.savefig(buf, format="png", facecolor=t["bg"])
        return buf.getvalue()
    finally:
        plt.close(fig)


def picture(m: str, results: dict, settings: dict, view: Optional[str] = None, width: int = 1200, height: int = 520,
            theme: str = "light", annotations: Optional[list] = None, overlays: Optional[list] = None,
            zoom: Optional[dict] = None, title: Optional[str] = None, stamp=None,
            overlays_out: Optional[list] = None, stimulus: Optional[dict] = None, axes: Optional[dict] = None,
            channels: Optional[str] = None):
    """render_png's figure, drawn and laid out, not yet saved (the caller closes it)."""
    width, height = max(300, min(int(width), 4000)), max(200, min(int(height), 3000))
    t = THEMES.get(theme, THEMES["light"])
    if axes and m in ("thd", "noise") and not is_generic(results) and (view or default_view(m, settings)) in ("spectrum", "bands"):
        # the window's axes are handed over in the dBV the data is in, their words in the page's units less the external
        # gain (graph.js pictureAxes): the trace drawn in dBV under them, an overlay moved by its own gain less the run's
        g = settings.get(m) or {}
        main_eg = float(g.get("extGain") or 0.0)
        settings = dict(settings, **{m: dict(g, units="dBV", extGain=0.0)})
        overlays = [(o[0], o[1], float(o[2]) - main_eg if len(o) > 2 and o[2] is not None else None) for o in overlays or []] or overlays
    fig = plt.figure(figsize=(width / 150, height / 150), dpi=150, facecolor=t["bg"])
    try:
        ax = fig.add_subplot(111)
        drawn = draw(ax, m, results, settings, view, theme, annotations, stimulus, channels if stimulus is None else None)
        if channels is not None and stimulus is None:  # the channels the window shows (a tone of a DAC run draws its own)
            _hide_channels(ax, str(channels))
        own = (ax.get_xlim(), ax.get_ylim())           # the main run's own scales, before any zoom
        if axes:                                       # the window's axes: their range is the picture's, as a zoom is
            got = window_ticks(ax, axes)
            zoom = got or None
        if zoom:                                       # first: the overlays are judged against the scales drawn
            z = {k: zoom.get(k) for k in ("x0", "x1", "y0", "y1")}
            if z["x0"] is not None and z["x1"] is not None and z["x1"] > z["x0"] and (ax.get_xscale() != "log" or z["x0"] > 0):
                ax.set_xlim(float(z["x0"]), float(z["x1"]))
            if z["y0"] is not None and z["y1"] is not None and z["y1"] > z["y0"] and (ax.get_yscale() != "log" or z["y0"] > 0):
                ax.set_ylim(float(z["y0"]), float(z["y1"]))
        if stimulus is not None and overlays and not stimulus.get("sweepLevel"):   # one tone of a DAC run: no other run's lines
            done = [(ov[0], False, "not drawn on one tone of a DAC run") for ov in overlays]
        else:                                          # (a DAC sweep at the channels on show: the overlays at them too)
            done = draw_overlays(ax, m, overlays, settings, view, theme, main=results,
                                  own=own if zoom else None, stimulus=stimulus) if overlays else []
        if overlays_out is not None:
            overlays_out.extend(done)
        if callable(stamp):
            stamp = stamp([lab for lab, ok, _ in done if ok])
        stamp = str(stamp)[:300] if stamp else ""
        notes = _overlay_notes(done)
        if overlays:
            if ax.get_legend() is not None or ax.get_legend_handles_labels()[1]:
                leg = ax.legend(loc="best", fontsize=7, frameon=False)
                for txt in leg.get_texts():
                    txt.set_color(t["muted"])
        if title:
            ax.set_title(str(title)[:200], color=t["text"], fontsize=10, loc="left")
        window_axes([ax])                              # each axis ticked and labelled as the window's graph labels it
        # the bottom margin is the stamp's: the date and run at the right, and over them what of the overlays wasn't laid
        # on or is cut; the maker's mark inside the plot, under the legend (in the margin, at the left, where the plot is
        # an image the name could not be read over)
        inside = drawn not in MARK_IN_MARGIN and not writes_words(ax)
        room = width * 0.995 - 10.0 - (0.0 if inside else _brand_px(9.0) + 16.0)
        lines = _wrap_px(" · ".join(([stamp] if stamp else []) + notes), STAMP_PT, room)
        rows = min(len(lines), max(1, int((height * 0.3) // STAMP_ROW)))
        if rows < len(lines):                          # more than a third of the picture's height: say less, and say so
            lines = lines[:rows - 1] + [_fit_px(lines[rows - 1], STAMP_PT, room)]
        if lines:
            fig.text(0.995, 4.0 / height, "\n".join(lines), ha="right", va="bottom", fontsize=STAMP_PT, color=t["muted"],
                     multialignment="right", linespacing=1.25)
        strip = max(24.0, 8.0 + STAMP_ROW * len(lines)) / height
        fig.tight_layout(rect=(0, strip, 1, 1))
        if not inside or mark_in_plot(fig, ax, theme) is None:
            brand(fig, theme, x=10.0 / width, y=4.0 / height, anchor="left", size=9.0)
        return fig
    except BaseException:
        plt.close(fig)
        raise
