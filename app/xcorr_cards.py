"""Cross-correlation's added cards on Noise & hum (app.present_pages): each figure beside the ordinary one it is the
counterpart of, under that one's name with "(cross-correlated)" and the mark of both inputs together (L×R), referred
exactly as that one is (the page's noise_level: its units and its DUT gain; the density input-referred where the
ordinary one is); measured with the larger side of its one-sigma beside it, or an upper bound; withheld with why;
marked where it rests on the splitter acknowledged at the run's start alone."""
from __future__ import annotations

import re
from typing import Any, Dict, List

from . import present as PR

KEY = "L×R"                       # both inputs together: the figure's one cell
ADDED = (("noise", "xnoise", "noise", True, 1.1), ("snr", "xsnr", "snr", True, 5.1),
         ("density", "xdensity", "density:1000", True, 7.05))
BOUND_WHY = "under what these averages can resolve"
REST_WHY = "rests on the splitter acknowledged at the run's start: the signal could not show it"
# a withheld card's reason in the card's few words (the whole reason is in its cell and its Detail), by what the
# reason says (app.engine XCORR_WHY)
SHORT = (("levels differ", "the inputs' levels differ"), ("not in phase", "the inputs are not in phase"),
         ("reversed", "one input is reversed"), ("carries nothing", "one input carries nothing"),
         ("splitter acknowledged", "no splitter at its start"), ("overloaded", "an input overloaded"),
         ("too few", "too few bins and averages"), ("ordinary figure", "the ordinary figure was not made"))
_NUM = re.compile(r"([−-]?)(\d+(?:\.(\d+))?)")


def _bounded(text: str, sign: str, value=None) -> str:
    """A figure's text as a bound: its number rounded outward at its own places, from the value where the text is the
    value at those places, else one place further out (another unit's figure)."""
    m = _NUM.search(str(text))
    if not m:
        return sign + str(text)
    shown = float(m.group(2)) * (-1 if m.group(1) else 1)
    dp = len(m.group(3) or "")
    step, up = 10.0 ** -dp, sign == "<"
    if value is not None and PR._ok(value) and abs(float(value) - shown) <= step / 2 + 1e-9:
        b = PR._outward(float(value), dp, up)
    else:
        b = shown + (step if up else -step)
    return sign + str(text)[:m.start()] + PR._m(b, dp) + str(text)[m.end():]


def _mark(c: Dict[str, Any], fg: Dict[str, Any], rests: bool) -> Dict[str, Any]:
    if fg.get("bound"):
        c["text"] = _bounded(c.get("text") or "", fg["bound"], c.get("value"))
        c.update(bound=fg["bound"], standing="a bound", why=REST_WHY if rests else BOUND_WHY, alt="")
    else:
        sg = float(fg["sigma"])
        c.update(alt=f"± {PR._m(sg, 2 if sg < 0.1 else 1)} dB", why=REST_WHY if rests else c.get("why", ""))
    return c


def figures(res: Dict[str, Any], got: Dict[str, Any], names: Dict[str, str]) -> List[Dict[str, Any]]:
    """The added figures of a Noise & hum result, each named after its ordinary figure."""
    from . import present_pages as PP
    x = res.get("xcorr")
    if not isinstance(x, dict) or x.get("live"):
        return []
    eg = float(got.get("extGain") or 0.0) if PR._ok(got.get("extGain")) else 0.0
    units = str(got.get("units") or "dBV")
    rests = bool(x.get("shown") and x.get("restsOnHookup"))
    n = x.get("averages")
    note = (f"Cross-correlated, {n} averages" if isinstance(n, int) else "Cross-correlated") + (
        " · rests on the splitter acknowledged at the start" if rests else "")
    out = []
    for key, fid, base, card, order in ADDED:
        fg = (x.get("figures") or {}).get(key) or {}
        name = (f"Noise, {PP.weight_words(res)}, RMS" if key == "noise" else names.get(base) or key)
        if key == "snr" and "RMS noise" in str(fg.get("name") or ""):
            name += ", RMS noise"                      # (beside an SNR read with the quasi-peak or average meter)
        name += " (cross-correlated)"
        why = (None if x.get("shown") else str(x.get("withheld") or "the signal contradicts the splitter")) or fg.get("withheld")
        short = None
        if why or fg.get("value") is None:
            if not why and not fg:
                continue
            cell = PR.cell(None, "—", why="withheld: " + str(why or "no reading"), standing="withheld")
            short = next((s for k, s in SHORT if k in str(why or "")), "no reading" if not why else "the signal contradicts the splitter")
        elif key == "noise":
            cell = _mark(PP.noise_level(float(fg["value"]) - eg, units, res, got), fg, rests)
        elif key == "snr":
            cell = _mark(PR.cell(float(fg["value"]), PR._m(float(fg["value"]), 1), "dB", "db", standing="measured"), fg, rests)
        else:
            v = fg.get("input") if PR._ok(fg.get("input")) else fg["value"]
            cell = _mark(PR.cell(float(v), PR._m(float(v), 2), "nV/√Hz", "density", standing="measured"), fg, rests)
        f = PR._figure(fid, name, {KEY: cell}, card, order, None)
        f["note"], f["_after"] = note, base
        if short:
            f["short"] = short                         # (else a withheld card says a broken stream, a converter run's reason)
        f["detail"] = [["Read from", "the cross-spectrum of IN L and IN R: the sum of its real part over the bins the ordinary "
                                     "figure sums, with its standard deviation"]]
        out.append(f)
    return out


def place(figs: List[Dict[str, Any]], added: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The ordinary figures in their order, each added one right after the figure it is the counterpart of."""
    out = list(figs)
    for f in added:
        base = f.pop("_after", None)
        at = next((i for i, g in enumerate(out) if g.get("id") == base), None)
        out.insert(len(out) if at is None else at + 1, f)
    return out
