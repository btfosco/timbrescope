"""The hookup, drawn: one description of the wiring, made from the very parts the hookup's key and checks are made from
(Controller._hookup_parts and _dac_hookup_parts), so a drawing never shows a connection the confirmation does not name.
The window draws it with one function (pages.js, QA.hookupDraw) on the hookup sheet, in the guide and in a prompt that
changes the bench, across the page where there is room and down it where there is not.

A description is plain JSON:
    blocks: the boxes in the chain's order, each {id, title, sub, pins, changed}; a pin is {id, label, side ("l": its
            left edge, where something comes in; "r": its right edge, where something goes out), ch ("L", "R" or ""),
            row (0 to 3: L+, L−, R+, R−, so that what is connected lines up), state}. state: "used"; "open" (nothing on
            it); "cap" (a 50 ohm terminator on it); "short" (a shorting cap); "term" (a device's input terminated or shorted); "listens" (an input reading a channel
            that is not played).
    links:  plain cables between two boxes with no pins ({from, to, label}: the computer's USB to the DAC).
    leads:  {from, to, ch, dashed, mark, changed}: from a pin to a pin; dashed for a return (the shield) or a channel
            that is not played; mark: what sits on the lead (an attenuator, a gain, a series resistor); changed: what a
            prompt asks to be changed, drawn heavier.
    apart:  boxes drawn apart with nothing leading to them ({title, sub}): the analyzer's outputs in a DAC's hookup.
    label:  the whole hookup in one sentence, for a screen reader.

`bench`, given by a prompt, is a change to the hookup the prompt asks for at the bench (the drawing of the state to
reach): {"load": ohms}, {"series": ohms}, {"tee": True}, {"imbalance": "+" or "−"}, {"swap": True}, {"shorted": True},
{"off": True}, {"terminated": True} (the device's inputs terminated, nothing from the analyzer's outputs: Noise & hum).
Without it the drawing is the hookup as confirmed. The characterisation's steps have wirings of their own, whatever the
project's (characterisation())."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

MINUS = "−"
ROWS = {("L", "+"): 0, ("L", MINUS): 1, ("R", "+"): 2, ("R", MINUS): 3}


def _ohms(r: float) -> str:
    return f"{r:g} Ω"


def _db(g: float) -> str:
    return ("+" if g > 0 else MINUS) + f"{abs(g):g} dB"


def _pin(pid: str, label: str, side: str, ch: str = "", row: int = 0, state: str = "used") -> Dict[str, Any]:
    return {"id": pid, "label": label, "side": side, "ch": ch, "row": row, "state": state}


def _lead(a: str, b: str, ch: str, dashed: bool = False, mark: Optional[str] = None, changed: bool = False) -> Dict[str, Any]:
    return {"from": a, "to": b, "ch": ch, "dashed": dashed, "mark": mark, "changed": changed}


def _inputs(balanced: bool, capped: Optional[List[str]] = None, title: str = "QA403 inputs") -> Dict[str, Any]:
    """The analyzer's inputs: all four legs, the unused half of each pair capped when they are unbalanced."""
    pins = []
    for c in "LR":
        for leg in ("+", MINUS):
            cap = (not balanced and leg == MINUS) or (capped is not None and f"IN {c}{leg}" in capped)
            pins.append(_pin(f"IN {c}{leg}", f"IN {c}{leg}", "l", c, ROWS[(c, leg)], "cap" if cap else "used"))
    return {"id": "in", "title": title, "sub": "balanced" if balanced else "unbalanced", "pins": pins, "changed": False}


def _finish(d: Dict[str, Any]) -> Dict[str, Any]:
    """Pins that no lead reaches marked open (an output) or left as they are (an input: capped, or listening), and
    the sentence for a screen reader."""
    ends = {x["from"] for x in d["leads"]} | {x["to"] for x in d["leads"]}
    for b in d["blocks"]:
        b["pins"].sort(key=lambda q: (q["side"], q["row"]))
    for b in d["blocks"]:
        for p in b["pins"]:
            if p["id"] not in ends and p["state"] == "used":
                p["state"] = "open"
    pins = {p["id"]: p["label"] for b in d["blocks"] for p in b["pins"]}
    said = [f"{pins.get(x['from'], x['from'])} to {pins.get(x['to'], x['to'])}" + (f" ({x['mark']})" if x["mark"] else "")
            for x in d["leads"]]
    caps = [p["label"] for b in d["blocks"] for p in b["pins"] if p["state"] == "cap"]
    shorts = [p["label"] for b in d["blocks"] for p in b["pins"] if p["state"] == "short"]
    terms = [p["label"] for b in d["blocks"] for p in b["pins"] if p["state"] == "term"]
    d["label"] = ("; ".join(said) if said else "Nothing connected") + (
        "; 50 Ω caps on " + ", ".join(caps) if caps else "") + (
        "; shorting caps on " + ", ".join(shorts) if shorts else "") + (
        "; the device's " + " and ".join(terms) + " terminated" if terms else "") + "".join(
        f"; {a['title']}: {a['sub']}" for a in d["apart"]) + "."
    return d


def analogue(p: Dict[str, Any], bench: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The hookup of the analyzer's outputs, what they feed and its inputs, from Controller._hookup_parts: the outputs'
    and inputs' wiring, the channels that play, what is connected (nothing, a device, the impedance jig), the device's
    name, its load and the load's rating, the jig's series resistor, the gain before the inputs and the attenuator
    after the outputs."""
    bench = bench or {}
    out_bal, in_bal = p["out"] == "balanced", p["in"] == "balanced"
    plays = str(p["channels"])
    dut = p["dut"]
    blocks: List[Dict[str, Any]] = []
    leads: List[Dict[str, Any]] = []
    outs = {"id": "out", "title": "QA403 outputs", "sub": "balanced" if out_bal else "unbalanced", "pins": [
        _pin(f"OUT {c}{leg}", f"OUT {c}{leg}", "r", c, ROWS[(c, leg)]) for c in "LR" for leg in ("+", MINUS)], "changed": False}
    if bench.get("shorted") or bench.get("off"):
        # the inputs on their own: shorting caps on all four (or nothing on them), the outputs unconnected
        ins = _inputs(False, ["IN L+", "IN L" + MINUS, "IN R+", "IN R" + MINUS] if bench.get("shorted") else [])
        ins["sub"] = "shorting caps on all four" if bench.get("shorted") else "nothing connected"
        if not bench.get("shorted"):
            for q in ins["pins"]:
                q["state"] = "open"
        d = {"blocks": [ins], "links": [], "leads": [],
             "apart": [{"title": "QA403 outputs", "sub": "OUT L±, R±: leave unconnected"}]}
        return _finish(d)
    ins = _inputs(in_bal)
    pad = p.get("pad")
    ext = p.get("ext") or (0.0, 0.0)
    if dut == "jig":
        rs = float(p.get("rs") or 0)
        name = str(p.get("device") or "").strip() or "the part"
        jig = {"id": "jig", "title": "Impedance jig", "sub": f"{_ohms(rs)} in series · {name} to ground", "changed": False,
               "pins": [_pin("jig:in", "resistor", "l", "L", 0), _pin("jig:a", "before the resistor", "r", "L", 0),
                        _pin("jig:node", "node", "r", "R", 2)]}
        for q in ins["pins"]:
            if q["id"] in ("IN L" + MINUS, "IN R" + MINUS):
                q["state"] = "cap"
        leads = [_lead("OUT L+", "jig:in", "L"), _lead("jig:a", "IN L+", "L"), _lead("jig:node", "IN R+", "R")]
        return _finish({"blocks": [outs, jig, ins], "links": [], "leads": leads, "apart": []})
    legs_out = ("+", MINUS) if out_bal else ("+",)
    legs_in = ("+", MINUS) if in_bal else ("+",)
    tee = bench.get("tee") or bench.get("imbalance")
    if dut == "none":
        for c in "LR":
            if c not in plays:
                continue
            if tee:                                    # common mode on a loopback: one output leg to both input legs
                for leg in ("+", MINUS):
                    mark = _ohms(10) if bench.get("imbalance") == leg else None
                    leads.append(_lead(f"OUT {c}+", f"IN {c}{leg}", c, mark=mark, changed=True))
                continue
            for leg in legs_out:
                if leg in legs_in:
                    tgt = c if not bench.get("swap") else ("R" if c == "L" else "L")
                    leads.append(_lead(f"OUT {c}{leg}", f"IN {tgt}{leg}", c,
                                       mark=(_db(-float(pad)) + " pad") if pad and leg == "+" else None,
                                       changed=bool(bench.get("swap"))))
        if tee:
            for q in ins["pins"]:
                q["state"] = "used" if q["ch"] in plays else q["state"]
        for c in "LR":                                 # an input pair the loopback leaves empty is terminated
            if c not in plays:
                for q in ins["pins"]:
                    if q["ch"] == c:
                        q["state"] = "cap"
        return _finish({"blocks": [outs, ins], "links": [], "leads": leads, "apart": []})
    if bench.get("terminated"):
        # Noise & hum: the device's inputs terminated (or shorted), nothing from the analyzer's outputs, its outputs to
        # the analyzer's inputs as the hookup has them
        load = float(p.get("load") or 0)
        name = str(p.get("device") or "").strip() or "The device"
        dpins = [_pin(f"dev:i{c}", f"in {c}", "l", c, ROWS[(c, "+")], "term") for c in "LR"]
        dpins += [_pin(f"dev:o{c}{leg}", f"out {c}{leg}", "r", c, ROWS[(c, leg or "+")]) for c in "LR" for leg in (legs_in if in_bal else ("",))]
        dev = {"id": "dev", "title": name, "sub": (f"{_ohms(load)} load on each output" if load > 0 else "inputs terminated"),
               "pins": dpins, "changed": False}
        leads = [_lead(f"dev:o{c}{leg if in_bal else ''}", f"IN {c}{leg}", c) for c in "LR" for leg in legs_in]
        return _finish({"blocks": [dev, ins], "links": [], "leads": leads,
                        "apart": [{"title": "QA403 outputs", "sub": "nothing on them for this reading"}]})
    load = float(bench["load"]) if "load" in bench else float(p.get("load") or 0)
    watts = p.get("watts") if "load" not in bench else None
    name = str(p.get("device") or "").strip() or "The device"
    sub = (f"{_ohms(load)} load on each output" + (f", rated {watts:g} W" if watts else "")) if load > 0 else (
        "no load" if "load" in bench else "no load named")
    dpins = []
    for c in "LR":
        for leg in (("+", MINUS) if (out_bal or tee) else ("",)):
            lab = f"in {c}{leg}" if c in plays else f"in {c}{leg} · not driven"
            dpins.append(_pin(f"dev:i{c}{leg}", lab, "l", c, ROWS[(c, leg or "+")]))
        for leg in (legs_in if in_bal else ("",)):
            dpins.append(_pin(f"dev:o{c}{leg}", f"out {c}{leg}", "r", c, ROWS[(c, leg or "+")]))
    dev = {"id": "dev", "title": name, "sub": sub, "pins": dpins, "changed": "load" in bench}
    for c in "LR":
        if c in plays:
            if tee:
                for leg in ("+", MINUS):
                    mark = _ohms(10) if bench.get("imbalance") == leg else None
                    leads.append(_lead(f"OUT {c}+", f"dev:i{c}{leg}", c, mark=mark, changed=True))
            else:
                for leg in legs_out:
                    mark = None
                    if leg == "+" and pad:
                        mark = _db(-float(pad)) + " pad"
                    if bench.get("series"):
                        mark = f"{_ohms(float(bench['series']))} in series" + (f", {mark}" if mark else "")
                    leads.append(_lead(f"OUT {c}{leg}", f"dev:i{c}{leg if out_bal else ''}", c, mark=mark,
                                       changed=bool(bench.get("series"))))
        g = float(ext[0] if c == "L" else ext[1])
        for leg in legs_in:
            src = f"dev:o{c}{leg if in_bal else ''}"
            tgt_c = c if not bench.get("swap") else ("R" if c == "L" else "L")
            leads.append(_lead(src, f"IN {tgt_c}{leg}", c, dashed=c not in plays,
                               mark=(_db(g) + " before the input") if g and leg == "+" else None,
                               changed=bool(bench.get("swap"))))
        if c not in plays:
            for q in ins["pins"]:
                if q["ch"] == c and q["state"] == "used":
                    q["state"] = "listens"
    return _finish({"blocks": [outs, dev, ins], "links": [], "leads": leads, "apart": []})


def dac(p: Dict[str, Any], name: str, bench: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """A DAC's hookup, from Controller._dac_hookup_parts: what plays the codes (this computer, or a player the person
    runs), the DAC named as its checks name it, its outputs (unbalanced or balanced), the analyzer's inputs as the
    Signal path has them, and the analyzer's outputs apart with nothing on them."""
    bench = bench or {}
    route, player = p.get("route"), p.get("player")
    person = route == "Test files" and player == "I play them"
    src = {"id": "src", "title": "Your player" if person else "This computer",
           "sub": "plays the test signals" if route == "Test files" else "plays the codes", "pins": [], "changed": False}
    bal = p.get("output") == "Balanced"
    in_bal = p.get("in") == "balanced"
    pins = []
    for c in "LR":
        for leg in (("+", MINUS) if bal else ("",)):
            pins.append(_pin(f"dac:{c}{leg}", f"OUT {c}{leg}", "r", c, ROWS[(c, leg or "+")]))
    box = {"id": "dac", "title": name or "The DAC", "sub": ("balanced outputs (XLR)" if bal else "unbalanced outputs (RCA)"),
           "pins": pins, "changed": False}
    ins = _inputs(in_bal)
    leads = []
    sw = bool(bench.get("swap"))
    for c in "LR":
        tgt = c if not sw else ("R" if c == "L" else "L")
        if bal:
            leads.append(_lead(f"dac:{c}+", f"IN {tgt}+", c, changed=sw))
            if in_bal:
                leads.append(_lead(f"dac:{c}{MINUS}", f"IN {tgt}{MINUS}", c, changed=sw))
        else:
            leads.append(_lead(f"dac:{c}", f"IN {tgt}+", c, changed=sw))
            if in_bal:                                 # its return (the shield) on IN−: never left open
                leads.append(_lead(f"dac:{c}", f"IN {tgt}{MINUS}", c, dashed=True, mark="return", changed=sw))
    return _finish({"blocks": [src, box, ins], "links": [{"from": "src", "to": "dac", "label": "digital" if person else "USB"}],
                    "leads": leads, "apart": [{"title": "QA403 outputs", "sub": "OUT L±, R±: leave unconnected"}]})


# The characterisation's wirings, step by step (app/characterise.py STEPS): the analyzer alone, in its own loopback,
# whatever the project's wiring. Its loopback cables are unbalanced; its balanced baseline is the four legs each to its own.
LOOP = {"out": "unbalanced", "in": "unbalanced", "channels": "LR", "dut": "none", "device": "", "load": 0.0, "watts": None,
        "rs": None, "ext": None, "ceiling": None, "pad": None, "demo": False}
CHAR_BENCH = {"shorted": {"shorted": True}, "loopback": {}, "rate-wait": {}, "baseline": {}, "swap": {"swap": True},
              "polarity": {"off": True}, "polarity:L": {"off": True}, "polarity:R": {"off": True},
              "baseline-balanced": "balanced"}


def characterisation(step: str) -> Optional[Dict[str, Any]]:
    """The wiring a characterisation step asks for, drawn, its changes marked; None for a step it doesn't know."""
    bench = CHAR_BENCH.get(step)
    if bench is None:
        return None
    if bench == "balanced":
        d = analogue(dict(LOOP, out="balanced", **{"in": "balanced"}))
    else:
        d = analogue(LOOP, bench)
    for x in d["leads"]:
        x["changed"] = step in ("loopback", "swap", "baseline-balanced")
    for b in d["blocks"]:                              # its caps are shorting caps, as its steps say
        for q in b["pins"]:
            if q["state"] == "cap":
                q["state"] = "short"
    return _finish(d)
