"""Figures in words, as a person reads them in a summary line, a reading's row, a prompt or a report: plain figures to
three significant figures (never exponent notation), an SI prefix where a unit has one in common use (3.33 mW, 398 µW,
10 kΩ), the minus sign the window prints (−12 dBV), and kHz from 1 kHz up as the window writes it. Plain Python."""
from __future__ import annotations

import math
import re
from typing import List, Optional, Sequence

MINUS = "−"
_HYPHEN_FIGURE = re.compile(r"(?<![\w.])-(?=\d)")


def minus(text: str) -> str:
    """A hyphen before a figure as the minus sign the window prints: "-102.7 dB" reads "−102.7 dB"."""
    return _HYPHEN_FIGURE.sub(MINUS, str(text))


def sig(v: float, n: int = 3, signed: bool = False) -> str:
    """A plain figure to n significant figures, with no exponent and no trailing zeros: 3.216 reads 3.22, 0.000398 reads
    0.000398, 5645520 reads 5650000, 16.0005 reads 16. A minus sign, never a hyphen; signed: a "+" before a positive
    figure; never "−0"."""
    v = float(v)
    if not math.isfinite(v):
        return "—"
    if v == 0:
        return "0"
    e = math.floor(math.log10(abs(v)))
    dp = n - 1 - e
    r = round(v, dp)
    if r != 0 and math.floor(math.log10(abs(r))) > e:       # 9.996 to 3 figures is 10.0, not 10.00
        dp -= 1
        r = round(v, dp)
    t = f"{r:.{max(dp, 0)}f}"
    if "." in t:
        t = t.rstrip("0").rstrip(".")
    if float(t) == 0:
        return "0"
    if t.startswith("-"):
        return MINUS + t[1:]
    return ("+" + t) if signed else t


def fixed(v: Optional[float], dp: int = 1, signed: bool = False) -> str:
    """A figure to dp decimals with the window's minus sign and no "−0.0": "—" for none."""
    if v is None or not math.isfinite(float(v)):
        return "—"
    t = f"{float(v):.{dp}f}"
    if float(t) == 0:
        t = t.lstrip("-")
        return t
    if t.startswith("-"):
        return MINUS + t[1:]
    return ("+" + t) if signed else t


def _value(text: str) -> float:
    """sig's figure back as a number."""
    return float(text.replace(MINUS, "-").lstrip("+"))


def _prefixed(v: float, unit: str, steps, n: int) -> str:
    """v with the prefix its size takes, steps from the largest down, 1000 apart. The prefix is settled after rounding:
    0.9996 V to 3 figures is 1 V, not 1000 mV."""
    i = next((j for j, (k, _) in enumerate(steps) if abs(v) >= k), len(steps) - 1)
    t = sig(v / steps[i][0], n)
    if i > 0 and abs(_value(t)) >= 1000:
        i -= 1
        t = sig(v / steps[i][0], n)
    return f"{t} {steps[i][1]}{unit}"


def power(w: Optional[float], n: int = 3) -> str:
    """A power: 200 W, 3.22 W, 3.33 mW, 398 µW, 5 µW; "—" for none."""
    if w is None or not math.isfinite(float(w)):
        return "—"
    if w == 0:
        return "0 W"
    return _prefixed(float(w), "W", ((1.0, ""), (1e-3, "m"), (1e-6, "µ"), (1e-9, "n")), n)


def volts(v: Optional[float], n: int = 3) -> str:
    """A voltage: 28.3 V, 1 V, 316 mV, 4.47 µV; "—" for none."""
    if v is None or not math.isfinite(float(v)):
        return "—"
    if v == 0:
        return "0 V"
    return _prefixed(float(v), "V", ((1.0, ""), (1e-3, "m"), (1e-6, "µ"), (1e-9, "n")), n)


def ohms(r: Optional[float], n: int = 3) -> str:
    """A resistance: 8 Ω, 33 Ω, 10 kΩ, 1 MΩ; "—" for none."""
    if r is None or not math.isfinite(float(r)):
        return "—"
    if r == 0:
        return "0 Ω"
    return _prefixed(float(r), "Ω", ((1e6, "M"), (1e3, "k"), (1.0, ""), (1e-3, "m")), n)


def hz(f: Optional[float], n: int = 3) -> str:
    """A frequency to n significant figures, kHz from 1 kHz up: 16000.5 reads 16 kHz, 1249.5 reads 1.25 kHz, 60.0586
    reads 60.1 Hz; "—" for none."""
    if f is None or not math.isfinite(float(f)):
        return "—"
    f = float(f)
    t = sig(f, n)
    # kHz decided after rounding: 999.6 Hz to 3 figures is 1 kHz, not 1000 Hz
    return f"{sig(f / 1000, n)} kHz" if abs(f) >= 1000 or (t != "—" and abs(_value(t)) >= 1000) else f"{t} Hz"


def hz_span(band) -> str:
    """A band as the readings name it, [lo, hi] Hz: "20 Hz – 20 kHz" (also for none), or the part of it a sweep covered."""
    return f"{hz(band[0])} – {hz(band[1])}" if band else "20 Hz – 20 kHz"


def seconds(t: Optional[float], n: int = 3) -> str:
    """A time: 1.2 s, 8.98 ms, 51.2 µs; "—" for none."""
    if t is None or not math.isfinite(float(t)):
        return "—"
    if t == 0:
        return "0 s"
    return _prefixed(float(t), "s", ((1.0, ""), (1e-3, "m"), (1e-6, "µ"), (1e-9, "n")), n)


def si(v: Optional[float], unit: str, n: int = 3) -> str:
    """Any unit with the prefixes from 1 down to pico: 20 H, 482 µH, 1 µF (0.9998 µF), 47 pF; "—" for none."""
    if v is None or not math.isfinite(float(v)):
        return "—"
    if v == 0:
        return f"0 {unit}"
    return _prefixed(float(v), unit, ((1.0, ""), (1e-3, "m"), (1e-6, "µ"), (1e-9, "n"), (1e-12, "p")), n)


def pct(p: Optional[float], n: int = 3) -> str:
    """A percentage, the figure only: 1.23, 0.0123, 0.000193; "—" for none."""
    if p is None or not math.isfinite(float(p)):
        return "—"
    return sig(p, n)


def pct_of_db(db: Optional[float], n: int = 3) -> str:
    """A ratio in dB as a percentage with its sign: −114.3 dB reads "0.000193 %"; "—" for none."""
    if db is None or not math.isfinite(float(db)):
        return "—"
    return pct(100.0 * 10 ** (float(db) / 20.0), n) + " %"


def retake(retaken: int, missing: int) -> str:
    """A stepped sweep's points taken a second time and left out, in words; "" for none: "3 points retaken, 1 left out",
    "1 point retaken", "2 points left out"."""
    if retaken and missing:
        return f"{retaken} point{'' if retaken == 1 else 's'} retaken, {missing} left out"
    if retaken:
        return f"{retaken} point{'' if retaken == 1 else 's'} retaken"
    if missing:
        return f"{missing} point{'' if missing == 1 else 's'} left out"
    return ""


def where(xs, unit: str = "Hz", most: int = 4) -> str:
    """Where a sweep's points are, as a list: "2 kHz, 5 kHz, 8 kHz", a level sweep's "−20 dBV, −10 dBV" (a point already
    in words, from retake_points, as it is); "…" after `most`."""
    words = [x if isinstance(x, str) else hz(x) if unit == "Hz" else minus(f"{float(x):+.4g} dBV") for x in list(xs)[:most]]
    return ", ".join(words) + (", …" if len(xs) > most else "")


WAY = {"L": "L→R", "R": "R→L"}           # crosstalk: the way a point was read, by the output driven


def _output_level(dbv: float, drive: dict) -> Optional[str]:
    """An output level (dBV) in a drive's own unit: "39.8 mV", "1.25 W"; None where the drive has no such unit."""
    if drive.get("unit") == "V":
        return volts(10 ** (float(dbv) / 20))
    if drive.get("unit") == "W" and drive.get("loadOhms"):
        return power(10 ** (float(dbv) / 10) / float(drive["loadOhms"]))
    return None


def retake_points(res: dict, unit: str = "Hz"):
    """A stepped sweep's retaken and left-out points (a run's results, or its meta: retaken, missing) in words, as two
    lists: by frequency, "2.52 kHz", crosstalk's with the way it was read, "2.52 kHz L→R" (missing's driven, retakenDriven);
    a level sweep's (unit "dBV") by its level at the device, "−28 dBV", or, where the level was set at the output
    (drive in V or W), by the output it aimed at, as the page's axis reads it: "39.8 mV" (missing's target, or the kept
    step's)."""
    drive = res.get("drive") or {}
    out_unit = unit == "dBV" and drive.get("unit") in ("V", "W")
    aimed = {round(float(st["dbv"]), 4): st.get("target") for st in (res.get("steps") or [])
             if isinstance(st, dict) and st.get("dbv") is not None} if out_unit else {}

    def level(dbv, target):
        said = _output_level(target, drive) if out_unit and target is not None else None
        return said or minus(f"{float(dbv):+.4g} dBV")

    again, out = [], []
    ways = res.get("retakenDriven") or []
    for i, x in enumerate(res.get("retaken") or []):
        if unit == "dBV":
            again.append(level(x, aimed.get(round(float(x), 4))))
        else:
            again.append(hz(x) + (f" {WAY[ways[i]]}" if i < len(ways) and ways[i] in WAY else ""))
    for m in res.get("missing") or []:
        if unit == "dBV":
            out.append(level(m.get("dbv"), m.get("target")))
        else:
            out.append(hz(m.get("f")) + (f" {WAY[m['driven']]}" if m.get("driven") in WAY else ""))
    return again, out


def mains_nominal(hz: float) -> float:
    """The nominal (50 or 60 Hz) a mains read at `hz` belongs to: the one Mains can be set to, so the one named (a
    family at 50.6 Hz was named "51 Hz" beside a check that said 50)."""
    return min((50.0, 60.0), key=lambda v: abs(v - float(hz)))


def sentences(parts) -> str:
    """Several causes one after the other, each ended by a full stop before the next one; the last as it is given."""
    out = ""
    for p in map(str, parts):
        out += (("" if not out else " " if out[-1] in ".!?" else ". ") + p) if p else ""
    return out


# -- a feedback loop's margins (engine.loop_margins), said alike by the cards, the readings and the pictures ----------------
LOOP_HOW = {"hookup": "known from the hookup", "set": "set", "automatic": "automatic"}


# what a loop's margins rest on that no sweep shows (the result's `assumed`, docs/api.md)
LOOP_TURNS = ("The margins assume that the phase read where the loop gain is largest in the sweep is within half a turn of the loop's "
              "true phase there: whole turns below the sweep can't be seen.")
LOOP_AUTOMATIC = ("The inversion was taken from the phase at the largest gain. A loop with a right-half-plane zero can read wrongly: "
                  "set Loop inversion.")
LOOP_SPARSE = ("There are fewer than 6 points an octave where the loop gain crosses 0 dB: the phase between them is taken the shortest "
               "way.")
LOOP_BETWEEN = ("Between the tones the loop gain is taken to run smoothly: a resonance narrower than the spacing of the tones is not "
                "seen.")
LOOP_POSITIVE = "The feedback is positive where the loop gain is largest: the loop oscillates, or Loop inversion is set the wrong way."


def _hz_said(f: float) -> str:
    return f"{sig(f / 1000)} kHz" if f >= 1000 else f"{sig(f)} Hz"


def loop_left_out(hz: Sequence[float], tones: bool = True, most: int = 6) -> str:
    """The frequencies inside a loop's sweep that have no figure, and what that means."""
    said = [_hz_said(float(f)) for f in hz[:most]] + ([f"{len(hz) - most} more"] if len(hz) > most else [])
    return (f"The {'tone' if tones else 'point'}{'s' if len(hz) > 1 else ''} at " + " and ".join(x for x in (", ".join(said[:-1]), said[-1]) if x)
            + f" {'were' if len(hz) > 1 else 'was'} left out: what the loop does there is not seen.")


def loop_delay_hides(ms: float) -> str:
    """Why a loop's margins can't be read where a delay turns its phase round before its largest gain."""
    return (f"The phase falls with frequency as a delay of {sig(ms, 2)} ms would make it: whole turns are hidden, and the margins cannot "
            "be read from this sweep.")


def loop_assumed(automatic: bool = False, sparse: bool = False, positive: bool = False, margins: bool = True, stepped: bool = False,
                 left: Sequence[float] = (), delay_ms: Optional[float] = None) -> List[str]:
    """What the margins of a loop read this way rest on, a sentence each. `margins` False: none are given, so only what
    holds of the curve itself. `left`: the frequencies inside the sweep that have no figure."""
    about = [t for t, on in ((LOOP_TURNS, True), (LOOP_AUTOMATIC, automatic), (LOOP_SPARSE, sparse)) if on and margins]
    return (about + ([LOOP_BETWEEN] if stepped else []) + ([loop_left_out(left, stepped)] if len(left) else [])
            + ([LOOP_POSITIVE] if positive else []) + ([loop_delay_hides(delay_ms)] if delay_ms else []))


def loop_untold(x: dict) -> bool:
    """The loop's inversion in doubt: nothing that depends on it is given (a run saved by an earlier version, which gave
    its figures all the same, keeps them)."""
    return bool((x or {}).get("inversionUnclear")) and (x or {}).get("inverted") is None


def loop_read_as(x: dict) -> str:
    """How a loop's response was read, T or -T, and how that was decided (a run saved before that was given: the first alone)."""
    x = x or {}
    how = x.get("inversionFrom")
    if loop_untold(x):
        return ("as measured: its phase doesn't fit an injection. Check that IN R is where the signal goes in and IN L where "
                "it comes back, or set Loop inversion" if how == "hookup" else
                "as measured: its phase fits neither T nor −T clearly. Set Loop inversion")
    if how:
        return ("read as −T, the inversion taken out" if x.get("inverted") else "read as T, with no inversion in it") + f" ({LOOP_HOW.get(how, how)})"
    return ("read as −T, the inversion taken out" if x.get("inverted") else "read as T: a broken loop") + (
        "; unclear: the band's phase sits near ±90°, so the inversion may be read wrong" if x.get("inversionUnclear") else "")


def loop_near(step, why: str = "") -> str:
    """Where a loop's phase isn't known between two points `step` (Hz, Hz), or its curve isn't (`why`)."""
    f = math.sqrt(float(step[0]) * float(step[1]))
    return (why or "the phase isn't resolved") + " near " + (f"{sig(f / 1000)} kHz" if f >= 1000 else f"{sig(f)} Hz")


def loop_withheld(x: dict, side: Optional[dict] = None, what: str = "") -> str:
    """Why a figure of a loop that hangs on its phase isn't given, "" where nothing says so: for the whole of it, or for
    one side of the band (`side`: its hf or lf) or the closest approach; `what` "pm": for its phase margin alone too."""
    if loop_untold(x):
        return ("phase doesn't fit an injection: set Loop inversion" if (x or {}).get("inversionFrom") == "hookup" else
                "inversion unknown: set Loop inversion")
    if (side or {}).get("unresolved"):
        return loop_near(side["unresolved"])
    if (side or {}).get("pmUnresolved") and what == "pm":
        return loop_near(side["pmUnresolved"], "too few points")
    if (side or {}).get("delayTurnsMs"):
        return f"whole turns hidden by a {sig(side['delayTurnsMs'], 2)} ms delay"
    if (side or {}).get("positiveFeedback"):
        return "positive feedback at its peak: check Loop inversion"
    if (side or {}).get("turnUnclear"):
        return "phase far ahead of the gain's: sweep lower"
    if (side or {}).get("wrongWay"):
        return "fits no working loop: check Loop inversion"
    return ""
