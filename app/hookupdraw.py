"""The hookup, drawn: one description of the wiring, made from the very parts the hookup's key and checks are made from
(Controller._hookup_parts and _dac_hookup_parts), so a drawing never shows a connection the confirmation does not name.
The window draws it with one function (pages.js, QA.hookupDraw) on the hookup sheet, in the guide and in a prompt that
changes the bench, across the page where there is room and down it where there is not.

The drawing is the truth of the wiring or it is not drawn: every conductor the program drives or reads, every piece of
equipment whose effect it allows for (an attenuator after the outputs, a gain or divider before an input, a load, a
series resistor), every cap, and the hot conductor apart from its return, where they really are, for the state the
step asks for. A wiring it can't draw truthfully (a loopback from balanced outputs into unbalanced inputs, or the other
way) is not drawn: `notDrawn` says why, and the checks carry it in words.

A description is plain JSON:
    blocks: the boxes in the chain's order, each {id, title, sub, pins, changed}; a pin is {id, label, side ("l": its
            left edge, where something comes in; "r": its right edge, where something goes out), ch ("L", "R" or ""),
            row (0 to 3: L+, L−, R+, R−, so that what is connected lines up), state}. state: "used"; "open" (nothing on
            it); "cap" (a 50 ohm terminator); "short" (a shorting cap); "term" (a device's input terminated or
            shorted); "listens" (an input reading a channel that is not played); "idle" (a device's input not driven).
    links:  plain cables between two boxes with no pins ({from, to, label}: what plays the codes to the DAC).
    leads:  {from, to, ch, kind, dashed, mark, changed}: from a pin to a pin. kind: "signal"; "return" (a lead's
            shield or common, drawn dashed); "idle" (a channel that is not played, its input listening, dashed). mark:
            what sits on the lead (an attenuator, a gain or divider, a series resistor); changed: what a prompt asks to
            be changed, drawn heavier.
    apart:  boxes drawn apart with nothing leading to them ({title, sub}): the analyzer's outputs in a DAC's hookup.
    notDrawn: the reason, where the wiring is not drawn (then nothing else is).
    label:  the whole hookup in one sentence, for a screen reader.

`bench`, given by a prompt, is a change to the hookup the prompt asks for at the bench (the drawing of the state to
reach): {"load": ohms}, {"series": ohms}, {"tee": True}, {"imbalance": "+" or "−"}, {"swap": True}, {"shorted": True},
{"off": True}, {"noise": {"input": Noise & hum's noise.input, "ohms": its inputOhms}} (the device's input as that
reading has it). Without it the drawing is the hookup as confirmed. The characterisation's steps have wirings of their
own, whatever the project's (characterisation())."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

from . import words as W

MINUS = "−"
ROWS = {("L", "+"): 0, ("L", MINUS): 1, ("R", "+"): 2, ("R", MINUS): 3}
OTHER = {"L": "R", "R": "L"}


def _ohms(r: float) -> str:
    return W.ohms(float(r))


def _db(g: float) -> str:
    return ("+" if g > 0 else MINUS) + f"{abs(g):g} dB"


def _pin(pid: str, label: str, side: str, ch: str = "", row: int = 0, state: str = "used") -> Dict[str, Any]:
    return {"id": pid, "label": label, "side": side, "ch": ch, "row": row, "state": state}


def _lead(a: str, b: str, ch: str, kind: str = "signal", mark: Optional[str] = None, changed: bool = False) -> Dict[str, Any]:
    return {"from": a, "to": b, "ch": ch, "kind": kind, "dashed": kind != "signal", "mark": mark, "changed": changed}


def _join(a: Optional[str], b: Optional[str]) -> Optional[str]:
    return ", ".join(x for x in (a, b) if x) or None


def _and(items: Sequence[str]) -> str:
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1] if items else ""


def _inputs(balanced: bool) -> Dict[str, Any]:
    """The analyzer's inputs, all four legs; on unbalanced inputs the unused half of each pair capped (unless a lead
    reaches it: the states are worked out from the leads, _finish)."""
    pins = [_pin(f"IN {c}{leg}", f"IN {c}{leg}", "l", c, ROWS[(c, leg)], "cap" if (not balanced and leg == MINUS) else "used")
            for c in "LR" for leg in ("+", MINUS)]
    # unbalanced, each lead's return is its shell (the connector's outer contact): said, as it isn't drawn
    return {"id": "in", "title": "QA403 inputs", "sub": "balanced" if balanced else "unbalanced, each lead's shell its return",
            "pins": pins, "changed": False}


def _outputs(balanced: bool, sub: Optional[str] = None) -> Dict[str, Any]:
    return {"id": "out", "title": "QA403 outputs", "sub": sub or ("balanced" if balanced else "unbalanced, each lead's shell its return"), "pins": [
        _pin(f"OUT {c}{leg}", f"OUT {c}{leg}", "r", c, ROWS[(c, leg)]) for c in "LR" for leg in ("+", MINUS)], "changed": False}


def _not_drawn(why: str) -> Dict[str, Any]:
    return {"blocks": [], "links": [], "leads": [], "apart": [], "notDrawn": why,
            "label": f"Not drawn for this wiring: {why}."}


def _finish(d: Dict[str, Any], ext: Optional[Sequence[float]] = None, loop: bool = False) -> Dict[str, Any]:
    """Each pin's state from the leads that reach it, by their final destination: an analyzer input a signal or return
    reaches is used, one only an unplayed channel reaches listens; one nothing reaches keeps its cap (unbalanced, the
    unused leg), is capped on a loopback (an input pair with nothing on it is terminated), else is open. The gain or
    divider before each analyzer input is drawn on the signal lead that reaches it. And the sentence for a screen
    reader."""
    leads = d["leads"]
    if ext:
        for x in leads:
            if x["to"].startswith("IN ") and x["kind"] != "return":
                g = float(ext[0] if x["to"][3] == "L" else ext[1])
                if g:
                    x["mark"] = _join(x["mark"], f"{_db(g)} before {x['to'][:4]}")
    into: Dict[str, List[Dict[str, Any]]] = {}
    for x in leads:
        into.setdefault(x["to"], []).append(x)
    froms = {x["from"] for x in leads}
    reached = {x["to"][:4] for x in leads if x["to"].startswith("IN ")}       # "IN L", "IN R"
    for b in d["blocks"]:
        b["pins"].sort(key=lambda q: (q["side"], q["row"]))
        for p in b["pins"]:
            if p["id"] in into:
                p["state"] = "listens" if all(x["kind"] == "idle" for x in into[p["id"]]) else "used"
            elif p["id"] in froms:
                p["state"] = "used"
            elif p["state"] in ("cap", "short", "term", "idle"):
                pass
            elif loop and p["id"].startswith("IN ") and p["id"][:4] not in reached:
                p["state"] = "cap"
            else:
                p["state"] = "open"
    pins = {p["id"]: p["label"] for b in d["blocks"] for p in b["pins"]}
    said = [f"{pins.get(x['from'], x['from'])} to {pins.get(x['to'], x['to'])}" + (" (its return)" if x["kind"] == "return" else "")
            + (f" ({x['mark']})" if x["mark"] else "") for x in leads]
    named = {s: [p["label"] for b in d["blocks"] for p in b["pins"] if p["state"] == s] for s in ("cap", "short", "term")}
    d["label"] = ("; ".join(said) if said else "Nothing connected") + (
        "; 50 Ω caps on " + ", ".join(named["cap"]) if named["cap"] else "") + (
        "; shorting caps on " + ", ".join(named["short"]) if named["short"] else "") + (
        "; the device's " + " and ".join(named["term"]) + " terminated" if named["term"] else "") + "".join(
        f"; {a['title']}: {a['sub']}" for a in d["apart"]) + "."
    return d


TEE_PAD_WORDS = ("with the {pad} pad, the tee goes on the analyzer's output and a {pad} pad in each cable from the tee "
                 "to {dest}, as the steps say")
TEE_DEVICE_WORDS = ("the common-mode connection (the tee on the analyzer's output, a cable from each side to the device's "
                    "+ and − legs, the device's ground to the analyzer's shell) is made as the steps say")
NOISE_UNSTATED_WORDS = ("the device's input is not stated for this reading (Noise & hum's own setting): the analyzer's "
                        "outputs stay silent, and the input is left as you leave it")


def mixed_loop_lines(out_bal: bool, plays: str, pad: float = 0.0, ext: Optional[Sequence[float]] = None,
                     swap: bool = False) -> List[str]:
    """A loopback between balanced and unbalanced, in sentences, pin by pin: for each channel that plays, its source,
    the attenuator in its cable and the gain or divider before its input where there are, where it lands, its return
    and the cap on the input pair's other leg; then the outputs with nothing on them and the input pairs nothing
    reaches. The hookup's checks and its drawing's words are both made from it (Controller.hookup_lines_of)."""
    ext = ext or (0.0, 0.0)
    dest = (lambda c: OTHER[c]) if swap else (lambda c: c)
    said = []
    for c in plays:
        d = dest(c)
        via = f" through a {pad:g} dB attenuator" if pad else ""
        g = float(ext[0] if d == "L" else ext[1])
        gain = f", with the {_db(g)} before IN {d}" if g else ""
        if out_bal:
            # half the voltage across the pair is OUT+'s own, before any attenuator (as the attenuator's line counts it)
            said.append(f"OUT {c}+ (half the voltage across the pair{', before the attenuator' if pad else ''}){via} to "
                        f"IN {d}+{gain}, the cable's shell its return (IN {d}+ reads it against ground), nothing on "
                        f"OUT {c}{MINUS}, a 50 Ω cap on IN {d}{MINUS}.")
        else:
            said.append(f"OUT {c}+{via} to IN {d}+{gain}, the cable's shell its return, nothing on OUT {c}{MINUS}, a 50 Ω "
                        f"cap on IN {d}{MINUS} (the pair reads IN {d}+ against it).")
    reached = {dest(c) for c in plays}
    for c in "LR":
        if c not in plays and c not in reached:
            said.append(f"Nothing on OUT {c}+ and OUT {c}{MINUS}, 50 Ω caps on IN {c}+ and IN {c}{MINUS}.")
        elif c not in plays:
            said.append(f"Nothing on OUT {c}+ and OUT {c}{MINUS}.")
        elif c not in reached:
            said.append(f"50 Ω caps on IN {c}+ and IN {c}{MINUS}.")
    return said


def _say_pins(pins: Sequence[str], what: str, one: str) -> str:
    """The pins something sits on, in a clause: "a 50 ohm terminator on IN L-", "... on IN L- and another on IN R-",
    "50 ohm terminators on IN L-, IN R+ and IN R-" (`what` the thing, `one` its plural)."""
    if len(pins) == 1:
        return f"{what} on {pins[0]}"
    if len(pins) == 2:
        return f"{what} on {pins[0]} and another on {pins[1]}"
    return f"{one} on {_and(pins)}"


def same_loop_line(balanced: bool, plays: str) -> str:
    """A loopback whose outputs and inputs are wired alike, as one tick of the hookup check: each cable the drawing
    (analogue) shows, the outputs it leaves open and the 50 ohm caps it puts on the inputs (Controller.hookup_lines_of).
    The attenuator and the gain before the inputs have ticks of their own."""
    legs = ("+", "-") if balanced else ("+",)
    cables = [f"OUT {c}{leg} to IN {c}{leg}" for c in plays for leg in legs]
    count = {1: "one cable", 2: "two cables", 4: "four cables"}[len(cables)]
    joined = " ".join(cables)
    opened = [f"OUT {c}{leg}" for c in "LR" for leg in ("+", "-") if f"OUT {c}{leg} to" not in joined]
    capped = [f"IN {c}{leg}" for c in "LR" for leg in ("+", "-") if f"to IN {c}{leg}" not in joined]
    if not balanced:
        # (the owner's words for an unbalanced loopback, sentence by sentence)
        line = (f"{_and(cables)}: {count}, " + ("with its shield as the return." if len(cables) == 1 else
                                                "with each cable's shield as the return."))
        if opened:
            line += " Nothing is connected to " + (", ".join(opened[:-1]) + " or " + opened[-1] if len(opened) > 1 else opened[0]) + "."
        if capped:
            line += (f" A 50 ohm terminator is on {capped[0]}." if len(capped) == 1 else
                     f" A 50 ohm terminator is on {capped[0]} and another on {capped[1]}." if len(capped) == 2 else
                     f" 50 ohm terminators are on {_and(capped)}.")
        return line
    line = f"{', '.join(cables)}: {count}, each output leg to the input leg of the same name"
    rest = []
    if opened:
        rest.append("nothing on " + _and(opened))
    if capped:
        rest.append(_say_pins(capped, "a 50 ohm terminator", "50 ohm terminators"))
    return line + ("; " + ", and ".join(rest) if rest else "") + "."


def mixed_loop_words(out_bal: bool, plays: str, pad: float = 0.0, ext: Optional[Sequence[float]] = None,
                     swap: bool = False) -> str:
    """mixed_loop_lines as the drawing's words where it isn't drawn."""
    return ("a loopback from " + ("balanced outputs into unbalanced inputs" if out_bal else "unbalanced outputs into "
            "balanced inputs") + " is cabled: " + " ".join(mixed_loop_lines(out_bal, plays, pad, ext, swap)).rstrip("."))


def analogue(p: Dict[str, Any], bench: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The hookup of the analyzer's outputs, what they feed and its inputs, from Controller._hookup_parts: the outputs'
    and inputs' wiring, the channels that play, what is connected (nothing, a device, the impedance jig), the device's
    name, its load and the load's rating, the jig's series resistor, the gain before the inputs and the attenuator
    after the outputs."""
    bench = bench or {}
    out_bal, in_bal = p["out"] == "balanced", p["in"] == "balanced"
    plays = str(p["channels"])
    dut = p["dut"]
    ext = p.get("ext") or (0.0, 0.0)
    pad = float(p.get("pad") or 0.0)
    sw = bool(bench.get("swap"))
    dest = (lambda c: OTHER[c]) if sw else (lambda c: c)

    if bench.get("shorted") or bench.get("off"):
        # the inputs on their own: shorting caps on all four (or nothing on them), the outputs unconnected
        ins = _inputs(False)
        for q in ins["pins"]:
            q["state"] = "short" if bench.get("shorted") else "open"
        ins["sub"] = "shorting caps on all four" if bench.get("shorted") else "nothing connected"
        return _finish({"blocks": [ins], "links": [], "leads": [],
                        "apart": [{"title": "QA403 outputs", "sub": "OUT L±, R±: leave unconnected"}]})

    ins = _inputs(in_bal)
    tee = bench.get("tee") or bench.get("imbalance")
    out_legs = ("+", MINUS) if out_bal else ("+",)
    in_legs = ("+", MINUS) if in_bal else ("+",)

    def out_mark(leg: str, after_tee: bool = False) -> Optional[str]:
        """What sits on a lead from an output leg: the attenuator (on every leg it is in), the series resistors."""
        m = None
        if pad:
            m = (f"after the {_db(-pad)} pad" if after_tee else f"{_db(-pad)} pad")
        if bench.get("series"):
            m = _join(f"{_ohms(float(bench['series']))} in series", m)
        return m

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
        return _finish({"blocks": [_outputs(out_bal), jig, ins], "links": [], "leads": leads, "apart": []}, ext)

    if dut == "none":
        if tee and pad:
            return _not_drawn(TEE_PAD_WORDS.format(pad=_db(-pad), dest="the analyzer's inputs"))
        if tee:                                        # common mode on a loopback: one output leg to both input legs
            leads = []
            for c in plays:
                for leg in ("+", MINUS):
                    mark = _join(out_mark("+", after_tee=True), _ohms(10) if bench.get("imbalance") == leg else None)
                    leads.append(_lead(f"OUT {c}+", f"IN {c}{leg}", c, mark=mark, changed=True))
            return _finish({"blocks": [_outputs(out_bal), ins], "links": [], "leads": leads, "apart": []}, ext, loop=True)
        if out_bal != in_bal:
            return _not_drawn(mixed_loop_words(out_bal, plays, pad, ext, sw))
        leads = [_lead(f"OUT {c}{leg}", f"IN {dest(c)}{leg}", c, mark=out_mark(leg), changed=sw)
                 for c in plays for leg in out_legs]
        return _finish({"blocks": [_outputs(out_bal), ins], "links": [], "leads": leads, "apart": []}, ext, loop=True)

    # a device
    load = float(bench["load"]) if "load" in bench else float(p.get("load") or 0)
    sensed = bool(bench.get("sense"))
    watts = p.get("watts") if "load" not in bench else None
    name = str(p.get("device") or "").strip() or "The device"
    sub = (f"{_ohms(load)} load on each output" + (f", rated {watts:g} W" if watts else "")) if load > 0 else (
        "no load" if "load" in bench else "no load named")
    if tee:
        return _not_drawn(((TEE_PAD_WORDS.format(pad=_db(-pad), dest="the device") + "; ") if pad else "") + TEE_DEVICE_WORDS)
    noise = bench.get("noise") or {}
    if bench.get("noise") is not None and noise.get("input") not in ("Shorted", "Terminated", "Generator, silent"):
        return _not_drawn(NOISE_UNSTATED_WORDS)
    quiet = noise.get("input") in ("Shorted", "Terminated")
    dev_in_legs = ("+", MINUS) if (out_bal or tee) else ("",)
    dpins = []
    for c in "LR":
        for leg in dev_in_legs:
            if quiet:
                # one resistor (or a short) across a balanced pair, from its + leg to its − leg; on an unbalanced
                # input, from it to its shell
                ohms = float(noise.get("ohms") or 0)
                what = "shorted" if noise["input"] == "Shorted" else (f"{_ohms(ohms)}" if ohms else "terminated")
                if not leg:
                    lab = f"in {c} · {what} to its shell"
                elif leg == "+":
                    lab = f"in {c}+ · " + ("short" if noise["input"] == "Shorted" else what) + f" to {c}{MINUS}"
                else:
                    lab = f"in {c}{MINUS} · same " + ("short" if noise["input"] == "Shorted" else "resistor")
                dpins.append(_pin(f"dev:i{c}{leg}", lab, "l", c, ROWS[(c, leg or "+")], "term"))
            else:
                dpins.append(_pin(f"dev:i{c}{leg}", f"in {c}{leg}" + ("" if c in plays else " · not driven"), "l", c,
                                  ROWS[(c, leg or "+")], "used" if c in plays else "idle"))
        for leg in (in_legs if in_bal else ("",)):
            dpins.append(_pin(f"dev:o{c}{leg}", f"out {c}{leg}", "r", c, ROWS[(c, leg or "+")]))
    if in_bal:                                         # what the hookup fixes: each output across its input pair
        sub += f"; each output's hot (+) side to IN+, its common ({MINUS}) side to IN{MINUS}"
    if quiet and dev_in_legs != ("",):                 # one part across each input pair, not one a leg
        sub += "; one " + ("short" if noise["input"] == "Shorted" else "resistor") + " across each input's + and − legs"
    if sensed and load > 0:                            # the sensing arrangement is the words', not drawn
        sub += "; the inputs sensed at the output terminals, as the words say"
    dev = {"id": "dev", "title": name, "sub": sub, "pins": dpins, "changed": "load" in bench}
    leads = []
    for c in "LR":
        if c in plays and not quiet:
            if tee:
                for leg in ("+", MINUS):
                    mark = _join(out_mark("+", after_tee=True), _ohms(10) if bench.get("imbalance") == leg else None)
                    leads.append(_lead(f"OUT {c}+", f"dev:i{c}{leg}", c, mark=mark, changed=True))
            else:
                for leg in out_legs:
                    leads.append(_lead(f"OUT {c}{leg}", f"dev:i{c}{leg if out_bal else ''}", c, mark=out_mark(leg),
                                       changed=bool(bench.get("series"))))
        for leg in in_legs:
            src = f"dev:o{c}{leg if in_bal else ''}"
            kind = "signal" if (c in plays or quiet) else "idle"
            leads.append(_lead(src, f"IN {dest(c)}{leg}", c, kind=kind, changed=sw))
    blocks = [dev, ins]
    apart = []
    if quiet:
        apart = [{"title": "QA403 outputs", "sub": "nothing on them for this reading"}]
    else:
        out_sub = "connected, silent for this reading" if noise.get("input") in ("Generator, silent", "Not stated") else None
        blocks = [_outputs(out_bal, (("balanced" if out_bal else "unbalanced") + ", " + out_sub) if out_sub else None)] + blocks
    return _finish({"blocks": blocks, "links": [], "leads": leads, "apart": apart}, ext)


def dac(p: Dict[str, Any], name: str, bench: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """A DAC's hookup, from Controller._dac_hookup_parts: what plays the codes (this computer, or a player the person
    runs) by a digital link (its connector isn't known, so it isn't named), the DAC named as its checks name it, its
    outputs (unbalanced or balanced), the analyzer's inputs as the Signal path has them, an unbalanced output's centre
    and shield apart where the inputs are balanced (the centre on IN+, the shield on IN−), and the analyzer's outputs
    apart with nothing on them, and a gain or divider before an input where one is set (a DAC's readings are scaled
    for it, as an analogue reading's are)."""
    bench = bench or {}
    route, player = p.get("route"), p.get("player")
    person = route == "Test files" and player == "I play them"
    src = {"id": "src", "title": "Your player" if person else "This computer",
           "sub": "plays the test signals" if route == "Test files" else "plays the codes", "pins": [], "changed": False}
    bal = p.get("output") == "Balanced"
    in_bal = p.get("in") == "balanced"
    pins = []
    for c in "LR":
        if bal:
            pins += [_pin(f"dac:{c}+", f"OUT {c}+", "r", c, ROWS[(c, "+")]), _pin(f"dac:{c}{MINUS}", f"OUT {c}{MINUS}", "r", c, ROWS[(c, MINUS)])]
        elif in_bal:
            pins += [_pin(f"dac:{c}", f"OUT {c} centre", "r", c, ROWS[(c, "+")]), _pin(f"dac:{c}s", f"OUT {c} shield", "r", c, ROWS[(c, MINUS)])]
        else:
            pins.append(_pin(f"dac:{c}", f"OUT {c}", "r", c, ROWS[(c, "+")]))
    box = {"id": "dac", "title": name or "The DAC", "sub": "balanced outputs" if bal else "unbalanced outputs",
           "pins": pins, "changed": False}
    ins = _inputs(in_bal)
    leads = []
    sw = bool(bench.get("swap"))
    for c in "LR":
        tgt = OTHER[c] if sw else c
        if bal:
            leads.append(_lead(f"dac:{c}+", f"IN {tgt}+", c, changed=sw))
            if in_bal:
                leads.append(_lead(f"dac:{c}{MINUS}", f"IN {tgt}{MINUS}", c, changed=sw))
        else:
            leads.append(_lead(f"dac:{c}", f"IN {tgt}+", c, changed=sw))
            if in_bal:                                 # its return (the shield) on IN−: never left open
                leads.append(_lead(f"dac:{c}s", f"IN {tgt}{MINUS}", c, kind="return", changed=sw))
    return _finish({"blocks": [src, box, ins], "links": [{"from": "src", "to": "dac", "label": "digital"}],
                    "leads": leads, "apart": [{"title": "QA403 outputs", "sub": "OUT L±, R±: leave unconnected"}]},
                   p.get("ext") or None)


def moves(before: Dict[str, Any], after: Dict[str, Any], what: str = "") -> List[str]:
    """The steps that take the bench from one drawing to another, generated from their pins, in the order they are
    done: the leads unplugged from the inputs whose lead changes, the caps taken off the inputs a lead now reaches,
    each lead connected (a return said as such), the caps fitted on the inputs left empty, and the caps that stay.
    `what`: whose leads ("the"), for the first step. None where either is not drawn."""
    if before.get("notDrawn") or after.get("notDrawn"):
        return []
    lab = {p["id"]: (b, p) for b in after["blocks"] for p in b["pins"]}
    old = {(x["from"], x["to"]) for x in before["leads"]}
    now = {(x["from"], x["to"]) for x in after["leads"]}
    new = [x for x in after["leads"] if (x["from"], x["to"]) not in old]
    order = lambda t: (t[:4], t[-1] != "+")             # noqa: E731  (IN L+, IN L−, IN R+, IN R−)
    gone = sorted({t for f, t in old - now}, key=order)
    capped = lambda d: {p["id"]: p["state"] for b in d["blocks"] for p in b["pins"]       # noqa: E731
                        if p["id"].startswith("IN ") and p["state"] in ("cap", "short")}
    was, will = capped(before), capped(after)
    kind = lambda ids, st: ("shorting cap" if any(st[i] == "short" for i in ids) else "50 Ω cap") + ("s" if len(ids) > 1 else "")   # noqa: E731
    steps = []
    if gone:
        steps.append(f"Unplug {what + ' ' if what else 'the '}lead{'s' if len(gone) > 1 else ''} from {_and(gone)}.")
    off = sorted((i for i in was if i not in will), key=order)
    if off:
        steps.append(f"Take the {kind(off, was)} off {_and(off)}.")
    for x in new:
        b, src = lab[x["from"]]
        dst = lab[x["to"]][1]["label"]
        owner = ("the analyzer's" if b["id"] == "out" else "the device's" if b["id"] == "dev" else
                 "the DAC's" if b["title"] == "The DAC" else f"{b['title']}'s")
        steps.append(f"Connect {owner} {src['label']}" + (" (its return)" if x["kind"] == "return" else "") + f" to {dst}.")
    on = sorted((i for i in will if i not in was), key=order)
    if on:
        steps.append(f"Fit {'a ' if len(on) == 1 else ''}{kind(on, will)} on {_and(on)}.")
    stay = sorted((i for i in will if i in was), key=order)
    if stay and (new or gone):
        steps.append(f"Leave the {kind(stay, will)} on {_and(stay)}.")
    return steps


# The characterisation's wirings, step by step (app/characterise.py STEPS): the analyzer alone, in its own loopback,
# whatever the project's wiring. The unbalanced procedure's loopback cables are unbalanced; the balanced loopback (the
# balanced procedure's, and the balanced baseline's) is the four legs each to its own, and its swap both legs of each
# input crossed.
LOOP = {"out": "unbalanced", "in": "unbalanced", "channels": "LR", "dut": "none", "device": "", "load": 0.0, "watts": None,
        "rs": None, "ext": None, "ceiling": None, "pad": None, "demo": False}
CHAR_BENCH = {"shorted": {"shorted": True}, "loopback": {}, "rate-wait": {}, "baseline": {}, "swap": {"swap": True},
              "polarity": {"off": True}, "polarity:L": "cell", "polarity:R": "cell", "baseline-balanced": "balanced",
              "loopback-balanced": "balanced", "rate-wait-balanced": "balanced", "swap-balanced": "balanced-swap"}
CHAR_CHANGES = ("loopback", "baseline", "swap", "baseline-balanced", "loopback-balanced",
                "swap-balanced")                   # the steps whose leads are the change


def characterisation(step: str) -> Optional[Dict[str, Any]]:
    """The wiring a characterisation step asks for, drawn, its changes marked; None for a step it doesn't know."""
    bench = CHAR_BENCH.get(step)
    if bench is None:
        return None
    if bench == "cell":
        c = step[-1]
        return _not_drawn(f"once Continue is pressed, the cell is held on IN {c}+, its + end on the centre and its − end "
                          "on the shell, for a second or two; nothing else is on the inputs")
    if bench in ("balanced", "balanced-swap"):
        d = analogue(dict(LOOP, out="balanced", **{"in": "balanced"}), {"swap": True} if bench == "balanced-swap" else None)
    else:
        d = analogue(LOOP, bench)
    for x in d["leads"]:
        x["changed"] = step in CHAR_CHANGES
    for b in d["blocks"]:                              # its caps are shorting caps, as its steps say
        for q in b["pins"]:
            if q["state"] == "cap":
                q["state"] = "short"
    return _finish(d)
