"""LTspice's AC analysis, exported as text (File > Export data as text), as reference curves for Frequency response.

    Freq.\tV(out)\tV(fb)
    1.00000000000000e+001\t(-6.02059991327962e+000dB,-1.79999999999999e+002°)\t(...)
    ...

Each value is (gain dB, phase degrees) in the default polar format, or (real, imaginary) in the Cartesian one; a
.step analysis repeats the table after a "Step Information: R1=1k  (Run: 1/3)" line. The file may be UTF-16 (newer
LTspice) or 8-bit (Windows-1252, as the degree sign shows).

The simulator's own .raw file is read as well (binary or ASCII, LTspice IV's 8-bit header or the later UTF-16 one,
plain or "fast access", stepped or not): an AC analysis gives the same curves without the export step. A .raw holds
every node and current, so the traces wanted are named, or V(out) is taken.

A transient analysis (a .raw, or the text export whose first column is time) is read for its distortion: the last
whole cycles of the waveform are resampled evenly and each harmonic read from its own FFT bin, the way LTspice's
.four does, giving THD and the harmonics to lay beside a measured Level & distortion run."""
from __future__ import annotations

import math
import re
from typing import Dict, List, Optional

import numpy as np

NUM = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
POLAR = re.compile(rf"\(\s*({NUM})\s*dB\s*,\s*({NUM})\s*(?:°|deg|\xb0)?\s*\)")
CART = re.compile(rf"\(\s*({NUM})\s*,\s*({NUM})\s*\)")
STEP = re.compile(r"Step Information:\s*(.*?)\s*(?:\(Run:.*\))?\s*$", re.I)
MAX_POINTS = 20000                 # per trace: more than any display needs (a dense sweep is thinned evenly)


class LtspiceError(ValueError):
    pass


def decode(raw: bytes) -> str:
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff") or (len(raw) > 3 and raw[1:2] == b"\x00" and raw[3:4] == b"\x00"):
        return raw.decode("utf-16")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252")


def parse(text: str) -> List[dict]:
    """Traces: [{name, step, f, gain, phase}] with f in Hz, gain in dB and phase in degrees, one per column and step."""
    lines = [ln.rstrip("\r\n") for ln in text.splitlines() if ln.strip()]
    if not lines:
        raise LtspiceError("the file is empty")
    head = lines[0].split("\t")
    if not head[0].strip().lower().startswith("freq"):
        if head[0].strip().lower().startswith("time"):
            raise LtspiceError("this is a transient analysis (time, not frequency): export an AC analysis instead")
        raise LtspiceError("not an LTspice AC export: the first column should be Freq.")
    names = [h.strip() for h in head[1:]]
    if not names:
        raise LtspiceError("no traces in the file: add a trace to the plot before exporting")
    traces: List[dict] = []
    step: Optional[str] = None
    cur: Dict[str, dict] = {}

    def flush():
        for n in names:
            t = cur.get(n)
            if t and t["f"]:
                traces.append(t)
        cur.clear()

    for ln in lines[1:]:
        m = STEP.match(ln)
        if m:
            flush()
            step = m.group(1).strip() or None
            continue
        cols = ln.split("\t")
        try:
            f = float(cols[0])
        except ValueError:
            continue
        for n, v in zip(names, cols[1:]):
            p = POLAR.search(v)
            if p:
                g, ph = float(p.group(1)), float(p.group(2))
            else:
                c = CART.search(v)
                if not c:
                    try:                                     # a plain number: a magnitude, as volts
                        x = float(v)
                    except ValueError:
                        continue
                    g, ph = (20 * math.log10(abs(x)) if x else -300.0), (0.0 if x >= 0 else 180.0)
                else:
                    re_, im = float(c.group(1)), float(c.group(2))
                    mag = math.hypot(re_, im)
                    g, ph = (20 * math.log10(mag) if mag else -300.0), math.degrees(math.atan2(im, re_))
            t = cur.setdefault(n, {"name": n, "step": step, "f": [], "gain": [], "phase": []})
            t["f"].append(f)
            t["gain"].append(g)
            t["phase"].append(ph)
    flush()
    if not traces:
        raise LtspiceError("no data rows: is it an AC analysis exported as text?")
    for t in traces:
        if any(b <= a for a, b in zip(t["f"], t["f"][1:])):
            order = sorted(range(len(t["f"])), key=lambda i: t["f"][i])
            for k in ("f", "gain", "phase"):
                t[k] = [t[k][i] for i in order]
        n = len(t["f"])
        if n > MAX_POINTS:
            keep = [round(i * (n - 1) / (MAX_POINTS - 1)) for i in range(MAX_POINTS)]
            for k in ("f", "gain", "phase"):
                t[k] = [t[k][i] for i in keep]
        t["f"] = [float(f"{v:.6g}") for v in t["f"]]
        t["gain"] = [round(v, 4) for v in t["gain"]]
        t["phase"] = [round(v, 3) for v in t["phase"]]
    return traces


# -- the simulator's .raw file ----------------------------------------------------------------------------------------
MAX_RAW_POINTS = 20_000_000


def is_raw(data: bytes) -> bool:
    return data[:6] == b"Title:" or data[:12] == "Title:".encode("utf-16-le")


def read_raw(data: bytes) -> dict:
    """An LTspice .raw file: {plot, flags, names, types, x, cols, steps}. x is the first variable (frequency or time,
    real), cols the others by column (complex for an AC analysis), steps the [start, end) rows of each .step run."""
    wide = data[:12] == "Title:".encode("utf-16-le")
    enc = "utf-16-le" if wide else "latin-1"
    at, binary, mlen = -1, True, 0
    for marker, is_bin in (("Binary:\n", True), ("Values:\n", False)):
        at = data.find(marker.encode(enc))
        if at >= 0:
            binary, mlen = is_bin, len(marker.encode(enc))
            break
    if at < 0:
        raise LtspiceError("not an LTspice .raw file: it has no Binary: or Values: section")
    head, body = data[:at].decode(enc, errors="replace"), data[at + mlen:]
    fields, names, types, in_vars = {}, [], [], False
    for ln in head.splitlines():
        if in_vars:
            parts = ln.split()
            if len(parts) >= 3 and parts[0].isdigit():
                names.append(parts[1])
                types.append(parts[2])
            continue
        if ln.strip().lower().startswith("variables:"):
            in_vars = True
            continue
        k, _, v = ln.partition(":")
        fields[k.strip().lower()] = v.strip()
    try:
        nv, n = int(fields["no. variables"]), int(fields["no. points"])
    except (KeyError, ValueError):
        raise LtspiceError("the .raw file's header doesn't say how many variables and points it holds")
    if nv != len(names) or nv < 2 or n < 1:
        raise LtspiceError("the .raw file's header and its list of variables disagree")
    if n > MAX_RAW_POINTS:
        raise LtspiceError(f"{n} points: too many to read")
    flags = fields.get("flags", "").lower().split()
    cplx, fast = "complex" in flags, "fastaccess" in flags
    try:
        if not binary:
            vals = [ln.split("\t")[-1].strip() for ln in body.decode(enc, errors="replace").splitlines() if ln.strip()]
            if len(vals) < n * nv:
                raise LtspiceError("the .raw file is cut short")
            if cplx:
                flat = np.array([complex(*(float(q) for q in v.split(","))) for v in vals[:n * nv]])
            else:
                flat = np.array([float(v) for v in vals[:n * nv]])
            arr = flat.reshape(n, nv)
            x, cols = arr[:, 0].real.copy(), arr[:, 1:]
        elif cplx or "double" in flags:
            dt = np.dtype("<c16" if cplx else "<f8")
            if len(body) < n * nv * dt.itemsize:
                raise LtspiceError("the .raw file is cut short")
            arr = np.frombuffer(body, dt, n * nv)
            arr = arr.reshape(nv, n).T if fast else arr.reshape(n, nv)
            x, cols = arr[:, 0].real.copy(), arr[:, 1:]
        else:                                          # a transient: time as a double, everything else as floats
            if len(body) < n * (8 + 4 * (nv - 1)):
                raise LtspiceError("the .raw file is cut short")
            if fast:
                x = np.frombuffer(body, "<f8", n).copy()
                cols = np.frombuffer(body, "<f4", n * (nv - 1), 8 * n).reshape(nv - 1, n).T.astype(float)
            else:
                rec = np.frombuffer(body, np.dtype([("x", "<f8"), ("v", "<f4", (nv - 1,))]), n)
                x, cols = rec["x"].copy(), rec["v"].astype(float)
    except ValueError as e:
        raise LtspiceError(f"the .raw file's data can't be read ({e})")
    if not cplx:
        x = np.abs(x)                                  # a compressed transient marks some points with a negative time
    cuts = [0] + [int(i) + 1 for i in np.nonzero(np.diff(x) < 0)[0]] + [n]
    return {"plot": fields.get("plotname", ""), "flags": flags, "names": names, "types": types, "x": x, "cols": cols,
            "steps": [(a, b) for a, b in zip(cuts, cuts[1:]) if b > a], "complex": cplx}


def _pick(names: List[str], types: List[str], want: Optional[List[str]]) -> List[int]:
    """The columns to take (indices into names, never 0): the ones named, or V(out), or the first few voltages."""
    lower = {nm.lower(): i for i, nm in enumerate(names) if i}
    if want:
        out = []
        for w in want:
            i = lower.get(str(w).strip().lower())
            if i is None:
                raise LtspiceError(f"no trace {w!r} in the file: it has " + ", ".join(names[1:31]) + ("…" if len(names) > 31 else ""))
            out.append(i)
        return out
    if "v(out)" in lower:
        return [lower["v(out)"]]
    volts = [i for i in range(1, len(names)) if types[i].lower() == "voltage"]
    return (volts or list(range(1, len(names))))[:6]


def _thin(t: dict) -> dict:
    n = len(t["f"])
    if n > MAX_POINTS:
        keep = [round(i * (n - 1) / (MAX_POINTS - 1)) for i in range(MAX_POINTS)]
        for k in ("f", "gain", "phase"):
            t[k] = [t[k][i] for i in keep]
    t["f"] = [float(f"{v:.6g}") for v in t["f"]]
    t["gain"] = [round(float(v), 4) for v in t["gain"]]
    t["phase"] = [round(float(v), 3) for v in t["phase"]]
    return t


def raw_ac(R: dict, want: Optional[List[str]] = None) -> List[dict]:
    """A .raw AC analysis as the text export's traces: [{name, step, f, gain, phase}]."""
    out = []
    for i in _pick(R["names"], R["types"], want):
        for k, (a, b) in enumerate(R["steps"]):
            v = R["cols"][a:b, i - 1]
            f = R["x"][a:b]
            keep = f > 0
            mag = np.abs(v[keep])
            gain = np.where(mag > 0, 20 * np.log10(np.maximum(mag, 1e-300)), -300.0)
            out.append(_thin({"name": R["names"][i], "step": f"step {k + 1}" if len(R["steps"]) > 1 else None,
                              "f": list(f[keep]), "gain": list(gain), "phase": list(np.degrees(np.angle(v[keep])))}))
    if not any(t["f"] for t in out):
        raise LtspiceError("no points in the AC analysis")
    return out


# -- a transient: the waveform's harmonics ----------------------------------------------------------------------------
MAX_HARMONIC = 20
PER_CYCLE = 1024                    # samples a cycle after resampling: harmonics far past the 20th, no aliasing to speak of


def parse_transient(text: str) -> List[dict]:
    """A transient exported as text: [{name, step, t, v}] (arrays), one per column and step."""
    lines = [ln.rstrip("\r\n") for ln in text.splitlines() if ln.strip()]
    if not lines or not lines[0].split("\t")[0].strip().lower().startswith("time"):
        raise LtspiceError("not a transient export: the first column should be time")
    names = [h.strip() for h in lines[0].split("\t")[1:]]
    if not names:
        raise LtspiceError("no traces in the file: add a trace to the plot before exporting")
    out, step, rows = [], None, []

    def flush():
        if rows:
            a = np.array(rows, dtype=float)
            for j, nm in enumerate(names):
                out.append({"name": nm, "step": step, "t": a[:, 0], "v": a[:, j + 1]})
            rows.clear()

    for ln in lines[1:]:
        m = STEP.match(ln)
        if m:
            flush()
            step = m.group(1).strip() or None
            continue
        cols = ln.split("\t")
        try:
            row = [float(c) for c in cols[:len(names) + 1]]
        except ValueError:
            continue
        if len(row) == len(names) + 1:
            rows.append(row)
    flush()
    if not out:
        raise LtspiceError("no data rows in the transient export")
    return out


def raw_transient(R: dict, want: Optional[List[str]] = None) -> List[dict]:
    out = []
    for i in _pick(R["names"], R["types"], want)[:None if want else 1]:
        for k, (a, b) in enumerate(R["steps"]):
            out.append({"name": R["names"][i], "step": f"step {k + 1}" if len(R["steps"]) > 1 else None,
                        "t": R["x"][a:b], "v": R["cols"][a:b, i - 1].real.astype(float)})
    return out


def transient_thd(t, v, f0: Optional[float] = None, cycles: Optional[int] = None, max_harmonic: Optional[int] = None) -> dict:
    """The distortion of a simulated waveform. The fundamental is `f0`, or found (the spectrum's largest line, made
    exact from the zero crossings); the last whole cycles (`cycles`, or those in the record's second half, the start-up
    left out) are resampled evenly and each harmonic read from its own FFT bin."""
    t, v = np.asarray(t, dtype=float), np.asarray(v, dtype=float)
    for _ in range(4):                                  # times must rise: drop the points that don't
        if len(t) < 2:
            break
        keep = np.concatenate([[True], np.diff(t) > 0])
        if keep.all():
            break
        t, v = t[keep], v[keep]
    if len(t) < 16 or not t[-1] > t[0]:
        raise LtspiceError("the transient is too short to analyse")
    span = t[-1] - t[0]
    found = f0 is None                                  # found here, so refined here; a typed one is taken as it is
    if f0 is None:
        half = t[0] + span / 2
        n = int(min(1 << 18, max(4096, 1 << int(np.ceil(np.log2(len(t) * 4))))))
        grid = np.linspace(half, t[-1], n, endpoint=False)
        y = np.interp(grid, t, v)
        y = y - y.mean()
        spec = np.abs(np.fft.rfft(y * np.hanning(n)))
        k = int(np.argmax(spec[1:])) + 1
        coarse = k / (span / 2)
        if not spec[k] > 0:
            raise LtspiceError("the waveform is flat: there is no tone in it")
        up = np.nonzero((y[:-1] < 0) & (y[1:] >= 0))[0]
        f0 = coarse
        if len(up) >= 2:
            cross = grid[up] + (grid[1] - grid[0]) * (-y[up]) / (y[up + 1] - y[up])
            fz = (len(cross) - 1) / (cross[-1] - cross[0])
            if abs(fz / coarse - 1) < 0.5 / max(1, k) + 0.02:
                f0 = fz
        # kept as found: rounded to five figures, 'whole' cycles of a simulation at 1234.5678 Hz weren't whole, and the
        # fundamental leaked into the harmonics (a pure sine read THD -86 dB)
        f0 = float(f0)
    f0 = float(f0)
    if found:
        f0 = _refine_f0(t, v, f0, span)
    if not f0 > 0:
        raise LtspiceError("the fundamental must be above 0 Hz")
    fit = int(np.floor(span * f0 * (1 + 1e-9)))
    if fit < 1:
        raise LtspiceError(f"the transient is shorter than one cycle of {f0:g} Hz")
    m = int(cycles) if cycles else max(1, fit // 2)
    m = max(1, min(m, fit, 4096))
    n = m * PER_CYCLE
    grid = t[-1] - (m / f0) + np.arange(n) / (f0 * PER_CYCLE)
    y = np.interp(grid, t, v)
    spec = np.fft.rfft(y) / n * 2
    a1 = abs(spec[m])
    if not a1 > 0:
        raise LtspiceError(f"there is nothing at {f0:g} Hz in the waveform")
    p1 = np.angle(spec[m])
    harm, power = [], 0.0
    top_h = int(max_harmonic) if max_harmonic else MAX_HARMONIC       # as Maximum harmonic order has it (H2-H20 read 0.55 dB over L&D's default)
    for h in range(2, top_h + 1):
        if h * m >= len(spec):
            break
        c = spec[h * m]
        amp = abs(c)
        power += amp * amp
        rel = np.degrees(np.angle(c) - h * p1) - (h - 1) * 90.0     # as sines: sin(wt) and sin(h wt + phase), as measured runs have it
        harm.append({"n": h, "hz": round(h * f0, 4), "dbc": round(20 * math.log10(max(amp / a1, 1e-15)), 2),
                     "dbv": round(20 * math.log10(max(amp / math.sqrt(2), 1e-15)), 2),
                     "phase": round(float((rel + 180) % 360 - 180), 1)})
    ratio = math.sqrt(power) / a1
    two = slice(n - 2 * PER_CYCLE, n) if m >= 2 else slice(0, n)
    wave = y[two][::4]
    return {"f0": f0, "cycles": m, "harmonicsCounted": top_h, "vrms": round(a1 / math.sqrt(2), 9), "dbv": round(20 * math.log10(a1 / math.sqrt(2)), 3),
            "dc": round(float(spec[0].real / 2), 9), "thd": round(20 * math.log10(max(ratio, 1e-15)), 2), "thdPct": float(f"{100 * ratio:.4g}"),
            "harmonics": harm, "points": int(len(t)), "wave": {"dt": 4 / (f0 * PER_CYCLE), "v": [float(f"{x:.6g}") for x in wave]}}


def _refine_f0(t: np.ndarray, v: np.ndarray, f0: float, span: float) -> float:
    """f0 refined to where the fundamental leaks least into the bins beside it, over a few whole cycles."""
    best = (None, f0)
    for _ in range(3):
        grid = f0 * (1 + np.linspace(-2e-5, 2e-5, 21))
        for cand in grid:
            m = max(1, int(np.floor(span * cand)) // 2)
            m = min(m, 64)
            n = m * 256
            g = t[-1] - (m / cand) + np.arange(n) / (cand * 256)
            y = np.interp(g, t, v)
            sp = np.abs(np.fft.rfft(y))
            leak = (sp[m - 1] + sp[m + 1]) / max(sp[m], 1e-30)
            if best[0] is None or leak < best[0]:
                best = (leak, float(cand))
        f0 = best[1]
    # a frequency within a part in a million of a round figure is that figure (the refinement's own wobble is less than the
    # leakage it minimises; a simulation at 1000 Hz reads 1000 Hz, not 999.99998)
    rounded = float(f"{best[1]:.6g}")
    return rounded if abs(rounded / best[1] - 1.0) < 1e-6 else best[1]


def load(data: bytes, want: Optional[List[str]] = None, f0: Optional[float] = None, cycles: Optional[int] = None, max_harmonic: Optional[int] = None) -> dict:
    """Whatever LTspice wrote: {kind: "ac", traces: [{name, step, f, gain, phase}]} for an AC analysis (text export or
    .raw), {kind: "tran", traces: [{name, step, f0, thd, harmonics, ...}]} for a transient; available: the traces a
    .raw holds."""
    if is_raw(data):
        R = read_raw(data)
        avail = R["names"][1:]
        first = R["names"][0].lower()
        if R["complex"] and first.startswith("freq"):
            return {"kind": "ac", "traces": raw_ac(R, want), "available": avail}
        if not R["complex"] and first == "time":
            waves = raw_transient(R, want)
        else:
            raise LtspiceError(f"this is {R['plot'] or 'an analysis'} that can't be used: an AC analysis or a transient can")
    else:
        text = decode(data)
        first = text.lstrip().split("\t")[0].strip().lower()
        if not first.startswith("time"):
            return {"kind": "ac", "traces": parse(text), "available": None}
        waves, avail = parse_transient(text), None
        if want:
            lower = [str(w).strip().lower() for w in want]
            waves = [w for w in waves if w["name"].lower() in lower]
            if not waves:
                raise LtspiceError("none of the traces named are in the file")
    out = []
    for w in waves[:24]:
        r = transient_thd(w["t"], w["v"], f0, cycles, max_harmonic)
        out.append(dict(r, name=w["name"], step=w["step"]))
    return {"kind": "tran", "traces": out, "available": avail}
