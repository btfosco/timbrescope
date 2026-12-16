"""Cross-correlation's added cards and rows (app.present for Level & distortion, app.present_pages for Noise & hum):
each cross-correlated figure beside the ordinary one it is read like, under the name of that one with
"(cross-correlated)", under the mark of both inputs together (L×R); measured with its one-sigma beside it, or an
upper bound; withheld with why; marked where it rests on the splitter hookup alone. The figures that compare the two
inputs as two device channels say once why they are not made."""
from __future__ import annotations

from typing import Any, Dict, List

from . import present as PR

KEY = "L×R"                       # both inputs together: the figure's one cell
# result key -> (figure id, the ordinary figure's id it stands beside, on a card, order offset)
THD = (("thd", "xthd", True, 2.1), ("thdn", "xthdn", True, 3.1), ("snr", "xsnr", True, 4.1), ("noise", "xnoise", False, 21.5))
NOISE = (("noise", "xnoise", True, 1.1), ("snr", "xsnr", True, 5.1), ("hiss", "xhiss", True, 6.1), ("density", "xdensity", True, 7.05))
PAIRED = ("match", "xtalk")       # comparing the inputs as two device channels: both inputs carry one channel
PAIRED_WHY = "not made: both inputs carry one channel"
BOUND_WHY = "under what these averages can resolve"
REST_WHY = "rests on the splitter hookup: the signal could not show it"


def _cell(fg: Dict[str, Any], rests: bool) -> Dict[str, Any]:
    unit = fg.get("unit") or ""
    dp = 2 if unit == "nV/√Hz" else 1
    v = fg.get("value")
    if v is None:
        return PR.cell(None, "—", why="no reading", standing="not measured")
    kind = "density" if unit == "nV/√Hz" else "dbv" if unit == "dBV" else "db"
    if fg.get("bound"):
        up = fg["bound"] == "<"
        b = PR._outward(float(v), dp, up)
        return PR.cell(b, fg["bound"] + PR._m(b, dp), unit, kind, bound=fg["bound"], standing="a bound",
                       why=REST_WHY if rests else BOUND_WHY)
    return PR.cell(float(v), PR._m(float(v), dp), unit, kind, standing="measured", alt=f"± {PR._m(float(fg['sigma']), 1)} dB",
                   why=REST_WHY if rests else "")


def figures(m: str, res: Dict[str, Any], names: Dict[str, str]) -> List[Dict[str, Any]]:
    """The added figures of a result, each named after its ordinary figure (names: the ordinary figure's id -> its name)."""
    x = res.get("xcorr")
    if not isinstance(x, dict) or x.get("live"):
        return []
    n = x.get("averages")
    note = (f"Cross-correlated, {n} averages" if isinstance(n, int) else "Cross-correlated") + (
        " · rests on the splitter hookup" if x.get("shown") and x.get("restsOnHookup") else "")
    out = []
    for key, fid, card, order in (THD if m == "thd" else NOISE):
        base = {"xthd": "thd", "xthdn": "thdn", "xsnr": "snr", "xnoise": "noiseLevel" if m == "thd" else "noise",
                "xhiss": "hiss", "xdensity": "density:1000"}[fid]
        name = (names.get(base) or (x.get("figures") or {}).get(key, {}).get("name") or key) .replace(" (cross-correlated)", "") + " (cross-correlated)"
        fg = (x.get("figures") or {}).get(key)
        if not x.get("shown"):
            cell = PR.cell(None, "—", why="withheld: " + str(x.get("withheld") or "the signal contradicts the splitter hookup"),
                           standing="withheld")
        elif not fg:
            continue
        else:
            cell = _cell(fg, bool(x.get("restsOnHookup")))
        f = PR._figure(fid, name, {KEY: cell}, card, order, "tone" if m == "thd" else None)
        f["note"], f["_after"] = note, base
        if fg and fg.get("note"):
            f["note"] += "; " + fg["note"]
        out.append(f)
    return out


def paired(figs: List[Dict[str, Any]], res: Dict[str, Any]) -> None:
    """Gain matching and crosstalk, where both inputs carry one channel: a dash and why, in their one place."""
    x = res.get("xcorr")
    if not isinstance(x, dict) or x.get("live"):
        return
    for f in figs:
        if f.get("id") in PAIRED:
            f["per"] = {k: PR.cell(None, "—", why=PAIRED_WHY, standing="not measured") for k in (f.get("per") or {"LR": None})}
            f["standing"], f["why"] = "not measured", PAIRED_WHY


def place(figs: List[Dict[str, Any]], added: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The ordinary figures in their order, each added one right after the figure it is read like (at the end where
    that one is not shown)."""
    out = list(figs)
    for f in added:
        base = f.pop("_after", None)
        at = next((i for i, g in enumerate(out) if g.get("id") == base), None)
        out.insert(len(out) if at is None else at + 1, f)
    return out
