"""A run's readings as text: the table the report prints, the CSV files and GET /api/v1/results/{m}/readings use.
Plain Python, so the API's readings work without the plotting extras."""
from __future__ import annotations

import csv
import datetime as _dt
from pathlib import Path
import math
import re
import threading
from typing import List, Optional

from . import settings as ST
from . import terms as TM
from . import words as W


def _sig(v, unit: str, sig: int = 4) -> str:
    """A figure to `sig` significant figures (|Z|: 0.02345 Ω, 8.123 Ω, 1000 Ω), with its unit."""
    if v is None:
        return "—"
    v = float(v)
    if v == 0:
        return f"0 {unit}"
    dp = max(0, sig - 1 - int(math.floor(math.log10(abs(v)))))
    return f"{v:.{dp}f} {unit}"


def _fmt(v, dp=2, unit=""):
    if v is None:
        return "—"
    if isinstance(v, (int, float)):
        t = f"{v:.{dp}f}"
        if t.startswith("-") and float(t) == 0:
            t = t[1:]                                  # no "-0.000"
        return t + ((' ' + unit) if unit else '')
    return str(v)


def density_text(v, hw=None, unit="nV/√Hz"):
    """A noise density printed no finer than it is known: rounded to the smallest power of ten at least a tenth of its
    95 % half-width `hw` (140 for ±87, 142 for ±8); with no half-width (a run kept before it was given), three
    significant figures. The window's QA.density (tiles.js) is the same rule."""
    if not isinstance(v, (int, float)) or not math.isfinite(v):
        return "—"
    if v == 0:
        e = 0
    elif isinstance(hw, (int, float)) and math.isfinite(hw) and hw > 0:
        e = math.ceil(math.log10(hw / 10) - 1e-9)
    else:
        e = math.floor(math.log10(abs(v))) - 2
    st = 10.0 ** e
    return _fmt(math.floor(v / st + 0.5) * st, max(0, -e), unit)


def _outward(v, dp, up):
    """A bound rounded away from what it bounds (up for "<", down for "more than"), so the figure printed never claims
    more than the bound does: -126.55 is "< -126.5", 110.59 "more than 110.5"."""
    if not isinstance(v, (int, float)):
        return v
    k = 10 ** dp
    return (math.ceil(v * k - 1e-9) if up else math.floor(v * k + 1e-9)) / k


MIXED = "(a bound: the leak at one tone beside it is below the noise)"   # a mark between a counted tone and an uncounted one


def drive_line(r: dict) -> str:
    """How the level was set, in words: '' for the generator's own level."""
    d = r.get("drive")
    if not d:
        return ""
    gains = " / ".join(f"{c} {v:+.2f} dB" for c, v in (d.get("gainDb") or {}).items())
    ds = r.get("drives") or {}
    if r.get("meas") == "xtalk" and ds.get("LR") and ds.get("RL") and any(
            ds["LR"].get(k) != ds["RL"].get(k) for k in ("generatorDbv", "probeDbv")):
        # each output probed and set alone: each direction's own level, as its output played it
        def way(name, x):
            c = name[0]
            got = f"generator {x.get('generatorDbv', 0):+.2f} dBV"
            if x.get("achievedDbv") is not None:
                got += f", reached {x['achievedDbv']:+.2f} dBV" + (f", {x['shortDb']:.2f} dB short" if (x.get("shortDb") or 0) > 0.25 else "")
            g = (x.get("gainDb") or {}).get(c)
            return (f"{name}: " + (f"gain {g:+.2f} dB at the {x['probeDbv']:+.1f} dBV probe, " if g is not None else "") + got)
        return (f"Set at the device's output: {d['text']}, each output alone, probed at {d['probeHz']:.0f} Hz; "
                + "; ".join(way(n, ds[k]) for n, k in (("L→R", "LR"), ("R→L", "RL"))))
    if r.get("meas") == "tvl":
        what = f"from {d['from']:.4g} to {d['text']}"
        gen = f"generator {d.get('generatorFrom', 0):+.2f} to {d.get('generatorDbv', 0):+.2f} dBV"
    else:
        what = d["text"]
        gen = f"generator {d.get('generatorDbv', 0):+.2f} dBV" + (f" (trimmed {d['trimDb']:+.2f} dB)" if d.get("trimDb") else "")
        if d.get("achievedDbv") is not None:
            gen += f"; reached {d['achievedDbv']:+.2f} dBV" + (f", {d['shortDb']:.2f} dB short" if (d.get("shortDb") or 0) > 0.25 else "")
    return (f"Set at the device's output: {what}; gain {gains} at the {d['probeDbv']:+.1f} dBV probe, "
            f"{d['probeHz']:.0f} Hz; {gen}")


def _hz(f: float) -> str:
    """A frequency in words, at 3 significant figures, kHz from 1 kHz up: a bin's frequency 16000.4883 reads 16 kHz. For
    a frequency inside a label or a cell of words ("−52.1 dB at 1.2 kHz"); a cell that holds the frequency alone keeps
    the row's one unit, Hz (_cell)."""
    return W.hz(f).replace(W.MINUS, "-")


_hz3 = _hz


def _sig3(v, unit: str = "") -> str:
    """A figure to 3 significant figures in a fixed unit (a row's unit stays the same whatever the size, so limits on
    readings and runs side by side read it): 2.82 V, 0.000398 W, 5650000."""
    if v is None or isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return "—"
    return W.sig(v).replace(W.MINUS, "-") + ((" " + unit) if unit else "")


def _oob_rows(rows: list, ch: dict) -> None:
    """What lies above the audio band, where the sample rate shows it."""
    o = {c: (ch.get(c) or {}).get("oob") for c in "LR"}
    first = o["L"] or o["R"]
    if not first:
        return
    rows.append([f"Out-of-band noise, {first['from'] / 1000:g} to {first['to'] / 1000:g} kHz"] + [_fmt((o[c] or {}).get("rms"), 1, "dBV") for c in "LR"])
    rows.append(["  largest peak there"] + ["none" if not (o[c] or {}).get("peak") else f"{o[c]['peak']['dbv']:.1f} dBV at {_hz(o[c]['peak']['hz'])}" for c in "LR"])


class _Rows(list):
    """A readings_rows call's rows, carrying the raw values behind them: each call its own, so two requests answered at
    once (the server answers each on its own thread) never grade or difference one run on the other's values.
    raw: by (row label, channel), rules grade on these; raw_rows: the same by (row index, channel), a label a run repeats
    ("  phase") keeps each its own; raw_least: by (row label, channel), what a reading shown as a dash is at least, for
    rules alone."""

    def __init__(self, *a):
        super().__init__(*a)
        self.raw, self.raw_rows, self.raw_least = {}, {}, {}
        self.raw_range = {}            # (0.52.0) by (row index, channel): (low, high) of a reading given as a range


_LAST = threading.local()              # this thread's last readings_rows call's raw values (last_raw and its kin)


def last_raw() -> dict:
    """The raw values behind the rows readings_rows last returned on this thread, {(label, "L"|"R"): value}: rules and
    compare grade and difference on these rather than on the printed text (-79.96 dB printed as -80.0 passed 'at most
    -80'). Code that grades reads them from readings_rows_raw, which hands them back with the rows."""
    return dict(getattr(_LAST, "raw", {}))


def last_raw_least() -> dict:
    """{(label, "L"|"R"): value} for the rows readings_rows last returned on this thread whose cell is a dash with a lower
    bound beside it (a Multitone sweep's worst, TD+N not given at some steps: '— (…; at least -60.4 dB)'): the worst is
    at least the value. Rules alone read it, where it settles them; it is no figure to difference runs by."""
    return dict(getattr(_LAST, "raw_least", {}))


def last_raw_rows() -> dict:
    """As last_raw, by the row's place in the list: {(index, "L"|"R"): value}."""
    return dict(getattr(_LAST, "raw_rows", {}))


def _cell(v, dp, unit: str) -> str:
    """A reading's cell, in the row's one unit whatever the figure's size, as limits on readings and runs side by side
    read it (a rule is in the reading's own unit; 1200 Hz in one run and 1.5 kHz in the next would differ by 300 kHz): a
    frequency at 3 significant figures in Hz (1200 Hz, 16000 Hz, 60.1 Hz); dp "sig": 3 significant figures (2.82 V,
    0.000398 W); else dp decimals."""
    if v is not None and isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
        if unit == "Hz" or dp == "sig":
            return _sig3(v, unit)
    return _fmt(v, 2 if dp == "sig" else dp, unit)


def _not_given_sweep(x: dict, best: bool = False) -> str:
    """A Multitone sweep's worst or best where TD+N isn't given at some steps (notGivenSteps): not known; the worst is
    at least the worst given."""
    from . import imd as I
    n = x["notGivenSteps"]
    lead = f"— (not given at {n} step{'s' if n > 1 else ''}: {I.not_given_words(x.get('notGivenWhy'))}"
    if not best and x.get("worstSeen") is not None:
        return lead + f"; at least {_fmt(x['worstSeen'], 1, 'dB')})"
    return lead + ")"


def _npr_line_words(r: dict, c: str) -> str:
    """An NPR sweep's bound, in words: 'a hum line in a notch', or 'a line in a notch' where any notch a line fills, at
    any step of channel c, holds a line standing on its own (lineAlone: it may not be hum, and the check, the notch's
    row and the tiles call it a line)."""
    alone = any(nt.get("lineAlone") for st in r.get("steps") or [] for nt in ((st.get(c) or {}).get("notches") or []) if nt.get("nprAtLeast"))
    return "a line in a notch" if alone else "a hum line in a notch"


def _mt_ref_hz(r: dict) -> Optional[float]:
    """A multitone's response reference as played: the tone nearest 1 kHz (app.imd analyse_periodic's gain1k), None where
    the run kept no tones."""
    hz = [t.get("hz") for c in "LR" for t in (((r.get("channels") or {}).get(c) or {}).get("tones") or []) if isinstance(t, dict)]
    hz = [float(f) for f in hz if isinstance(f, (int, float))]
    return min(hz, key=lambda f: abs(f - 1000.0)) if hz else None


def _keep(rows: list, label: str, c: str, v) -> None:
    """The raw value behind the next row's cell for channel c, for rules and runs side by side."""
    if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and isinstance(rows, _Rows):
        rows.raw[(label, c)] = float(v)
        rows.raw_rows[(len(rows), c)] = float(v)


def _keep_range(rows: list, c: str, lo, hi) -> None:
    """(0.52.0) The two ends of the range the next row's cell for channel c gives ("-81.0 to -78.0 dB"): a limit
    grades the whole range, never its lower end alone."""
    ok = all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in (lo, hi))
    if ok and isinstance(rows, _Rows):
        rows.raw_range[(len(rows), c)] = (float(lo), float(hi))


def _keep_partial(rows: list, c: str, lo, hi, words: str) -> None:
    """(N7) A sweep's worst (lo: at least the largest figure read) or best (hi: at most the least) where a step measured
    on channel c gave no reading of the device (`words` say so): a limit fails it only where the steps read already fail
    it, and otherwise does not judge it."""
    fin = lambda v: float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None  # noqa: E731
    if isinstance(rows, _Rows):
        rows.raw_range[(len(rows), c)] = (fin(lo), fin(hi), str(words))


def _steps_unread(r: dict, x: dict, c: str) -> Optional[str]:
    """(N7) Where an IMD sweep's channel has steps measured that gave no reading of the device (none of the signal on the
    input, noSignalSteps; or nothing to know its IMD by, missingSteps), words saying how many of how many; else None."""
    if r.get("mode") == "Single":
        return None
    k = int(x.get("noSignalSteps") or 0) + int(x.get("missingSteps") or 0)
    if k <= 0:
        return None
    n = sum(1 for st in r.get("steps") or [] if isinstance(st, dict) and st.get(c) is not None)
    return f"{k} of {max(n, k)} steps of the sweep gave no reading of the device, so it isn't known"


def _ends(r: dict) -> tuple:
    """Output impedance's readings at the ends of its series: ((key, label) low, (key, label) high), named for the tones
    actually played (|Z| at 25 Hz and at 16 kHz for ISO's 2/3 octaves); a run from before the ends were kept, at 20 Hz
    and 20 kHz as read then."""
    e = r.get("ends") or {}
    if e.get("lo") and e.get("hi"):
        return ("zLo", "|Z| at " + _hz(e["lo"])), ("zHi", "|Z| at " + _hz(e["hi"]))
    return ("z20", "|Z| at 20 Hz"), ("z20k", "|Z| at 20 kHz")


def pair(rows: list, label: str, v, dp, unit: str) -> None:
    """A reading of the pair of channels (R less L): one figure, under L with nothing under R, which the report prints
    across both columns. Its raw value is kept as L's."""
    _keep(rows, label, "L", v)
    rows.append([label, _fmt(v, dp, unit), ""])


DBU = 2.2185                           # 0 dBu is 0.775 V: +2.2185 dB on dBV


def as_window(m: str, g: Optional[dict]) -> Optional[tuple]:
    """(units, external gain dB) where the window shows a run's level reading (Level & distortion's and the generator
    page's Level, Noise & hum's Noise) otherwise than as dBV at the analyzer's inputs: in the Units chosen, less the
    External gain (input-referred); None where it shows it as it is. In dBr against the left channel's level (tiles.js
    QA.unitOff) both sides of the ratio have the gain in them, so none is taken off: the gain given is 0."""
    if m not in ("thd", "gen", "noise") or not g:
        return None
    u, eg = str(g.get("units") or "dBV"), float(g.get("extGain") or 0.0)
    if u == "dBr" and not (g.get("dbrRef") == "Typed" or m == "noise"):
        eg = 0.0
    return None if u == "dBV" and not eg else (u, eg)


def _window_row(rows: list, m: str, r: dict, ch: dict, key: str, g: dict) -> None:
    """The level reading just added as the window's tile shows it (tiles.js QA.fmtLevel): in the Units chosen and less
    the External gain, a row of its own under it that says so; dBW into the run's load, a dash where it named none."""
    u, eg = as_window(m, g)
    # BS.468-4 section 3, as the tile: dBqps through its own weighting and quasi-peak meter alone; any other weighting, dBu
    unit = "dBqps" if (u == "dBu" and key == "detected" and r.get("detector") == "Quasi-peak" and r.get("weighting") == "468"
                       and r.get("weightingUser") is not True) else u
    label = f"  in {unit}" + (f", input-referred (less the {W.sig(eg, 4).replace(W.MINUS, '-')} dB DUT gain)" if eg else "")
    load = r.get("loadOhms") if isinstance(r.get("loadOhms"), (int, float)) and r.get("loadOhms") > 0 else None
    if u == "dBr":
        typed = g.get("dbrRef") == "Typed" or m == "noise"
        ref = g.get("dbrVal") if typed else (ch.get("L") or {}).get(key)
        label += f" (0 dBr is {W.sig(float(ref or 0.0), 4).replace(W.MINUS, '-')} dBV" + (")" if typed else ", the left channel's level)")
    cells = []
    for c in "LR":
        v = (ch.get(c) or {}).get(key)
        if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v):
            cells.append("—")
            continue
        x = float(v) - eg
        if u == "V":
            _keep(rows, label, c, 10 ** (x / 20))
            cells.append(_sig3(10 ** (x / 20), "V"))
        elif u == "W":
            if load is None:
                cells.append("— (the run named no load)")
                continue
            _keep(rows, label, c, 10 ** (x / 10) / load)
            cells.append(_sig3(10 ** (x / 10) / load, "W"))
        else:
            x = x + DBU if u == "dBu" else x - float(ref or 0.0) if u == "dBr" else x
            _keep(rows, label, c, x)
            cells.append(_fmt(x, 1, unit))
    rows.append([label] + cells)


# A run whose analyzer input clipped (Level & distortion, Noise & hum): its readings are the analyzer's clipped input, not
# the device's. A clipped sine reads less RMS, fundamental, peak and power than it had, so those are lower bounds ("more
# than", rounded down); its distortion, noise and every ratio are no figure of the device's at all (a dash). What clipping
# can't touch (the tone's phase and polarity, the mains frequency, the analyzer's own floors) stays as it is.
CLIPPED_ROW = ["The input clipped", "the analyzer's readings, not the device's: choose a higher input range", ""]
_CLIP_KEEP = ("Gain at the probe", "Polarity", "Phase", "Interchannel phase, R−L", "  noise, generator off",
              "Read with", "Mains frequency, as found", "Floor on +", "Blocks' overlap")
_CLIP_LEAST = ("RMS level", "Output, volts RMS", "Fundamental", "Gain", "Positive peak", "Wideband RMS", "Peak, true (between samples)",
               "  sample peak")


def _clipped_rows(m: str, rows: "_Rows") -> "_Rows":
    """rows (of a run whose input clipped) as they may be given: a first row that says so, the levels as lower bounds,
    the rest a dash; the raw values behind any row changed dropped, so no rule grades and no comparison differences them."""
    out = _Rows([list(CLIPPED_ROW)])
    out.raw, out.raw_least = dict(rows.raw), dict(rows.raw_least)
    raw_rows = rows.raw_rows
    for i, row in enumerate(rows):
        label = row[0]
        keep = label.startswith(_CLIP_KEEP) and not (label == "Gain at the probe" and m == "noise")
        # (a level in dBr against the left channel's own clipped level is no bound: a dash)
        least = m == "thd" and (label in _CLIP_LEAST or label.startswith(("  in ", "Output power into")) and "dBr" not in label)
        if keep and not least:
            for c in "LR":
                if (i, c) in raw_rows:
                    out.raw_rows[(i + 1, c)] = raw_rows[(i, c)]
            out.append(row)
            continue
        cells = []
        for k, c in ((1, "L"), (2, "R")):
            cell = row[k] if len(row) > k else ""
            v = raw_rows.get((i, c))
            if cell == "" or str(cell).strip() == "":
                cells.append(cell)
            elif least and v is not None:
                num, _, unit = str(cell).partition(" ")
                dp = len(num.split(".")[1]) if "." in num else 0
                cells.append("more than " + _fmt(_outward(v, dp, False), dp, unit.split(" (")[0]))
            else:
                cells.append("—")
        out.raw.pop((label, "L"), None)
        out.raw.pop((label, "R"), None)
        out.raw_least.pop((label, "L"), None)
        out.raw_least.pop((label, "R"), None)
        out.append([label] + cells)
    return out


def readings_rows(m: str, r: dict, g: Optional[dict] = None) -> List[List[str]]:
    """The run's readings as rows of [reading, L, R]. A row with nothing under R holds one figure for the pair of
    channels, or for the run (the report prints it across both columns); a channel with no reading has a dash. g: the
    run's settings of its measurement, for its level reading as the window shows it besides (as_window), marked so."""
    return readings_rows_raw(m, r, g)[0]


def readings_rows_raw(m: str, r: dict, g: Optional[dict] = None) -> tuple:
    """(rows, raw, raw_rows, raw_least): readings_rows' rows with the raw values behind them, this call's own (last_raw,
    last_raw_rows, last_raw_least say what each holds). Rules and runs side by side read these, never a value another
    call made in between."""
    if _generic(r):
        # a digital run's generic result [design 12.4, 11.1]: its rows are app.dacviews', before anything analogue reads it;
        # its cells are words already, so no raw values stand behind them, but for Three-tone's totals
        from . import dacviews
        rows = [list(x) for x in dacviews.readings_rows(r)]
        # (0.50.0) Three-tone's totals graded by their unrounded figures, a range by its upper end, as on the analogue page
        raw, raw_rows = dacviews.graded_raw(r, rows)
        _LAST.raw, _LAST.raw_rows, _LAST.raw_least = dict(raw), dict(raw_rows), {}
        return rows, raw, raw_rows, {}
    rows = _rows(m, r, g)
    _LAST.raw, _LAST.raw_rows, _LAST.raw_least = rows.raw, rows.raw_rows, rows.raw_least
    out = list(rows)
    _LAST.raw_range, _LAST.range_for = dict(rows.raw_range), id(out)       # (readings_graded's ranges, for these rows alone)
    return out, dict(rows.raw), dict(rows.raw_rows), dict(rows.raw_least)


def readings_graded(m: str, r: dict) -> tuple:
    """(0.52.0) What a limit on a reading grades: (rows, raw, raw_rows, raw_least, ranges, units), readings_rows_raw's
    with `ranges` {(row index, channel): (low, high)} for a reading given as a range and `units` {(row index, channel):
    unit} where a figure is graded in another unit than its cell prints (a DAC's time in ns, printed in ps). A digital run's rows carry every
    reading's own figure, unrounded (app.dacviews.graded_values), where readings_rows_raw keeps Three-tone's alone
    (runs side by side difference by those, as before)."""
    if _generic(r):
        from . import dacviews
        rows, vals, ranges, units = dacviews.graded_values(r)
        last = {row[0]: i for i, row in enumerate(rows)}                       # (a name given twice: its last row, as rules find it)
        raw = {(name, c): vals[(i, c)] for name, i in last.items() for c in "LR" if (i, c) in vals}
        return rows, raw, vals, {}, ranges, units
    rows, raw, raw_rows, least = readings_rows_raw(m, r)
    ranges = dict(getattr(_LAST, "raw_range", {})) if getattr(_LAST, "range_for", None) == id(rows) else {}
    return rows, raw, raw_rows, least, ranges, {}


def _generic(r) -> bool:
    """Whether a result is a digital run's generic one (results["generic"] == "dac")."""
    return isinstance(r, dict) and r.get("generic") == "dac"


def _dac_source_words(r: dict) -> Optional[str]:
    """A digital run's source in words for its CSV: the route and the device it played to."""
    d = r.get("dac") or {}
    dev = d.get("device") if isinstance(d.get("device"), dict) else {}
    route = TM.choice_label("dac", "source", d.get("route")) if d.get("route") else ""     # (the route as the window names it)
    name = str(dev.get("name") or "")
    if name and name.lower() == str(d.get("route") or "").lower():
        name = ""                                     # (the file route's own device, "Test files": the route says it)
    return (route + (f", {name}" if name else "")) or None


def noise_snr_ref(r: dict, g: Optional[dict] = None) -> Optional[str]:
    """The reference Noise & hum's SNR is stated against, in words ('6 dBV', 'the rated 10 W into 8 Ω'): the run's, else
    the settings' (g) for a run kept before its results held it; None with neither."""
    ref = r.get("snrRef")
    if ref is None and g:
        ref = g.get("snrRef")
    if ref is None:
        return None
    from .engine import snr_ref_words           # here, as readings takes engine nowhere at the top
    return snr_ref_words(float(ref), r.get("ratedDbv"), r.get("rated"))


def noise_snr_label(r: dict, g: Optional[dict] = None) -> str:
    """Noise & hum's SNR row, named with its reference ('SNR re 6 dBV', 'SNR re rated 10 W into 8 Ω'), as the card is:
    two runs against different references are two readings, never one that changed; with no reference kept, the bare
    'SNR'. (Before 0.24.0 the row was 'SNR against …': a limit rule kept under that name is read as this row,
    app.terms.reading_now.)"""
    words = noise_snr_ref(r, g)
    return "SNR" if words is None else "SNR re " + re.sub(r"^the ", "", words)


def _rows(m: str, r: dict, g: Optional[dict] = None) -> "_Rows":
    """readings_rows' rows, as a _Rows carrying their raw values."""
    ch = r.get("channels") or {}
    rows = _Rows()
    def both(label, key, dp=3, unit=""):
        for c in "LR":
            # (0.52.0, G3) the figure as measured where the run keeps it beside its rounding (Level & distortion's)
            x = ch.get(c) or {}
            # (N5) a figure the stored reading withholds (a dash) is never graded, whatever `exact` holds
            _keep(rows, label, c, None if x.get(key) is None else
                  (x.get("exact") or {}).get(key, x.get(key)) if isinstance(x.get("exact"), dict) else x.get(key))
        rows.append([label] + [_cell((ch.get(c) or {}).get(key), dp, unit) for c in "LR"])
    d = r.get("drive")
    if d:
        rows.append(["Gain at the probe"] + [_fmt((d.get("gainDb") or {}).get(c), 3, "dB") for c in "LR"])
    if m == "gen":
        sg = r.get("signal") or {}
        from .gen import level_text
        rows.append(["Played", f"{sg.get('text', '')}, {level_text(sg)} for {W.sig(sg.get('playedS', 0))} s", ""])
    win = as_window(m, g)
    if m in ("thd", "gen"):
        both("RMS level", "level", 1, "dBV")
        if win:
            _window_row(rows, m, r, ch, "level", g)
        if r.get("loadOhms"):
            both(f"Output power into {W.ohms(r['loadOhms'])} (the nominal load, as typed" + (f", ±{r['loadTolPct']:g} %: ±{abs(10 * math.log10(1 + r['loadTolPct'] / 100)):.2f} dB" if r.get("loadTolPct") else "") + ")", "watts", "sig", "W")
        if d or r.get("loadOhms"):
            both("Output, volts RMS", "volts", "sig", "V")
        both("Fundamental", "fundamental", 1, "dBV"); both("Gain", "gain", 3, "dB")
        for c in "LR":                                 # (0.52.0) a limit grades the figure, or the bound, unrounded
            x = ch.get(c) or {}
            # (N6) the bound as worked out where the run keeps it ("< −79.996", never its rounding "< −80.00")
            ex = x.get("exact") if isinstance(x.get("exact"), dict) else {}
            _keep(rows, "THD", c, ex.get("thd", x["thd"]) if x.get("thd") is not None else
                  ex.get("thdBound", x.get("thdBound")) if x.get("thdBound") is not None else None)
        rows.append(["THD"] + [(_fmt(x["thd"], 1, "dB") if x.get("thd") is not None else ("< " + _fmt(x["thdBound"], 1, "dB") + ", no harmonic above the noise") if x.get("thdBound") is not None else "—")
                              for x in ((ch.get(c) or {}) for c in "LR")])
        both("THD+N", "thdn", 1, "dB"); both("SNR", "snr", 1, "dB")
        # a notch is of THD+N and SNR: where neither is given (no signal found, no tone) it says nothing
        notch = {c: x.get("notchHz") if (x := ch.get(c) or {}).get("thdn") is not None or x.get("snr") is not None else None for c in "LR"}
        # (not with the One octave notch: the setting chose that one, the result's `notch` names it, and it is not the
        # same either side, f0/√2 to f0·√2: 293 Hz below a 1 kHz tone and 414 Hz above, which "±293 Hz" misstated)
        if (r.get("notchNominalHz") is not None and "octave" not in str(r.get("notch") or "").lower()
                and any((notch[c] or 0) > r["notchNominalHz"] * 1.001 for c in "LR")):
            # widened past the one stated, where the tone's leakage stands over the noise: what THD+N and SNR leave out
            rows.append(["THD+N notch, either side"] + [_fmt(notch[c], 1, "Hz") for c in "LR"])
        # the notch of [AES17 5.2.8] (Q from 1.2 to 3; its shape unstated there, a second-order response here): its Q and
        # shape printed with the reading [design 10.1, Decision 8]
        if any((ch.get(c) or {}).get("notchQ") is not None and notch[c] is not None for c in "LR"):
            rows.append(["THD+N notch, Q and shape"] + [(ch.get(c) or {}).get("notchWords") or "—" if notch[c] is not None else "— (no THD+N or SNR read)" for c in "LR"])
        # listening by the strongest peak, and none stood clear of the noise: nothing to read against a tone, and why
        for row in rows:
            if row[0] in ("Fundamental", "THD", "THD+N", "SNR") and len(row) == 3:
                for i, c in enumerate("LR"):
                    if (ch.get(c) or {}).get("noSignal") and row[1 + i] == "—":
                        row[1 + i] = "— (no signal found)"
        # a noise or a file the generator played: no tone to read these against, on the channels it played
        if r.get("toneless"):
            from .gen import REPEATS_LOW
            on = (r.get("signal") or {}).get("channels") or "LR"
            for row in rows:
                if row[0] in ("Fundamental", "Gain", "THD", "THD+N", "SNR") and len(row) == 3:
                    for i, c in enumerate("LR"):
                        if c in on and row[1 + i] == "—":
                            row[1 + i] = "— (no tone in this signal)"
                if row[0] == "RMS level" and len(row) == 3:
                    for i, c in enumerate("LR"):
                        if c in on and (rp := (ch.get(c) or {}).get("repeats")) is not None and rp < 100.0 * REPEATS_LOW and row[1 + i] != "—":
                            row[1 + i] += " (little of the noise played)"
        if any((ch.get(c) or {}).get("polarity") for c in "LR"):
            from .headline import inverted_words
            # one tone can't tell an inversion from a delay of half a cycle: said as the headline says it
            f0 = (r.get("tone") or {}).get("hz") or r.get("fundamentalHz")
            words = {"same": "normal", "inverted": inverted_words(f0), "unclear": "unclear at this frequency"}
            rows.append(["Polarity"] + [words.get((ch.get(c) or {}).get("polarity"), "—") for c in "LR"])
        if any((ch.get(c) or {}).get("peakPos") is not None for c in "LR"):
            both("Positive peak", "peakPos", "sig", "V"); both("Negative peak", "peakNeg", "sig", "V"); both("Peaks, positive over negative", "asym", 3, "dB")
        rv = r.get("recovery")
        if rv:
            def rvc(key, dp, unit, scale=1.0):
                return [_fmt(None if (rv["channels"].get(c) or {}).get(key) is None else rv["channels"][c][key] * scale, dp, unit) for c in "LR"]
            rows.append(["Burst over the quiet tone (played " + f"{rv['downDb']:g} dB)"] + rvc("stands", 2, "dB"))
            rows.append(["Burst compression (negative: expanded)" if rv.get("expanded") else "Burst compression"] + rvc("compression", 2, "dB"))
            rows.append(["Back within 1 dB after"] + rvc("recoveryMs", 1, "ms")); rows.append(["Back within 0.1 dB after"] + rvc("settleMs", 1, "ms"))
            rule = rv.get("rule") or "Within 1 dB"
            rows.append([f"Attack, read as {rule}"] + rvc("attackMs", 1, "ms")); rows.append(["  the burst's overshoot first"] + rvc("overshootDb", 2, "dB"))
            rows.append([f"Release, read as {rule}"] + rvc("releaseMs", 1, "ms"))
            rows.append(["Deepest departure after the burst"] + rvc("dip", 2, "dB")); rows.append(["Shift of the output's mean"] + rvc("baselineV", 3, "mV", 1000.0))
            rows.append(["Mean back after"] + rvc("baselineMs", 1, "ms"))
        _oob_rows(rows, ch)
        made = {c: (ch.get(c) or {}).get("made") for c in "LR"}
        if any(made.values()):
            # bins too coarse to read the mains' multiples apart: hum and noise only together (humCoarse), the two apart a dash
            # (and so where the mains reads at the other nominal: humOther)
            coarse = any(made[c] and (made[c].get("humCoarse") or made[c].get("humOther")) for c in "LR")
            for key, label in (("thd", "distortion"), ("hum", "hum"), ("noise", "noise")) + ((("humNoise", "hum and noise, not told apart"),) if coarse else ()):
                rows.append([f"THD+N breakdown: {label}"] + [
                    "—" if not made[c] or made[c]["share"].get(key) is None else f"{100 * made[c]['share'][key]:.0f} %" + (f" ({made[c][key]:.1f} dB)" if made[c].get(key) is not None else "")
                    for c in "LR"])
        both("SINAD", "sinad", 1, "dB"); both("ENOB", "enob", 2, "bits"); both("Phase", "phase", 1, "°")
        if any((ch.get(c) or {}).get("snrMeasured") is not None for c in "LR"):
            both("SNR, generator off", "snrMeasured", 1, "dB"); both("  noise, generator off", "noiseOff", 1, "dBV")
            both("  equivalent input noise", "ein", 1, "dBV"); both("Dynamic range (tone 60 dB down)", "dynamicRange", 1, "dB"); both("  measured from the tone's level", "dynamicRangeRef", 1, "dBV")
        both("THD, even harmonics", "thdEven", 1, "dB"); both("THD, odd harmonics", "thdOdd", 1, "dB")
        hgr = r.get("harmonicGroup") or [2, 5]
        both(f"THD, H{hgr[0]} to H{hgr[1]}", "thdGroup", 1, "dB")
        both("THD+N as a level", "thdnLevel", 1, "dBV"); both("THD as a level", "thdLevel", 1, "dBV"); both("Noise alone", "noiseLevel", 1, "dBV")
        rows.append(["Noise spectral density at 1 kHz, tone on"] + [density_text(((((ch.get(c) or {}).get("density") or {}).get("at") or {}).get("1000")),
                                                                   ((((ch.get(c) or {}).get("density") or {}).get("atHw") or {}).get("1000"))) for c in "LR"])
        both("Wideband RMS", "rmsWide", 1, "dBV"); both("Peak, true (between samples)", "peakV", "sig", "V"); both("  sample peak", "samplePeakV", "sig", "V")
        both("Crest factor", "crest", 2, "dB")
        # (only where both channels played: a run stored with one channel playing may still hold a match against the
        # silent input, which the window doesn't show either)
        if r.get("match") and set("LR") <= set(r.get("channelsPlayed") or (r.get("tone") or {}).get("channels") or "LR"):
            pair(rows, "Gain matching, R−L", r["match"].get("db"), 3, "dB")
            pair(rows, "Interchannel phase, R−L", r["match"].get("deg"), 1, "°")
        if r.get("crosstalk"):
            xt = r["crosstalk"]
            # a reading to the places it carries (whole dB near its floor), a bound in whole dB rounded up
            rows.append(["Crosstalk L→R / R→L"] + [(_fmt(xt[d], xt.get("dp" + d, 1), "dB") if xt.get(d) is not None else ("< " + _fmt(_outward(xt.get("floor" + d), 0, True), 0, "dB") + ", below the listening input's noise") if xt.get("floor" + d) is not None else "—") for d in ("LR", "RL")])
    elif m == "noise":
        if r.get("inputCondition"):
            rows.append(["Read with"] + [r["inputCondition"]] * 2)
        if any((ch.get(c) or {}).get("detected") is not None for c in "LR"):
            both(f"Noise, {str(r.get('detector', '')).lower()} detector" + (", highest" if r.get("qpRead") == "Highest" else ""), "detected", 1, "dBV")
            if win:                              # the figure the Noise tile shows, with a detector chosen
                _window_row(rows, m, r, ch, "detected", g)
            if r.get("detector") == "Quasi-peak":
                both("  its mean reading", "detectedMean", 1, "dBV"); both("  the most it reached", "detectedHighest", 1, "dBV")
        both("Noise (band, weighting)", "rms", 1, "dBV")
        if win and not any((ch.get(c) or {}).get("detected") is not None for c in "LR"):
            _window_row(rows, m, r, ch, "rms", g)
        both("Unweighted", "unweighted", 1, "dBV"); both("A-weighted", "a", 1, "dBV")
        both("C-weighted", "c", 1, "dBV"); both("DC", "dc_mv", 3, "mV"); both(noise_snr_label(r, g), "snr", 1, "dB")
        if any((ch.get(c) or {}).get("blocks") for c in "LR"):
            def bs(c, k, dp, unit):
                return _fmt(((ch.get(c) or {}).get("blocks") or {}).get(k), dp, unit)
            rows.append(["The blocks one by one, loudest"] + [bs(c, "max", 1, "dBV") for c in "LR"])
            rows.append(["  quietest"] + [bs(c, "min", 1, "dBV") for c in "LR"])
            rows.append(["  mean"] + [bs(c, "mean", 1, "dBV") for c in "LR"])
            rows.append(["  standard deviation"] + [bs(c, "sd", 2, "dB") for c in "LR"])
        if r.get("rated"):
            rows.append([f"SNR re rated output, {r['rated']}"] + [_fmt((r.get("snrRated") or {}).get(c), 1, "dB") for c in "LR"])
        _oob_rows(rows, ch)
        if any((ch.get(c) or {}).get("bands") for c in "LR"):
            wide = (r.get("bandsWide") or [10.0, 20000.0])[1]
            for key, label in (("audio", "Noise, 20 Hz – 20 kHz, unweighted"), ("noHum", "Noise, 400 Hz – 20 kHz (hum left out)"),
                               ("wide", f"Noise, 10 Hz – {wide / 1000:g} kHz")):
                rows.append([label] + [_fmt(((ch.get(c) or {}).get("bands") or {}).get(key), 1, "dBV") for c in "LR"])
        if any("hiss" in (ch.get(c) or {}) for c in "LR"):
            both("Hum (the mains and its multiples)", "hum", 1, "dBV"); both("Hiss (the rest)", "hiss", 1, "dBV")
            if any((ch.get(c) or {}).get("hissCovered") for c in "LR"):
                # a dash, and why: the hum lines' skirts through this window leave too little floor in the band
                rows[-1] = rows[-1][:1] + [("— (the hum’s skirts through this window hide the hiss: a window with lower sidelobes reads it)"
                                            if (ch.get(c) or {}).get("hissCovered") else cell) for c, cell in zip("LR", rows[-1][1:])]
            rows.append(["Hum's share of the noise"] + [_fmt(None if (ch.get(c) or {}).get("humShare") is None else 100 * ch[c]["humShare"], 0, "%") for c in "LR"])
            rows.append(["Hum, peak to peak (unweighted, 10 Hz – 3 kHz)"] + [_fmt(None if (ch.get(c) or {}).get("humPp") is None else 1e3 * ch[c]["humPp"], 4, "mV") for c in "LR"])
            rows.append(["Hum is mostly"] + [(((ch.get(c) or {}).get("humKind") or {}).get("name")
                                              or (f"not read: the mains reads {W.mains_nominal(ch[c]['humOther']):g} Hz, not the project’s {float(r.get('mains') or 0):g}" if (ch.get(c) or {}).get("humOther")
                                                  else "bins too coarse to tell hum from noise" if (ch.get(c) or {}).get("humCoarse") else "—")) for c in "LR"])
            if r.get("mainsHz"):
                rows.append(["Mains frequency, as found", f"{r['mainsHz']:.3f} Hz", ""])
        for rng, v in (r.get("floors") or {}).items():
            rows.append([f"Floor on +{rng} dBV", _fmt(v["L"], 1, "dBV"), _fmt(v["R"], 1, "dBV")])
    elif m == "fr":
        # a channel the generator didn't play into has no gain, bandwidth, delay or phase: a dash under it in every row
        # (the right input as the reference is read, against the generator, whether or not R played)
        # (channelsRead: those, and L over R wherever IN L heard the device, whichever output fed it; a run kept before
        # it was given: those that played, and the reference)
        played = r.get("channelsRead") or (r.get("channelsPlayed") or "LR") + ("R" if r.get("reference") == "Right input" else "")
        ch = {c: ch.get(c) if c in played else None for c in "LR"}
        ref = _hz(r.get("refHz") or 1000.0)
        both("Gain at 1 kHz", "gain1k", 3, "dB")
        # the match between the channels only where both played (a run stored before this held one against the silent
        # input; the window's tile checks the same)
        mt = (r.get("match") or {}) if set("LR") <= set(played) else {}
        if mt.get("phaseDevDeg") is not None:           # one figure for the pair, across both columns (not one under L and again under R)
            pair(rows, "Gain matching, R−L, at 1 kHz", mt.get("at1kDb"), 3, "dB")
            pair(rows, "  largest across " + W.hz_span(r.get("flatSpan")), mt.get("bandMaxDb"), 3, "dB")
            pair(rows, "  its largest change from 1 kHz", mt.get("bandDevDb"), 3, "dB")
            rows.append(["Interchannel phase, R−L, largest", _fmt(mt["phaseDevDeg"], 1, "°") + " at " + _hz(mt["phaseDevAt"]), ""])
            rows.append(["  at 1 kHz / 10 kHz / 20 kHz", " / ".join(_fmt(mt.get(k), 1, "°") for k in ("phase1kDeg", "phase10kDeg", "phase20kDeg")), ""])
        if (r.get("refHz") or 1000.0) != 1000.0:
            both(f"Gain at {ref}, the reference", "gainRef", 3, "dB")
        if r.get("reference") == "Right input":
            rows.append(["Readings are of", "L over R", "the reference itself, against the generator"])
        if str(r.get("target") or "").startswith("RIAA"):           # the plain curve, or with the IEC replay pole
            curve = "the RIAA + IEC curve" if str(r["target"]).startswith("RIAA + IEC") else "the RIAA curve"
            both(f"Against {curve}, lowest", "flatMin", 3, "dB"); both(f"Against {curve}, highest", "flatMax", 3, "dB")
        else:
            both(f"Flatness against {ref}, low", "flatMin", 3, "dB"); both("Flatness, high", "flatMax", 3, "dB")
        for i, a in enumerate((ch.get("L") or {}).get("at") or (ch.get("R") or {}).get("at") or []):
            def at(c, k, dp, unit):
                x = ((ch.get(c) or {}).get("at") or [])
                return _fmt(x[i].get(k) if i < len(x) else None, dp, unit)
            rows.append([f"At {_hz(a.get('readHz') or a['hz'])}: against {ref}", at("L", "gain", 3, "dB"), at("R", "gain", 3, "dB")])
            rows.append(["  phase", at("L", "phase", 1, "°"), at("R", "phase", 1, "°")])
            gap = next((x[i]["between"] for x in ((ch.get(c) or {}).get("at") or [] for c in "LR") if i < len(x) and x[i].get("between")), None)
            if gap:                                     # a line across a wide gap out of the band is no reading
                rows.append([f"  not read: the nearest points, {_hz(gap[0])} and {_hz(gap[1])}, are too far apart", "", ""])
        # named for where they were read: a stepped sweep's end tone may be 20.5 Hz rather than 20
        ra = (ch.get("L") or {}).get("readAt") or (ch.get("R") or {}).get("readAt") or {}
        lo, hi = _hz(ra.get("20") or 20.0), _hz(ra.get("20000") or 20000.0)
        both(f"Phase at {lo}", "phase20", 1, "°"); both(f"Phase at {hi}", "phase20k", 1, "°"); both(f"Group delay at {lo}", "gd20us", 0, "µs")
        both(f"Phase delay at {hi}", "pd20kUs", 2, "µs")
        if any((ch.get(c) or {}).get("fittedDelayFrames") is not None for c in "LR"):
            # what the sweep found from the outputs to the inputs; the analyzer's own part of it, which is what the phase has taken out; the rest
            rows.append(["Round-trip delay"] + [_fmt(None if (ch.get(c) or {}).get("fittedDelayFrames") is None else ch[c]["fittedDelayFrames"] / r["fs"] * 1000, 4, "ms") for c in "LR"])
            both("  the analyzer's own, taken out of the phase", "delayMs", 4, "ms")
            both("  the device adds", "extraDelayUs", 1, "µs")
        else:
            both("Delay taken out of the phase (the analyzer's own)", "delayMs", 4, "ms")

        def corner(c, key, label):
            k = ((ch.get(c) or {}).get("corners") or {}).get(key)
            if not k or k.get("hz") is None:
                return "—"
            if not k["beyond"]:
                _keep(rows, label, c, k["hz"])
            return ("beyond " if k["beyond"] else "") + _sig3(k["hz"], "Hz")
        for key, label in (("lo3", "Lower −3 dB cutoff"), ("hi3", "Upper −3 dB cutoff"), ("lo1", "Lower ±1 dB point"), ("hi1", "Upper ±1 dB point")):
            rows.append([label] + [corner(c, key, label) for c in "LR"])
        if any((ch.get(c) or {}).get("cohMean") is not None for c in "LR"):
            both("Coherence, mean " + W.hz_span(r.get("flatSpan")), "cohMean", 3, ""); both("  lowest", "cohMin", 3, ""); both("  at", "cohMinAt", 1, "Hz")
        lp = {c: v for c, v in (r.get("loop") or {}).items() if c in played}
        if lp:
            rel = any(v.get("label") != c for c, v in lp.items())

            def lv(label, fn, dp, unit):
                out = []
                for c in "LR":
                    v = lp.get(c)
                    try:
                        x = fn(v) if v else None
                    except (KeyError, TypeError):
                        x = None
                    _keep(rows, label, c, x)
                    out.append(_cell(x, dp, unit) if x is not None else "—")
                rows.append([label] + out)
            tag = " (L over R)" if rel else ""
            lv("Loop gain at 1 kHz" + tag, lambda v: v["loop1k"], 2, "dB")
            lv("  feedback at 1 kHz", lambda v: v["feedback1k"], 2, "dB")
            if any(v.get("inversionFrom") for v in lp.values()):      # (a run saved before it was given says nothing of it)
                rows.append(["  loop measured as"] + [W.loop_read_as(lp[c]) if lp.get(c) else "—" for c in "LR"])
            if any(v.get("assumed") for v in lp.values()):
                rows.append(["  assumptions and limits"] + [W.loop_assumed_said(lp.get(c)) or "—" for c in "LR"])

            def why(fn):
                """The cause beside each dash of the row just added: fn(the channel's loop) in words, "" for none."""
                for i, c in enumerate("LR", 1):
                    t = fn(lp[c]) if lp.get(c) and rows[-1][i] == "—" else ""
                    if t:
                        rows[-1][i] = f"— ({t})"
            for k, word, ph in (("hf", "above", "−180°"), ("lf", "below", "+180°")):
                lv(f"Loop crossover {word} the band", lambda v: v[k]["crossHz"], 1, "Hz")
                for i, c in enumerate("LR", 1):
                    n = ((lp.get(c) or {}).get(k) or {}).get("crossings") or 1
                    if n > 1:
                        rows[-1][i] += f" (the smallest phase margin of {n} crossovers)"
                lv("  phase margin", lambda v: v[k]["pm"], 1, "°")
                why(lambda v: W.loop_withheld(v, v[k], "pm"))
                most = {c: ((lp.get(c) or {}).get(k) or {}).get("pmAtMost") for c in "LR"}
                if any(v is not None for v in most.values()):
                    # (at most that: a limit it already fails is failed, any other isn't judged; written rounded up)
                    row = rows.pop()
                    for i, c in enumerate("LR", 1):
                        if most[c] is not None:
                            _keep_partial(rows, c, None, most[c], "the sweep ends above 0 dB, so the last crossover wasn't swept")
                            row[i] = (_fmt(_outward(most[c], 1, True), 1, "°") + " or less (the sweep ends above 0 dB)" if W.loop_at_most(most[c])
                                      else f"— ({W.LOOP_BEYOND})")      # (a bound that says nothing is no figure)
                    rows.append(row)
                lv(f"Loop phase {ph} {word} the band", lambda v: v[k]["gmHz"], 1, "Hz")
                lv("  gain margin", lambda v: v[k]["gm"], 1, "dB")
                for i, c in enumerate("LR", 1):
                    x = ((lp.get(c) or {}).get(k) or {}).get("gm")
                    if x is not None and x < 0 and lp[c].get("inversionFrom"):
                        rows[-1][i] += " (would oscillate: the gain must fall by this much)"
                    elif x is not None and W.loop_fall_unknown(lp[c][k]):
                        rows[-1][i] += f" (may oscillate if the gain falls: {W.loop_fall_unknown(lp[c][k])})"
                why(lambda v: W.loop_gm_withheld(v, v[k], ph))
                if any((v.get(k) or {}).get("gmFall") is not None for v in lp.values()):
                    lv("  maximum gain drop", lambda v: v[k].get("gmFall"), 1, "dB")
                    lv("  at", lambda v: v[k].get("gmFallHz"), 1, "Hz")
            lv("Modulus margin", lambda v: v["closest"]["dist"], 3, "")
            why(lambda v: W.loop_withheld(v, v.get("closest")))
            lv("  at", lambda v: v["closest"]["hz"], 1, "Hz")
        if any("sweepThd1k" in (ch.get(c) or {}) for c in "LR"):
            def swept(c):
                """The sweep's THD at 1 kHz, or the floor it was under: too small for this sweep to read."""
                x = ch.get(c) or {}
                if x.get("sweepThd1k") is not None:
                    b = x.get("sweepThdBound1k")
                    return _fmt(x["sweepThd1k"], 1, "dB") + (f" (up to {_fmt(b, 1, 'dB')} with the harmonics unseen)" if b is not None and b - x["sweepThd1k"] >= 1 else "")
                if x.get("sweepFloor1k") is None:
                    return _fmt(None, 1, "dB")
                return "< " + _fmt(x["sweepFloor1k"], 1, "dB") + ", H2 to H5 all below the sweep's noise (a bound)"
            rows.append(["THD at 1 kHz, from the sweep"] + [swept(c) for c in "LR"])
        if any((ch.get(c) or {}).get("sweepThd1k") is not None for c in "LR"):
            both("  H2", "sweepH2_1k", 1, "dB"); both("  H3", "sweepH3_1k", 1, "dB")
        if any((ch.get(c) or {}).get("sweepThdMax") for c in "LR"):
            rows.append(["Worst THD from the sweep"] + [(_fmt(w.get("db"), 1, "dB") + " at " + (_hz(w["hz"]) if w.get("hz") is not None else "—")) if w else _fmt(None, 1, "dB")
                                                         for w in ((ch.get(c) or {}).get("sweepThdMax") for c in "LR")])
        if r.get("stepRiseFloorUs") is not None:
            if any((ch.get(c) or {}).get("stepRiseUs") is not None for c in "LR"):
                both("Step response, rise 10-90 %", "stepRiseUs", 2, "µs")
                rows.append(["  a flat device's, here"] + [_fmt(r["stepRiseFloorUs"] if ch.get(c) else None, 2, "µs") for c in "LR"])
                both("Step response, overshoot", "stepOvershootPct", 2, "%")
                if r.get("stepOvershootFloorPct") is not None:
                    rows.append(["  a flat device's, here"] + [_fmt(r["stepOvershootFloorPct"] if ch.get(c) else None, 2, "%") for c in "LR"])
                both("  the step's sag by 1-3 ms (a low corner)", "stepSagPct", 2, "%")
                if any((ch.get(c) or {}).get("ringKhz") is not None for c in "LR"):
                    both("Ringing", "ringKhz", 2, "kHz")
            else:
                why = "no settled step: the response is far from flat"
                rows.append(["Step response"] + [why if ch.get(c) else _fmt(None) for c in "LR"])
    elif m == "tvf":
        both("Worst THD+N", "worstThdn", 1, "dB"); both("  at", "worstAt", 1, "Hz"); both("Best THD+N", "bestThdn", 1, "dB")
        both("  at", "bestAt", 1, "Hz")
        if any((ch.get(c) or {}).get("bestBlind") for c in "LR"):
            # every step's harmonics above the band: the best is the noise alone, as the tile says
            rows.append(["  what it reads"] + ["noise only: its harmonics are above the band" if (ch.get(c) or {}).get("bestBlind") else _fmt(None) for c in "LR"])
        both("Worst THD, normalised", "worstThdNorm", 1, "dB"); both("  at", "worstThdNormAt", 1, "Hz")
        if any((st.get(c) or {}).get("hMains") for st in r.get("steps") or [] for c in "LR"):
            # a harmonic on a mains multiple where hum was read is left out of the normalised THD: each step named
            from .engine import _on_mains_words
            rows.append(["  left out: hum on the mains"] + [_on_mains_words(r["steps"], c, "hMains") or "none" if ch.get(c) else _fmt(None) for c in "LR"])
        if any((ch.get(c) or {}).get("worstThdNormStep") is not None for c in "LR"):
            # the graph's steps are each gated alone: where one stands over the reading, it is named, so the two agree
            rows.append(["  highest step, gated alone"] + [
                (_fmt(x["worstThdNormStep"], 1, "dB") + " at " + _hz(x["worstThdNormStepAt"])) if x.get("worstThdNormStep") is not None
                else _fmt(None) for c in "LR" for x in [ch.get(c) or {}]])
        if r.get("outside"):                      # no generator: the response against a reference tone, and no phase
            ref = (r["outside"].get("ref") or {}).get("hz")
            both("Response, lowest" + (f" (against {_hz(ref)})" if ref else ""), "gainMin", 3, "dB"); both("Response, highest", "gainMax", 3, "dB")
            rows.append(["Tones heard", str(len(r.get("steps") or [])), ""])
            _keep(rows, "  in", "L", r["outside"].get("heardS"))
            rows.append(["  in", f"{W.sig(r['outside'].get('heardS', 0))} s", ""])
        else:
            both("Gain, lowest", "gainMin", 3, "dB"); both("Gain, highest", "gainMax", 3, "dB")
            both("Phase, first step", "phaseFirst", 1, "°"); both("Phase, last step", "phaseLast", 1, "°")
    elif m == "imp":
        Z = (ch.get("Z") or {})
        one = lambda label, v: rows.append([label, v, ""])            # noqa: E731
        one("|Z| at 1 kHz", _sig(Z.get("z1k"), "Ω")); one("  phase", _fmt(Z.get("phase1k"), 1, "°"))
        a = Z.get("at1k") or {}
        one("  as R", _sig(a.get("r"), "Ω", a.get("rFigures") or 4))    # to the figures it holds: a capacitor's R is noise
        if a.get("lH") or a.get("cF"):                                # to the figures the reading holds, its prefix after rounding
            one("  and L" if a.get("lH") else "  and C", W.si(a["lH"], "H") if a.get("lH") else W.si(a["cF"], "F"))
        else:                                                         # a reactance within its own noise is named neither
            one("  and L or C", f"none measurable (|X| < {W.ohms(a['xBoundOhm'])})" if a.get("xBoundOhm") else
                f"not read ({a['xWhy']})" if a.get("xWhy") else "—")
        one("Lowest |Z|", _sig((Z.get("min") or {}).get("ohm"), "Ω") + " at " + _hz((Z.get("min") or {}).get("hz")))
        one("Highest |Z|", _sig((Z.get("max") or {}).get("ohm"), "Ω") + " at " + _hz((Z.get("max") or {}).get("hz")))
        one("|Z| at 20 Hz", _sig(Z.get("z20"), "Ω")); one("|Z| at 20 kHz", _sig(Z.get("z20k"), "Ω"))
        one("Series resistor", _fmt(r.get("rs"), 1, "Ω"))
    elif m == "pop":
        def pk(c, key, unit="V", dp=4, scale=1.0):
            x = (ch.get(c) or {})
            if not x.get("found") and key != "quietDbv" and not ("found" in x and x["found"] is None):    # (None: not judged)
                return "none"
            v = x.get(key)
            return _fmt(None if v is None else v * scale, dp, unit)
        rows.append(["Pop, largest peak", pk("L", "peakV"), pk("R", "peakV")])
        rows.append(["  between the samples", pk("L", "truePeakV"), pk("R", "truePeakV")])
        rows.append(["  A-weighted, 20 Hz–20 kHz", _fmt((ch.get("L") or {}).get("peakADbv"), 1, "dBV"), _fmt((ch.get("R") or {}).get("peakADbv"), 1, "dBV")])
        rows.append(["  at", pk("L", "atS", "s", 3), pk("R", "atS", "s", 3)])
        rows.append(["  transient duration", pk("L", "widthMs", "ms", 2), pk("R", "widthMs", "ms", 2)])
        if r.get("loadOhms"):
            rows.append([f"  energy into a resistor of {W.ohms(r['loadOhms'])} (the nominal load)", pk("L", "energyJ", "mJ", 4, 1000.0), pk("R", "energyJ", "mJ", 4, 1000.0)])
        rows.append(["Quietest quarter second", pk("L", "quietDbv", "dBV", 1), pk("R", "quietDbv", "dBV", 1)])
        if any((ch.get(c) or {}).get("restV") is not None for c in "LR"):
            rows.append(["  the analyzer's resting level there, taken off"] + [_fmt(None if (ch.get(c) or {}).get("restV") is None else ch[c]["restV"] * 1000, 3, "mV") for c in "LR"])
        rows.append(["Listened for", f"{W.sig(r.get('duration'))} s", ""])
        rows.append(["  on the input range", f"+{r.get('inputRange')} dBV", ""])
    elif m == "wf":
        from .flutter import pct_text

        def wp(label, key):
            rows.append([label] + [(pct_text((ch.get(c) or {}).get(key)) + " %") if (ch.get(c) or {}).get(key) is not None else "—" for c in "LR"])
        wp(f"W&F, quoted as {r.get('standard')} ({r.get('how')})", "reading")
        from .flutter import FLUTTER, PEAK_WORDS, PEAKS
        # the peak statistic and the flutter band in use (wf.peak, wf.split), not the defaults'
        pw = r.get("peakHow") or PEAK_WORDS[PEAKS.get(r.get("peak"), "p95")]
        fb = r.get("flutterBand") or FLUTTER
        wp(f"Weighted, {pw}", "weightedPeak"); wp("Weighted, RMS", "weightedRms"); wp("Weighted, average (NAB)", "weightedAvg")
        wp(f"Unweighted, {pw}", "unweightedPeak"); wp("Unweighted, RMS", "unweightedRms")
        wp("Wow, 0.5 to 6 Hz, RMS", "wowRms"); wp(f"Flutter, {fb[0]:g} to {fb[1]:g} Hz, RMS", "flutterRms")
        wp("Drift, 0.05 to 0.5 Hz, RMS", "driftRms")
        both("Speed error", "speedErrorPct", 3, "%"); both("Measured carrier frequency", "carrierHz", 2, "Hz"); both("  its level", "level", 1, "dBV")
        for k in range(2):
            def line(c, k=k):
                L = (ch.get(c) or {}).get("lines") or []
                return f"{pct_text(L[k]['pct'])} % at {L[k]['hz']:.3g} Hz" if len(L) > k else ("none above the rest" if k == 0 and ch.get(c) else "—")
            rows.append(["Strongest line" if k == 0 else "  next", line("L"), line("R")])
        rows.append(["Listened for", _fmt((ch.get("L") or ch.get("R") or {}).get("seconds"), 1, "s"), ""])
        rows.append(["  on the input range", f"+{r.get('inputRange')} dBV" if r.get("inputRange") else "0 dBV", ""])
    elif m == "cmrr":
        def hummed(c, hz):
            # a tone given as a bound because the input's hum was in its reading (the graph's hum and mainsOther lists,
            # as the window looks at them): a run stored before the marks carried 'hum' is read the same way
            gc = (r.get("graph") or {}).get(c) or {}
            return hz is not None and any(abs(float(h) - float(hz)) < 0.01 for h in (gc.get("hum") or []) + (gc.get("mainsOther") or []))

        def cm(c, key):
            x = (ch.get(c) or {}).get(key)
            if not x:
                return "—"
            if x.get("db") is not None:
                return _fmt(x.get("db"), x.get("dp", 1), "dB")
            if x.get("hum") or any(hummed(c, t) for t in x.get("tones") or []):
                # a tone beside the mark read the input's hum, so is a bound
                return "more than " + _fmt(_outward(x.get("floor"), 0, False), 0, "dB") + " (a bound: the hum at a tone beside it)"
            if x.get("mixed"):
                return "more than " + _fmt(_outward(x.get("floor"), 0, False), 0, "dB") + " " + MIXED
            return "more than " + _fmt(_outward(x.get("floor"), 0, False) if key != "worst" else None, 0, "dB")
        # a rejection to the places it carries (whole dB near the floor); every bound in whole dB, rounded down
        rows.append(["CMRR, lowest"] + [(lambda x: "—" if x is None else "more than " + _fmt(_outward(x.get("floorWorst"), 0, False), 0, "dB") if not x.get("worst") else
                                         ("more than " + _fmt(_outward(x["worst"]["db"], 0, False), 0, "dB") + " (near the floor: "
                                          + (f"the lowest of {x['worst'].get('counted')} readings, each" if (x["worst"].get("counted") or 1) > 1 else "one reading,")
                                          + " within about ±2 dB)") if x["worst"].get("nearFloor") else
                                         # no one reading stands clear of the rest (Crosstalk's rule): a bound at no one tone
                                         ("more than " + _fmt(_outward(x["worst"]["db"], 0, False), 0, "dB") + " (no one tone stands clear: the lowest of "
                                          + f"{x['worst'].get('counted')} readings, each within about ±{float(x['worst'].get('spread') or 0):.1f} dB)") if x["worst"].get("noneClear") else
                                         ("more than " + _fmt(_outward(x["worst"]["db"], 0, False), 0, "dB") + " at " + _hz3(x["worst"]["hz"]) + " (a bound)") if x["worst"].get("bound")
                                         else (_fmt(x["worst"]["db"], x["worst"].get("dp", 1), "dB") + " at " + _hz3(x["worst"]["hz"])))(ch.get(c)) for c in "LR"])
        for key, label in (("at50", "At 50 Hz"), ("at60", "At 60 Hz"), ("at1k", "At 1 kHz"), ("at10k", "At 10 kHz"), ("at20k", "At 20 kHz")):
            if any((ch.get(c) or {}).get(key) for c in "LR"):
                rows.append([label, cm("L", key), cm("R", key)])
        # which figure this is: the IEC 10 ohm imbalance reads some 20 dB under the balanced source on the same input
        rows.append(["Method", str(r.get("method") or "Balanced source"), ""])
    elif m == "trend" and r.get("hand"):
        h = r["hand"]
        rows.append(["Readings by hand", str(r.get("points")), ""])
        rows.append(["  against", h["what"][0].lower() + h["what"][1:], ""])
        bal = r.get("balance")
        if bal:
            _keep(rows, "Balance, R−L, at most", "L", bal["worst"])
            rows.append(["Balance, R−L, at most", _fmt(bal["worst"], 3, "dB"), ""])
            rows.append(["  at", str(bal["at"]), ""])
        tone = r.get("signal") == "Tone"
        for row in h["rows"]:
            rows.append([f"Reading at {row['label']}"] + [
                _fmt(row[c]["level"], 3, "dBV") + (f" · THD+N {_fmt(row[c]['thdn'], 1, 'dB')}" if tone and row[c]["thdn"] is not None else "") for c in "LR"])
            rows.append([f"  balance at {row['label']}", _fmt(row["balance"], 3, "dB"), ""])
    elif m == "trend":
        rows.append(["Readings", str(r.get("points")), ""])
        _keep(rows, "  over", "L", r.get("duration"))
        rows.append(["  over", f"{W.sig(r['duration'])} s" if r.get("duration") is not None else "—", ""])
        if r.get("balance"):
            rows.append(["Balance, R−L, first", _fmt(r["balance"]["first"], 3, "dB"), ""])
            rows.append(["Balance, R−L, last", _fmt(r["balance"]["last"], 3, "dB"), ""])
        for key, label, dp, unit, scale in (("level", "RMS level", 3, "dBV", 1), ("thdn", "THD+N", 1, "dB", 1), ("thd", "THD", 1, "dB", 1),
                                            ("hz", "Frequency", 3, "Hz", 1), ("dc", "DC", 3, "mV", 1000)):
            if not any((ch.get(c) or {}).get(key) for c in "LR"):
                continue
            for stat, what in (("first", "first"), ("last", "last"), ("min", "lowest"), ("max", "highest"), ("span", "span"), ("step", "largest jump")):
                def v(c):
                    x = ((ch.get(c) or {}).get(key) or {}).get(stat)
                    return _fmt(None if x is None else x * scale, dp, unit if stat not in ("span", "step") or unit != "dBV" else "dB")
                # (the level's span is the card's RMS level, highest less lowest: one figure, one name)
                rows.append(["DC span" if key == "dc" and stat == "span" else f"{label}, {'highest less lowest' if key == 'level' and stat == 'span' else what}", v("L"), v("R")])
            if key == "thd":                        # the readings with nothing above the floor, left out of the figures above
                rows.append(["THD, readings below the floor"] + [str(((ch.get(c) or {}).get(key) or {}).get("belowFloor", 0))
                                                                 if (ch.get(c) or {}).get(key) else "—" for c in "LR"])
    elif m == "maxout":
        tgt = f"{r['target']:g} % {r['metric']}"

        def pt(c, sub=None):
            x = ch.get(c) or {}
            return (x.get(sub) or {}) if sub else x

        def out(c, sub=None):
            x = pt(c, sub)
            if not x or x.get("dbv") is None:
                return "—"
            v = _sig3(x.get("watts"), "W") if r.get("loadOhms") else _sig3(x.get("volts"), "V")
            why = str(x.get("why", ""))
            # its bound: a search the gain's fall stopped, the maximum is at most that ("le"); one a limit stopped, more
            # than that ("ge"); one over the target at every level found none ("none")
            bound = x.get("bound") or ("eq" if x.get("reached") else "le" if why in ("compression", "THD floor") else
                                       "none" if why.startswith("over") else "ge")
            if bound == "none":
                return "over the target at every level"
            return {"eq": "", "le": "at most ", "ge": "more than "}.get(bound, "more than ") + v
        rows.append([f"Maximum output at {tgt}, {_hz(r['freq'])}" + (f", into {W.ohms(r['loadOhms'])}" if r.get("loadOhms") else ""), out("L"), out("R")])
        both("  as a level", "dbv", 1, "dBV"); both("DUT input sensitivity", "genDbv", 1, "dBV"); both("Gain there", "gain", 2, "dB")
        # a rating into another load than the one connected: the comparison is of its voltage, named
        against = f"  re rated output's voltage ({r['ratedVoltsText']})" if r.get("ratedByVolts") and r.get("ratedVoltsText") else "  re rated output"
        if any(pt(c).get("againstRatedDb") is not None for c in "LR"):
            both(against, "againstRatedDb", 2, "dB")
        if r.get("burst"):
            b = r["burst"]
            rows.append([f"Burst output ({b['cyclesOn']} cycles" + (f" at {_hz(b['hz'])}" if b.get("hz") else "") + (f" after {b['cyclesBefore']} at −{b['downDb']:g} dB)" if b.get("cyclesBefore") else
                                                                    ", one an acquisition)"), out("L", "burst"), out("R", "burst")])
            rows.append(["Dynamic headroom"] + [_fmt(pt(c, "burst").get("headroomDb"), 2, "dB") for c in "LR"])
            if any(pt(c, "burst").get("headroomRatedDb") is not None for c in "LR"):
                rows.append([against] + [_fmt(pt(c, "burst").get("headroomRatedDb"), 2, "dB") for c in "LR"])
        if r.get("mode") == "Across frequency":
            def bw(c, k, which="bandwidth"):
                # an edge by what is known of it: beyond the sweep; unknown beyond where a limit (or a point only at most
                # a figure, not 3 dB under) ended the walk; at most that far out where it was read off a point only at
                # most a figure (the low edge then at least that frequency, the high at most)
                b = pt(c).get(which) or {}
                if b.get("underAtRef"):
                    ref = pt(c).get("refHz") or pt(c).get("hz")
                    return f"already {b['refDbv'] - b['atRefDbv']:.1f} dB under at " + (_hz(ref) if ref else "the reference")
                e = b.get(k) or {}
                if not e:
                    return "—"
                lead = ("unknown beyond " if e.get("unknown") else "beyond " if e.get("beyond") else
                        ("at least " if k == "lo" else "at most ") if e.get("atMost") else "")
                return lead + _hz(e["hz"])
            rows.append(["Half power, low"] + [bw(c, "lo") for c in "LR"])
            rows.append(["Half power, high"] + [bw(c, "hi") for c in "LR"])
            if any(pt(c).get("ratedBandwidth") for c in "LR"):
                def rbw(c, k):
                    return bw(c, k, "ratedBandwidth")
                rows.append([(f"Power bandwidth (3 dB under the rated output's voltage, {r['ratedVoltsText']}), low"
                              if r.get("ratedByVolts") and r.get("ratedVoltsText") else "Power bandwidth (half the rated power), low")]
                            + [rbw(c, "lo") for c in "LR"])
                rows.append(["Power bandwidth, high"] + [rbw(c, "hi") for c in "LR"])
            for p in r.get("points") or []:
                # the frequency played (bin-centred), as the half-power rows and the tiles give it; asked, in a run kept before
                rows.append([f"  at {_hz(p.get('played') or p['f'])}"] + [(lambda x: "—" if not x or x.get("dbv") is None else
                                                      (_sig3(x.get("watts"), "W") if r.get("loadOhms") else _sig3(x.get("volts"), "V"))
                                                      + ("" if x.get("reached") else " (at most)" if x.get("why") in ("compression", "THD floor") else " (not reached)"))(p.get(c)) for c in "LR"])
    elif m == "xtalk":
        D = r.get("directions") or {}

        def x(d, key):
            v = (D.get(d) or {}).get(key) or {}
            if not v and key == "worst" and (D.get(d) or {}).get("boundMax") is not None:
                # nothing counted anywhere: below the highest bound, as the summary says
                return "< " + _fmt(_outward(D[d]["boundMax"], 0, True), 0, "dB") + ", below noise floor (a bound)"
            if not v:
                return "—"
            # a reading to the places it carries (whole dB near its floor); every bound in whole dB, rounded up
            if v.get("db") is not None and (v.get("noneClear") or v.get("nearFloor")):
                # the largest of readings none of which stands clear of the rest: a bound at its upper edge
                # (xtalk.analyse), no one tone
                from . import xtalk as XT
                return "< " + _fmt(_outward(v["db"], 0, True), 0, "dB") + " (" + XT.none_clear_words(v) + ")"
            if v.get("db") is not None and v.get("bound"):
                return "< " + _fmt(_outward(v["db"], 0, True), 0, "dB") + " (a bound: nothing counted stands over it)"
            if v.get("db") is not None:
                return _fmt(v["db"], v.get("dp", 1), "dB")
            # a top tone the input's hum was in, in a run stored before the marks carried 'hum': the direction's hum and
            # mainsOther lists say so, as the window's top tile reads them
            Dd = D.get(d) or {}
            if v.get("hum") or (key in ("atHi", "at20k") and v.get("hz") is not None
                                and any(abs(float(h) - float(v["hz"])) < 0.01 for h in (Dd.get("hum") or []) + (Dd.get("mainsOther") or []))):
                # a tone beside the mark read the input's hum, so is a bound
                return "< " + _fmt(_outward(v.get("floor"), 0, True), 0, "dB") + " (a bound: the hum at a tone beside it)"
            if v.get("mixed"):
                return "< " + _fmt(_outward(v.get("floor"), 0, True), 0, "dB") + " " + MIXED
            return "< " + _fmt(_outward(v.get("floor"), 0, True), 0, "dB") + ", below noise floor (a bound)"
        ends = r.get("ends")
        # the top: the series' last tone, named for what it was (16 kHz for ISO's 2/3 octaves), else 20 kHz as read
        top = ("atHi", "At " + _hz(ends["hi"])) if ends and ends.get("hi") else ("at20k", "At 20 kHz")
        def raw(d, key):
            # (0.52.0, G3) the figure behind each cell, unrounded: a reading's dB, a bound's own level (the cell rounds
            # it up to whole dB), so a limit grades the figure, never a whole-dB rounding with half a step more on it
            v = (D.get(d) or {}).get(key) or {}
            if not v:
                return (D.get(d) or {}).get("boundMax") if key == "worst" else None
            return v.get("db") if v.get("db") is not None else v.get("floor")
        for key, label in (("worst", "Worst"), ("at1k", "At 1 kHz"), ("at10k", "At 10 kHz"), top):
            for c, d in (("L", "LR"), ("R", "RL")):
                _keep(rows, label + ", L→R / R→L", c, raw(d, key))
            rows.append([label + ", L→R / R→L", x("LR", key), x("RL", key)])
        def worst_at(d):
            w = (D.get(d) or {}).get("worst") or {}
            # where no one reading stands clear, the largest reading's tone is only where the noise added: none is named
            return None if (w.get("noneClear") or w.get("nearFloor")) else w.get("hz")
        for c, d in (("L", "LR"), ("R", "RL")):
            _keep(rows, "  worst at", c, worst_at(d))
        rows.append(["  worst at"] + [("near the floor, no one tone" if ((D.get(d) or {}).get("worst") or {}).get("nearFloor")
                                       else "no one tone stands clear" if ((D.get(d) or {}).get("worst") or {}).get("noneClear")
                                       else _cell(worst_at(d), 0, "Hz")) for d in ("LR", "RL")])
    elif m == "imd":
        def worst_imd():
            # the worst read, and beside it the most the steps can be (worstMax: products under the noise at their
            # gates, a step below the noise at its bound) where that stands 0.5 dB or more over it
            cells = []
            for c in "LR":
                x = ch.get(c) or {}
                v, top = x.get("worst"), x.get("worstMax") if x.get("worstMax") is not None else x.get("unseenBound")
                _keep(rows, "Worst IMD", c, v)
                if x.get("notGivenSteps"):
                    # Multitone: TD+N not given at some steps: the worst isn't known, only at least the worst given
                    if isinstance(x.get("worstSeen"), (int, float)) and math.isfinite(x["worstSeen"]):
                        rows.raw_least[("Worst IMD", c)] = float(x["worstSeen"])
                    cells.append(_not_given_sweep(x))
                    continue
                if v is not None and x.get("worstAtMost"):
                    # NPR: a hum line fills the worst step's notch: at most that (a bound, graded only where it settles)
                    cells.append("< " + _fmt(_outward(v, 1, True), 1, "dB") + ", " + _npr_line_words(r, c))
                    gap = _steps_unread(r, x, c)
                    if gap:                            # (N7) and a measured step gave no reading: as below
                        _keep_partial(rows, c, x.get("worstSeen"), None, gap)
                    continue
                gap = _steps_unread(r, x, c)
                if gap:
                    # (N7) a measured step gave no reading: at least the largest figure read, judged only where that fails
                    _keep_partial(rows, c, x.get("worstSeen") if x.get("worstAtMost") else v, None, gap)
                elif v is not None and top is not None and top > v:
                    # (0.52.0, N7) graded by the whole range, as Three-tone's totals (G2), however narrow: the cell gives it
                    # where it reaches 0.5 dB, the rule grades it always
                    _keep_range(rows, c, v, top)
                elif v is None and top is not None:
                    _keep(rows, "Worst IMD", c, top)   # (0.52.0) the bound graded unrounded
                cells.append(_fmt(v, 1, "dB") + (f" (< {_fmt(_outward(top, 1, True), 1, 'dB')} with what is under the noise)" if top is not None and top - v >= 0.5 else "")
                             if v is not None else ("< " + _fmt(_outward(top, 1, True), 1, "dB") + ", below noise floor") if top is not None else "—")
            rows.append(["Worst IMD"] + cells)

        def best_imd():
            # a figure only where every step read one with nothing that matters under the noise; else under bestUnder
            cells = []
            for c in "LR":
                x = ch.get(c) or {}
                _keep(rows, "Best IMD", c, x.get("best") if x.get("best") is not None else x.get("bestUnder"))
                gap = None if x.get("notGivenSteps") else _steps_unread(r, x, c)
                if gap:                                # (N7) at most what the steps read give, judged only where that fails
                    _keep_partial(rows, c, None, x.get("best") if x.get("best") is not None else x.get("bestUnder"), gap)
                if x.get("notGivenSteps"):
                    cells.append(_not_given_sweep(x, best=True))
                    continue
                cells.append(_fmt(x["best"], 1, "dB") if x.get("best") is not None else
                             ("< " + _fmt(_outward(x["bestUnder"], 1, True), 1, "dB") + (", " + _npr_line_words(r, c) if x.get("bestAtMost") else ", some products under the noise")) if x.get("bestUnder") is not None else "—")
            rows.append(["Best IMD"] + cells)
        if r.get("mode") == "Frequency":
            worst_imd(); both("  at", "worstAt", 0, "Hz"); best_imd()
        if r.get("mode") == "Sweep":
            worst_imd(); best_imd()
            def at1pct(c):
                # a point refined to 0.1 dB: one decimal; the two steps either side where no line joins them
                x, why = (ch.get(c) or {}).get("levelAt1pct"), (ch.get(c) or {}).get("levelAt1pctWhy")
                if not x:
                    if why == "notGiven":
                        return "— (not read: TD+N isn’t given at a step it may lie at)"
                    return "— (over 1 % from the first step)" if why == "over" else "—"
                if x.get("between"):
                    a, b = (e["dbv"] for e in x["between"])
                    dp = 1 if _fmt(a, 1) != _fmt(b, 1) else 2
                    return f"between {_fmt(a, dp)} and {_fmt(b, dp, 'dBV')}"
                return _fmt(x.get("dbv"), 1, "dBV")
            for c in "LR":
                # (0.52.0, G3) the level itself, or the two steps it lies between as a range: never its tenth of a dB
                x = (ch.get(c) or {}).get("levelAt1pct") or {}
                if x.get("between"):
                    a, b = (e.get("dbv") for e in x["between"])
                    if a is not None and b is not None:
                        _keep_range(rows, c, min(a, b), max(a, b))
                else:
                    _keep(rows, "Where IMD reaches 1 %", c, x.get("dbv"))
            rows.append(["Where IMD reaches 1 %"] + [at1pct(c) for c in "LR"])
        std = r.get("std")
        if std == "Multitone":
            both("TD+N" + (" at the last step" if r.get("mode") == "Sweep" else ""), "imd", 2, "dB")
            # (not given: the dash says why, never taken for below the noise)
            from . import imd as I
            for c in "LR":
                why = I.not_given_words((ch.get(c) or {}).get("imdNotGiven"))
                if why and rows[-1][1 + "LR".index(c)] == "—":
                    rows[-1][1 + "LR".index(c)] = f"— (not given: {why})"
            if r.get("tonesN"):
                # imd.mtDensity: the tones as played (a run from before the setting played three to an octave), the band
                # from the lowest tone to the highest
                band = f", {_hz(r['f1'])} to {_hz(r['f2'])}" if r.get("f1") is not None and r.get("f2") is not None else ""
                # (imd.mtCount: a number typed, spread on a log scale)
                how = "the number typed" if r.get("mtCount") else f"{r.get('mtDensity') or 3} to an octave"
                rows.append(["  tones played", f"{r['tonesN']}, {how}{band}", ""])
            if r.get("humInTdn") is not None:
                # imd.mtHum: the hum counted in TD+N, the noise and the SNR, or left out of them; both TD+N figures given
                rows.append(["  the hum in TD+N, the noise and the SNR", "counted" if r["humInTdn"] else "left out", ""])
                if any((ch.get(c) or {}).get("imdHum") is not None for c in "LR"):
                    both("  TD+N with the hum", "imdHum", 2, "dB"); both("  TD+N with the hum left out", "imdNoHum", 2, "dB")
            both("  Multitone TD", "td", 1, "dB")
            both("  even orders (the gaps on multiples of 4)", "even", 1, "dB"); both("  odd orders (the gaps between the tones)", "odd", 1, "dB")
            if any((ch.get(c) or {}).get("noise") is not None for c in "LR"):
                both("  noise, with the tones playing (the odd bins)", "noise", 1, "dB"); both("    as a level", "noiseDbv", 1, "dBV")
            # distortion against frequency: the stretches against the tones' total, or each tone's band against the tone
            # (imd.mtRef "Each tone", as the graph shows it)
            per = (g or {}).get("mtRef") == "Each tone" and any((ch.get(c) or {}).get("bands") for c in "LR")
            key = "bands" if per else "segments"

            def worst(c, k="td"):
                s = [x for x in ((ch.get(c) or {}).get(key) or []) if x.get(k) is not None]
                if not s:
                    return "—" if not (ch.get(c) or {}).get(key) else ("below the noise in every " + ("band" if per else "stretch"))
                w = max(s, key=lambda x: x[k])
                return _fmt(w[k], 1, "dB") + ", " + (_hz(w["hz"]) + " (" + _hz(w["lo"]) + " to " + _hz(w["hi"]) + ")" if per else _hz(w["lo"]) + " to " + _hz(w["hi"]))
            if per:
                rows.append(["  products, the worst band against the tone in it", worst("L"), worst("R")])
                rows.append(["  all but the tones, the worst band against the tone in it", worst("L", "tdn"), worst("R", "tdn")])
            elif any((ch.get(c) or {}).get("segments") for c in "LR"):
                rows.append(["  products, the worst stretch between two tones", worst("L"), worst("R")])
            if any((ch.get(c) or {}).get("hum") is not None for c in "LR"):
                def hum(c):
                    h = (ch.get(c) or {}).get("hum")
                    if not h:
                        return "—"
                    if (ch.get(c) or {}).get("humLeft"):
                        return "— (a line couldn't be taken out)"
                    if h.get("unread"):
                        return "— (a line's level not known)"
                    if h.get("dbv") is None:
                        return "none above the noise"
                    # within this of the figure 19 times in 20, the fit's own uncertainty (the frequency and level go together)
                    return _fmt(h["dbv"], 1, "dBV") + (" ± " + _fmt(h["pm"], 1, "dB") if (h.get("pm") or 0) >= 0.1 else "")
                rows.append(["Hum, the mains' multiples (taken out of the gaps)", hum("L"), hum("R")])
            # (a typed number of tones: the tone nearest 1 kHz may lie far from it, 20.5 Hz of two tones: named as played)
            ref_hz = _mt_ref_hz(r) if r.get("mtCount") else None
            both("Response, lowest against " + (_hz(ref_hz) if ref_hz else "1 kHz"), "flatMin", 3, "dB"); both("Response, highest", "flatMax", 3, "dB")
            both("RMS level", "rms", 1, "dBV")
            if any((ch.get(c) or {}).get("snr") is not None for c in "LR"):
                both("SNR, the tones over the noise with nothing playing", "snr", 1, "dB"); both("  that noise", "noiseOff", 1, "dBV")
                if any((ch.get(c) or {}).get("humOff") is not None for c in "LR"):
                    both("  hum with nothing playing (" + ("counted in" if r.get("humInTdn") else "taken out of") + " that noise)", "humOff", 1, "dBV")
            if r.get("crosstalk"):
                def xt(d):
                    x = r["crosstalk"][d]
                    if x.get("noSignal"):
                        return "— (no signal on IN " + d[0] + ")"     # the driven input held none of the tones
                    if x.get("worst"):
                        if x["worst"].get("bound"):          # where the bound is set, not where the leak leads: it may lead elsewhere
                            return "< " + _fmt(_outward(x["worst"]["db"], 1, True), 1, "dB") + ", a bound set at " + _hz(x["worst"]["hz"]) + ": too near the noise to read closer"
                        return _fmt(x["worst"]["db"], 1, "dB") + " at " + _hz(x["worst"]["hz"])
                    return "< " + _fmt(_outward(x.get("floorWorst"), 0, True), 0, "dB") + ", below noise floor"
                rows.append(["Crosstalk at the tones, worst, L→R / R→L", xt("LR"), xt("RL")])
        elif std == "NPR":
            # a notch a hum line fills: its NPR is at least the figure ("> "), and the row says why; each figure to the
            # decimals its notch's bins allow (imd.npr_decimals: whole dB under 73 bins)
            from . import imd as I
            for c in "LR":
                _keep(rows, "NPR, worst notch", c, (ch.get(c) or {}).get("npr"))
            rows.append(["NPR, worst notch"] + [("> " if (ch.get(c) or {}).get("nprAtLeast") and (ch.get(c) or {}).get("npr") is not None else "")
                                                + _cell((ch.get(c) or {}).get("npr"), I.npr_worst_decimals(ch.get(c)), "dB") for c in "LR"])
            for i, nt in enumerate(((ch.get("L") or ch.get("R") or {}).get("notches")) or []):
                cells = [(((ch.get(c) or {}).get("notches") or [{}] * 3)[i] or {}) for c in "LR"]
                hummed = any(x.get("nprAtLeast") for x in cells)
                # (a line standing on its own, which may not be hum: lineAlone)
                alone = hummed and all(x.get("lineAlone") for x in cells if x.get("nprAtLeast"))
                rows.append([f"  notch at {_hz(nt['hz'])}" + ((" (a line in it)" if alone else " (a hum line in it)") if hummed else "")]
                            + [("> " if x.get("nprAtLeast") and x.get("npr") is not None else "") + _fmt(x.get("npr"), I.npr_decimals(x.get("bins")), "dB") for x in cells])
            # the notches a hum line was taken out of (in them or beside them), read without it
            outs = [[nt for nt in ((ch.get(c) or {}).get("notches") or []) if nt.get("humIn") and not nt.get("nprAtLeast")] for c in "LR"]
            if any(outs):
                rows.append(["  hum taken out of the notch at"] + [", ".join(_hz(nt["hz"]) for nt in o) if o else "—" for o in outs])
            both("RMS level", "rms", 1, "dBV")
        else:
            # a reading below the noise is "<" the bound it is under, as the tiles show it: the IMD under its bound, and
            # each order under its own (one "<" an order), never a bare dash
            def under(label, v, bound, dp, top=None, tot=None, span=None):
                rows_c = []
                for c in "LR":
                    x = ch.get(c) or {}
                    if top is not None and top(x):
                        # products under the noise can add 0.5 dB or more: the seen sum to the most they can make,
                        # kept as no single figure for rules (tot: where a total's own figures are, Three-tone's: a rule
                        # grades its upper end, unrounded, the most the products can make)
                        y = tot(x) if tot is not None else x
                        if tot is not None:
                            _keep(rows, label, c, y["imdMax"])
                        # (0.52.0) both ends kept: a limit grades the whole range, as Three-tone's totals (G2)
                        _keep_range(rows, c, v(x), y["imdMax"])
                        rows_c.append(f"{_fmt(v(x), dp)} to {_fmt(_outward(y['imdMax'], dp, True), dp, 'dB')} ({y['productsRead'] - y['productsSeen']} of {y['productsRead']} products under the noise)")
                        continue
                    if tot is not None and v(x) is None and bound(x) is not None:
                        # (Three-tone: under the noise, "<" its bound rounded up, and a rule grades the bound unrounded)
                        _keep(rows, label, c, bound(x))
                        rows_c.append("< " + _fmt(_outward(bound(x), 1, True), 1, "dB"))
                        continue
                    if v(x) is None and bound(x) is not None:
                        # (0.52.0) under the noise: below the level a product must pass to be seen, rounded up, and a
                        # rule grades that level unrounded, as Three-tone's totals (a run from before the bound was
                        # saved: its noise)
                        _keep(rows, label, c, bound(x))
                        rows_c.append("< " + _fmt(_outward(bound(x), 1, True), 1, "dB"))
                        continue
                    _keep(rows, label, c, v(x))
                    # (N7) a range under 0.5 dB is printed as its seen sum, and graded as the range it is all the same
                    lo_hi = span(x) if span is not None and v(x) is not None else None
                    if lo_hi is not None and lo_hi[1] is not None and lo_hi[0] is not None and lo_hi[1] > lo_hi[0]:
                        _keep_range(rows, c, lo_hi[0], lo_hi[1])
                    rows_c.append(_fmt(v(x), dp, "dB") if v(x) is not None else "—")
                rows.append([label] + rows_c)
            if std == "Three-tone" and r.get("mode") in ("Single", "Sweep"):
                # three tones: the total, each order's and the triple beats', each a reading of its own (a rule can hold
                # any of them), "<" its bound below the noise, a range where its products under the noise can add 0.5 dB;
                # a level sweep's at its last step, as a pair's IMD is (the worst and best above)
                last = " at the last step" if r.get("mode") == "Sweep" else ""
                for label, k in (("Three-tone IMD" + last, "imd"), ("Second-order IMD" + last, "d2"), ("Third-order IMD" + last, "d3"), ("Triple beat" + last, "beat")):
                    t = lambda x, k=k: (x.get("totals") or {}).get(k) or {}              # noqa: E731
                    under(label, lambda x, t=t: t(x).get("imd"), lambda x, t=t: t(x).get("bound"), 1,
                          lambda x, t=t: t(x).get("imd") is not None and t(x).get("imdMax") is not None and t(x).get("productsRead") is not None
                          and t(x).get("productsSeen") is not None and t(x)["imdMax"] - t(x)["imd"] >= 0.5, tot=t,
                          span=lambda x, t=t: (t(x).get("imd"), t(x).get("imdMax")))
                both("  the noise in the products' lobes", "floor", 1, "dB")
                if r.get("reference"):
                    rows.append(["  read against", str(r["reference"]), ""])
                if r.get("summing"):
                    rows.append(["  summed", str(r["summing"]), ""])
                for i, f in enumerate(((r.get("tones3") or {}).get("hz") or [r.get("f1"), r.get("f2"), r.get("f3")])[:3]):
                    both(f"{('Lower', 'Middle', 'Upper')[i]} tone, {_hz(f or 0)}", f"tone{i + 1}", 1, "dBV")
                three_done = True
            else:
                three_done = False
            # to 1 decimal: a product near its gate scatters by about 1.5 dB either way
            if not three_done:
                under("IMD" + (" at the last step" if r.get("mode") in ("Sweep", "Frequency") else ""), lambda x: x.get("imd"),
                      lambda x: x.get("bound") if x.get("bound") is not None else x.get("floor"), 1,
                      lambda x: x.get("imd") is not None and x.get("imdMax") is not None and x.get("productsRead") is not None
                      and x.get("productsSeen") is not None and x["imdMax"] - x["imd"] >= 0.5,
                      span=lambda x: (x.get("imd"), x.get("imdMax")))
                both("  the noise in the products' lobes", "floor", 1, "dB")
                both("  below this when nothing is seen (a bound)", "bound", 1, "dB")
                # every order read (the tile's Higher orders too); DIM's are its nine products, which the tile lists instead
                orders = sorted({int(o) for c in "LR" for o in ((ch.get(c) or {}).get("orders") or {})} | {2, 3}) if r.get("kind") != "DIM" else [2, 3]
                for o in orders:
                    key = f"d{o}"
                    under(key, lambda x, o=o, key=key: x.get(key) if o in (2, 3) else (x.get("orders") or {}).get(str(o)),
                          lambda x, o=o: (x.get("orderBounds") or {}).get(str(o)), 1)
                if any((ch.get(c) or {}).get("amfm") for c in "LR"):
                    def part(x, k):
                        # a part under the noise in its two bins is given as "<" its bound, not the noise as a figure
                        if x.get(k) is not None or x.get(k + "Bound") is None:
                            return _fmt(x.get(k), 1, "dB")
                        return "< " + _fmt(_outward(x[k + "Bound"], 1, True), 1, "dB") + ", below noise floor (a bound)"
                    for k, label in (("am", "  AM component"), ("fm", "  FM component")):
                        rows.append([label] + [part(((ch.get(c) or {}).get("amfm") or {}), k) for c in "LR"])
                if r.get("reference"):
                    rows.append(["  read against", str(r["reference"]), ""])
                if r.get("summing"):
                    rows.append(["  summed", str(r["summing"]), ""])
                # against frequency the levels are the last step's, its own pair (results f1, f2 are the pair as set)
                last_st = (r.get("steps") or [{}])[-1] if r.get("mode") == "Frequency" else {}
                at_last = ", at the last step" if last_st.get("f1") is not None and last_st.get("f2") is not None else ""
                tf1, tf2 = (last_st["f1"], last_st["f2"]) if at_last else (r.get("f1", 0), r.get("f2", 0))
                both(f"Tone 1, {_hz(tf1)}{at_last}", "tone1", 1, "dBV"); both(f"Tone 2, {_hz(tf2)}{at_last}", "tone2", 1, "dBV")
        # an input with none of the signal played on it (noSignal): its headline readings are dashes, and say why
        heads = ("IMD", "IMD at the last step", "TD+N", "TD+N at the last step", "NPR, worst notch", "Worst IMD", "Best IMD", "Three-tone IMD", "Three-tone IMD at the last step")
        for row in rows:
            if row[0] in heads and len(row) == 3:
                for i, c in enumerate("LR"):
                    x = ch.get(c) or {}
                    if (x.get("noSignal") or x.get("noSignalSteps")) and row[1 + i] == "—":
                        row[1 + i] = "— (no signal)"
        both("Level (equivalent sine)", "level", 1, "dBV")
        if r.get("loadOhms"):
            both("  as watts", "watts", "sig", "W")
    elif m == "wave":
        both("Peak-to-peak level", "vpp", "sig", "V"); both("Gain", "gainDb", 3, "dB")
        if any((ch.get(c) or {}).get("polarity") for c in "LR"):
            # from the fundamental's phase: the graph lines each trace up on its own rising edge and doesn't show it
            from .headline import inverted_words
            # from the fundamental alone, so an inversion and a delay of half a cycle read alike: said as the headline says it
            inv = inverted_words(r.get("freq"))
            words = {"same": "Normal", "inverted": inv[0].upper() + inv[1:], "unclear": "Unclear"}
            rows.append(["Polarity"] + [words.get((ch.get(c) or {}).get("polarity"), "—") for c in "LR"])
        st = r.get("stimulus") or {}
        if r.get("shape") == "Square":
            both("Rise time, 10-90 %", "riseUs", 2, "µs"); both("Fall time", "fallUs", 2, "µs")
            rows.append(["  the stimulus's own", _fmt(st.get("riseUs"), 2, "µs"), _fmt(st.get("riseUs"), 2, "µs")])
            both("Overshoot", "overshootPct", 2, "%"); both("Undershoot", "undershootPct", 2, "%")
            both("Ringing", "ringKhz", 2, "kHz")
            rows.append(["Settling time (1 %)"] + [(_fmt(x["settleUs"], 1, "µs") if x.get("settleUs") is not None else f"> {x['settleBeyondUs']:.0f} µs, not settled" if x.get("settleBeyondUs") else "—")
                                                for x in ((ch.get(c) or {}) for c in "LR")])
            both("Tilt", "tiltPct", 3, "%"); both("  a low corner near", "lfCornerHz", 2, "Hz"); both("Slew rate", "slewVus", 3, "V/µs")
            both("  rising", "slewRiseVus", 3, "V/µs"); both("  falling", "slewFallVus", 3, "V/µs")
        else:
            both("Linearity error", "linearityPct", 3, "%"); both("Ramp asymmetry", "symmetryPct", 2, "%")
            both("Flat at the peaks", "flatPct", 1, "%"); both("Slew rate", "slewVus", 4, "V/µs")
            both("  rising", "slewRiseVus", 4, "V/µs"); both("  falling", "slewFallVus", 4, "V/µs")
    elif m == "zout" and r.get("side") == "input":
        rows.append(["Input impedance, by a series resistor, each leg", W.ohms(r.get("rs")), ""])
        rows.append(["  in all", W.ohms(r.get("rsTotal")), ""])
        lo, hi = _ends(r)
        both(lo[1], lo[0], 0, "Ω"); both("|Z| at 1 kHz", "z1k", 0, "Ω"); both(hi[1], hi[0], 0, "Ω")
        both("Lowest |Z|", "worst", 0, "Ω"); both("  at", "worstAt", 0, "Hz")
        both("As a resistance", "rp", 0, "Ω"); both("  Parallel capacitance (Cp)", "cpPf", 0, "pF")
        both("Level change at 1 kHz, resistor in", "change1k", 3, "dB")
    elif m == "zout":
        lo, hi = _ends(r)
        both(lo[1], lo[0], 4, "Ω"); both("|Z| at 1 kHz", "z1k", 4, "Ω"); both(hi[1], hi[0], 4, "Ω")
        both("Largest |Z|", "worst", 4, "Ω"); both("  at", "worstAt", 0, "Hz")
        both(f"Damping factor at 1 kHz, against {r.get('nominal', 8):g} Ω", "df1k", "sig"); both("Lowest damping factor", "dfMin", "sig")
        both("Series R", "seriesR", 4, "Ω"); both("Series L", "seriesLuH", 1, "µH")
        both("Level change at 1 kHz, second load", "change1k", 3, "dB")
        if r.get("speaker"):
            rows.append([f"Into {r['speaker']['name']}, highest against {_hz(r['speaker'].get('refHz') or 1000.0)}"] + [
                "—" if not (ch.get(c) or {}).get("spk") else f"{ch[c]['spk']['max']:+.2f} dB at {_hz(ch[c]['spk']['maxAt'])}" for c in "LR"])
            rows.append(["  lowest"] + ["—" if not (ch.get(c) or {}).get("spk") else f"{ch[c]['spk']['min']:+.2f} dB at {_hz(ch[c]['spk']['minAt'])}" for c in "LR"])
            rows.append(["  from highest to lowest"] + [_fmt(((ch.get(c) or {}).get("spk") or {}).get("span"), 2, "dB") for c in "LR"])
        if any((ch.get(c) or {}).get("watts2") is not None for c in "LR"):
            both("Power into the second load, at most", "watts2", "sig", "W")
    elif m == "tvl" and d:
        u = d["unit"]
        for pct in ("1", "3", "10"):
            rows.append([f"Output at {pct} % THD+N"] + [_fmt(((ch.get(c) or {}).get("outAt") or {}).get(pct), 4, u)
                                                         + (" (over from the first step)" if ((ch.get(c) or {}).get("outAtWhy") or {}).get(pct) == "over" else "")
                                                         for c in "LR"])
        both("Largest output", "maxOut", 4, u); both(f"THD+N at 1 {u}", "thdnAtOne", 1, "dB")
        both("Worst THD+N, short of the stop" if r.get("stopReason") == "thdn" else "Worst THD+N, every step", "worstTopThdn", 1, "dB"); both("Gain, largest change", "gainDeparture", 2, "dB"); both("  the gain it is measured against", "gainRef", 3, "dB")
    if m == "tvl" and r.get("noiseMod"):
        nm = r["noiseMod"]
        rows.append(["Noise modulation, the band that moved most"] + [(f"{nm[c]['worst']['db']:.2f} dB at {_hz(nm[c]['worst']['hz'])}" if nm.get(c) and nm[c].get("worst") else "—") for c in "LR"])
        rows.append(["  what chance alone would move it (99 in 100 sweeps stay under)"] + [(f"{nm[c]['worst']['chanceDb']:.2f} dB" if nm.get(c) and nm[c].get("worst") else "—") for c in "LR"])
        rows.append(["  what chance allows the worst of the bands counted"] + [(f"{nm[c]['worst']['chanceWorstDb']:.2f} dB" if nm.get(c) and nm[c].get("worst") and nm[c]["worst"].get("chanceWorstDb") is not None else "—") for c in "LR"])
        rows.append(["  the worst band over that: the modulation that is more than chance"] + [(f"{nm[c]['worst']['excessDb']:+.2f} dB" if nm.get(c) and nm[c].get("worst") and nm[c]["worst"].get("excessDb") is not None else "—") for c in "LR"])
        if nm.get("rangesChanged"):
            # the analyzer's own floor stepped with the range, about 6 dB a range: the spread isn't the device's alone
            why = "the input range changed (" + ", ".join(f"{r:+d}" for r in nm.get("ranges") or []) + " dBV): the analyzer's floor moved with it"
            rows.append(["  why that isn't judged"] + [why if nm.get(c) and nm[c].get("worst") else "—" for c in "LR"])
        rows.append(["  bands counted from"] + [(_hz(nm[c]["from"]) if nm.get(c) and nm[c].get("from") else "—") for c in "LR"])
    if m == "tvl":
        from .dynamics import text as dyn_text
        rows.append(["Static curve"] + [dyn_text((ch.get(c) or {}).get("dynamics")) if ch.get(c) else "—" for c in "LR"])
    if m == "tvl" and not d:
        window = next(((ch.get(c) or {}).get("worstTopWindow") for c in "LR" if (ch.get(c) or {}).get("worstTopWindow")), "-20 to 0 dBV")
        both("Worst THD+N, " + window.replace("-", W.MINUS), "worstTopThdn", 1, "dB"); both("Gain, largest change", "gainDeparture", 2, "dB"); both("  the gain it is measured against", "gainRef", 3, "dB")
        for lv in ("0", "-10", "-20", "-40"):
            # the nearest step's: said where it isn't the nominal level (a -60 to -30 dBV sweep printed 'THD+N at 0 dBV' from its -30 dBV step)
            rows.append([f"THD+N at {lv} dBV"] + [(_fmt(x.get("thdn"), 1, "dB") + ("" if x.get("at", True) or x.get("dbv") is None else f" (at {x['dbv']:+g} dBV)"))
                                                  for x in ((((ch.get(c) or {}).get("thdnAt") or {}).get(lv) or {}) for c in "LR")])
    if m in ("tvf", "tvl", "fr", "xtalk", "cmrr", "imd", "zout") and (r.get("retaken") or r.get("missing")):
        # a stepped sweep's points whose first block didn't hold the tone asked for: taken again, or left out of the curve
        unit = "dBV" if m == "tvl" or (m == "imd" and r.get("mode") == "Sweep") else "Hz"     # as engine.proof_unit
        again, out = W.retake_points(r, unit)        # by frequency (crosstalk's with its way), level, or the output aimed at
        rows.append(["Retaken and left out", W.retake(len(again), len(out)), ""])
        if again:
            rows.append(["  retaken", W.where(again, unit, 8), ""])
        if out:
            rows.append(["  left out, not judged", W.where(out, unit, 8), ""])
    if m in ("thd", "noise"):
        _window_figure_rows(rows, r, ch)
    if m == "fr" and any((ch.get(c) or {}).get("effectiveAverages") is not None for c in "LR"):
        rows.append([AVERAGING_LABEL] + [averaging_text((ch.get(c) or {}).get("overlapPct"), (ch.get(c) or {}).get("effectiveAverages"),
                                                        (ch.get(c) or {}).get("averages")) if ch.get(c) else "—" for c in "LR"])
    if m in ("thd", "noise") and r.get("overloaded") is True:
        return _clipped_rows(m, rows)
    return rows


AVERAGING_LABEL = "Blocks' overlap, and the averages in effect"
XCORR_LABEL = "Cross-correlation"
XCORR_ROWS = {"noise": ("noise", "snr", "density")}


def xcorr_cell(fg: dict) -> str:
    """A cross-correlated figure as the readings, the CSV and the report write it: measured, with its one-sigma
    ("-121.4 dBV ± 0.3 dB"), or a bound ("< -118.2 dBV"; "> 112.0 dB" for a ratio over the noise)."""
    if isinstance(fg, dict) and fg.get("withheld"):
        return f"— (withheld: {fg['withheld']})"
    if not isinstance(fg, dict) or fg.get("value") is None:
        return "—"
    unit = fg.get("unit") or ""
    dp = 2 if unit == "nV/√Hz" else 1
    v = float(fg["value"])
    if fg.get("bound"):
        up = fg["bound"] == "<"
        k = 10 ** dp
        b = (math.ceil(v * k - 1e-9) if up else math.floor(v * k + 1e-9)) / k
        return f"{fg['bound']} {W.fixed(b, dp)} {unit}"
    sg = float(fg.get("sigma") or 0.0)
    return f"{W.fixed(v, dp)} {unit} ± {W.fixed(sg, 2 if sg < 0.1 else 1)} dB"


def xcorr_text(x: dict) -> str:
    """The row on how a run's cross-correlated figures stand: the channel on both inputs and the averages; what the
    signal said of the splitter hookup; or why they are withheld; or, live, that they are read when the run is made."""
    if x.get("live"):
        return str(x.get("words") or "")
    if not x.get("shown"):
        return f"withheld: {x.get('withheld') or 'the signal contradicts the splitter'}; the ordinary figures of each input stand"
    rest = ("; the signal could not show the splitter: the figures rest on the splitter acknowledged at the run's start"
            if x.get("restsOnHookup") else "; the signal agrees with the splitter acknowledged at the run's start")
    return f"both inputs on one output, by a splitter, {x.get('averages')} averages{rest}"
LEAK_LABEL = "Limited by the window's leakage"


def averaging_text(overlap_pct, effective, blocks, overlap_range=None) -> str:
    """The overlap and the effective number of averages [design F4/F5 5; Heinzel 2002, 10, eq. 27], as the readings
    print them: "87.5 %: 2.43 averages in effect, of 8 blocks" where blocks overlap, "0 %: 4 averages, each block its own capture" where none do.
    `overlap_range`: [least, most], percent, where neighbouring blocks overlap unevenly: "0–87.5 %: 2.84 averages in
    effect, of 4 blocks"."""
    if not isinstance(effective, (int, float)):
        return "—"
    if overlap_range and all(isinstance(v, (int, float)) for v in overlap_range) and overlap_range[1] > 0:
        return (f"{W.sig(overlap_range[0], 3)}–{W.sig(overlap_range[1], 3)} %: {W.sig(effective, 3)} averages in effect, "
                f"of {blocks} blocks")
    ov = float(overlap_pct or 0.0)
    if ov > 0:
        return f"{W.sig(ov, 3)} %: {W.sig(effective, 3)} averages in effect, of {blocks} blocks"
    n = W.sig(effective, 3)
    return f"0 %: {n} average{'' if n == '1' else 's'}" + (", each block its own capture" if (blocks or 0) > 1 else "")


def leak_text(lk: Optional[dict]) -> str:
    """A channel's leakage message [design F4/F5 4] in its row: the readings it limits, the window, the leak and the
    floor. The message is the program's own; the window's transform it is worked from is [Heinzel 2002, 8]."""
    if not lk:
        return "no"
    from .engine import reading_name
    names = ", ".join(reading_name(k) for k in lk.get("readings") or [])
    if lk.get("per") == "band":          # a band reading's sums over its bins
        return (f"{names} (through {lk.get('window')}: the tone leaks {W.sig(lk.get('leakDbc'), 3)} dBc in all into the "
                f"bins read, the floor there {W.sig(lk.get('floorDbc'), 3)} dBc in all)")
    return (f"{names} (through {lk.get('window')}: the tone leaks up to {W.sig(lk.get('leakDbc'), 3)} dBc a bin, the floor "
            f"there {W.sig(lk.get('floorDbc'), 3)} dBc a bin)")


def _window_figure_rows(rows: list, r: dict, ch: dict) -> None:
    """Level & distortion's and Noise & hum's rows on how the spectrum was read: the overlap and the averages in effect
    [design F4/F5 5], and, where a channel's readings are limited by the window's leakage, which and by how much
    [design F4/F5 4]."""
    if r.get("effectiveAverages") is not None:
        rows.append([AVERAGING_LABEL, averaging_text(r.get("overlapPct"), r.get("effectiveAverages"),
                                                     r.get("blocksAveraged", r.get("averages")), r.get("overlapRangePct")), ""])
    x = r.get("xcorr")
    if isinstance(x, dict):
        rows.append([XCORR_LABEL, xcorr_text(x), ""])
        for k in XCORR_ROWS.get(r.get("meas"), ()):
            fg = (x.get("figures") or {}).get(k)
            if fg:
                # one figure of both inputs together: the same in both columns, so a rule on either reads it
                rows.append([fg["name"], xcorr_cell(fg), xcorr_cell(fg)])
    if any((ch.get(c) or {}).get("leakLimited") for c in "LR"):
        rows.append([LEAK_LABEL] + [leak_text((ch.get(c) or {}).get("leakLimited")) for c in "LR"])


def as_measured_words(created, why: str = "") -> str:
    """How a run given as it was made says so: its figures and verdict with the settings and limits of its time."""
    try:
        when = _dt.datetime.fromisoformat(str(created)).strftime("%d %b %Y %H:%M")
    except ValueError:
        when = str(created or "its time")
    return f"As measured: analysed and graded on {when}, with the analysis settings and limits then in force" + (f" ({why})" if why else "")


def as_shown_measured_words(created, made, graded_now: bool) -> str:
    """How a run given as the window shows it as measured says so: its stored readings, and its grade as kept or, where
    the limits have changed since, graded again with today's (made: when)."""
    if not graded_now:
        return as_measured_words(created) + ", as the window shows it"
    try:
        when = _dt.datetime.fromisoformat(str(created)).strftime("%d %b %Y %H:%M")
    except ValueError:
        when = str(created or "its time")
    return (f"As measured: analysed on {when} with the analysis settings of its time, and graded again on "
            f"{made.strftime('%d %b %Y %H:%M')} with the limits then in force, as the window shows it")


def as_now_words(made) -> str:
    """How a run analysed again as the window shows it says so (made: when)."""
    return f"Recalculated on {made.strftime('%d %b %Y %H:%M')} with the analysis settings and limits then in force, as the window shows it"


def levels_text(levels) -> str:
    """A recipe run's levels in words, as its record keeps them ({level: words}): "1 W", "1 W, 8 Ω"."""
    return ", ".join(str(v) for v in (levels or {}).values() if str(v).strip()) if isinstance(levels, dict) else ""


def recipe_rows(rec: dict, recipe_run: Optional[dict] = None) -> list:
    """The recipe a run was a step of, as the CSV's header gives it: [(key, value)]; none for a run of its own. The
    round's count ("2 of 3") comes from its recipe run where that is given, else the round alone ("2")."""
    ref = rec.get("recipe") if isinstance(rec.get("recipe"), dict) else None
    if not ref or not ref.get("run"):
        return []
    out = [("recipe", ref.get("name") or ref.get("id")), ("recipe run", ref.get("run"))]
    if ref.get("step") is not None:
        out.append(("recipe step", f"{int(ref['step']) + 1}, {ref.get('stepName') or ST.TITLES.get(rec.get('meas'), '')}"))
    if ref.get("pass") is not None:                 # a round of a run at every level in turn
        of = ((recipe_run or {}).get("series") or {}).get("of")
        out.append(("recipe round", f"{int(ref['pass']) + 1}" + (f" of {of}" if of else "")))
    lv = levels_text(ref.get("levels")) or str(ref.get("level") or "")
    if lv:
        out.append(("recipe levels", lv))
    return out


def _csv_hz(f) -> str:
    """A frequency in words for a CSV cell: W.hz with a plain minus."""
    return W.hz(float(f)).replace(W.MINUS, "-")


def _band_words(g: dict, r: Optional[dict] = None) -> Optional[str]:
    """The band a run was read in: the setting's name and its edges, as the results give them (cut where the sample
    rate cuts them), else as the settings give them."""
    name = g.get("band")
    if name is None:                                   # no band setting: none to name
        return None
    b = (r or {}).get("band")
    if not (isinstance(b, (list, tuple)) and len(b) == 2):
        from .engine import BAND_EDGES
        b = BAND_EDGES.get(name, (g.get("lo", 20.0), g.get("hi", 20000.0)))
    try:
        edges = f"{_csv_hz(b[0])} to {_csv_hz(b[1])}"
    except (TypeError, ValueError):
        return name
    return f"{name}, {edges}" if name else edges


def _weighting_words(rec: dict, g: dict, r: Optional[dict] = None) -> Optional[str]:
    """The weighting a run was read with, with the user's own curve and its name when it was on."""
    r = r or {}
    if g.get("weight") is None:                        # no weighting setting: none to name
        return None
    w = r.get("weighting") or g.get("weight")
    user = r["weightingUser"] if "weightingUser" in r else g.get("weightUser") == "On"
    name = ((rec.get("settings") or {}).get("userWeighting") or {}).get("name") or "User"
    if w == "User":
        return f'User, the curve "{name}"'
    w = TM.choice_label("thd", "weight", w)            # (a weighting by the name the window shows it by: ITU-R 468, CCIR-ARM)
    return f'{w}, with the user curve "{name}"' if user else w


def _size_row(m: str, g: dict, r: Optional[dict] = None) -> tuple:
    """(label, value) of the size the run was read with, by the setting's own name (FFT size, FFT size per step, Length,
    Block): the first of them that applies to the run's settings (a stepped response has none); (None, None) else. An
    adaptive frequency sweep gives the range of its steps' own sizes."""
    if m == "tvf" and g.get("fftMode") == "Adaptive":
        sizes = sorted({st.get("fft") for st in ((r or {}).get("steps") or []) if st.get("fft")})
        f = (ST.SCHEMA.get(m) or {}).get("fft")
        label = f.label if f is not None else "FFT size"
        if sizes:
            return label, f"adaptive, {sizes[0]} to {sizes[-1]}" if len(sizes) > 1 else f"adaptive, {sizes[0]}"
        return label, "adaptive"
    for key in ("fft", "len", "nfft"):
        f = (ST.SCHEMA.get(m) or {}).get(key)
        if f is None or g.get(key) in (None, ""):
            continue
        try:
            applies = f.relevant is None or bool(f.relevant(g))
        except (KeyError, TypeError):                  # settings from an older version, without what the rule reads
            applies = True
        if applies:
            return f.label, g.get(key)
    return None, None


def _fr_rows(g: dict, r: Optional[dict] = None) -> list:
    """A response's CSV: what its gain is against, with what the analysis took out of it (the loopback calibration, a
    correction curve, the RIAA target curve, its phase and so its group delay with it, as the run's results say), and whether the analyzer's delay is in its phase
    and delays."""
    if not g:
        return []
    r = r or {}
    ref = W.hz(float(g.get("normHz") or 1000.0)).replace(W.MINUS, "-")
    done = r.get("corrected") or {}
    target = str(r.get("target") or g.get("target") or "Flat")
    curve = ("the RIAA + IEC curve" if target.startswith("RIAA + IEC") else "the RIAA curve") if target.startswith("RIAA") else None
    rel = g.get("norm") == "1 kHz"
    out = [x for x in ("the loopback calibration" if done.get("cal") else None,
                       f"the correction curve {done['curve']}" + (f" (from {done['curveOn']} alone)" if done.get("curveOn") in ("IN L", "IN R") else "")
                       if done.get("curve") else None,
                       curve + ("" if rel else " (0 dB at 1 kHz)") if curve else None) if x]
    said = ", ".join(out[:-1]) + " and " + out[-1] if len(out) > 1 else out[0] if out else ""
    rows = [("gain against", (f"the gain at {ref} (0 dB there)" + (f", after taking out {said}" if said else "")) if rel
             else "the generator (absolute)" + (f", less {said}" if said else ""))]
    if curve:
        rows.append(("phase", f"{curve}'s phase taken out, and so its group delay out of the group delay"))   # the delays come from the phase
    if r.get("reference") == "Right input":
        rows.insert(0, ("reference", "the right input: L over R"))
    return rows + [("analyzer delay", "included in the phase and the delays" if g.get("delay") == "Included" else "removed from the phase and the delays")]


def device_words(sess: dict) -> str:
    """A run's device under test in words, from its own settings.session: device, model, serial and tubes, or none for
    a loopback check."""
    if (sess or {}).get("dut") == "none":
        return "none (loopback check)"
    return ", ".join(str(x) for x in ((sess or {}).get(k) for k in ("device", "model", "serial", "tubes")) if x)


def origin_words(rec: dict) -> str:
    """Where a run imported from elsewhere came from, from its record's importedFrom: 'Project A, its r0001'; empty for
    a run measured in this project."""
    o = rec.get("importedFrom")
    if not isinstance(o, dict) or not (o.get("project") or o.get("id")):
        return ""
    return ", its ".join(str(x) for x in (o.get("project") or "another project", o.get("id")) if x)


def view_of(m: str, rec: dict) -> Optional[dict]:
    """A run's page as the window draws it (app.runpage.page) from its own record alone, for a CSV written without the
    program's state beside it (the report and the window's CSV give theirs, Controller.present_of); None where its
    page is built on no presentation."""
    from . import present as PR
    from . import runpage as RPG
    if m not in PR.PAGES or not isinstance(rec.get("results"), dict):
        return None
    got = {k: rec.get(k) for k in ("results", "verdict", "settings", "appVersion", "name", "note")}
    got["runId"] = rec.get("id")
    lim = (rec.get("settings") or {}).get("limits")
    stopped = (rec.get("results") or {}).get("stopped")
    if rec.get("verdict") is None and (lim or {}).get("on") and rec.get("incomplete") is not True \
            and not (isinstance(stopped, str) and stopped.startswith("cancelled")):
        # (0.52.0, G4) no verdict because a limit saved with it could not judge a channel: said, as the window says it
        from . import limits as LM
        try:
            ug = LM.ungraded(m, rec["results"], lim, (rec.get("settings") or {}).get("moreLimits"))
        except Exception:                              # noqa: BLE001  (a record too old to grade: nothing said of it)
            ug = None
        if ug:
            got["ungraded"] = ug
    pres = PR.present(m, got, rec.get("_mode") or "as measured", lim)
    return RPG.page(m, rec, pres) if pres is not None else None


def verdict_said(view: Optional[dict], rec: Optional[dict] = None) -> str:
    """(0.52.0, G4) A run's verdict in force as its page says it, for its CSV: "PASS", "FAIL: THD+N", "Not judged: THD+N
    has no figure on R.", with the limits it was graded against ("graded against the limits saved with the run" or
    "graded against today's limits") where any judged it; "" where no verdict is in force."""
    p = getattr((view or {}).get("page"), "p", None) or {}
    g = p.get("grade") or {}
    if not g.get("inForce"):
        return ""
    if g.get("state") == "ungraded":
        return "Not judged" + (f": {g['why']}" if g.get("why") else "")
    word = {"fail": "FAIL", "marginal": "MARGINAL"}.get(str(g.get("overall") or g.get("state")), "PASS")
    lim = str((p.get("line") or {}).get("limit") or "")
    said = word + (f": {lim.split(': ', 1)[1]}" if word == "FAIL" and lim.startswith("limit FAIL: ") else "")
    from . import present as PR
    rec = rec or {}
    against = rec.get("_gradedAgainst") or ("today" if rec.get("_mode") == "analysed again" else "saved")
    return f"{said} ({PR.BASIS_WORDS[against]})"


CSV_READINGS_HEAD = ["reading", "L", "R", "how it stands", "table"]
_LEAD_PLUS = re.compile(r"^((?:[<>≤≥]|at (?:least|most))\s?)?\+(?=\d)")


def csv_text(cell, typed=()):
    """A cell as a CSV writes it for programs and spreadsheets: every minus sign the plain hyphen-minus, no figure
    beginning with "+" (a spreadsheet takes it for a formula); the report and the window keep their own signs. What a
    person typed (typed: a run's name, its note, the device's, …) stays as typed wherever it stands in the cell."""
    if not isinstance(cell, str) or TM.is_typed(cell):      # (a person's typed words, marked where made: as typed)
        return cell
    kept: list = []
    for x in sorted((t for t in typed or () if isinstance(t, str) and t), key=len, reverse=True):
        if x in cell:
            cell = cell.replace(x, "\ue000" + chr(0xE100 + len(kept)) + "\ue001")
            kept.append(x)
    out = _LEAD_PLUS.sub(lambda m: m.group(1) or "", cell.replace("\u2212", "-"))
    return re.sub("\ue000([\ue100-\ue1ff])\ue001", lambda m: kept[ord(m.group(1)) - 0xE100], out) if kept else out


class AsciiWriter:
    """A csv writer whose every cell is written by csv_text (typed: the person's own words, kept as typed)."""

    def __init__(self, w, typed=()):
        self.w, self.typed = w, [str(t) for t in typed or () if t]

    def writerow(self, row):
        self.w.writerow([csv_text(c, self.typed) for c in row])

    def writerows(self, rows):
        for r in rows:
            self.writerow(r)


CSV_CHECKS_HEAD = ["check", "word", "detail", "at"]


def _csv_cells(row: list, n: int) -> list:
    """A table's row as CSV cells: a cell across several columns written once, in the first of them, the others left
    empty (a figure of both channels under L, as before); a line across the table, its first cell."""
    from . import runpage as RPG
    out: list = []
    for c in row:
        out.append(RPG.text(c))
        if isinstance(c, dict):
            out += [""] * (int(c.get("span") or 1) - 1)
    return out + [""] * max(0, n - len(out))


def every_rows(view: dict) -> List[List[str]]:
    """The readings table of a run's CSV: "All results" as the window opens it, one record a row: [reading, L, R,
    how it stands, table] (a figure of both channels under L, R empty; what is said once of many readings a row of its
    own; a crosstalk reading of a DAC by the channel that heard it, as the line above the table says)."""
    rows: List[List[str]] = []
    dac = (getattr(view.get("page"), "p", None) or {}).get("source") == "dac"
    shared_done = False
    for t in view.get("everyAll") or view.get("every") or []:
        head = t.get("head") or []
        if t.get("kind") == "figures":
            cols = list(t.get("cols") or ["L", "R"][:len(t.get("numeric") or [])])
            n = len(cols)
            way = cols[:1] == ["L→R"]
            for r in t["rows"]:
                cells = _csv_cells(r, len(head))
                spans = len(r) > 1 and isinstance(r[1], dict)
                at = {c: cells[1 + i] for i, c in enumerate(cols)}
                how = "; ".join(x for x in cells[1 + n:] if x)
                if way:                                # (a DAC's by the channel that heard it, as the line above says)
                    vals = [at["L→R"], at["R→L"]] if not dac else [at["R→L"], at["L→R"]]
                    if spans:
                        vals = [cells[1], ""]
                elif spans:                            # (one figure of both channels, of another kind, a count: under L)
                    vals = [cells[1], ""]
                else:                                  # (each channel's figure under its own head; the part on the jig's under L)
                    vals = [at.get("L", at.get(cols[0], "") if cols and cols[0] not in ("L", "R") else ""), at.get("R", "")]
                name = cells[0] + ((" (L: R→L, R: L→R)" if dac else " (L: L→R, R: R→L)") if way else "")
                rows.append([name, vals[0], vals[1], how, t.get("title") or ""])
        elif t.get("kind") == "record":
            # (what is said once of many readings: a row each, at the first of the record's tables, from the page's
            # own list of them, never by recognising a sentence)
            pg0 = view.get("page")
            if not shared_done and pg0 is not None and hasattr(pg0, "shared_lines"):
                shared_done = True
                from .runpage import SHARED_HEAD
                rows += [[x, "", "", "", SHARED_HEAD] for x in pg0.shared_lines()]
            ways = len(head) > 1 and head[1].startswith("L→R")
            title = t.get("title") or ""
            for r in t["rows"]:
                cells = _csv_cells(r, 3)
                if ways and not isinstance(r[1] if len(r) > 1 else None, dict):
                    cells = [cells[0], cells[2], cells[1]]              # (by the channel that heard it, as before)
                rows.append([cells[0], cells[1], cells[2], "", title])
    pg = view.get("page")
    # (a section "The record" of the DAC's answers alone, a converter sweep's since 0.29.0, is no whole record)
    from . import dacviews as _DV
    if dac and pg is not None and not any(str(sec.get("title")) == "The record" and any(
            str(r[0]).strip() not in _DV.ANSWER_ROWS for r in sec.get("rows") or []) for sec in pg.p.get("record") or []):
        # (a converter's page whose record gives no section "The record", a sweep's: the run's own lines its readings
        # always gave, the mains, the clock, the word length the system reports, each with a figure, kept in the CSV)
        from . import dacviews as DV
        names = {r[0] for r in rows}
        try:
            kept = DV.readings_rows(pg.rec.get("results") or {})
        except Exception:                              # noqa: BLE001  (a result its rows cannot be read from)
            kept = []
        for x in kept:
            label = str(x[0])
            cells = [str(c) for c in list(x[1:3]) + ["", ""]][:2]
            # (the filter, mode and firmware the DAC shows, typed, where they hold something: kept whatever they say, as
            # typed; the other rows, the one field of earlier versions among them, as 0.24.0 kept them: with a figure)
            typed = label in ("DUT filter", "DUT mode", "DUT firmware")
            if label.startswith(" ") or label.startswith("Departures") or not (typed or re.search(r"\d", " ".join(cells))):
                continue
            name = pg.w.shown(label)
            if name in names:
                continue
            names.add(name)
            raw = typed or TM.is_typed(x[1])            # (a person's words, marked where made: as typed, never worded)
            rows.append([name, cells[0] if raw else pg.w.shown(cells[0]), cells[1] if raw else pg.w.shown(cells[1]), "", "The record"])
    return rows


# the head of the readings at full precision: a DAC run's (app.dacviews.csv_rows), an analogue run's alike since 0.20.0
CSV_FULL_HEAD = ["procedure", "key", "channel", "label", "value", "unit", "bound", "reason", "standing", "interval low",
                 "interval high", "named", "departures", "notes", "range low", "range high"]


_PREFIX = {"p": 1e-12, "n": 1e-9, "µ": 1e-6, "u": 1e-6, "m": 1e-3, "k": 1e3, "M": 1e6}
_BASE_KINDS = {"volts": "V", "watts": "W", "ohm": "Ω", "hz": "Hz"}


_NUM_UNIT = re.compile(r"^\s*(?:[<>≤≥~]|more than|less than|at least|at most)?\s?([−+-]?(?:\d[\d,]*\.?\d*|\.\d+)(?:e[+-]?\d+)?)"
                       r"(?:\s?([^\s(;,·/]+(?:/√?\w+)?))?")


def _held_in(v: float, text: str, unit: str) -> Optional[str]:
    """The unit v is held in where `text` writes it in `unit` (scaled by the unit's prefix or not), else None."""
    m = _NUM_UNIT.match(str(text or ""))
    if not m:
        return None
    try:
        t = float(m.group(1).replace("−", "-").replace(",", ""))
    except ValueError:
        return None
    num = m.group(1)
    half = 0.5 * 10 ** -(len(num.split(".")[1]) if "." in num else 0)
    near = lambda a: abs(a - t) <= max(abs(t) * 0.006, half) + 1e-12      # noqa: E731
    pre, base = unit[:1], unit[1:]
    scaled = pre in _PREFIX and base and base[:1] not in ("B", "b")
    if scaled and v != 0 and near(v / _PREFIX[pre]) and not near(v):
        return base
    if near(v):
        return unit
    return None


def _value_unit(c: dict) -> str:
    """The unit a figure's number is held in, which is not always the unit its text is written in: a voltage is held in
    volts and written "911.0 mV", a power in watts, an impedance in ohms, a THD in dB written as its percentage where the
    page asks for per cent. Read from where the page writes that number: its text in its unit (scaled by the unit's
    prefix or not), else the second form beside it ("−78.1 dB"); a figure whose text alone carries its unit ("0.0967
    W") takes it from there."""
    unit = str(c.get("unit") or "")
    v = c.get("value")
    m = _NUM_UNIT.match(str(c.get("text") or ""))
    if not unit and m and c.get("kind") not in ("count", "ratio"):
        unit = m.group(2) or ""
    if not unit and c.get("kind") in _BASE_KINDS:
        unit = _BASE_KINDS[c.get("kind")]
    if not isinstance(v, (int, float)):
        return unit
    pre, base = unit[:1], unit[1:]
    if v == 0 and pre in _PREFIX and base and base[:1] not in ("B", "b") and (c.get("kind") in _BASE_KINDS or c.get("kind") == "si"):
        return base                                    # (nought held in the base unit, as every other figure of its kind)
    got = _held_in(float(v), str(c.get("text") or ""), unit)
    if got is not None:
        return got
    alt = _NUM_UNIT.match(str(c.get("alt") or ""))
    if alt and alt.group(2):
        got = _held_in(float(v), str(c.get("alt")), alt.group(2))
        if got is not None:
            return got
    pre, base = unit[:1], unit[1:]
    if v == 0 and pre in _PREFIX and base and base[:1] not in ("B", "b") and (c.get("kind") in _BASE_KINDS or c.get("kind") == "si"):
        return base
    return unit


def _csv_full(view: dict) -> List[List[str]]:
    """An analogue run's readings at full precision, the head and the columns a DAC run's (CSV_FULL_HEAD), a row a
    reading and channel of its readable table: each figure of its page (procedure "figure", key the presentation's id:
    "thd", "thdn", "density:1000"), then the run's other readings (procedure "reading", key the row's name as it was
    before the list renamed any, app.terms.reading_was; a sub-row's its own name, "the largest sample"). The number as
    the run holds it,
    at full precision; its unit in its column; "<" or ">" a bound's; a reading that is a word in `value`, `unit` empty;
    a figure's second figure ("0.0125 %", "phase +0.06°"), where it was read and why it stands so in `notes`; a reading
    shown as a dash with its number empty and why in `reason`. Every word in the page's words."""
    from . import present as PR

    class DV:                                          # (nought written "0", never "-0")
        @staticmethod
        def _csv_num(x):
            t = _DV._csv_num(x)
            return "0" if t in ("-0", "-0.0") else t
    from . import dacviews as _DV
    pg = view.get("page")
    if pg is None:
        return []
    w = pg.w
    out: List[List[str]] = [[], ["readings at full precision"], list(CSV_FULL_HEAD)]
    for f in sorted(pg.p.get("figures") or [], key=lambda f: f.get("order") or 0):
        per = f.get("per") or {}
        # (each channel the run holds a number for its own row, though the page gives them as one figure)
        for ch, c in (getattr(per, "held", None) or per).items():
            c = c or {}
            word = c.get("word") if c.get("kind") == "word" else None
            v = DV._csv_num(c.get("value")) if word is None else ""
            unit = "" if word is not None or not v else _value_unit(c)
            dash = word is None and not v
            iv = c.get("interval") or [None, None]
            notes = [x for x in (str(c.get("alt") or ""), str(c.get("where") or ""), "" if dash else str(c.get("why") or "")) if x]
            out.append(["figure", str(f.get("id") or ""), ch, w.said(f.get("name") or ""),
                        word if word is not None else v if v else "", unit, str(c.get("bound") or ""),
                        w.said(c.get("why") or c.get("text") or "") if dash else "",
                        PR.STANDING_SAID.get(c.get("standing"), c.get("standing") or ""),
                        DV._csv_num(iv[0]) if isinstance(iv, (list, tuple)) and len(iv) == 2 else "",
                        DV._csv_num(iv[1]) if isinstance(iv, (list, tuple)) and len(iv) == 2 else "",
                        "", "", "; ".join(w.said(x) for x in notes), "", ""])
    if pg.p.get("source") == "dac" or (pg.rec.get("results") or {}).get("generic") == "dac":
        return out
    try:
        rows, _raw, raw_rows, _least = readings_rows_raw(pg.m, pg.rec.get("results") or {}, (pg.rec.get("settings") or {}).get(pg.m))
        ranges = dict(getattr(_LAST, "raw_range", {})) if getattr(_LAST, "range_for", None) == id(rows) else {}
    except Exception:                                  # noqa: BLE001  (a result its rows cannot be read from)
        return out
    parent = ""
    for i, r in enumerate(rows):
        name = str(r[0])
        if not name.startswith(" "):
            parent = name.strip()
        if len(r) < 2 or (pg.m == "thd" and (name.strip() in pg._FIGURED or name.strip().startswith(pg._FIGURED_LEAD))):
            continue                                   # (Level & distortion's figures given above; every other page's
        # (readings each a row too, the page's figures beside them; the key the row's name as it was before the list
        # renamed it, a sub-row's its own: a program finds a row by it, the text column beside it says today's name)
        key = TM.reading_was(pg.m, name).strip()
        pair = len(r) < 3 or str(r[2]) == ""
        for k, ch in enumerate(["LR"] if pair else ["L", "R"]):
            cell = str(r[1 + k])
            held = raw_rows.get((i, "L" if pair else ch))
            if held is None and pair:
                held = raw_rows.get((i, "R"))
            m = _NUM_UNIT.match(cell)
            dash = cell.startswith(("—", "–"))
            most = ranges.get((i, ch)) if " or less" in cell else None
            if held is None and most is not None:      # ("85.1 ° or less": the bound itself, as a limit grades it)
                held = most[1]
            num = DV._csv_num(held) if held is not None and m else ""
            # (a bound in its column: "<", ">", or the words "more than" (a clipped output) and "less than")
            lead = cell.strip()[:9]
            bound = ">" if lead.startswith((">", "≥", "more than", "at least")) else "<" if most is not None or lead.startswith(("<", "≤", "less than", "at most")) else ""
            unit = (_held_in(float(held), cell, m.group(2) or "") or (m.group(2) or "")) if (m and num) else ""
            rest = cell[m.end():].strip() if (m and num) else ""
            out.append(["reading", key, ch, w.said(name.strip()),
                        num if num else ("" if dash else w.said(cell)),          # (a reading in words: its words)
                        unit, bound if num else "",
                        w.said(re.sub(r"^[—–]\s*\(?|\)$", "", cell)) if dash else "", "", "", "", "", "",
                        w.said(rest) if rest else "", "", ""])
    return out


def _csv_tables(view: dict) -> List[List[str]]:
    """The page's own tables and a sweep's steps as the window shows them, each a block: its title, the words said once
    above it, its head (a group over the head said in each column's head), a row a record."""
    out: List[List[str]] = []
    for t in view.get("everyAll") or view.get("every") or []:
        if t.get("kind") not in ("steps", "table"):
            continue
        head = list(t.get("head") or [])
        over: List[str] = []
        for g in t.get("top") or []:
            over += [str(g[0] or "")] * int(g[1] if len(g) > 1 else 1)
        head = [(over[i] + " " + h).strip() if i < len(over) and over[i] else h for i, h in enumerate(head)]
        out += [[], ["table", t.get("title") or ""], head]           # (the head always the row under the title)
        out += [_csv_cells(r, len(head)) for r in t.get("rows") or []]
        out += [["note", x] for x in list(t.get("before") or []) + list(t.get("after") or [])]
    return out


def _csv_checks(view: dict) -> List[List[str]]:
    """The run's checks as the window lists them, one record a row: [check, word, detail, at] (a check made tone by
    tone or step by step, a row each of its tones or steps), then each check's evidence, one record a row, as the
    window opens it."""
    pg = view.get("page")
    if pg is None:
        return []
    t = pg.p.get("checkTable") or {}
    summary = {x.get("id"): x for x in (pg.p.get("summary") or {}).get("rows") or []}
    rows: List[List[str]] = []
    for r in t.get("run") or []:
        s = summary.get(r.get("id"))
        if s is not None:                              # the DAC check page: what it found and why, as its table says them
            # (a check named for a fault that failed with no Found of its own: its finding first, never "a fault" alone)
            found = pg.w.named(s["found"]) if s.get("found") else ""
            # (Word-length reduction's finding starts a sentence where it stands first, "No rounding …"; after "found", not)
            found = found[:1].lower() + found[1:] if found.startswith("No rounding") else found
            lead = ("found " + found) if found else (r["finding"] if r.get("finding") and r.get("label") == "failed" else "")
            detail = "; ".join(x for x in (lead, pg.w.named(s.get("why") or "")) if x)
        else:
            detail = "; ".join(x for x in pg.run_check_said(r) if x)
        if r.get("finding") and r.get("label") == "confirmed" and not detail:
            detail = str(r["finding"])                 # (a check named for the fault, passed: "none found")
        rows.append([str(r.get("name") or ""), str(r.get("labelWord") or ""), detail, ""])
    cols = {c.get("id"): str(c.get("name") or "") for c in t.get("columns") or []}
    for r in t.get("tone") or []:
        for k, x in (r.get("cells") or {}).items():
            if not x:
                continue
            words = "" if x.get("label") == "confirmed" else str(x.get("cell") or "")
            why = "" if x.get("label") == "confirmed" else pg.w.named(x.get("whyWords") or x.get("tip") or "")
            rows.append([str(r.get("name") or ""), str(x.get("labelWord") or ""), "; ".join(y for y in (words, why) if y),
                         pg.w.named(cols.get(k, k))])
    if not rows:
        return []
    out: List[List[str]] = [[], list(CSV_CHECKS_HEAD)] + rows
    for e in view.get("evidence") or []:
        if e.get("kind") != "evidence" or not (e.get("rows") or e.get("before") or e.get("after")):
            continue
        title = str(e.get("title") or "")
        title = title.split(" ", 1)[1] if title[:1] in "✓✗?○◐i•–·!" and " " in title else title     # (• the noted mark since 0.39.0)
        head = list(e.get("head") or [])
        out += [[], ["evidence", title]] + ([head] if e.get("rows") else [])     # (the head, where it has rows, under the title)
        for r in e["rows"]:
            cells = _csv_cells(r, len(head))
            out.append(["", cells[0].strip()] if len(r) == 1 and not isinstance(r[0], dict) else cells)
        out += [["note", x] for x in list(e.get("before") or []) + list(e.get("after") or [])]
    return out


def write_csv(path: Path, m: str, rec: dict, recipe_run: Optional[dict] = None, stimulus: Optional[dict] = None,
              view: Optional[dict] = None) -> None:
    """A run's CSV: its details (the recipe, step, round and levels it was measured at, for a recipe's step) and its
    notices, every reading as the window's "All results" gives it, the page's own tables, its checks and their
    evidence, then every point of its graphs at full precision; a digital run that played several tones, the spectrum on
    show at one of them after (stimulus: dacviews.csv_rows). Its words are its page's in the window (view: the run's
    page, app.runpage.page; made from its own record where not given); its numbers as they always were."""
    r = rec["results"]
    if view is None:
        try:
            view = view_of(m, rec)
        except Exception:                              # noqa: BLE001  (a result too old for its page's presentation)
            view = None
    with open(path, "w", newline="", encoding="utf-8") as f:
        sess = (rec.get("settings") or {}).get("session") or {}
        w = AsciiWriter(csv.writer(f), [rec.get("name"), rec.get("note"), sess.get("device"), sess.get("name"), rec.get("device")]
                        + list(getattr((view or {}).get("page"), "w", None).typed if (view or {}).get("page") is not None else []))
        w.writerow(["run", rec["id"], ST.TITLES[m], rec["created"]])
        a = rec.get("analyzer") or {}
        g = (rec.get("settings") or {}).get(m) or {}
        pth = (rec.get("settings") or {}).get("path") or {}
        ext = f"{pth.get('extL') or 0:g} / {pth.get('extR') or 0:g}" if pth.get("extL") or pth.get("extR") else None
        answers = "; ".join(f"{k}: {v}" for k, v in (rec.get("answers") or {}).items() if str(v).strip())     # typed at a recipe's step
        generic = _generic(r)
        win = None if generic else as_window(m, g)
        shown = None if not win else (f"in {win[0]}" + (f", less the {win[1]:g} dB DUT gain (input-referred)" if win[1] else "")
                                      + "; every other reading at the analyzer's inputs, in its own unit")
        # a digital run (generic result): where its codes came from and their format, in place of the analogue
        # page's own settings (its FFT size, window, band, load and level are not what it was read with)
        analogue = () if generic else (
                           _size_row(m, g, r), ("window", TM.choice_label("thd", "win", g["win"]) if g.get("win") else g.get("win")),
                           ("band", _band_words(g, r)), ("weighting", _weighting_words(rec, g, r)),
                           ("load ohms", r.get("loadOhms")), ("level", drive_line(r)),
                           ("loads ohms (0: open)", " then ".join(f"{x:g}" for x in r["loads"]) if r.get("loads") else None),
                           *(_fr_rows(g, r) if m == "fr" else []),
                           # the SNR's reference, which the noise's SNR row is named with
                           *([("SNR reference level", noise_snr_ref(r, g))] if m == "noise" else []))
        digital = (("digital source", _dac_source_words(r)), ("format", (r.get("dac") or {}).get("format"))) if generic else ()
        conversion = (((r.get("dac") or {}).get("record") or {}).get("playback") or {}).get("conversion") if generic else None
        if conversion:                                 # (a player stated as converting the files: every such run's CSV says it)
            from .dacanalyse import CONVERTED_RUN_WORDS
            digital += (("Player conversion", TM.choice_label("dac", "conversion", conversion)), ("measured through", CONVERTED_RUN_WORDS))
        for key, value in (("created (UTC)", rec.get("createdUtc")), ("analysis", rec.get("analysis")), *recipe_rows(rec, recipe_run),
                           ("name", rec.get("name")), ("note", rec.get("note")), ("answers", answers),
                           ("imported from", origin_words(rec)),
                           ("device under test", device_words((rec.get("settings") or {}).get("session") or {})),
                           ("probe / preamp gain L / R dB", ext), ("level reading as the window shows it", shown),
                           ("analyzer", _describe_analyzer(a) if a else None),
                           ("sample rate Hz", a.get("rate")), *digital, *analogue,
                           # (a setting its record did not hold that it was made with all the same: inferred, and why)
                           *((x["label"], f"{x['said']}: {x['why']}") for x in ST.inferred_said(m, rec.get("settings")))):
            if key is not None and value not in (None, ""):
                w.writerow([key, value])
        for x in (view or {}).get("notices") or []:       # the run's notices, as its page says them
            w.writerow(["notice", x["text"]])
        said = verdict_said(view, rec)
        if said:                                       # (0.52.0, G4) the verdict, its cause and which limits, as the window says
            w.writerow(["verdict", said])
        if generic and m == "xtalk":                  # (a DAC's crosstalk reading is the channel that heard it)
            w.writerow(["crosstalk readings", "each is the channel that heard it: L is R→L (heard on L), R is L→R (heard on R)"])
        w.writerow([])
        if view is not None:
            w.writerow(CSV_READINGS_HEAD)
            w.writerows(every_rows(view))
            w.writerows(_csv_tables(view))
        else:                                          # (a run its page cannot present: its readings as kept)
            w.writerow(["reading", "L", "R"])
            w.writerows(readings_rows(m, r, g))
        if view is not None and not generic:
            w.writerows(_csv_full(view))               # (every run's readings at full precision, a DAC's after it as before)
            w.writerows(_csv_checks(view))
        w.writerow([])
        if generic:
            # what follows the readings table is app.dacviews' (every reading at full precision, the checks, every
            # point of every graph), never the analogue page's spectrum, which a generic result doesn't have
            from . import dacviews
            w.writerows(dacviews.csv_rows(r, stimulus, view))
            return
        if m in ("tvf", "tvl"):
            # an outside source: the analyzer played nothing, so nothing is known of the level at the device's input
            # (the cell is left empty) and the "gain" is each tone's level against the reference tone
            ext = r.get("outside")
            gain = f"level against the tone at {_csv_hz((ext.get('ref') or {}).get('hz') or 1000.0)} dB" if ext else "gain dB"
            w.writerow(["step", "set", "frequency Hz", "generator level dBV", "target at output dBV", "input range"] +
                       [f"{c} {k}" for c in "LR" for k in ("level dBV", "volts", "watts", gain, "phase deg", "THD dB",
                                                           "THD+N dB", "SNR dB", "even dB", "odd dB",
                                                           "floor, generator off dB")] + ["FFT size"])
            for i, st in enumerate(r["steps"], 1):
                row = [i, st["set"], st["f"], None if ext else st["dbv"], st.get("target"), st["inputRange"]]
                for c in "LR":
                    x = st[c] or {}
                    row += [x.get("level"), x.get("volts"), x.get("watts"), x.get("gain"), x.get("phase"), x.get("thd"),
                            x.get("thdn"), x.get("snr"), x.get("even"), x.get("odd"), x.get("floor")]
                w.writerow(row + [st.get("fft")])
        elif m == "imp":
            g = r["graph"]
            w.writerow(["frequency Hz", "|Z| ohm", "phase deg", "R ohm", "X ohm"])
            for i, fq in enumerate(g["f"]):
                w.writerow([fq, g["mag"][i], g["phase"][i], g["r"][i], g["x"][i]])
        elif m == "xtalk":
            D = r["directions"]
            w.writerow(["frequency Hz", "L→R dB", "L→R floor dB", "R→L dB", "R→L floor dB"])
            # each direction by its own tones: a tone left out one way is missing from that direction's f alone, so a
            # row is the tones of both, each direction's cells blank where it has no reading at that tone
            by = {d: {fq: (D[d]["db"][i], D[d]["floor"][i]) for i, fq in enumerate(D[d]["f"])} for d in ("LR", "RL")}
            for fq in sorted(set(by["LR"]) | set(by["RL"])):
                w.writerow([fq] + [x for d in ("LR", "RL") for x in (by[d][fq] if fq in by[d] else ("", ""))])
        elif m == "pop":
            z = r["graph"]["zoom"]
            w.writerow(["seconds", "L volts", "R volts"])
            for i in range(len(z["L"])):
                w.writerow([round(z["t0"] + i * z["dt"], 6), z["L"][i], z["R"][i]])
        elif m == "wf":
            g = r["graph"]
            cs = [c for c in "LR" if g.get(c)]
            w.writerow(["seconds"] + [f"{c} {k} %" for c in cs for k in ("weighted", "unweighted")])
            n = max([len(g[c]["weighted"]) for c in cs] or [0])
            for i in range(n):
                w.writerow([round(i * g[cs[0]]["dt"], 4)] + [(g[c][k][i] if i < len(g[c][k]) else "") for c in cs for k in ("weighted", "unweighted")])
        elif m == "cmrr":
            g = r["graph"]
            w.writerow(["frequency Hz"] + [f"{c} {k}" for c in "LR" for k in ("CMRR dB", "floor dB", "differential gain dB", "common-mode gain dB")])
            for i, fq in enumerate(g["f"]):
                w.writerow([fq] + [(g[c][k][i] if g.get(c) else None) for c in "LR" for k in ("cmrr", "floor", "gainDiff", "gainCm")])
        elif m == "trend":
            g = r["graph"]
            hand = r.get("hand")
            w.writerow(([hand["what"], "place on the graph"] if hand else ["seconds"])
                       + [f"{c} {k}" for c in "LR" for k in ("level dBV", "fundamental dBV", "THD+N dB", "THD dB", "frequency Hz", "DC V")] + ["balance R-L dB"])
            for i, t in enumerate(g["t"]):
                w.writerow(([hand["labels"][i], t] if hand else [t]) + [g[c][k][i] for c in "LR" for k in ("level", "fund", "thdn", "thd", "hz", "dc")]
                           + [(g.get("balance") or [None] * len(g["t"]))[i]])
        elif m == "maxout":
            w.writerow(["step", "frequency Hz", "generator level dBV", "input range"] +
                       [f"{c} {k}" for c in "LR" for k in ("level dBV", "volts", "watts", "THD dB", "THD+N dB")])
            for i, st in enumerate(r["steps"], 1):
                row = [i, st["f"], st["dbv"], st["inputRange"]]
                for c in "LR":
                    x = st[c] or {}
                    row += [x.get("level"), x.get("volts"), x.get("watts"), x.get("thd"), x.get("thdn")]
                w.writerow(row)
        elif m == "imd":
            # the levels are those of the sine with the same peak (as the readings say): a multitone's true RMS is less
            # Multitone and NPR: the band played, from its lowest tone (or bin) to its highest, not a pair of tones
            band = r.get("std") in ("Multitone", "NPR")
            # Three-tone: its own columns after every other (the upper tone's frequency, each input's triple beat and
            # upper tone), nothing else moved
            three = r.get("std") == "Three-tone"
            t3hz = ((r.get("tones3") or {}).get("hz") or [None] * 3)[2] if three else None
            w.writerow(["step", "generator level dBV (equivalent sine)", "target at output dBV", "drawn at Hz"] + (["band from Hz", "band to Hz"] if band else ["tone 1 Hz", "tone 2 Hz"]) + [f"{c} {k}" for c in "LR" for k in
                       ("level dBV, peak as a sine", "volts, peak as a sine", "watts, peak as a sine", "IMD dB", "IMD at most dB", "d2 dB", "d3 dB", "tone 1 dBV", "tone 2 dBV",
                        "floor, generator off dB")] + (["tone 3 Hz"] + [f"{c} {k}" for c in "LR" for k in ("triple beat dB", "tone 3 dBV")] if three else []))
            for i, st in enumerate(r["steps"], 1):
                row = [i, st["dbv"], st.get("target"), st.get("f"), st.get("f1", r.get("f1")), st.get("f2", r.get("f2"))]
                for c in "LR":
                    x = st[c] or {}
                    # the IMD is the products seen: with some under the noise it is the least the step's IMD can be, and
                    # beside it the most (imdMax: those under the noise at their gates; nothing seen, the bound)
                    top = x.get("imdMax") if x.get("imdMax") is not None else x.get("imd")
                    # (Multitone TD+N not given: the cell says so, not blank as a step below the noise is)
                    ng = x.get("imdNotGiven")
                    if ng:
                        from . import imd as I
                        ng = "not given (" + I.not_given_words(ng) + ")"
                    row += [x.get(k) for k in ("level", "volts", "watts")] + [ng or x.get("imd")] + [ng or top] + [x.get(k) for k in ("d2", "d3", "tone1", "tone2", "floorOff")]
                if three:
                    row += [t3hz] + [(st[c] or {}).get(k) for c in "LR" for k in ("beat", "tone3")]
                w.writerow(row)
            last = r["steps"][-1] if r["steps"] else {}
            segs = {c: ((r.get("channels") or {}).get(c) or {}).get("segments") for c in "LR"}
            if any(segs.values()):
                w.writerow([])
                w.writerow(["stretch from Hz", "to Hz", "centre Hz"] + [f"{c} {k}" for c in "LR" for k in
                           ("TD+N dB", "products dB", "even orders dB", "odd orders dB", "noise dB")])
                s0 = next(v for v in segs.values() if v)
                for i, s in enumerate(s0):
                    w.writerow([s["lo"], s["hi"], s["hz"]] + [((segs[c] or [{}] * (i + 1))[i]).get(k) for c in "LR" for k in ("tdn", "td", "even", "odd", "noise")])
            # each tone's band, from the tone before it to the tone after, against that tone (as IEC 60268-21 refers it)
            bands = {c: ((r.get("channels") or {}).get(c) or {}).get("bands") for c in "LR"}
            if any(bands.values()):
                w.writerow([])
                w.writerow(["tone Hz", "band from Hz", "to Hz"] + [f"{c} {k}" for c in "LR" for k in
                           ("tone dBV", "all but the tones dB against the tone", "products dB against the tone", "even orders dB against the tone",
                            "odd orders dB against the tone", "noise dB against the tone")])
                b0 = next(v for v in bands.values() if v)
                for i, s in enumerate(b0):
                    w.writerow([s["hz"], s["lo"], s["hi"]] + [((bands[c] or [{}] * (i + 1))[i]).get(k) for c in "LR" for k in ("tone", "tdn", "td", "even", "odd", "noise")])
            w.writerow([])
            if three:
                # every product of three tones: dB against the reference the run names, its group, and why it was left out
                # of the totals or that it lies on a mains multiple
                w.writerow(["product (last step)", "Hz", "L dB", "R dB", "group", "note"])
                for i, p in enumerate((last.get("L") or last.get("R") or {}).get("products", [])):
                    note = ("excluded: " + p["why"]) if p.get("why") else (p["hum"] + ": may include hum") if p.get("hum") else ""
                    w.writerow([p["name"], p["hz"]] + [((last.get(c) or {}).get("products") or [{}] * (i + 1))[i].get("dbc") for c in "LR"]
                               + [{"d2": "second order", "d3": "third order", "beat": "triple beat"}.get(p.get("cls"), ""), note])
            else:
                w.writerow(["product (last step)", "Hz", "L dBc", "R dBc"])
                for i, p in enumerate((last.get("L") or last.get("R") or {}).get("products", [])):
                    w.writerow([p["name"], p["hz"]] + [((last.get(c) or {}).get("products") or [{}] * (i + 1))[i].get("dbc") for c in "LR"])
        elif m == "wave":
            g = r["graph"]
            w.writerow(["time us", "stimulus V", "L V", "R V"])
            for i in range(g["points"]):
                w.writerow([round(i * g["T"] / g["points"] * 1e6, 4), g["stim"][i]] + [g[c][i] if g.get(c) else "" for c in "LR"])
        elif m == "zout":
            g = r["graph"]
            w.writerow(["frequency Hz"] + [f"{c} {k}" for c in "LR" for k in ("|Z| ohm", "phase deg", "R ohm", "X ohm",
                                                                            "damping factor", "level change dB")])
            for i, fq in enumerate(g["f"]):
                row = [fq]
                for c in "LR":
                    d = g.get(c)
                    row += [d[k][i] for k in ("mag", "phase", "r", "x", "df", "change")] if d else [""] * 6
                w.writerow(row)
        elif m == "fr":
            # the gain's reference in its heading: against the gain at 1 kHz (the default), else the device's own
            rel = f" against {W.hz(float(g.get('normHz') or 1000.0)).replace(W.MINUS, '-')}" if g.get("norm") == "1 kHz" else ""
            g = r["graph"]
            # with the right input as the reference the device's response is L over R: its columns first, each input's
            # own then said to be against the generator (the readings above are of L over R)
            lr = r.get("reference") == "Right input" and bool(g.get("rel"))
            own = " (against the generator)" if lr else ""
            has_coh = any("coh" in (g.get(c) or {}) for c in "LR")
            keys = ("gain", "phase", "gd") + (("coh",) if has_coh else ())
            head = ["frequency Hz"] + (([f"L over R gain dB{rel}", "L over R phase deg", "L over R group delay us"]) if lr else [])
            for c in "LR":
                head += [f"{c} gain dB{rel}{own}", f"{c} phase deg{own}", f"{c} group delay us{own}"] + ([f"{c} coherence"] if has_coh else [])
            w.writerow(head)
            # every frequency either channel was read at; a channel the generator didn't play into has no response, and
            # one that wasn't read has no points: their cells are left empty (the right input as the reference is read
            # whether or not it played)
            shown = r.get("channelsRead") or (r.get("channelsPlayed") or "LR") + ("R" if r.get("reference") == "Right input" else "")
            at = {c: {fq: i for i, fq in enumerate((g.get(c) or {}).get("f") or [])} if c in shown else {} for c in "LR"}
            on_l = {fq: i for i, fq in enumerate((g.get("L") or {}).get("f") or [])}
            for fq in sorted(set(at["L"]) | set(at["R"])):
                row = [fq]
                if lr:
                    i = on_l.get(fq)
                    row += [g["rel"][k][i] if i is not None and i < len(g["rel"].get(k) or []) else "" for k in ("gain", "phase", "gd")]
                for c in "LR":
                    i = at[c].get(fq)
                    row += [g[c][k][i] if i is not None and k in g[c] and i < len(g[c][k]) else "" for k in keys]
                w.writerow(row)
            for c, d in (g.get("loop") or {}).items():
                lm = (r.get("loop") or {}).get(c, {})
                label = lm.get("label", c)
                out = "inversion taken out, " if lm.get("inverted") or not lm.get("inversionFrom") else "as measured, "
                w.writerow([])
                w.writerow(["frequency Hz", f"loop gain {label} dB", f"loop phase {label} deg ({out}unwrapped)"])
                for i, fq in enumerate(d["f"]):
                    w.writerow([fq, d["gain"][i], d["phase"][i]])
        else:
            sp = r["graph"]["spectrum"]
            n = sp["cols"]
            w.writerow(["column centre Hz", "L max dBV", "L min dBV", "R max dBV", "R min dBV"])
            for i in range(n):
                fq = (sp["fmin"] + (sp["fmax"] - sp["fmin"]) * (i + 0.5) / n if sp.get("lin")       # the columns as the axis was made
                      else sp["fmin"] * (sp["fmax"] / sp["fmin"]) ** ((i + 0.5) / n))
                w.writerow([round(fq, 3), sp["Lmx"][i] / 10, sp["Lmn"][i] / 10, sp["Rmx"][i] / 10, sp["Rmn"][i] / 10])
            if m == "thd":
                w.writerow([])
                w.writerow(["harmonic", "Hz", "L dBc", "L dBV", "L phase deg", "R dBc", "R dBV", "R phase deg"])
                for hl, hr in zip(r["channels"]["L"]["harmonics"], r["channels"]["R"]["harmonics"]):
                    w.writerow([f"H{hl['n']}", hl["hz"], hl["dbc"], hl["dbv"] if hl["dbc"] is not None else None, hl.get("phase"),
                                hr["dbc"], hr["dbv"] if hr["dbc"] is not None else None, hr.get("phase")])


def _describe_analyzer(a: dict) -> str:
    if a.get("demo"):
        text = "simulated QA403 (demo)"
    else:
        text = "QuantAsylum QA403 " + str(a.get("serial") or "")
        if a.get("firmware") is not None:
            text += f", firmware {a['firmware']}"
    if a.get("rate"):
        text += f", {int(a['rate']) // 1000} kHz"
    if a.get("calibrated"):
        text += ", calibration loaded"
    c = a.get("check384")
    if isinstance(c, dict):                            # a run at 384 kHz: the analyzer's own check it rested on
        if c.get("checkedAt"):
            text += ", 384 kHz check passed " + str(c["checkedAt"])[:10]
        elif c.get("case") == "forced":
            text += ", 384 kHz offered without a check"
    return text


def analyzer_line(recs: list, ctl) -> str:
    """The analyzer as the runs recorded it when they were measured. Runs from before that was recorded fall back to
    what is connected now, and say so."""
    seen, missing = {}, []
    for rec in recs:
        a = rec.get("analyzer")
        if a:
            seen.setdefault(_describe_analyzer(a), []).append(rec["id"])
        else:
            missing.append(rec["id"])
    parts = [k if len(seen) == 1 and not missing else f"{k} ({', '.join(v)})" for k, v in seen.items()]
    if missing:
        st = ctl.status()
        now = {"demo": st.get("demo"), "serial": st.get("serial"), "firmware": st.get("firmware"), "rate": st.get("rate"),
               "calibrated": ctl.qa is not None and ctl.qa.calibration is not None}
        parts.append(f"{_describe_analyzer(now) if st.get('connected') else 'not recorded'} "
                     f"({', '.join(missing)}: as connected when this report was made)")
    return "**Analyzer: " + ("; ".join(parts) if parts else "not recorded")
