"""A result in a sentence, and what counts as good: for someone who doesn't yet read the tiles at a glance.

headline(m, results, own) -> {"text": the run on show in plain words, "good": the figures usual for this kind of
reading}. The first is worked out from the result; the second is fixed text per measurement, a yardstick and not a
verdict (the project's limits are the verdict). Figures are for line-level and power audio electronics.
"""
from __future__ import annotations

import re
from typing import Optional

from . import words as W


def half_cycle(f0: Optional[float]) -> str:
    """Half a cycle of the tone at f0 Hz, in words: 'half a cycle, 500 µs' ('half a cycle' with no frequency). One tone
    can't tell an inversion from a delay of that much (a converter or DSP stage), so a polarity read inverted from one
    tone's phase says both."""
    return "half a cycle" + (f", {W.seconds(1 / (2 * f0), 2)}" if f0 else "")


def inverted_words(f0: Optional[float]) -> str:
    """A polarity read inverted from one tone's phase, hedged as the headline hedges it: 'inverted, or delayed by about
    half a cycle, 500 µs'."""
    return f"inverted, or delayed by about {half_cycle(f0)}"

GOOD = {
    "thd": "For scale (rules of thumb): under 0.01 % (−80 dB) is usual for solid-state line gear; 0.05 to 1 % (−66 to −40 dB) for valve stages at working level, mostly second harmonic; above 1 % can be heard on most music.",
    "noise": "For scale (rules of thumb): a quiet line stage is under −90 dBV (32 µV) unweighted, and −100 dBV A-weighted is very quiet. Hum that stands out of the hiss is heard long before the total says so.",
    "fr": "For scale (rules of thumb): ±0.1 dB from 20 Hz to 20 kHz is flat for solid-state gear; ±0.5 dB for valve gear with transformers. A droop of 1 dB at 20 Hz or 20 kHz is common and hard to hear; a peak above 20 kHz points at a transformer resonance or too little stability margin.",
    "tvf": "For scale (rules of thumb): distortion that rises toward 20 Hz is a transformer or a coupling capacitor running out; toward 20 kHz, feedback running out. Flat across the band is the ideal.",
    "tvl": "For scale (rules of thumb): at low levels THD+N falls 1 dB for each dB of level (it is noise); where it turns and rises, distortion has taken over; where it shoots up, the stage clips. The lowest point is its best working level.",
    "xtalk": "For scale (rules of thumb): −60 dB is inaudible in normal listening. Valve stereo gear is typically −50 to −70 dB at 1 kHz and up to 26 dB worse at 20 kHz where capacitance couples the channels (6 dB an octave from 1 kHz, says the Audio Measurement Handbook); solid-state line gear −80 dB or better.",
    "zout": "For scale (rules of thumb): solid-state power amplifiers are under 0.1 Ω (a damping factor over 80 against 8 Ω); valve amplifiers with feedback 0.5 to 2 Ω, without 2 to 8 Ω. A line stage under 1 kΩ drives any cable and any input.",
    "imd": "For scale (rules of thumb): SMPTE under 0.1 % (−60 dB) is clean; valve gear reads 0.3 to 2 %. The high-frequency pair (CCIF) shows what the SMPTE pair doesn’t: trouble near the top of the band.",
    "maxout": "For scale (rules of thumb): 1 % THD+N is the EIA/CTA-2006 clipping convention and the usual definition of an amplifier’s power; makers rate home amplifiers at their own figure, often 0.1 % or less; 3 to 10 % is guitar and single-ended valve practice, where clipping is soft.",
    "cmrr": "For scale (rules of thumb): 40 dB is a plain balanced input; 60 dB a good one; 80 dB or more needs a transformer or trimmed resistors, and matters most at mains frequency.",
    "wave": "For scale (rules of thumb): a square wave’s overshoot under 10 % with ringing that dies in a cycle or two is well behaved; tilt on a low square is the low-frequency rolloff; ringing that doesn’t die is too little stability margin.",
    "trend": "For scale (rules of thumb): a valve amplifier’s level and bias drift for 10 to 30 minutes from cold; a few hundredths of a dB afterwards is steady.",
    "pop": "For scale (rules of thumb): a switch-on thump under 100 mV at a power amplifier’s input is harmless; a volt or more wants a muting delay.",
    "imp": "For scale (rules of thumb): a line input is usually 10 kΩ to 1 MΩ, falling at high frequencies with its capacitance; a loudspeaker swings between about 0.8 and 5 times its nominal impedance.",
    "gen": "",
    "wf": "For scale (rules of thumb): a good turntable reads under 0.05 % weighted (peak, two sigma); 0.1 % is fair; above 0.2 % is heard on held piano notes. "
          "A cassette deck is good under 0.1 %, a reel-to-reel under 0.05 %. A test record's own centre hole and warps add a few hundredths.",
    # the DAC's own measurements: a DAC's figures carry their standing beside them and no yardstick [design 11.3, 11.2]
    "dac": "", "nmod": "", "oob": "", "lowlevel": "", "jtest": "", "impulse": "",
}
# an input impedance's own rules of thumb (Output & input impedance run on a device's input)
GOOD_ZOUT_INPUT = ("For scale (rules of thumb): a line input is usually 10 kΩ to 1 MΩ, with 50 to 300 pF across it (its cable included). "
                   "The source driving it should be a tenth of that or less; a valve stage's 1 MΩ grid suits almost anything.")
ORDINAL = {2: "second", 3: "third", 4: "fourth", 5: "fifth"}
# a run whose input clipped: its figures are the analyzer's clipped input, not the device (a clipped sine reads less level
# and power than it had, and distortion the device needn't have), so none of them is given as the device's
CLIPPED = ("The analyzer’s input clipped: these readings are the analyzer’s, not the device’s. "
           "Choose a higher input range (or Auto) and measure again.")


def _pct(db: float) -> str:
    """A ratio in dB as a percentage in plain figures, as the tiles print it: 0.00022 %, never 2.2e-04 %."""
    return W.pct_of_db(db)


def _both(vals, fmt) -> str:
    vals = [v for v in vals if v is not None]
    if not vals:
        return "—"
    return fmt(vals[0]) if len(vals) == 1 or abs(vals[0] - vals[1]) < 0.05 else " / ".join(fmt(v) for v in vals)


def _thd(r: dict, own: Optional[dict], ext_db: float = 0.0) -> str:
    if r.get("overloaded") is True:
        return CLIPPED
    # only the channels the generator played into: the other input holds noise, its THD+N and polarity no reading
    played = (r.get("tone") or {}).get("channels") or "LR"
    named = {k: c for k, c in (r.get("channels") or {}).items() if k in played and c and c.get("thdn") is not None}
    ch = list(named.values())
    if not ch:
        return r.get("summary") or ""
    worst = max(ch, key=lambda c: c["thdn"])
    text = f"THD+N is {_both([c['thdn'] for c in ch], lambda v: f'{v:.1f} dB')} ({_pct(worst['thdn'])})"
    lv = worst.get("level")
    if lv is not None and ext_db:
        # the level as the Level tile shows it: less the external gain, so referred to the device's input; the analyzer's
        # own figure (and the power, which is into the load at the analyzer's input) beside it
        text += f" at {W.volts(10 ** ((lv - ext_db) / 20))} input-referred ({W.volts(10 ** (lv / 20))} at the analyzer"
        text += (f", {W.power(worst['watts'])})" if worst.get("watts") else ")")
    elif lv is not None:
        text += f" at {W.volts(10 ** (lv / 20))}"
        if worst.get("watts"):
            text += f", {W.power(worst['watts'])}"
    made = worst.get("made")
    if made:
        share = made["share"][made["most"]]
        why = (f"the mains reads {W.mains_nominal(made['humOther']):g} Hz, not the project’s {made['mains']:g}" if made.get("humOther") and made.get("mains")
               else "the bins too coarse to tell them apart")
        what = {"thd": "distortion", "hum": "hum", "noise": "noise", "humNoise": f"hum and noise ({why})"}[made["most"]]
        text += f": {'nearly all' if share > 0.9 else 'mostly' if share > 0.6 else 'the largest part'} {what}"
        if made["most"] == "thd":
            hs = [h for h in (worst.get("harmonics") or []) if h.get("dbc") is not None]
            if hs:
                top = max(hs, key=lambda h: h["dbc"])
                text += f", the {ORDINAL.get(top['n'], str(top['n']) + 'th')} harmonic largest"
        elif made["most"] == "hum" and made.get("humKind"):
            text += f" ({made['humKind']['name']})"
    text += "."
    if own and own.get("same"):
        text += " That is the analyzer’s own floor: the device is at least this good."
    elif own and own.get("close"):
        # to a tenth, as the tile: a margin short of the three-times rule (app.baseline) never reads as one clear of it
        text += f" Only {own['least']:.1f} dB above the analyzer’s own: part of it is the analyzer’s."
    inv = [k for k, c in named.items() if c.get("polarity") == "inverted"]
    if inv:
        # one tone can't tell an inversion from a delay of half a cycle (a converter or DSP stage): say both
        f0 = (r.get("tone") or {}).get("hz") or r.get("fundamentalHz")     # the generator's frequency: the phase is read there
        at = f" at {W.hz(f0)}" if f0 else ""
        late = half_cycle(f0)
        if len(inv) == len(named):
            text += f" The tone’s phase reads inverted{at}: the output is inverted, or the device delays it by about {late}."
        elif any(c.get("polarity") == "same" for c in named.values()):
            text += f" One channel reads inverted against the other{at} (or lags it by about {late})."
        else:                                      # the other's polarity unclear (or unread): name the one that is inverted
            text += f" The {'left' if inv[0] == 'L' else 'right'} channel reads inverted{at} (or is delayed by about {late})."
    return text


def _noise(r: dict, own: Optional[dict], ext_db: float = 0.0) -> str:
    if r.get("overloaded") is True:
        return CLIPPED
    ch = [c for c in (r.get("channels") or {}).values() if c and c.get("rms") is not None]
    if not ch:
        return r.get("summary") or ""
    # the figure the tiles and the verdict use: the chosen meter's reading where there is one (quasi-peak for 468,
    # average for ARM), else the RMS; less the external gain the tiles take off: input-referred, as the tile says
    read = lambda c: (c["detected"] if c.get("detected") is not None else c["rms"]) - ext_db        # noqa: E731
    worst = max(ch, key=read)
    volts = W.volts(10 ** (read(worst) / 20))
    wt = {"None": "unweighted", "A": "A-weighted", "C": "C-weighted"}.get(r.get("weighting"), f"{r.get('weighting')}-weighted")
    if r.get("weighting") == "User" or r.get("weightingUser") is True:       # the user's curve named: never "unweighted" through it
        mine = "through your curve" + (f" ({r['weightingUserName']})" if r.get("weightingUserName") else "")
        wt = mine if r.get("weighting") in ("User", "None", None) else f"{wt} and {mine}"
    det = r.get("detector") if any(c.get("detected") is not None for c in ch) else None
    text = (f"Noise is {_both([read(c) for c in ch], lambda v: f'{v:.1f} dBV')} ({volts}), {wt}"
            + (f", {det.lower()}" + (", highest" if r.get("qpRead") == "Highest" else "") if det and det != "RMS" else "")
            + (f", input-referred (less the {W.sig(ext_db, 4)} dB DUT gain)" if ext_db else ""))
    share = worst.get("humShare")
    other = next((c.get("humOther") for c in ch if c.get("humOther")), None)
    if other:
        # the mains read at the other nominal: the hum at the project's isn't the hum, and no share of it is given
        text += f": the mains lines stand at {W.mains_nominal(other):g} Hz, not the project’s {float(r.get('mains') or 0):g} (see the check)"
    elif share is not None:
        if share > 0.5:
            text += f": {'nearly all' if share > 0.9 else 'mostly'} hum" + (f" ({worst['humKind']['name']})" if worst.get("humKind") else "")
        elif share > 0.05:
            text += f": mostly hiss, with {100 * share:.0f} % hum" + (f" ({worst['humKind']['name']})" if worst.get("humKind") else "")
        else:
            text += ": hiss, with no hum to speak of"
    text += "."
    if own and own.get("same"):
        text += " That is the analyzer’s own noise on this input range: the device is at least this quiet."
    elif own and own.get("close"):
        text += f" Only {own['least']:.1f} dB above the analyzer’s own noise: part of it is the analyzer’s."
    return text


def headline(m: str, results: Optional[dict], own: Optional[dict] = None, ext_db: float = 0.0) -> Optional[dict]:
    if not results:
        return None
    if results.get("generic") == "dac":
        # a digital run's generic result [design 12.4, 11.1]: app.dacviews words it, before anything analogue reads it;
        # it carries no yardstick [design 11.3], for a DAC-capable measurement's digital run too
        from . import dacviews
        return dacviews.headline(results)
    try:
        text = _thd(results, own, ext_db) if m == "thd" else _noise(results, own, ext_db) if m == "noise" else (results.get("summary") or "")
    except (KeyError, TypeError, ValueError):
        text = results.get("summary") or ""
    if text and not text.endswith((".", "?", "!")):
        text += "."
    text = re.sub(r"(?<![\w.])-(?=\d)", "−", text)       # a minus sign before a number, as the tiles print it
    good = GOOD.get(m, "")
    if m == "zout" and results.get("side") == "input":
        good = GOOD_ZOUT_INPUT
    return {"text": text, "good": good}
