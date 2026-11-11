"""LTspice's AC analysis, exported as text (File > Export data as text), as reference curves for Frequency response.

    Freq.\tV(out)\tV(fb)
    1.00000000000000e+001\t(-6.02059991327962e+000dB,-1.79999999999999e+002°)\t(...)
    ...

Each value is (gain dB, phase degrees) in the default polar format, or (real, imaginary) in the Cartesian one; a
.step analysis repeats the table after a "Step Information: R1=1k  (Run: 1/3)" line. The file may be UTF-16 (newer
LTspice) or 8-bit (Windows-1252, as the degree sign shows). Transient exports (time, not frequency) are refused: there
is nothing to compare a response with."""
from __future__ import annotations

import math
import re
from typing import Dict, List, Optional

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
