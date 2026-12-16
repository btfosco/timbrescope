"""A cross-correlated result as Level & distortion and Noise & hum show it (app.present calls apply on the page's
presentation): one device channel's figures, named by its channel, not two inputs'; each band figure against what the
averages leave of the analyzer's own noise, "<" where the reading is within that floor (">" for a ratio over the
noise) and "limited by the analyzer" within 9.54 dB of it; every card saying it is cross-correlated and over how many
averages. A result whose same-signal check did not pass shows its inputs' power averages, each card saying so."""
from __future__ import annotations

import re
from typing import Any, Dict, Optional

from . import present as PR

# figure id -> (the standing it takes, from the engine's chans[c]["xcorr"], and whether its bound is ">" (a ratio of
# the tone over the noise: the higher, the better))
THD_FIGURES = {"thdn": ("thdn", False), "thdnLevel": ("thdn", False), "sinad": ("thdn", True), "enob": ("thdn", True),
               "snr": ("noise", True), "noiseLevel": ("noise", False), "density:1000": ("density", False)}
NOISE_FIGURES = {"noise": ("rms", False), "rms": ("rms", False), "a": ("a", False), "c": ("c", False),
                 "unweighted": ("unweighted", False), "itu468": ("itu468", False), "hiss": ("hiss", False),
                 "band:audio": ("band:audio", False), "band:noHum": ("band:noHum", False), "band:wide": ("band:wide", False),
                 "snr": ("rms", True), "snrRated": ("rms", True), "density:1000": ("density", False)}
# read from one input's waveform (or from power-averaged extra acquisitions), never from the cross-spectrum
ONE_INPUT = ("rmsWide", "asym", "crest", "snrMeasured", "dynamicRange", "blocksMax", "blocksMean", "blocksSd", "offset")
# between the two inputs, which carry one signal: nothing to read
DROPPED = ("match", "xtalk", "ownMargin")
CHANNEL = {"L": "left", "R": "right"}
_NUM = re.compile(r"([−-]?)(\d+(?:\.(\d+))?)")


def words(res: Dict[str, Any]) -> str:
    """'cross-correlated, 64 averages' (the effective number where blocks overlapped)."""
    x = res.get("xcorr") or {}
    n = x.get("averages")
    eff = x.get("effectiveAverages")
    if PR._ok(eff) and PR._ok(n) and abs(float(eff) - float(n)) > 0.05:
        return f"cross-correlated, {int(n)} averages ({PR._m(float(eff), 1)} in effect)"
    return f"cross-correlated, {int(n)} averages" if PR._ok(n) else "cross-correlated"


def _bounded(text: str, up: bool, value: Optional[float] = None) -> str:
    """A figure's text as a bound ("<" up, ">" not): its first number rounded outward at its own places, from the
    value where the text is the value at those places, else one place further out than the text (another unit's
    figure, whose value the cell does not hold), so the bound is never short of the reading."""
    m = _NUM.search(str(text))
    if not m:
        return str(text)
    neg = m.group(1) != ""
    shown = float(m.group(2)) * (-1 if neg else 1)
    dp = len(m.group(3) or "")
    step = 10.0 ** -dp
    if value is not None and PR._ok(value) and abs(float(value) - shown) <= step / 2 + 1e-9:
        b = PR._outward(float(value), dp, up)
    else:
        b = shown + (step if up else -step)
    return ("<" if up else ">") + str(text)[:m.start()] + PR._m(b, dp) + str(text)[m.end():]


def _apply_standing(c: Dict[str, Any], st: Optional[Dict[str, Any]], greater: bool, n: Any) -> None:
    if not isinstance(c, dict) or c.get("value") is None or not isinstance(st, dict):
        return
    if c.get("standing") in ("clipped", "withheld"):
        return
    floor = f"what {int(n)} averages leave of the analyzer's own noise" if PR._ok(n) else "the cross-correlation's floor"
    if st.get("standing") == "under":
        c["text"] = _bounded(c.get("text") or "", not greater, c.get("value"))
        if c.get("alt") and not greater:
            c["alt"] = _bounded(c["alt"], True)
        c.update(bound=">" if greater else "<", standing="limited by the analyzer",
                 why=f"within {floor}: the device is at least this good")
    elif st.get("standing") == "close":
        mg = st.get("marginDb")
        c.update(standing="limited by the analyzer",
                 why=(f"only {PR._m(float(mg), 1)} dB above {floor}: part of it is that residual" if PR._ok(mg)
                      else f"near {floor}: part of it is that residual"))


def _one(per: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The one channel's cell of a figure whose two inputs read alike (merged as LR) or the first input's."""
    if not isinstance(per, dict):
        return None
    return per.get("LR") or per.get("L")


def apply(m: str, out: Dict[str, Any], res: Dict[str, Any]) -> None:
    x = res.get("xcorr") or {}
    if not isinstance(x, dict) or not x:
        return
    said = words(res)
    figs = out.get("figures") or []
    if not x.get("applied"):
        ck = x.get("check") or {}
        why = "not confirmed" if ck.get("outcome") == "unconfirmed" else "failed"
        for f in figs:
            f["note"] = "; ".join(w for w in (f.get("note"), f"Power average: the cross-correlation's check {why}") if w)
        out["pageNote"] = "; ".join(w for w in (out.get("pageNote"), "Not cross-correlated: one signal on both inputs was "
                                                + ("not confirmed" if why == "not confirmed" else "not found")
                                                + ", so each input's power average is shown (Checks says why).") if w)
        return
    dev = x.get("channel") or "L"
    table = THD_FIGURES if m == "thd" else NOISE_FIGURES
    stands = (((res.get("channels") or {}).get("L") or {}).get("xcorr")) or {}
    n = x.get("averages")
    shown = []
    for f in figs:
        if f.get("id") in DROPPED:
            continue
        c = _one(f.get("per"))
        if c is None:
            shown.append(f)
            continue
        c = dict(c)
        fid = f.get("id")
        if fid in table:
            key, greater = table[fid]
            st = stands.get(key) if key != "density" else (stands.get("density") or {}).get("1000")
            _apply_standing(c, st, greater, n)
        if fid in ONE_INPUT and c.get("value") is not None and not c.get("why"):
            c["why"] = "IN L alone, not cross-correlated"
        f["per"] = {dev: c}
        f["standing"], f["why"] = c.get("standing"), c.get("why", "")
        if fid not in ONE_INPUT:
            f["note"] = "; ".join(w for w in (f.get("note"), said[0].upper() + said[1:]) if w)
        shown.append(f)
    out["figures"] = shown
    out["missing"] = [x for x in out.get("missing") or [] if x.get("id") not in DROPPED]
    sup = x.get("suppressionDb")
    out["pageNote"] = "; ".join(w for w in (out.get("pageNote"), (
        f"Cross-correlated: the device's {CHANNEL.get(dev, dev)} channel, fed to both inputs; {int(n) if PR._ok(n) else ''} "
        f"averages take the analyzer's own noise {PR._m(float(sup), 1) if PR._ok(sup) else '—'} dB down, not its distortion.")) if w)
    for k in out.get("checks") or []:
        k["bears"] = [b for b in k.get("bears") or [] if b not in DROPPED]

