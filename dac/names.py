"""Public names, and what each reading, series and check was made from, for anything a person reads: a part by the
level it was played at ("−1 dBFS", never "t1"), a check by what it looks at ("Range consistency", never "K2"), a
reading by its plain name. One registry, read by the window's projection (app/present.py); the procedures' own labels,
keys and check names stay as they are (analysis and the repeat procedure read them).

stamp() runs where a procedure's result is made (dac.meas.run): it sets each reading's and series' `stimulus` from the
parts the procedure read (codes, never English: the part named in the reading's key, the one part the procedure read,
or, for the procedures whose unsuffixed readings belong to the highest-level part read, that part), and adds to each
check's figures what it was made from (its family, the part, the channels) and its evidence as rows. Nothing it adds is
a figure: a reading, a bound, a standing or a word is never touched."""
from __future__ import annotations

import math
import re
from typing import Any, Dict, Iterable, List, Optional

from . import text as _text

# the procedures whose readings with no part in their key belong to the highest-level part the procedure read
# (spectra.x2_figures: "sinad", "enob" and the rest are the loudest tone's; the others carry ":<level re L1>")
HIGHEST_UNSUFFIXED = ("spectra.x2_figures",)
# readings whose key names no part though each is of one: polarity's two signals
KEY_PART = {"polarityBurst": "pol:burst", "polarityTwoTone": "pol:two-tone"}
# keys whose last code is a count, never a level re L1 (a repeat's index)
COUNTED = ("repeat:",)


def code_in(text: str, codes: Iterable[str]) -> Optional[str]:
    """The part code that a name or key names among `codes`, the longest first so "pol:two-tone" is never read as a
    part "pol"; None where it names none."""
    t = str(text or "")
    for code in sorted((str(c) for c in codes), key=len, reverse=True):
        if re.search(r"(?<![\w-])" + re.escape(code) + r"(?![\w-])", t):
            return code
    return None

# a reading's plain name, by its key's code (the key's first part: "thdn", "h2", "dynamicRange", "floor:-1" ...)
READINGS = {
    "thdn": "THD+N", "thdnRemovedBins": "THD+N, the removed bins", "thdnNarrow": "THD+N, narrow notch",
    "thdnClose": "Close to the tone", "thdnWide": "THD+N, beyond the band", "thdnUp": "THD+N one range up",
    "thdnAgain": "THD+N read again", "thdn22k4": "THD+N to 22.4 kHz", "thdnReach": "THD+N to the analyzer's reach",
    "thdnFull": "THD+N, the whole band", "dynamicRange": "Dynamic range", "dynamicRangeRemovedBins": "Dynamic range, the removed bins",
    "dynamicRangeNoNotch": "Dynamic range, no notch", "dynamicRangeUnweighted": "Dynamic range, unweighted",
    "drA": "Dynamic range, A-weighted", "drUnweighted": "Dynamic range, unweighted", "dr468Qp": "Dynamic range, ITU-R 468 quasi-peak",
    "gainMatching": "Gain matching", "polarityBurst": "Polarity, burst", "polarityTwoTone": "Polarity, two tones",
    "stepOvershootPct": "Overshoot", "stepRiseUs": "Rise time", "stepSagPct": "Sag", "ringKhz": "Ringing frequency",
    "ringBefore": "Ringing before the peak", "ringAfter": "Ringing after the peak", "envelopeFloor": "Noise floor of the envelope",
    "sinad": "SINAD", "snr": "SNR", "enob": "ENOB", "sfdr": "SFDR", "excessNoise": "Excess noise",
    "floor": "Noise floor", "floorDensity": "Noise spectral density", "foldCandidates": "Aliased harmonics",
    "crosstalkFull": "Crosstalk, the whole band", "fullScaleV": "Full-scale output", "smallestSlipNs": "Smallest slip seen",
    "repeatSpread": "Repeatability", "repeatSd": "Standard deviation over the repeats", "repeatMean": "Mean of the repeats",
}
for _h in range(2, 11):
    READINGS[f"h{_h}"] = f"H{_h}"
# a check's own readings with no plain name of their own above ("k1Noise", "k1IdleNoise")
CHECK_READINGS = {"noise": "THD+N level", "idleNoise": "Idle channel noise"}

# a check's family, by the code its name begins with or its path name (the procedures' own names, dac.model.PATH_CHECKS
# and the run's own checks by id), and its plain name; FAMILIES says what each guards and the scope its producer
# makes it at
CHECKS = {
    "K1": "own", "K2": "ranges", "K3 with and without": "lowpass", "K3 for DSD": "lowpass", "K4": "known",
    "K5 two methods": "methods", "K5 split": "split", "K8": "averages", "two two-clock methods": "clock",
    "readback": "readback", "rate": "rate", "level": "level", "word length (toggle)": "wordlength",
    "word length (sub-LSB tone)": "sublsb", "word length (dither)": "dither", "continuity": "continuity",
    "channels": "channels", "dop": "dop", "de-emphasis": "deemphasis", "bit for bit": "bitforbit",
    "staircase monotonic": "staircase", "DSD profile check": "dsdprofile",
}
# the check page's own name for a check the registry keeps as main named it (the record, the report and the CSV say it
# as before; only "DAC: device and path" names it, app.present._dac_checks)
CHECK_PAGE_FAMILIES = {"lock and switching": "dsdlock"}
# the run's own checks, by the id they are kept under, and the family each is a member of (a slip in the stream is
# continuity's own evidence: one check, never two rows)
# the reason each of the run's own checks stands for, where a run kept before reasons were recorded holds its id alone
RUN_REASONS = {"stream.slip": "slip", "stream.glitch": "glitch", "procedure.failed": "procedure-failed",
               "dac.mute": "mute-suspected", "clock.gate": "gated", "not.built": "not-built",
               "part.unreadable": "part-unreadable", "part.left": "left-out", "three.mains": "product-on-mains",
               "part.olderFiles": "older-files"}
# an older run's own checks, kept before they carried an id: each read by its words as the check it is (the window,
# the report and the film strip read them by this one list)
RUN_WARNINGS = (
    (re.compile(r"^(?P<label>.+?)(?: \((?P<ch>[LR])\))? is (?P<st>limited by the analyzer|limited by the test signal): "
                r"(?P<value>.*?)\.?$", re.S), "reading.limited"),
    (re.compile(r"^The DAC may mute on"), "dac.mute"),
    (re.compile(r"^\d+ readings? shown as a dash by the clock's gate"), "clock.gate"),
    (re.compile(r"^Not built yet, shown as dashes"), "not.built"),
    (re.compile(r"^The (?:description|signal|capture) of part "), "part.unreadable"),
    (re.compile(r"^\S.* was left out: it was not heard in "), "part.left"),
    (re.compile(r"^A slip in the stream"), "stream.slip"),
    (re.compile(r"^The block check(?: \(7\.3\))? flagged the record"), "stream.glitch"),
    (re.compile(r"^The procedure \S+ failed"), "procedure.failed"),
)


def procedure_copies(res: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """The run's list repeats each procedure's check in these words ("<Name> <word>: <detail>"): each, by its words."""
    out = {}
    for p in ((res or {}).get("dac") or {}).get("results") or []:
        for k in p.get("checks") or []:
            n = str(k.get("name") or "")
            out[_text.minus(f"{n[:1].upper() + n[1:]} {k.get('word')}: {k.get('detail')}")] = k
    return out


def run_check_id(c: Dict[str, Any]) -> Optional[str]:
    """The id of one of the run's own checks: its own, else the one its words name (an older run's); None for a
    procedure's check copied into the run's list."""
    if c.get("id"):
        return str(c["id"])
    for rx, cid in RUN_WARNINGS:
        if rx.search(str(c.get("text") or "")):
            return cid
    return None
RUN_CHECKS = {"run.losses": "acqlost", "stream.slip": "continuity", "stream.glitch": "continuity", "procedure.failed": "procedure",
              "reading.limited": "limited", "dac.mute": "mute", "clock.gate": "gate", "not.built": "notbuilt",
              "part.unreadable": "parts", "part.left": "parts",
              # (0.52.0: test files played by hand that were written with other settings, app.dacanalyse)
              "part.olderFiles": "parts",
              # (0.50.0: Three-tone's products on a mains multiple, the analogue run's own check, app.present names it so)
              "three.mains": "imdmains"}
# each family: its plain name, its hover line (what the check does, at most HOVER_MAX words) and the scope its producer
# makes it at: the whole run, a tone (one check per part played), a channel. Each name and line is written from what
# the producer compares (the function named beside it), never from its code; INFO says it in two or three sentences
FAMILIES = {
    # dac.meas.checks.k1_analyzer
    "own": ("Analyzer's share of each reading", "Is each result about 9.5 dB clear of the analyzer's own?", "run"),
    # dac.meas.checks.k2_ranges (_k2_part)
    "ranges": ("Same harmonics on two input ranges", "Harmonics read again on the analyzer's next input range should match.",
               "tone"),
    # dac.meas.checks.k3_lowpass
    "lowpass": ("Same readings through a low-pass", "Results with and without a low-pass filter should agree.", "run"),
    # dac.meas.checks.k4_known
    "known": ("Known distortion read back", "A harmonic added on purpose should read back at its sent level.",
              "channel"),
    # dac.meas.checks.k5_chain
    "methods": ("Figures: FFT vs filters", "THD+N and noise worked out again by time-domain filters.",
                "tone"),
    # dac.meas.checks.k5_split
    "split": ("Tones plus noise equal the total", "Fitted tones plus leftover noise should match the raw capture's power.",
              "tone"),
    # dac.meas.checks.k8_averages
    "averages": ("Power vs synchronous averaging", "Power and synchronous averages should agree on each harmonic.",
                 "tone"),
    # dac.clock.turnback.k5_methods (_part_result)
    "clock": ("Harmonics: resampled vs not", "Harmonics read without resampling should match the reported ones.",
              "tone"),
    # dac.pathcheck.readback
    "readback": ("Device reports the format sent", "What the device reports of its rate, format and volume.",
                 "run"),
    # dac.pathcheck._ratecheck_read
    "rate": ("DAC runs at the rate sent", "A tone's image near half the rate shows the rate played.", "run"),
    # dac.pathcheck._level
    "level": ("Output level vs maker and past runs", "The output at the maximum level, against the maker's and past runs.",
              "run"),
    # dac.pathcheck.wordlength_toggle
    "wordlength": ("Active word length (bit toggle)", "Low bits toggled one at a time: how many move the output.", "run"),
    # dac.pathcheck._sublsb_ch
    "sublsb": ("Sub-LSB tone", "A tone below the last 16-bit step, and what comes out.", "run"),
    # dac.pathcheck._dither_way_ch
    "dither": ("Word-length reduction", "Low-level tones show whether the path dithers, rounds or truncates.",
               "run"),
    # dac.pathcheck._continuity_long, and the run's stream.slip and stream.glitch (app.dacanalyse)
    "continuity": ("Stream continuity", "Each record searched for a break in the stream.", "run"),
    # dac.pathcheck._channels
    "channels": ("Channel identification", "A tone on one channel should arrive on its own input.", "run"),
    # dac.pathcheck._dop
    "dop": ("DSD decoding", "The decoded DSD tone at its level, with the stream's own noise.", "run"),
    # dac.pathcheck._deemphasis
    "deemphasis": ("De-emphasis", "Whether the response falls where CD de-emphasis would cut treble.", "run"),
    # (dac.model.PATH_CHECKS names it; no producer makes it in this version)
    "bitforbit": ("Bit-perfect", "The codes sent should reach the DAC unchanged.", "run"),
    # dac.meas.lowlevel (the staircase check)
    "staircase": ("Monotonicity", "Each one-step rise of a slow staircase, read for its rise.",
                  "run"),
    # dac.dsd.checks (the profile's checks)
    "dsdprofile": ("DSD modulator behaves", "Checks on the DSD modulator that made the test signals.", "run"),
    # app.dacanalyse (procedure.failed)
    "procedure": ("Every measurement ran", "Whether a step of the analysis stopped with an error.", "run"),
    # app.dacanalyse._checks (reading.limited)
    "limited": ("Readings limited by analyzer or signal", "Results under about 9.5 dB clear of the analyzer's or signal's own.",
                "run"),
    # app.dacanalyse._checks (dac.mute)
    "mute": ("Zero-data auto-mute", "Whether digital silence reads quieter than the DAC's noise.", "run"),
    # app.dacanalyse._checks (clock.gate)
    "gate": ("Readings held for clock timing", "Results shown as dashes because the DAC's clock was not timed.",
             "run"),
    # app.dacanalyse._checks (not.built)
    "notbuilt": ("Readings not made yet", "Results this version of the program does not make yet.", "run"),
    # dac.meas.dsd.s11_lock (the DoP check again, on the run's DSD tones, as dac.pathcheck._dop makes it)
    "dsdlock": ("DSD locks and stays locked", "Every DSD tone decoded, with no moment of hiss.", "run"),
    # app.dacanalyse (part.unreadable, part.left, part.olderFiles)
    "parts": ("Every test signal analysed", "Whether each signal played was heard and analysed.", "run"),
}
# what each check compares, what each result means and what to do, two or three sentences (behind its (i))
INFO = {
    "own": "Each result (THD+N, the residual, every harmonic, dynamic range, idle noise) is set beside the analyzer's own "
           "figure for the same input range and sample rate, from its saved characterisation. A result about 9.5 dB or "
           "more clear of it is verified (AES17's three-times rule); one closer is limited by the analyzer or given as "
           "a bound or a range, and one whose analyzer figure is only partly known is not judged or limited. Where results are not "
           "judged, characterise the analyzer for these inputs and levels on the Analyzer page, then measure again.",
    "ranges": "Each tone is read on its analyzer input range and again one range up, and each harmonic is compared "
              "between the two. Confirmed when every harmonic seen stands about 9.5 dB or more over both the difference "
              "between the ranges and the analyzer's loopback figure, and the first range read again agrees. Where no "
              "harmonic stood above the noise there is nothing to compare: it is noted, which is normal for a clean DAC.",
    "lowpass": "With a low-pass described, the same PCM measurement is compared with and without it, the filter's own "
               "response taken off: confirmed when every pair agrees within 0.5 dB, failed when one does not. A figure "
               "read one way only leaves it not checked, and on a DSD run no such comparison is made.",
    "known": "A tone is played with a harmonic of known level added, its phase stepped through a full turn, and a circle "
             "is fitted to the results. Confirmed when the added harmonic (and the extra tone that is no harmonic, "
             "where one was sent) reads within 0.5 dB of what was sent; failed when it does not; inconclusive when a "
             "phase step does not clear the noise.",
    "methods": "THD+N, the noise under the −60 dB tone, dynamic range and idle noise are worked out a second time by a "
               "chain of time-domain filters that shares no code with the FFT band sums that give the reported figure. "
               "Confirmed when the two agree within 0.1 dB; failed when they do not, and the reported figure is then in "
               "doubt: measure again.",
    "split": "Each tone is read by fitting its lines and taking what is left as noise. Here the power of those lines plus "
             "what is left is held against the raw capture's own power, over the whole band and, where there is a "
             "tone, away from it. Confirmed within 0.1 dB; a difference means power was lost or added, and the "
             "figures built on the split are in doubt.",
    "averages": "Each harmonic is read from a power average, which keeps everything, and from an average over the "
                "signal's periods, which keeps only what is locked to the tone. Confirmed when every line both show "
                "agrees within 1 dB; failed when one shows more than the other can hold. Not shown: no harmonic could "
                "be compared.",
    "clock": "The reported harmonics come from resampling the capture onto the DAC's clock. Here they are read a second "
             "way, without resampling, and every harmonic compared (20 dB or more over the noise, alone in its lobe) "
             "must agree within 0.5 dB. Not compared: no harmonic qualified, or the signal was read by averaging its "
             "periods.",
    "readback": "Where the route allows, the device is asked what it is doing while the stream runs: its rate, its "
                "format, its volume and mute where it reports them, sole use and the transport. Failed names a "
                "condition that does not hold; test files have no read-back, so it is not checked there.",
    "rate": "A tone 50 Hz under half the sample rate is played: a DAC running at the rate sent puts its image 100 Hz "
            "above it. Confirmed when the image is there; failed when it is elsewhere, or when neither the tone nor "
            "the 997 Hz reference came through.",
    "level": "The output at the maximum input level is held against the maker's figure (within 1 dB) and against the "
             "same DAC's earlier runs (within 0.05 dB). Failed: it differs from one of them; check the DAC's volume "
             "and settings, then measure again.",
    "wordlength": "Tones made by toggling one bit at a time, from bit 12 down, are played; a bit in use moves the tone "
                  "by 3 to 9 dB from the bit before. Confirmed when every bit sent is shown in use; otherwise the "
                  "result says how many bits were seen.",
    "sublsb": "A tone at −110 dBFS, smaller than the last step of a 16-bit word, is played and read. Failed when it "
              "comes out gone, squared or distorted. A clean tone is never confirmed on its own: a path that dithers "
              "to a shorter word passes it too.",
    "dither": "Low-level tones, with and without an offset, and the −110 dBFS tone are read against a table of what "
              "each way of shortening a word does to them. Failed: they match one such rule, named in the result; "
              "confirmed: no rounding shown; otherwise it cannot say.",
    "continuity": "Every record of the run is searched for a break in the stream: the stream's own counts, blocks and "
                  "periods unlike their neighbours, a splice in the samples, and the timing tones round a record. "
                  "Failed: something was found in a record, said in its row; results that use the record may be "
                  "withheld or marked, the notice says which; measure again. Inconclusive: a record could not show a "
                  "slip as small as one sample.",
    "channels": "A quiet tone is played on the left only, then on the right only. Confirmed when each arrives on its "
                "own input and not on the other (or 20 dB under it); failed when it arrives on the other input or on "
                "both.",
    "dop": "A DSD tone is played. The level, noise and THD+N of the decoded tone are compared with those of the stream as "
           "sent. Confirmed when they match; it shows the stream decoded, not that every bit arrived.",
    "deemphasis": "The response is read where CD de-emphasis (50/15 µs) would cut it by 0.3 dB or more. Confirmed when "
                  "it stays flat there; failed when it follows that curve.",
    "bitforbit": "It would compare the codes sent with those the DAC receives. This version does not make this check, so "
                 "no run shows it.",
    "staircase": "A slow staircase of the smallest steps (one LSB at a time) is played, averaged over its cycles, and "
                 "each step's level read, channel by channel. Confirmed when every step rises by more than three times "
                 "the scatter of a rise; failed when one falls by that much; inconclusive when a step moves less.",
    "dsdprofile": "Each DSD modulator, Low noise or High level, was checked at every DSD rate when it was made. The checks "
                  "cover repeating patterns, idle tones, harmonics and noise against level, overloads, and stability. The "
                  "checks are not repeated in a run, so they do not appear in its results.",
    "procedure": "Each step of the analysis runs on its own; one that stops with an error leaves its results as "
                 "dashes with the error beside them, and the rest of the run stands. Failed names the step: measure "
                 "again, and keep the run if it repeats.",
    "limited": "Each result less than about 9.5 dB clear of the analyzer's own figure, or of the test signal's, is listed "
               "here. The DAC's own may be better than the result shows; it is not a fault of the DAC.",
    "mute": "Digital silence is held against the noise under the −60 dBFS tone. If silence reads quieter, or exactly "
            "silent, the DAC may mute on all-zero codes, and its idle-noise result flatters it.",
    "gate": "A result that needs the DAC's clock timed is shown as a dash when the clock could not be timed well "
            "enough on that record. The results it holds back are counted here.",
    "notbuilt": "Some results of this measurement are not made by this version of the program. They are shown as "
                "dashes and named here; nothing else of the run depends on them.",
    "dsdlock": "The DSD decoding check made again on the run's DSD tones: each decoded tone at its level, its noise "
               "compared with the stream's own, and every tone searched for a loss of lock (a burst of hiss). Failed: a tone "
               "was not decoded, or lost lock; otherwise it says what could not be shown.",
    "parts": "Every signal played must be heard, match what was sent and be analysed. One not heard whole is left out "
             "of the run; one that could not be matched or analysed is named. Measure again to read them.",
}
# the checks named for the fault or the thing they look for (the owner, 13 December 2026): beside the name and the
# verdict stands what was found ("Gain compression: none found · confirmed"), from the check's own words (its Found,
# its fault, its short reason), "none found" where a pass has none; a name that states a property ("Frequency
# stability", "Stream continuity") reads right with its verdict alone, and one that says what was found ("Input heard
# no signal", app.present.FAULT_SAID) is that finding; said where it passed or failed (app.present, a row's `finding`)
FAULT_NAMED = ("maxgain", "dither", "mute", "oob", "deemphasis")
NONE_FOUND = "none found"
# Word-length reduction's own good outcome, its finding said first (the owner's decision for 0.43.0): "No rounding
# detected · confirmed", and with the width where it is known, "No rounding to 16 bits detected · confirmed"
DITHER_NONE = "No rounding detected"


def none_found(family: Optional[str]) -> str:
    """What a check named for the fault it looks for found where it passed with no words of its own."""
    return DITHER_NONE if family == "dither" else NONE_FOUND
# a failed one's finding where its reason gives no words of its own: its fault, as the check page names it
# (app.present.PATH_FAULTS), else "found"
FAULT_FOUND = {"deemphasis": "de-emphasis applied", "dither": "path shortens words"}


def finding_failed(family: Optional[str], cell: Optional[str] = None, word: Optional[str] = None) -> str:
    """What a failed check named for a fault found: its reason's short words, else its fault's, else "found"."""
    if cell and cell not in (word, "failed"):
        return cell
    return FAULT_FOUND.get(family or "", "found")


# the checks whose name today IS the fault, said alone where they fail ("Input clipped", never "Input clipped failed"),
# the one list (app.present: a failure's notice, the run's flag, the checks line); a check named for a property
# ("Frequency stability", "Tone found") fails as "<name> failed", one named for the fault it looks for with its finding
FAULT_IS_NAME = ("clipped", "thdthdn", "window", "notch", "apart", "bin", "heard", "mains", "band", "oob", "inpeak",
                 "runclip", "sweepclip", "note")

# each check's name in 0.23.0 where it has changed since (from 0.23.0's own registry): a notice's id, made from the
# check's name then, stays what it was ("failed:Left and right not swapped")
NAMES_0_23 = {
    "averages": "Harmonics by two kinds of average",
    "bitforbit": "Codes pass unchanged",
    "channels": "Left and right not swapped",
    "continuity": "No dropouts",
    "deemphasis": "No de-emphasis applied",
    "dither": "How the path shortens words",
    "dop": "DSD arrives whole (DoP)",
    "edge": "The stimulus's own edge",
    "leakage": "Window leakage near the noise",
    "maxgain": "Gain held up to the target",
    "mute": "DAC mutes on silence?",
    "oob": "Energy above the band",
    "settled": "Tone’s frequency moves",
    "staircase": "Smallest steps rise in order",
    "sublsb": "Tone smaller than one bit",
    "tone": "No tone found",
    "wordlength": "Bits in use, by toggling"
}


def evidence_name(family: Optional[str], plain: Optional[str] = None) -> str:
    """The name a path check's stored evidence carries, as every version since 0.9.0 stored it: its first name."""
    was = FORMERLY.get(family or "", plain if plain is not None else (FAMILIES.get(family or "") or ("",))[0])
    return was[0] if isinstance(was, tuple) else was


def notice_id(family: Optional[str], name: str) -> str:
    """A failed check's notice id, as 0.23.0 gave it: "failed:" and the check's name then."""
    return "failed:" + NAMES_0_23.get(family or "", name)


def with_finding(name: str, finding: Optional[str], word: Optional[str] = None) -> str:
    """A check's name with its finding before its verdict: "Word-length reduction: none found · confirmed"; without a
    verdict, "Word-length reduction: none found"; the name alone where there is no finding."""
    return name + (f": {finding}" if finding else "") + (f" · {word}" if word else "")


# the name each check had before this version, so the help's search finds it by either
FORMERLY = {
    "note": "After-run note", "own": "Analyzer's own margin", "ranges": "Range consistency", "lowpass": "With and without the low-pass",
    "known": "Known distortion", "methods": "Two methods agree", "split": "Lines and noise add up",
    "averages": "Two averages agree", "clock": "Two clock methods agree", "readback": "What the device plays",
    "rate": "Sample rate", "level": "Level", "wordlength": "Word length", "sublsb": "Below the last bit",
    "dither": "Word length, by dither", "continuity": "Continuity", "channels": "Left and right", "dop": ("DSD over PCM", "DoP decoding"),
    "deemphasis": ("De-emphasis", "No de-emphasis applied"), "maxgain": "Gain held up to the target", "bitforbit": "Bit for bit", "staircase": "Staircase rises", "dsdprofile": "DSD profile",
    "procedure": "Each procedure ran", "limited": "Readings at a limit", "mute": "Silence played",
    "gate": "The clock's gate", "notbuilt": "Not built yet", "parts": "Every part read",
    "clipped": "Input headroom", "thdthdn": "THD against THD+N", "window": "Window", "settled": ("Tone settled", "Tone wanders", "Tone’s frequency moves"),
    "notch": "Notch", "leakage": ("Leakage", "Window leakage near the noise"), "apart": "Harmonics apart", "range": "Range settled", "tone": ("A tone to read", "No tone found"),
    "bin": "Tone on a bin", "connected": "What is connected", "gain": "Gain", "heard": "Each input hears",
    "ratings": "Parts' ratings", "band": "The band read", "oob": "Above the band", "inpeak": "Input peak",
}
# the analogue after-run checks, by their id: the family each is a member of, its plain name and its hover line
# (app.engine, the function that writes each id)
_CLIPPED = ("clipped", "Input clipped", "The analyzer's input clipped during the acquisition.")
_THDTHDN = ("thdthdn", "THD read above THD+N", "THD counts harmonics past the band THD+N stops at.")
_WINDOW = ("window", "Window changed for distortion", "Distortion was read through another window.")
_SETTLED = ("settled", "Frequency stability", "Whether the tone's frequency holds within the analysis block.")
_NOTCH = ("notch", "THD+N's notch differs", "THD+N's notch was widened, or departs from AES17's.")
_LEAK = ("leakage", "Spectral leakage below noise", "Whether the tone's window leakage stays below what is read.")
_APART = ("apart", "Harmonics not resolved", "Harmonics too close to the tone or each other to read.")
_RANGE = ("range", "Input range settled", "Whether the tone settled after the attenuator changed range.")
_TONE = ("tone", "Tone found", "Whether a tone stands clear of the noise to read against.")
_BIN = ("bin", "Tone and FFT bins", "The tone was moved onto an FFT bin, or is off one.")
_CONNECTED = ("connected", "Matches what is connected", "The gain and delay against what the Project page says.")
_GAIN = ("gain", "Device gain", "The device's gain at the tone, as read.")
_HEARD = ("heard", "Input heard no signal", "An input played to read no signal.")
_RATINGS = ("ratings", "Within the parts' ratings", "The output against the ratings of the parts named.")
_STEP = ("step", "Sequence step", "How this run was taken within its sequence.")
_MAINS = ("mains", "Mains hum", "The tone near the mains, or hum at another mains frequency.")
_BAND = ("band", "Band cut short", "The band asked for reaches past what this rate reads.")
_OOB = ("oob", "Out-of-band energy", "A tone or noise far above the audio band at the input.")
_INPEAK = ("inpeak", "Input peak too high", "An input read more than the peak this program allows.")
# cross-correlation averaging (app.engine xcorr_*): one device channel fed to both inputs
_XCORR = ("xcorr", "One signal on both inputs", "Whether the signal agrees with the splitter cross-correlation rests on.")
# the stepped sweeps' own (engine._sweep_checks and the checks beside it, app.xtalk, app.outside): each a step or a
# list of steps where it was found (the check's `at`)
_RETAKE = ("retake", "Points retaken or left out", "Steps whose first acquisition missed the tone, read again or left out.")
_SETTLE = ("settle", "Each step settled", "Each step read until its results agreed within Settling tolerance.")
_REACH = ("reach", "Harmonics inside the band", "Whether each step's harmonics fall where THD and THD+N read.")
_LOUDER = ("louder", "A line stronger than the tone", "Steps where another line was stronger than the tone.")
_REGULATE = ("regulate", "Output held at its target", "With the output held, whether each step reached its target.")
_TOPHELD = ("topheld", "Top step held under the level limit", "The sweep's top step, held under the level limit.")
_OVERLOAD = ("overload", "Overloaded steps set aside", "Steps that overloaded the input, left out of the figures.")
_GAINREAD = ("gainread", "Gain read to 0.1 dB", "Steps too near the noise to read their gain finely.")
_STOPWORST = ("stopworst", "Worst THD+N below the stop", "Whether any step below the one that stopped the sweep was read.")
_RANGEKEPT = ("rangekept", "One input range throughout", "Whether the sweep kept one input range for every step.")
_STOPPED = ("stopped", "Sweep ran to its end", "Whether the sweep was stopped before its last step.")
_CALIBRATED = ("calibrated", "Analyzer's response taken out", "The stored loopback calibration, taken out of gain and phase.")
_OUTSIDE = ("outside", "Tones from an outside source", "What was heard of an outside source's tones.")
_SWEEPCLIP = ("sweepclip", "Input clipped during the sweep", "The analyzer's input clipped at one step or more.")
_LATE = ("late", "Response inside the sweep's gate", "Whether each output's sweep reached its input in time.")
_LONE = ("lone", "Lone bands given as bounds", "Sweep bands over the floor with no neighbour that did.")
_FLOOR = ("floor", "Crosstalk above the floor", "Whether any crosstalk stood clear of the analyzer's floor.")
_DRIVE = ("drive", "Level reached at each output", "Whether each output reached the level set at the device.")
_GRADED = ("graded", "Graded against the limit", "Whether a bound settles the crosstalk limit either way.")
# Noise & hum, Intermodulation and Readings over time (app.engine.analyse_noise, app.imd.analyse, app.trend.analyse)
_RUNCLIP = ("runclip", "Input clipped on a reading", "The analyzer's input clipped while the run read.")
_IMDMAINS = ("imdmains", "Products clear of the mains", "Whether hum or supply ripple falls where a product is read.")
_IMDBINS = ("imdbins", "Each tone on a bin of its own", "Whether the multitone's tones sit on bins of their own.")
_IMDHUM = ("imdhum", "Hum taken out of the gaps", "Whether each hum line could be fitted and taken out.")
_NPRHUM = ("nprhum", "Notches clear of hum", "Whether hum or another line fills a notch of the noise.")
_IMDORDER = ("imdorder", "Every product read apart", "Whether each product an order counts was read on its own.")
_IMDGRADED = ("imdgraded", "Graded against the IMD limit", "Whether each channel's IMD could be held against the limit.")
_IMDSTOP = ("imdstop", "IMD sweep ran to its end", "Whether the IMD sweep stopped before its last step.")
_TRENDSTOP = ("trendstop", "Ran to its end", "Whether the run was stopped before its end.")
# Frequency response, Output & input impedance, Impedance and CMRR (app.engine.analyse_fr and its calibration checks,
# app.zout, app.imp, app.cmrr): their checks are kept without an id, each read by its opening words
_ACLIP = ("aclip", "Input clipped during the run", "The analyzer's input clipped while the run played.")
_FRREF = ("frref", "Right input as the reference", "Whether L over R could be formed from the right input.")
_FRLATE = ("frlate", "Response inside the recording", "Whether the device's response arrived before the recording stopped.")
_FRPHASE = ("frphase", "Phase followed between tones", "Whether the phase could be followed from one tone to the next.")
_FRGATE = ("frgate", "Harmonics gated out of the response", "Whether the sweep is long enough to gate its harmonics out.")
_FRCAL = ("frcal", "Calibration fits the run", "Whether the stored calibration was made as this run was.")
_FRCORR = ("frcorr", "Correction curve applied", "Whether the correction curve is there and changes the result.")
_FRREFHZ = ("frrefhz", "Reference frequency read", "Whether the sweep reached the frequency flatness is read against.")
_ZRES = ("zres", "Series resistor suits the input", "Whether the level fell a readable amount with the resistor in.")
_ZSPK = ("zspk", "Loudspeaker curve covers the sweep", "Whether the loudspeaker's curve covers the sweep's tones and 1 kHz.")
_ZCAP = ("zcap", "Capacitance across the load counted", "Whether a shunt both loads share could read as the output's.")
_ZSWAP = ("zswap", "Load swapped between the passes", "Whether the level moved the way the second load should move it.")
_ICAP = ("icap", "Capacitance at the node counted", "Whether a shunt at the jig's node could read as the part.")
_IFAR = ("ifar", "Part near the resistor's value", "Whether the part's impedance stays near the series resistor's value.")
_CMFLOOR = ("cmfloor", "Common-mode tone above the floor", "Whether anything came through clear of the floor.")
_CMHUM = ("cmhum", "Common-mode tones clear of hum", "Whether hum beside a tone was in its result.")
_CMWIRED = ("cmwired", "Input rewired for common mode", "Whether the second pass reads well under the first.")
_CMIEC = ("cmiec", "IEC's imbalance method", "The 10 Ω imbalance passes, the lower rejection of the two reported.")
ANALOGUE = {
    "sweep.points_left_out": _RETAKE, "sweep.points_retaken": _RETAKE,           # engine.proof_checks
    "sweep.never_settled": _SETTLE,                                              # engine._sweep_checks
    "sweep.h2_beyond_reach": _REACH, "sweep.h2_past_band": _REACH, "sweep.h3_beyond_reach": _REACH,
    "sweep.h3_past_band": _REACH, "tvl.h2_beyond_reach": _REACH, "tvl.h3_beyond_reach": _REACH,
    "tvl.h2_past_band": _REACH, "tvl.h3_past_band": _REACH,                       # engine._stop_reach_checks
    "sweep.tone_spread": None, "sweep.harmonics_unread": None, "sweep.harmonics_beside": None,   # (set below)
    "sweep.on_mains": None, "sweep.thdn_dip": None, "sweep.harmonics_on_mains": None, "sweep.harmonics_by_mains": None,
    "sweep.harmonics_hum_moved": None, "sweep.harmonics_hum_unsure": None, "sweep.moved_off_mains": None,
    "sweep.left_off_mains": None, "sweep.louder_other_mains": None, "xtalk.hum_bounds": None,
    "sweep.louder_line": _LOUDER,                                                # engine.louder_checks
    "sweep.regulated": _REGULATE, "sweep.held_ceiling": _REGULATE, "sweep.played_ceiling": _REGULATE,
    "sweep.held_short": _REGULATE, "sweep.not_held": _REGULATE, "sweep.held_lost": _REGULATE,   # engine.regulated_checks
    "tvl.top_held": _TOPHELD, "tvl.overloaded_left_out": _OVERLOAD, "tvf.overloaded_left_out": _OVERLOAD,
    "tvl.gain_near_noise": _GAINREAD, "tvl.no_worst_below_stop": _STOPWORST, "tvl.range_changed": _RANGEKEPT,
    "sweep.stopped": _STOPPED, "sweep.calibrated": _CALIBRATED,
    "outside.listened": _OUTSIDE, "outside.range_raised": _OUTSIDE, "outside.blocks_lost": _OUTSIDE,
    "outside.out_of_order": _OUTSIDE, "outside.not_steady": _OUTSIDE, "outside.no_normalised": _OUTSIDE,
    "outside.clipped": _SWEEPCLIP, "xtalk.clipped": _SWEEPCLIP, "outside.rectangle": None, "outside.window_leaks": None,
    "xtalk.late": _LATE, "xtalk.unheard": None, "xtalk.unheard_some": None, "xtalk.lone_bands": _LONE,
    "xtalk.below_floor": _FLOOR, "xtalk.drive_short": _DRIVE, "xtalk.limit_straddled": _GRADED,
    "thd.clipped": _CLIPPED, "thd.clipped_retaken": _CLIPPED,                     # engine.thd (analyse)
    "thd.thd_over_thdn": _THDTHDN, "thd.window_chosen": _WINDOW,
    "thd.skirt_past_notch": _SETTLED, "thd.tone_wanders": _SETTLED,
    "thd.notch_widened": _NOTCH, "thd.notch_departs": _NOTCH,
    "thd.leak_read_nothing": _LEAK, "thd.leak_near_floor": _LEAK,
    "thd.harmonics_beside": _APART, "thd.spread_crowded": _APART, "thd.harmonics_unread": _APART,
    "thd.release_unsettled": _RANGE, "thd.release_settled": _RANGE,
    "thd.no_signal": _TONE, "thd.no_tone_near_typed": _TONE,
    "thd.moved_onto_bin": _BIN, "thd.sync_off_bin": _BIN,
    "path.loopback": _CONNECTED, "path.gain": _GAIN, "path.unheard": _HEARD,     # engine.path_checks
    "parts.clipped_level": _RATINGS, "parts.over_rating": _RATINGS,              # engine.parts_check
    "step.held_to_ceiling": _STEP, "step.note": _STEP, "step.referred": _STEP,   # engine (a recipe's step)
    "tone.mains": _MAINS, "mains.other": _MAINS,                                 # engine.mains_checks, other_mains
    # the sweeps' checks of a kind Level & distortion has: its name (the step's tone wandering, its harmonics not told
    # apart, hum near the tone or its harmonics, leakage through the window, an input that heard nothing)
    "sweep.tone_spread": _SETTLED, "sweep.harmonics_unread": _APART, "sweep.harmonics_beside": _APART,
    "sweep.on_mains": _MAINS, "sweep.thdn_dip": _MAINS, "sweep.harmonics_on_mains": _MAINS, "sweep.harmonics_by_mains": _MAINS,
    "sweep.harmonics_hum_moved": _MAINS, "sweep.harmonics_hum_unsure": _MAINS, "sweep.moved_off_mains": _MAINS,
    "sweep.left_off_mains": _MAINS, "sweep.louder_other_mains": _MAINS, "xtalk.hum_bounds": _MAINS,
    "outside.rectangle": _LEAK, "outside.window_leaks": _LEAK, "xtalk.unheard": _HEARD, "xtalk.unheard_some": _HEARD,
    "band.reach": _BAND, "input.out_of_band": _OOB, "input.peak": _INPEAK,       # engine.band_check, input checks
    "xcorr.same": _XCORR, "xcorr.live": _XCORR,                                   # engine._xcorr_check_entry, xcorr_noise
    # (kept without an id by their producers: UNNAMED_CHECKS reads each by its opening words)
    "run.clipped": _RUNCLIP, "imd.low_on_mains": _IMDMAINS, "imd.product_on_mains": _IMDMAINS,
    "imd.three_on_mains": _IMDMAINS, "imd.sidebands_on_mains": _IMDMAINS, "imd.bins_coarse": _IMDBINS, "imd.hum_unread": _IMDHUM, "imd.hum_left": _IMDHUM,
    "imd.not_given": _IMDHUM, "npr.line_in_notch": _NPRHUM, "npr.near_mains": _NPRHUM, "npr.other_mains": _NPRHUM,
    "imd.product_shared": _IMDORDER, "imd.product_unread": _IMDORDER, "imd.unheard": _HEARD, "imd.ungraded": _IMDGRADED,
    "imd.stopped": _IMDSTOP, "imd.short_of_target": _IMDSTOP, "trend.stopped": _TRENDSTOP,
    "fr.clipped": _ACLIP, "fr.clipped_tones": _ACLIP, "zout.clipped": _ACLIP, "imp.clipped": _ACLIP, "cmrr.clipped": _ACLIP,
    "fr.reference_missing": _FRREF, "fr.late": _FRLATE, "fr.late_averages": _FRLATE, "fr.phase_unfollowed": _FRPHASE,
    "fr.short_sweep": _FRGATE, "fr.cal_missing": _FRCAL, "fr.cal_other": _FRCAL, "fr.cal_range": _FRCAL,
    "fr.corr_missing": _FRCORR, "fr.corr_cancels": _FRCORR, "fr.ref_outside": _FRREFHZ, "fr.stopped": _STOPPED,
    "zin.small_drop": _ZRES, "zin.large_drop": _ZRES, "zout.no_speaker": _ZSPK, "zout.speaker_cover": _ZSPK,
    "zout.speaker_ref": _ZSPK, "zout.capacitance": _ZCAP, "zout.load_unchanged": _ZSWAP, "zout.loads_reversed": _ZSWAP,
    "imp.capacitance": _ICAP, "imp.far": _IFAR,
    "cmrr.nothing_through": _CMFLOOR, "cmrr.hum": _CMHUM, "cmrr.not_rewired": _CMWIRED, "cmrr.iec": _CMIEC,
}
# an analogue check made before checks carried an id (an older run): one row of its own, its words kept
ANALOGUE_UNNAMED = ("note", "Note saved with the run", "Something the run noticed after it ended, in its own words.")
# the after-run checks of Noise & hum, Intermodulation and Readings over time that their producers keep without an id:
# each read by the words its producer always opens it with (app.engine.analyse_noise, app.imd.analyse and
# one_product_checks, app.engine.imd_judged, app.trend.analyse), as the check it is: (pattern, id, reason). Only those
# pages' checks are read so; one that matches none is a note kept with the run, its words as they are.
UNNAMED_CHECKS = {
    "noise": ((re.compile(r"^A line stands at [\d.]+ Hz and none near"), "mains.other", "mains-other"),
              (re.compile(r"^The input clipped"), "run.clipped", "clipped")),
    "imd": ((re.compile(r"^The input clipped"), "run.clipped", "clipped"),
            (re.compile(r"^The low tone \([\d.]+ Hz\) sits on "), "imd.low_on_mains", "low-tone-on-mains"),
            (re.compile(r" lies on the \w+ multiple of the [\d.]+ Hz mains: a hum or buzz line there reads as "), "imd.product_on_mains",
             "product-on-mains"),
            # (Three-tone's, since 0.49.0: app.imd.three_mains_words)
            (re.compile(r"^Three-tone's .+ (?:lies on a multiple|lie on multiples) of the [\d.]+ Hz mains: "),
             "imd.three_on_mains", "product-on-mains"),
            (re.compile(r"^Orders? [\d, and]+ of the sidebands \("), "imd.sidebands_on_mains", "sidebands-on-mains"),
            (re.compile(r"^Lines stand at [\d.]+ Hz multiples"), "mains.other", "mains-other"),
            (re.compile(r"^The bins are [\d.]+ Hz wide at this FFT size"), "imd.bins_coarse", "bins-coarse"),
            (re.compile(r"a hum line lies almost on a bin of its own"), "imd.hum_unread", "hum-unread"),
            (re.compile(r"a hum line near .+ couldn't be taken out"), "imd.hum_left", "hum-left"),
            (re.compile(r"^(?:[LR](?: and [LR])?: )?TD\+N isn't given at "), "imd.not_given", "not-given"),
            (re.compile(r"notch holds a (?:hum )?line"), "npr.line_in_notch", "line-in-notch"),
            (re.compile(r"notch is \d+ bins, .*hum there can't be told from distortion"), "npr.near_mains", "notch-near-mains"),
            (re.compile(r"the notches hold hum on [\d.]+ Hz mains"), "npr.other_mains", "mains-other"),
            (re.compile(r"^d\d+ is read from "), "imd.product_shared", "product-shared"),
            (re.compile(r"^d\d+ isn't read for this pair"), "imd.product_unread", "product-unread"),
            (re.compile(r"^IN [LR]: none of the signal played is on this input"), "imd.unheard", "unheard"),
            # (joined by "so" or, where the sweep's worst isn't known, "and"; "graded" in a run kept before 0.26.0)
            # (the channel it names is the one it begins with: "L: … and R is not judged." is no such sentence)
            (re.compile(r"^([LR]): .*\b(?:so|and) \1 is not (?:graded|judged)\.$", re.S), "imd.ungraded", "ungraded"),
            (re.compile(r"^the input overloaded on its "), "imd.stopped", "stopped-overload"),
            (re.compile(r", above the [\d.]+ dB stop, at step \d+$"), "imd.stopped", "stopped-at-limit"),
            (re.compile(r"^The sweep ends short of the target"), "imd.short_of_target", "short-of-target"),
            (re.compile(r"^cancelled (?:before|during|while) "), "imd.stopped", "stopped-by-hand")),
    # Frequency response (app.engine.analyse_fr, its calibration's checks, app.engine.loopback_checks keep ids of their own)
    "fr": ((re.compile(r"^L over R can't be formed"), "fr.reference_missing", "right-ref-missing"),
           (re.compile(r"^The input clipped during the sweep"), "fr.clipped", "clipped"),
           (re.compile(r"^The (?:tone at .+? clipped the input and is|\d+ tones from .+? clipped the input and are) left out"),
            "fr.clipped_tones", "tones-clipped"),
           (re.compile(r"^IN [LR](?: and IN [LR])?: the device's delay"), "fr.late", "late-top"),
           (re.compile(r"^IN [LR](?: and IN [LR])?: a device this late"), "fr.late_averages", "late-averages"),
           (re.compile(r"the phase turns more than a third of a cycle between"), "fr.phase_unfollowed", "phase-unfollowed"),
           (re.compile(r"^The sweep lasts .+ too short for the harmonics' echoes"), "fr.short_sweep", "short-sweep"),
           (re.compile(r"^Calibration is on but none is stored"), "fr.cal_missing", "cal-missing"),
           (re.compile(r"^The calibration was read on the"), "fr.cal_range", "cal-range"),
           (re.compile(r"^The calibration(?: covers|'s [LR] channel differs| was made)"), "fr.cal_other", "cal-other"),
           (re.compile(r"^Correction is on but no curve"), "fr.corr_missing", "corr-missing"),
           (re.compile(r"^The correction curve, on both inputs, cancels"), "fr.corr_cancels", "corr-cancels"),
           (re.compile(r"^The (?:sweep stopped before the reference frequency|reference frequency, .+ is outside the sweep)"),
            "fr.ref_outside", "ref-outside"),
           (re.compile(r"^The sweep stopped early"), "fr.stopped", "fr-stopped-early")),
    # Output & input impedance (app.zout)
    "zout": ((re.compile(r"^The (?:left|right) output fell by only"), "zin.small_drop", "drop-small"),
             (re.compile(r"^The (?:left|right) output fell by \d+ dB with the resistor in"), "zin.large_drop", "drop-large"),
             (re.compile(r"^The input clipped"), "zout.clipped", "clipped"),
             (re.compile(r"Import one \(a file, or an Impedance run of this project\)"), "zout.no_speaker", "speaker-missing"),
             (re.compile(r"^The imported curve covers"), "zout.speaker_cover", "speaker-cover"),
             (re.compile(r"^The (?:sweep|imported curve) doesn't reach 1 kHz"), "zout.speaker_ref", "speaker-ref"),
             (re.compile(r"^IN [LR]: the output impedance reads over"), "zout.capacitance", "cap-untyped"),
             (re.compile(r"^The (?:left|right) output's level changed by at most"), "zout.load_unchanged", "load-unchanged"),
             (re.compile(r"^The (?:left|right) output got (?:louder|quieter) with the"), "zout.loads_reversed", "loads-reversed")),
    # Impedance (app.imp)
    "imp": ((re.compile(r"^The part reads over 5 kΩ at the top of the band"), "imp.capacitance", "cap-untyped-node"),
            (re.compile(r"^The input clipped"), "imp.clipped", "clipped"),
            (re.compile(r"^The part reads .+, far from the "), "imp.far", "far-from-rs")),
    # Common-mode rejection (app.cmrr; engine.mains_move_checks keep ids of their own)
    "cmrr": ((re.compile(r"^The input clipped"), "cmrr.clipped", "clipped"),
             (re.compile(r"^Nothing came through in the common-mode pass"), "cmrr.nothing_through", "cm-nothing-through"),
             (re.compile(r"^The listening input hums at multiples of"), "mains.other", "mains-other"),
             (re.compile(r"^\d+ tones? of the common-mode pass read no more than the hum"), "cmrr.hum", "cm-hum"),
             (re.compile(r"^The second pass reads about what the first did"), "cmrr.not_rewired", "not-rewired"),
             (re.compile(r"^IEC 60268-3's method"), "cmrr.iec", "iec-method")),
    "trend": ((re.compile(r"^The input clipped in \d+ reading"), "run.clipped", "clipped"),
              (re.compile(r"^Stopped (?:early, .+ into .+|while it waited for the next reading): the readings so far are (?:kept|saved)"),
               "trend.stopped", "trend-stopped")),
}


# Check lines a kept run may hold that this version took out with what made them, by measurement and version: kept in
# the run's record, read nowhere (not its checks, notices, flags, report, CSV or count). 0.33.0: a loudspeaker driver's
# parameters on the Impedance page (app.imp's readout), the owner's decision of 15 December 2026, and its three checks.
RETIRED_CHECKS: Dict[str, tuple] = {
    "imp": ("0.33.0", (re.compile(r"^The resonance's peak \(fs ÷ Qms"), re.compile(r"^f1 × f2 ÷ fs² is"),
                       re.compile(r"^The DC resistance typed"))),
}


def retired_check(meas: Optional[str], c: Any) -> bool:
    """Whether check `c` of a run of `meas` is a line this version took out with what made it (RETIRED_CHECKS)."""
    if meas not in RETIRED_CHECKS or not isinstance(c, dict):
        return False
    text = str(c.get("text") or "")
    return any(rx.search(text) for rx in RETIRED_CHECKS[meas][1])


def without_retired_checks(meas: Optional[str], res: Any) -> Any:
    """`res` with no check RETIRED_CHECKS names (a shallow copy where it held one; itself otherwise): what every place
    that reads a run's checks reads."""
    if not isinstance(res, dict) or meas not in RETIRED_CHECKS or not isinstance(res.get("checks"), list):
        return res
    kept = [c for c in res["checks"] if not retired_check(meas, c)]
    return res if len(kept) == len(res["checks"]) else dict(res, checks=kept)


def unnamed_check(meas: Optional[str], c: Dict[str, Any]) -> tuple:
    """(id, reason) of a check of these pages kept without an id, read by its opening words; (None, None) for any other."""
    if c.get("id") or meas not in UNNAMED_CHECKS:
        return None, None
    text = str(c.get("text") or "")
    for rx, cid, reason in UNNAMED_CHECKS[meas]:
        if rx.search(text):
            return cid, reason
    return None, None
INFO.update({
    "clipped": "Shown when the analyzer's input clipped. Failed: the level, THD, THD+N and SNR are not the device's; "
               "choose a higher input range and measure again. Noted: a peak the first look missed clipped it, and the "
               "acquisition was taken again on a higher range.",
    "thdthdn": "Shown when THD reads above THD+N: THD counts each harmonic up to the order set wherever it falls, while "
               "THD+N stops at the top of its band. Maximum harmonic order: All in band keeps both to the same band.",
    "window": "Shown when the window chosen leaks too much for a distortion result. THD, the harmonics, THD+N and SNR "
              "are then taken through Hann from the same blocks; the spectrum keeps the window chosen.",
    "settled": "Shown when the tone's frequency moves within a block (wow, drift, modulation), spreading its harmonics "
               "past their lobes or its skirt past THD+N's notch. Part of THD or THD+N may then be the tone's own "
               "spread, or not read; a steadier source or a smaller FFT reads it better.",
    "notch": "Shown when THD+N's notch was widened for the tone, or departs from the Q AES17 allows. THD+N and SNR "
             "leave out what lies within the notch, and a departure is named on the THD+N card.",
    "leakage": "Shown when the tone's leakage through the window comes near what THD+N and SNR read. Those figures are "
               "then in doubt, or not read at all; a window with lower side lobes or a tone on a bin reads them "
               "better.",
    "apart": "Shown when the tone lies too few FFT bins above 0 Hz, or spread too wide, for its harmonics to be told apart from "
             "it or from each other. THD and the harmonics are then not read; a larger or smaller FFT, as the row "
             "says, reads them.",
    "range": "After the analyzer leaves its +42 dBV range, its attenuator takes time to release. Confirmed when the tone "
             "settled within the time allowed; inconclusive when it had not, and a longer wait after a range change is "
             "safer.",
    "tone": "Shown when no tone stands clear of the noise in the band (or none near the frequency typed), so THD, "
            "THD+N and SNR have nothing to be read against. Check the signal, its level and the frequency.",
    "bin": "Shown when the tone was moved onto an FFT bin, or when synchronous averaging was asked with the tone off a "
           "bin. In the second case the blocks were power-averaged instead.",
    "connected": "After each run the gain (and, where read, the delay) is held against what the Project page says is "
                 "connected: a loopback reads the wiring's own gain and the analyzer's own delay. Inconclusive: they "
                 "disagree; look at Test configuration on the Project page, then at the cables.",
    "gain": "The device's gain at the tone, as this run read it, said beside the results. It notes the figure and "
            "claims nothing either way.",
    "heard": "Shown when an input played to read no signal: its results there are left out, its level and gain among "
             "them. Check its cable, then measure again.",
    "ratings": "The output reached is held against the ratings of the parts named on the Project page (a load, a "
               "transformer). Failed: it went past one; let the part cool, lower the level or fit a part rated for it. "
               "Inconclusive: the input clipped, so the level reached is not known.",
    "step": "A sequence's step can hold the level to a ceiling, refer a result to another round or add its own note. "
            "Noted: the results are as the step took them, said here.",
    "mains": "Shown when the tone sits on or near the mains, so THD+N reads its hum low, or a harmonic falls on it and "
             "THD reads hum as distortion, or the hum is at another mains frequency than the one set. Move the tone "
             "clear of the mains, or set Mains frequency to the frequency found.",
    "band": "Shown when the band asked for reaches past what this sample rate reads: it was read to the highest "
            "frequency the rate reaches. A higher rate reaches it.",
    "oob": "Shown when the input carries a tone or broad energy far above the audio band that is not a harmonic of the "
           "signal. The device may be oscillating, or a switching supply or a transmitter is getting in.",
    "inpeak": "Shown when an input read more than the peak this program allows, below the analyzer's rating. Lower the "
              "level, or put a divider before the input.",
    "xcorr": "Cross-correlation on Noise & hum rests on the splitter acknowledged at the run's start: one device output "
             "on both inputs. The signal is held against it over the band: a shared part standing clear and in phase "
             "agrees; levels apart, a reversed or out-of-phase shared part contradicts, and the cross-correlated figures "
             "are withheld; nothing shared standing clear enough (a quiet device) shows nothing, and the figures rest on "
             "the splitter acknowledged.",
    "note": "An older run saved its after-run notes without saying which check made them. Its words are shown as they "
            "were saved.",
    # the stepped sweeps' own, each from the code that makes it (app.engine, app.xtalk, app.outside)
    "retake": "A step whose first acquisition did not hold the tone asked for, or not at the level the gain so far led to "
              "expect, is read again after a longer dwell. Noted: the second acquisition is kept. Not checked: even the second "
              "missed it, so the step is left out of the curve, the figures and the grade; give the device a longer Dwell "
              "time.",
    "settle": "With Settling tolerance set, each step is read again until the levels of two acquisitions in a row agree within it, up to a number of tries. "
              "A step that never agreed keeps its last try, or the try nearest the tries' median where that is chosen; a "
              "tone near a mains multiple can beat with hum and never settle.",
    "reach": "THD counts harmonics up to 0.45 of the sample rate, THD+N only up to the top of its band. A step whose "
             "second or third harmonic lies beyond one of them reads less distortion than the device makes there; a "
             "higher Analyzer sample rate or a wider Band takes the harmonic in.",
    "louder": "At some steps another line on the input, often hum, was stronger than the tone. The tone still stood clear "
              "of the noise beside it, so the step was read and kept.",
    "regulate": "With Output regulation on, the generator is moved at each step until the device's output is "
                "back at its target. A step held short of it, played at the generator's ceiling or whose held input "
                "heard nothing says so here, with where.",
    "topheld": "A level sweep set at the device's output stops before a step that would take the generator over the "
               "level ceiling. Noted: its top step is the last one under it.",
    "overload": "A step that overloaded the analyzer's input reads the input clipping, not the device. It is left out of "
                "the worst THD+N, the marks, the gain's figures and the grade, and shown in the table of every step.",
    "gainread": "A level sweep's gain is read only where the tone stands far enough over the noise in its own lobe to "
                "give it to 0.1 dB. Steps under that are left out of the gain's largest change.",
    "stopworst": "A sweep stopped by its THD+N limit takes its worst THD+N from the steps below the one that stopped it. "
                 "Where none was read there, no worst figure is given.",
    "rangekept": "The analyzer's own noise floor moves about 6 dB with each input range. A level sweep whose range changed "
                 "reads that as noise modulation, so that figure is not judged; set Analyzer input range (dBV) to the one the loudest "
                 "step needs.",
    "stopped": "Shown when the sweep was stopped before its last step: its results are those of the steps it reached. "
               "Run it again for the whole sweep.",
    "calibrated": "The stored loopback calibration at this rate and wiring is taken out of each step's gain and phase. "
                  "The results as made are saved beside them.",
    "outside": "An outside source (a test record, a CD, a file) plays the tones and the analyzer only listens. These "
               "notes say how long it listened, what it recorded and what it may have missed.",
    "sweepclip": "Shown when the analyzer's input clipped at one step or more: what it read there is the input "
                 "clipping, not the device. Choose a higher input range and measure again.",
    "late": "A swept crosstalk measurement is taken in a time gate round the sweep. A device slower than the gate, such as "
            "a DSP stage, reaches its input outside it, so nothing is said of that direction; the Stepped method reads it.",
    "lone": "A band of the sweep that stood over the floor with no neighbour that did is given as a bound at its own "
            "result, not a figure. A narrow span or a sharp resonance does this; the Stepped method reads it tone by tone.",
    "floor": "Shown when no crosstalk stood clear of the analyzer's floor in either direction. The channels are "
             "separated better than the analyzer can read at this level, and the figures are bounds.",
    "drive": "With the level set at the device's output, each output is set for its own direction. Shown when the right "
             "output fell short of that level, or went over it, by more than the trim allows.",
    "graded": "A worst figure known only as a bound can straddle the crosstalk limit: under it, it settles a pass; over "
              "it, it settles nothing. Shown when a channel is left ungraded for that.",
    "runclip": "Shown when the analyzer's input clipped while the run read: what it read then is the input clipping, not "
               "the device. Choose a higher Analyzer input range and measure again.",
    "imdmains": "Shown when the low tone, a product or a sideband the IMD result counts falls on the mains or one of its "
                "multiples. Hum or the device's supply ripple there reads as IMD, so the figure may read high. A low tone "
                "clear of the mains avoids it; for SMPTE, SMPTE low tone: Away from mains does that.",
    "imdbins": "The multitone's tones each sit on a bin of their own, spaced so its products fall in the gaps. Where the FFT's bins "
               "are too coarse for that, the lowest tones fall in equal steps and the products there read coarsely; a "
               "larger FFT size, or a lower rate, spaces them.",
    "imdhum": "The hum lines in the multitone's spectrum are fitted and taken out of the gaps between the tones. Shown "
              "when a line could not be fitted or taken out: the hum, and the results that count it, are then not given "
              "or are read with it.",
    "nprhum": "Each notch of the noise should hold only what the device adds. Shown when hum or another line fills a "
              "notch, so its figure is a bound, or when a notch lies so near the mains' multiples that hum there can't be "
              "told from distortion; a larger FFT size separates them.",
    "imdorder": "An order's figure adds up its products. Shown when a product lies on a tone, a harmonic or another "
                "product: it is left out, so that order reads low, or the order is not read for this pair at all.",
    "imdgraded": "With limits on, each channel's IMD is held against the limit. Shown when a channel could not be: "
                 "nothing came back on it, a figure is not given, or what lies under the noise could take it over.",
    "imdstop": "An IMD level sweep stops where the input overloads, or once IMD passes the IMD stop threshold. Noted: "
               "the steps it read are saved, and a sweep that ends short of its target output says so here. Not checked: "
               "the sweep was stopped by hand, its steps so far saved.",
    "trendstop": "Shown when the run was stopped before its end: before the time set, or, taken by hand, while it "
                 "waited for the next sample. The samples so far are saved and drawn; run it again for the whole of it.",
    # (Frequency response, Output & input impedance, Impedance and CMRR: each written from the code that makes it)
    "aclip": "Shown when the analyzer's input clipped while the run played. Failed: what was read then is the input "
             "clipping, not the device; choose a higher Analyzer input range (dBV) and measure again. On a stepped frequency "
             "response, tones that clipped while others did not are left out of the curve, and it is inconclusive.",
    "frref": "With Reference signal set to IN R, the left input is read over the right. Failed: the right input could "
             "not serve (it heard nothing, or too little), so the results are of the left against the generator.",
    "frlate": "A device slower than the silence after the sweep, or than the noise's blocks allow, has the end of its "
              "response cut off by the recording. Failed: the curve is left out above the frequency named. "
              "Inconclusive: fewer of the noise's averages were in the record than asked.",
    "frphase": "The stepped method follows the phase from tone to tone. Shown where it turns more than a third of a "
               "cycle between two tones: the group delay beside that step and the phase delay beyond it are left out. "
               "More tones an octave follow it.",
    "frgate": "A log sweep's harmonics land ahead of its response and are gated out of it, if the sweep is long enough. "
              "Shown when it is too short at this rate: a distorting device's harmonics then ripple the low end. A longer "
              "Sweep length gates them.",
    "frcal": "With Path calibration on, the stored loopback run is taken out of the gain and phase. Shown when none is stored, "
             "or when it was made at another rate, wiring or input range than this run, or covers less of the band, or "
             "looks like a curve rather than a path.",
    "frcorr": "With Correction curve set to On, the imported curve is taken out of the response. Shown when none is imported, "
              "or when it is set on both inputs and so cancels in L over R.",
    "frrefhz": "Flatness, the corners and the limit are read against the gain at the reference frequency. Shown when "
               "the sweep did not reach it (outside the span, or stopped before it): those have nothing to read against.",
    "zres": "An input's impedance is read from how far the level falls with the series resistor in. Shown when it fell "
            "by almost nothing (was it put in, or is the input far above the resistor?) or by a great deal (far "
            "below it, read near the noise): a resistor nearer the input's impedance reads it better.",
    "zspk": "The response into a loudspeaker is worked out from this run and the loudspeaker's impedance. Shown when none "
            "is imported, when its curve covers few or none of the sweep's tones, or when 1 kHz lies outside, so the "
            "response is read against another frequency.",
    "zcap": "A capacitance both loads share (the analyzer's input and the cable) reads as part of a high output "
            "impedance at the top of the band. Shown when the impedance there is over 5 kΩ and none is typed under "
            "Analysis; typing it takes it out.",
    "zswap": "The output impedance comes from how much the level moves between the two loads. Shown when it barely "
             "moved (the load not swapped, or an impedance too small for these loads), or moved the wrong way (the "
             "loads swapped round, or a cable moved between the passes).",
    "icap": "A capacitance at the jig's node (the analyzer's input and the cable) reads as part of a part over a few "
            "kilohms at the top of the band. Shown when none is typed under Analysis; typing it takes it out.",
    "ifar": "The part is read against the series resistor. Shown when its impedance runs far from the resistor's value: "
            "there the result is less precise, and a resistor nearer the impedances of interest reads them better.",
    "cmfloor": "Each common-mode tone counts only where it stands clear of the floor beside it. Noted when none did: the "
               "rejection is better than this level and FFT size can read, and every figure is a bound.",
    "cmhum": "A common-mode tone that does not stand clear of the hum beside it is given as a "
             "bound at its own result, not as the rejection. Shown with the tones where that happened.",
    "cmwired": "The second pass drives both legs at once, so a balanced input should put out far less. Shown when it "
               "read about what the first did: was the input rewired for common mode between the passes?",
    "cmiec": "IEC 60268-3's method puts 10 Ω in series with each leg in turn, as a real source is never quite balanced. "
             "Noted when it was used: the lower rejection of the two is the figure, the balanced-source pass saved beside it in the table.",
})
# Square & triangle, Maximum output, Switching transients, the Signal generator and Wow & flutter (app.wave, app.maxout,
# app.pop, app.gen, app.flutter): their after-run checks are kept without an id, each read by the words its producer
# always opens it with, as the check it is (each producer's function beside it); the reason each records beside its word
_INVERTED = ("inverted", "Output inverted", "Output falls as the stimulus rises: inverted or half a cycle late.")
_SQMAINS = ("sqmains", "Square's harmonics clear of the mains", "Whether the square's low harmonics sit on multiples of the mains.")
_EDGE = ("edge", "Stimulus rise time", "How fast the square's own edges rise at this sample rate.")
_FLATTOP = ("flattop", "Flat top reached before the next edge", "Whether the output settled on its flat top before the next edge.")
_FLATPEAKS = ("flatpeaks", "Peaks no flatter than the stimulus's", "Whether the triangle's peaks stay flat longer than the stimulus's.")
_ACQLOST = ("acqlost", "Recording completeness", "Whether part of any recording in the run may be missing.")
_LOST = ("lost", "Every block of the listening kept", "Whether any part of the recording is missing.")
_NOTSTOPPED = ("notstopped", "Stream stopped after the recording", "Whether the analyzer's stream stopped once the recording was complete.")
_POPFOUND = ("popfound", "A pop stood out of the noise", "Whether anything stood out of the noise while it listened.")
_STOPPEDRUN = ("stoppedrun", "Ran for the time set", "Whether the run was stopped before the time set.")
_WFTONE = ("wftone", "A steady test tone heard", "Whether a steady tone near the chosen test tone was heard.")
_WFCARRIER = ("wfcarrier", "The test tone chosen", "Whether the tone heard is the one chosen, near its frequency.")
_WFCHECK = ("wfcheck", "Flutter added as a check", "What the analyzer's own added flutter should read back.")
_GENPLAYED = ("genplayed", "Played at the frequencies asked", "Whether the signal played at the frequencies asked, within 1 %.")
_GENTONE = ("gentone", "One steady tone to read against", "Whether the signal has one steady tone for THD, THD+N and SNR.")
_GENBACK = ("genback", "The noise played came back", "Whether each input heard the noise the generator played.")
_RECOVERY = ("recovery", "Recovery after the burst read", "Whether the device's recovery after a burst could be read.")
_MAXGAIN = ("maxgain", "Gain compression", "Whether the gain fell before the distortion reached the target.")
_MAXFLOOR = ("maxfloor", "THD seen down to the target", "Whether THD's floor lay under the target, so its crossing was seen.")
_MAXCOLLAPSE = ("maxcollapse", "Output held up as the level rose", "Whether the output collapsed: muting, protection or fold-back.")
_MAXREACH = ("maxreach", "Target reached in the search", "Whether each channel's distortion reached the target before the search stopped.")
_MAXSKIP = ("maxskip", "Harmonics within the reading's reach", "Frequencies whose harmonics lie past the reach of the distortion reading.")
_MAXJUDGE = ("maxjudge", "THD resolved at each frequency", "Where THD could not be resolved, so THD+N judged the search.")
_MAXHELD = ("maxheld", "Held at the level found", "Whether the output held when the level found was played for longer.")
_MAXHOLD = ("maxhold", "How long each level played", "How long each level of the search played before it was read.")
ANALOGUE.update({
    "wave.unheard": _HEARD, "wave.inverted": _INVERTED, "wave.on_mains": _SQMAINS, "wave.edge": _EDGE,      # app.wave.analyse
    "wave.unsettled": _FLATTOP, "wave.top_rises": _FLATTOP, "wave.flat_peaks": _FLATPEAKS,
    "run.losses": _ACQLOST,                                                                                  # app.lost, every page
    "pop.lost": _LOST, "pop.none": _POPFOUND, "pop.not_stopped": _NOTSTOPPED, "run.stopped": _STOPPEDRUN,     # app.pop.analyse
    "wf.no_tone": _WFTONE, "wf.stretch": _WFTONE, "wf.other_tone": _WFCARRIER, "wf.far_off": _WFCARRIER,     # app.flutter.analyse
    "wf.played": _WFCHECK,
    "gen.moved": _GENPLAYED, "gen.no_tone": _GENTONE, "gen.not_one_tone": _GENTONE, "gen.little_back": _GENBACK,   # app.gen.analyse
    "gen.recovery_unread": _RECOVERY, "gen.recovery_unsettled": _RECOVERY, "gen.ansi": _RECOVERY,
    "maxout.compressed": _MAXGAIN, "maxout.floor": _MAXFLOOR, "maxout.near_floor": _MAXFLOOR,                   # app.maxout.analyse
    "maxout.collapsed": _MAXCOLLAPSE, "maxout.range": _MAXREACH, "maxout.short": _MAXREACH, "maxout.unheard": _HEARD,
    "maxout.skipped": _MAXSKIP, "maxout.blind_odd": _MAXSKIP, "maxout.by_thdn": _MAXJUDGE,
    "maxout.held_fell": _MAXHELD, "maxout.held_metric": _MAXHELD, "maxout.held_ok": _MAXHELD,
    "maxout.short_term": _MAXHOLD, "maxout.held_each": _MAXHOLD,
})
_CLIP = (re.compile(r"^The input clipped"), "run.clipped", "clipped")
_STOP = (re.compile(r"^Stopped early"), "run.stopped", "listen-stopped")
UNNAMED_CHECKS.update({
    "wave": (_CLIP, (re.compile(r"^IN [LR] reads no \w+(?: of its own)?:"), "wave.unheard", "unheard"),
             (re.compile(r"^IN [LR] is inverted, or delayed by about "), "wave.inverted", "wave-inverted"),
             (re.compile(r"^The square's harmonics? .+ within a bin of a multiple of the mains"), "wave.on_mains", "square-on-mains"),
             (re.compile(r"^The stimulus's own edges rise in "), "wave.edge", "stimulus-edge"),
             (re.compile(r"^IN [LR]: the output was still more than 1 % from its flat top"), "wave.unsettled", "not-settled"),
             (re.compile(r"^IN [LR]: the flat top rises towards the next edge"), "wave.top_rises", "top-rises"),
             (re.compile(r"^The (?:left|right) output's peaks are flat for "), "wave.flat_peaks", "peaks-flat")),
    # ("is" where at least one part missing was counted, "may be" where each is only estimated: app.pop.loss_words)
    "pop": ((re.compile(r"^Part of the recording is missing"), "pop.lost", "pop-blocks-lost"),
            (re.compile(r"^Part of the recording may be missing"), "pop.lost", "pop-blocks-maybe"), _CLIP,
            (re.compile(r"^Nothing stood out of the noise"), "pop.none", "no-pop"),
            (re.compile(r"^The analyzer's stream could not be stopped"), "pop.not_stopped", "not-stopped"), _STOP),
    "wf": (_CLIP, (re.compile(r"^No steady tone near [\d.]+ Hz on either input"), "wf.no_tone", "no-tone"),
           (re.compile(r"^IN [LR]: the tone was there from "), "wf.stretch", "tone-stretch"),
           (re.compile(r"^IN [LR]'s tone reads [\d.]+ Hz: the record's tone looks like "), "wf.other_tone", "other-tone"),
           (re.compile(r"^IN [LR]'s tone is at .+: the speed is far off"), "wf.far_off", "speed-far-off"),
           (re.compile(r"^The analyzer played [\d.]+ Hz swinging "), "wf.played", "flutter-played"), _STOP),
    "gen": (_CLIP, (re.compile(r"^The (?:burst's tone|modulation|second tone) plays at "), "gen.moved", "played-moved"),
            (re.compile(r"^No tone in this signal: "), "gen.no_tone", "no-tone-signal"),
            (re.compile(r"^(?:A burst|An AM tone|An FM tone|Two tones) (?:is|are) not one steady tone"), "gen.not_one_tone", "not-one-tone"),
            (re.compile(r"^IN [LR]: little of the noise played came back"), "gen.little_back", "little-back"),
            (re.compile(r"^The recovery after the burst couldn't be read"), "gen.recovery_unread", "recovery-unread"),
            (re.compile(r"^The device hadn't settled before the next burst"), "gen.recovery_unsettled", "recovery-unsettled"),
            (re.compile(r"^(?:ANSI S3\.22's |The )criteria (?:of ANSI S3\.22 )?\(within"), "gen.ansi", "ansi-step"), _STOP),
    "maxout": (_CLIP, (re.compile(r"^IN [LR]: at [\d.]+ Hz the gain had fallen "), "maxout.compressed", "gain-fell"),
               (re.compile(r"^IN [LR]: at [\d.]+ Hz THD's floor \("), "maxout.floor", "thd-floor"),
               (re.compile(r"^IN [LR]: at [\d.]+ Hz THD read .+ but its floor there"), "maxout.near_floor", "thd-near-floor"),
               (re.compile(r"^IN [LR]: above [−\d.-]+ dBV in, the output fell"), "maxout.collapsed", "output-collapsed"),
               (re.compile(r"^IN [LR]: the analyzer's input clipped above "), "maxout.range", "input-range-short"),
               (re.compile(r"^IN [LR] didn't reach "), "maxout.short", "target-not-reached"),
               (re.compile(r"^IN [LR]: no signal at any level tried"), "maxout.unheard", "no-signal-search"),
               (re.compile(r" left out: the second harmonic lies beyond the reach of "), "maxout.skipped", "freq-left-out"),
               (re.compile(r" the third harmonic lies beyond the reach of "), "maxout.blind_odd", "third-out-of-reach"),
               (re.compile(r" THD couldn't be resolved \(the tone sits too close to DC"), "maxout.by_thdn", "judged-by-thdn"),
               (re.compile(r"^Held .+ the output had fallen "), "maxout.held_fell", "held-fell"),
               (re.compile(r"^Held .+ read .+ against the .+ found"), "maxout.held_metric", "held-metric"),
               (re.compile(r"^Confirmed: held "), "maxout.held_ok", "held-ok"),
               (re.compile(r"^Short-term: each level played about "), "maxout.short_term", "short-term"),
               (re.compile(r"^Each level was held [\d.]+ s before it was read"), "maxout.held_each", "held-each")),
})
INFO.update({
    "inverted": "The output's fundamental is held against the stimulus's: where the output falls as the stimulus rises it "
                "is inverted, or a whole half cycle late, which one tone can't tell apart. Each trace is drawn lined up on "
                "its own rising edge, so the graph doesn't show it.",
    "sqmains": "A low square's odd harmonics below 1 kHz are held against the multiples of the mains. Where one lies within "
               "a bin of a multiple, hum there is reduced by the averaging, not removed, and reads into the tilt; a "
               "nearby frequency that misses them is named.",
    "edge": "The square played is built from its harmonics below 0.45 times the sample rate, so its edges rise in a time set "
            "by the rate. A rise time near the stimulus's own is the stimulus's, and the overshoot is the device's answer "
            "to that edge, not to a true step.",
    "flattop": "After each edge the output is read until it stays within 1 % of its flat top. Where it has not by the next "
               "edge, overshoot and ringing are read, settling only as a bound and tilt not, and a lower square frequency "
               "gives it room; a top that rises rather than sags is a bass boost or a slow settling.",
    "flatpeaks": "A triangle's peaks are held against the stimulus's own: peaks that stay flat for more of the period than "
                 "the stimulus's are clipping or slew limiting. The figure is on the Flat at the peaks result.",
    "acqlost": "If part of a recording may be missing, the app repeats that recording once; this check appears if part of the "
               "second recording may be missing too, or if the recording could not be repeated (a DAC plays its test file only "
               "once, and a recording that overloaded is not repeated). The results are shown, but the run is not judged against "
               "limits, and in a DAC run the checks that need the whole recording are not judged either. Run the measurement "
               "again: closing other programs may help.",
    "lost": "A missing part that the app could count is filled with silence of the same length, so the times after it are "
            "right. A part that it could only estimate from the arrival times of the data is not filled, and the times "
            "after it may be too early. A peak found at such a gap may come from the gap and not from the device.",
    "notstopped": "The recording is complete, but the app could not stop the analyzer's stream afterwards, or some USB transfers "
                  "did not finish. If the next run fails, unplug the analyzer, plug it back in and connect again.",
    "popfound": "A pop is a peak that stands ten times or more over the quietest quarter second. Where none did, nothing "
                "is given as a pop: switch the device while it listens, or come down a range for a small one.",
    "stoppedrun": "Shown when the run was stopped before the time set. What was read before the stop is saved, with no "
                  "verdict where a limit grades it; run it again for the whole of it.",
    "wftone": "Wow and flutter is read from a steady tone near the test tone chosen. Failed: no such tone was heard on "
              "either input; noted: it was there for part of the recording only, and only that stretch was read.",
    "wfcarrier": "The tone heard is held against the test tone chosen: one near the other test tone offered, 4.76 % away, "
                 "is named rather than taken for a speed error, and one more than 5 % off is said. Set Carrier frequency to the "
                 "one played.",
    "wfcheck": "With the analyzer playing its own tone and a flutter of its own added, the result should come back as the "
               "flutter put in. The words say what a check reads, weighted or not, as the statistic chosen.",
    "genplayed": "A burst's cycle is a whole number of frames, and a modulation or a second tone makes whole cycles in the "
                 "block, so what plays can be off the frequency typed. Shown where it is more than 1 % off.",
    "gentone": "THD, THD+N, SNR, SINAD and the noise are read against one steady tone. A noise, a file, a burst, two tones "
               "or a modulated tone has none, so those results are left blank and the level, wideband result, crest "
               "factor and spectrum stand.",
    "genback": "A noise loops once a block, so what came back of it repeats from block to block and the input's own noise "
               "doesn't. An input that holds little of it reads its own floor: check its lead and that the device is on.",
    "recovery": "A burst with a quieter tone between is read for how soon the device recovers after it and settles at its "
                "start. Shown where that could not be read, where the device had not settled before the next burst, or "
                "where a standard's rule was applied to another step than its own.",
    "maxgain": "As the search climbs, the gain at each level is held against its largest so far. Where it fell before the "
               "distortion reached the target, the device is compressing or clipping where the distortion can't see it, "
               "and the maximum is at most the figure given.",
    "maxfloor": "THD is read only as far as its floor allows. Where the floor lay over the target, or a result over the "
                "target lay near it, where THD passed the target isn't known and the figure is a bound; a larger FFT "
                "lowers the floor.",
    "maxcollapse": "Shown where the output fell as the level rose (muting, protection or fold-back). The maximum is then "
                   "more than the last clean output, how much more isn't known.",
    "maxreach": "Shown where a channel's search stopped before its distortion reached the target: at the Stop generator level set, at "
                "the analyzer's input range or a part's rating. The maximum is then more than the figure given.",
    "maxskip": "Across frequency, a frequency whose second harmonic lies past the reach of the distortion reading is left "
               "out, and one whose third does is said. A higher sample rate with a wider band reaches them.",
    "maxjudge": "Where the tone sits too close to DC for THD to be resolved at this rate, the search was judged by THD+N "
                "there. The check names the frequencies where that was so.",
    "maxheld": "With Confirmation measurement on, the level found is played again for the time held. Noted: the output and "
               "the distortion held; otherwise the output fell or the distortion rose, and the maximum is a short-term "
               "figure.",
    "maxhold": "How long each level of the search played before its block was read. A supply that sags or a stage that "
               "heats shows less when held longer: Dwell time sets that.",
})
HOVER_MAX = 12                                  # words in a hover line (a test holds every one to it)


def hover(family: Optional[str]) -> str:
    """A check's hover line: what it does, in at most HOVER_MAX words ('' for a family the registry doesn't know)."""
    if family in FAMILIES:
        return FAMILIES[family][1]
    for fam, name, h in list(ANALOGUE.values()) + [ANALOGUE_UNNAMED]:
        if fam == family:
            return h
    return ""


def info(family: Optional[str]) -> str:
    """What a check compares, what each result means and what to do, in two or three sentences ('' if unknown)."""
    return INFO.get(family or "", "")


def topic(family: Optional[str]) -> Optional[str]:
    """The help topic of a check's (i): one per family, in the Guide (check_topics writes them)."""
    return f"check_{family}" if family in INFO else None


# further paragraphs of a check's topic, after its first: what a hiss means on either route, and what is open among the
# DSD profiles' own checks (dac.dsd.checks.PROFILE_FINDINGS, held to it by a test)
INFO_MORE: Dict[str, Tuple[str, ...]] = {
    "dop": ("A hiss means that the DAC did not decode the stream as DSD. Over DoP, it means that the DAC did not lock.",),
    "dsdprofile": (
        "Some are still open. From DSD128 to DSD256 every profile passed all the checks.",
        "At DSD64 three profiles have open checks: Low noise in both rate families, and High level in the 44.1 kHz family. "
        "A tone between about −60 and −25 dB SA-CD brings out small odd harmonics that belong to the modulator, up to "
        "−130 dB SA-CD with Low noise and −110 dB SA-CD with High level, and the noise beside a tone at −60 dB SA-CD "
        "isn’t shaped as designed. With Low noise, the check for repeating patterns is also inconclusive, because "
        "the modulator becomes unstable with a DC input above its highest level.",
        "At DSD512 and DSD1024 the check of the idle tone is inconclusive with every profile, because the tone is under "
        "the noise of the stream.",
        "High level at DSD1024 in the 44.1 kHz family failed the check for patterns in the modulator’s error. At "
        "0 dB SA-CD the autocorrelation of the error departs from its expected value by up to 0.0216, and the limit is "
        "0.0212. With 1000 other dither sequences it went over the limit twice. For comparison, white noise goes over "
        "the limit in about 7 of 1000 records.",
    ),
}


def check_topics() -> Dict[str, Dict[str, Any]]:
    """Every check's help topic, as app/ui/help.json holds them (a test holds the two the same): its name, its
    paragraph, and the name it had before, so the Guide's search finds it by either."""
    names = {fam: v[0] for fam, v in FAMILIES.items()}
    names.update({fam: name for fam, name, _ in list(ANALOGUE.values()) + [ANALOGUE_UNNAMED]})
    out = {}
    for fam, name in names.items():
        paras = [INFO[fam], *INFO_MORE.get(fam, ())]
        was = FORMERLY.get(fam)
        if isinstance(was, tuple):                     # (more than one name before this one: each, in the order they came)
            paras.append("Earlier versions called this check " + ", then ".join(f"“{w}”" for w in was) + ".")
        elif was and was != name:
            paras.append(f"Earlier versions called this check “{was}”.")
        out[topic(fam)] = {"hover": hover(fam), "title": name, "paras": paras}       # the hover line on the check's (i), wherever it is named
    return out

# what a check bears on: the readings (by key code) a family's outcome can move, and whether it bears on every
# reading's standing rather than a value
AFFECTS = {
    "own": {"standings": True}, "ranges": {"keys": ["h2", "h3", "h4", "h5", "h6", "h7", "h8", "h9", "h10", "thdn"]},
    "methods": {"keys": ["thdn", "dynamicRange"]}, "split": {"keys": ["thdn", "sinad", "snr", "enob"]},
    "averages": {"keys": ["h2", "h3", "h4", "h5", "h6", "h7", "h8", "h9", "h10"]}, "clock": {"keys": ["thdn", "sinad", "snr"]},
    "level": {"keys": ["fullScaleV"]}, "continuity": {"all": True}, "rate": {"all": True}, "wordlength": {"all": True},
    "lowpass": {"keys": ["thdn"]}, "known": {"keys": ["thdn"]},
}


def _part_entry(part: Any) -> Dict[str, Any]:
    spec = getattr(part, "spec", None)
    return {"level": getattr(spec, "level", None), "freq": getattr(spec, "freq", None), "fmt": getattr(spec, "fmt", None),
            "kind": getattr(spec, "kind", None)}


def level_name(level: Optional[float], fmt: Optional[str] = "pcm") -> str:
    """A level as a person reads it: "−1 dBFS", "0 dBFS", "digital zero" (none), "−6 dB SA-CD" (DSD)."""
    if level is None:
        return "digital zero"
    unit = "dB SA-CD" if str(fmt or "").lower() == "dsd" else "dBFS"
    v = round(float(level), 2) + 0.0
    return ("+" if v > 0 else "") + _text.minus(f"{v:g}") + " " + unit      # (a level over full scale with its sign: "+3.1 dB SA-CD")


def stimulus(name: str, part: Any, l1_dbfs: Optional[float]) -> Dict[str, Any]:
    """What was played as a part: {part, name, level {value, unit}, re {value, unit} (re L1), hz, kind}: its public
    name is its real level, never "re L1" and never its code."""
    e = _part_entry(part)
    lvl = e["level"]
    unit = "dB SA-CD" if str(e["fmt"] or "").lower() == "dsd" else "dBFS"
    out = {"part": name, "name": level_name(lvl, e["fmt"]), "kind": e["kind"],
           "level": None if lvl is None else {"value": float(lvl), "unit": unit},
           "re": None if lvl is None or l1_dbfs is None else {"value": round(float(lvl) - float(l1_dbfs), 6), "unit": "dB re L1"},
           "hz": None if e["freq"] is None else float(e["freq"])}
    return out


def _used(res: Any, inp: Any) -> List[str]:
    """The parts the procedure's record says it read, as the input holds them (the record's parts, a map or a list)."""
    parts = (getattr(res, "record", None) or {}).get("parts")
    names = list(parts.keys()) if isinstance(parts, dict) else [p.get("name") for p in parts or [] if isinstance(p, dict)]
    return [n for n in names if n in (getattr(inp, "parts", None) or {})]


def _by_key(key: str, inp: Any, used: Iterable[str], l1: Optional[float]) -> Optional[str]:
    """The part a key names: one of its colon-separated codes that is a part the input holds ("k1Thdn:t0", "spectrum:
    t1:L:floor"), or a level re L1 as its last code ("floor:-1", "sinad:-60") matched to a part read at that level."""
    parts = getattr(inp, "parts", None) or {}
    if KEY_PART.get(str(key)) in parts:
        return KEY_PART[str(key)]
    bits = str(key).split(":")
    for i in range(len(bits)):
        for j in range(len(bits), i, -1):
            cand = ":".join(bits[i:j])
            if cand in parts and (i > 0 or j < len(bits)):
                return cand
    last = bits[-1] if len(bits) > 1 and not str(key).startswith(COUNTED) else None
    if last is not None and re.fullmatch(r"-?\d+(?:\.\d+)?", last) and l1 is not None:
        want = float(last)
        for n in used or parts:
            lvl = _part_entry(parts[n])["level"]
            if lvl is not None and abs((float(lvl) - float(l1)) - want) < 1e-6:
                return n
    return None


def stamp(res: Any, inp: Any) -> Any:
    """Each reading's and series' stimulus, and each check's family, part, channels and evidence rows, set from what
    the procedure read (see the module's words). Returns res."""
    parts = getattr(inp, "parts", None) or {}
    l1 = getattr(inp, "l1_dbfs", None)
    used = _used(res, inp)
    tones = [n for n in used if _part_entry(parts[n])["level"] is not None]
    only = used[0] if len(used) == 1 else None
    highest = max(tones, key=lambda n: float(_part_entry(parts[n])["level"])) if tones else None

    def which(key: str, unsuffixed_ok: bool) -> Optional[str]:
        n = _by_key(key, inp, used, l1)
        if n is None and unsuffixed_ok:
            n = only or (highest if res.procedure in HIGHEST_UNSUFFIXED else None)
        return n

    for r in getattr(res, "readings", []) or []:
        if getattr(r, "stimulus", None) is None:
            n = which(r.key, ":" not in r.key)
            if n is not None:
                r.stimulus = stimulus(n, parts[n], l1)
    for s in getattr(res, "series", []) or []:
        if getattr(s, "stimulus", None) is None:
            n = which(s.key, False)
            if n is not None:
                s.stimulus = stimulus(n, parts[n], l1)
    for c in getattr(res, "checks", []) or []:
        if getattr(c, "evidence", None) is not None:
            continue
        fam, plain = family(c.name)
        f = c.figures if isinstance(c.figures, dict) else {}
        # the part a check was made on: a part's code among its name's codes ("K2 two ranges (t1)"), else the one part
        # the procedure read
        part = code_in(c.name, parts) or only
        ch = f.get("channels") if isinstance(f.get("channels"), dict) else f
        c.evidence = {"family": fam, "name": evidence_name(fam, plain), "part": part,       # (as stored since 0.9.0)
                      "stimulus": stimulus(part, parts[part], l1) if part in parts else None,
                      "channels": sorted(k for k in ("L", "R") if k in ch), "rows": rows(fam, f)}
    return res


def family(check_name: str) -> tuple:
    """(family id, plain name) of a check, by the code its name begins with or its path name; (None, a neutral name)
    for a check the registry doesn't know (a test pins that no check this version makes is one)."""
    name = str(check_name or "")
    for code in sorted(CHECKS, key=len, reverse=True):
        if any(n == code or n.startswith(code + " ") or n.startswith(code + ":") for n in (name, name[:1].lower() + name[1:])):
            return CHECKS[code], FAMILIES[CHECKS[code]][0]
    return None, UNKNOWN_CHECK


UNKNOWN_CHECK = "A check of this run"


def _db(v: Any, unit: str = "dB", signed: bool = False) -> str:
    try:
        return _text.num(float(v), unit, signed=signed) if v is not None and math.isfinite(float(v)) else _text.DASH
    except (TypeError, ValueError):
        return _text.DASH


def rows(fam: Optional[str], f: Dict[str, Any]) -> Dict[str, Any]:
    """A check's evidence as a table, from its structured figures: {head, rows}; empty rows where the family keeps
    none (the table then says so, never a row made up)."""
    ch = f.get("channels") if isinstance(f.get("channels"), dict) else {}
    if fam == "level":
        return {"head": ["Channel", "Full-scale output now", "Earlier", "Difference", "Within"],
                "rows": [[c, _text.num(x.get("nowL2V") or x.get("l2V"), "V"), _text.num(x.get("earlierV"), "V") if x.get("earlierV") else _text.DASH,
                          _db(x.get("earlierDb"), signed=True), "yes" if x.get("earlierOk") else "no" if x.get("earlierOk") is False else _text.DASH]
                         for c, x in sorted(ch.items())]}
    if fam == "continuity":
        return {"head": PILOT_HEAD, "rows": pilot_rows(f)}
    if fam == "methods":
        return {"head": ["Channel", "One method", "The other", "Difference"],
                "rows": [[c, _db(x.get("chain")), _db(x.get("bands")), _db(x.get("diff"), signed=True)]
                         for c, x in sorted(f.items()) if c in ("L", "R") and isinstance(x, dict)]}
    if fam == "split":
        out = []
        for c, x in sorted(f.items()):
            if c in ("L", "R") and isinstance(x, dict):
                for k, label in (("band", "In the band"), ("awayFromTone", "Away from the tone")):
                    y = x.get(k) or {}
                    out.append([c, label, _db(y.get("splitDbv"), "dBV"), _db(y.get("rawDbv"), "dBV"), _db(y.get("diffDb"), signed=True)])
        return {"head": ["Channel", "Where", "Lines and noise", "Raw capture", "Difference"], "rows": out}
    if fam == "ranges":
        out = []
        for c, x in sorted(ch.items()):
            for h, y in sorted(((x or {}).get("harmonics") or {}).items(), key=lambda t: int(t[0]) if str(t[0]).isdigit() else 0):
                d = (y or {}).get("difference") or {}
                out.append([c, f"H{h}", _difference_words(d), _db(d.get("overNoiseDb"), signed=True)])
        return {"head": ["Channel", "Harmonic", "Difference between ranges", "Over the noise"], "rows": out}
    if fam == "clock":
        return {"head": ["Agreement needed", "Least over the noise", "Largest difference"],
                "rows": [[_db(f.get("tolDb")), _db(f.get("minOverNoiseDb")), _db(f.get("largestDiffDb"))]] if f else []}
    if fam == "averages":
        return {"head": ["Flagged"], "rows": [[str(len(f.get("flagged") or [])) if f.get("flagged") else "none"]]}
    if fam == "own":
        st = f.get("standings") if isinstance(f.get("standings"), dict) else {}
        said = f.get("standingWords") if isinstance(f.get("standingWords"), dict) else {}
        return {"head": ["Reading", "Channel", "Standing"],
                "rows": [[reading_name(k.split("|")[0]), k.split("|")[1] if "|" in k else "", said.get(k) or v]
                         for k, v in st.items()]}
    return {"head": [], "rows": []}


def _fixed(v: Any, unit: str = "dB", dp: int = 1, signed: bool = False, toward: Optional[str] = None) -> str:
    """A figure with a fixed number of decimals (one per column of a table): signed where asked ("+6.0", "−17.4"),
    never "−0.0"; a bound rounded outward (toward "up" or "down")."""
    try:
        x = float(v)
    except (TypeError, ValueError):
        return _text.DASH
    if not math.isfinite(x):
        return _text.DASH
    k = 10 ** dp
    if toward == "up":
        x = math.ceil(x * k - 1e-9) / k
    elif toward == "down":
        x = math.floor(x * k + 1e-9) / k
    t = f"{x:.{dp}f}"
    if float(t) == 0:
        t = f"{0:.{dp}f}"
    elif t.startswith("-"):
        t = "\u2212" + t[1:]
    elif signed:
        t = "+" + t
    return t + (" " + unit if unit else "")


# the tables of a check's evidence as the window shows them: headers in a bench user's words, a signed figure under a
# header that says what it is set against ("Difference vs noise"), one number of decimals per column. Made from the
# check's figures each time it is shown (the rows the run kept, rows(), stay as they were kept)
TABLED = ("level", "methods", "split", "ranges", "clock", "averages")


def evidence_table(fam: Optional[str], f: Dict[str, Any], unit: Optional[str] = None) -> Dict[str, Any]:
    """A check's evidence as the window tables it: {head, rows, numeric (the columns that hold figures)}; unit: the
    unit the second method's figures are in (its reading's)."""
    f = f if isinstance(f, dict) else {}
    ch = f.get("channels") if isinstance(f.get("channels"), dict) else {}
    if fam == "level":
        return {"head": ["Channel", "Output at the maximum level, this run", "Earlier run", "Difference", "Within tolerance"],
                "numeric": [1, 2, 3],
                "rows": [[c, _fixed(x.get("nowL2V") or x.get("l2V"), "V", 3),
                          _fixed(x.get("earlierV"), "V", 3) if x.get("earlierV") else _text.DASH,
                          _fixed(x.get("earlierDb"), "dB", 2, signed=True),
                          "yes" if x.get("earlierOk") else "no" if x.get("earlierOk") is False else _text.DASH]
                         for c, x in sorted(ch.items())]}
    if fam == "methods":
        return {"head": ["Channel", "Time-domain filters", "FFT band sums (reported)", "Difference"], "numeric": [1, 2, 3],
                "rows": [[c, _fixed(x.get("chain"), unit or "dB"), _fixed(x.get("bands"), unit or "dB"),
                          _fixed(x.get("diff"), dp=3, signed=True)]
                         for c, x in sorted(f.items()) if c in ("L", "R") and isinstance(x, dict)]}
    if fam == "split":
        out = []
        for c, x in sorted(f.items()):
            if c in ("L", "R") and isinstance(x, dict):
                for k, label in (("band", "The whole band"), ("awayFromTone", "Away from the tone")):
                    y = x.get(k) or {}
                    out.append([c, label, _fixed(y.get("splitDbv"), "dBV"), _fixed(y.get("rawDbv"), "dBV"),
                                _fixed(y.get("diffDb"), dp=3, signed=True)])
        return {"head": ["Channel", "Band", "Fitted tones plus noise", "Raw capture, Hann average", "Difference"],
                "numeric": [2, 3, 4], "rows": out}
    if fam == "ranges":
        out = []
        for c, x in sorted(ch.items()):
            for h, y in sorted(((x or {}).get("harmonics") or {}).items(), key=lambda t: int(t[0]) if str(t[0]).isdigit() else 0):
                d = (y or {}).get("difference") or {}
                out.append([c, f"H{h}", _difference_fixed(d), _fixed(d.get("overNoiseDb"), signed=True)])
        return {"head": ["Channel", "Harmonic", "Difference between the two ranges", "Difference vs noise"],
                "numeric": [2, 3], "rows": out}
    if fam == "clock":
        return {"head": ["Must agree within", "Line vs noise needed to compare", "Largest difference"], "numeric": [0, 1, 2],
                "rows": [[_fixed(f.get("tolDb")), _fixed(f.get("minOverNoiseDb"), signed=True),
                          _fixed(f.get("largestDiffDb"), dp=2, signed=True)]] if f else []}
    if fam == "averages":
        n = len(f.get("flagged") or [])
        return {"head": ["Harmonics flagged"], "numeric": [0], "rows": [[str(n)]]}
    return {"head": [], "rows": [], "numeric": []}


def _difference_fixed(d: Dict[str, Any]) -> str:
    """The difference between ranges as the two-ranges check used it, one decimal: its figure where it stands over its
    noise, else its "<" bound, rounded outward."""
    from dac import capture as _CP
    try:
        v, seen = _CP.difference_as_printed(d)
    except (KeyError, TypeError, ValueError):
        return _fixed(d.get("dbc"), "dBc")
    if v is None:
        return _text.DASH
    return _fixed(v, "dBc") if seen else "< " + _fixed(v, "dBc", toward="up")


def _difference_words(d: Dict[str, Any]) -> str:
    """A difference between ranges as the two-ranges check's verdict used it (dac.capture.difference_as_printed): its
    figure where it stands over its noise, else its "<" bound, rounded outward."""
    from dac import capture as _CP
    try:
        v, seen = _CP.difference_as_printed(d)
    except (KeyError, TypeError, ValueError):
        return _db(d.get("dbc"), "dBc")
    if v is None:
        return _text.DASH
    return _db(v, "dBc") if seen else _text.bound("<", v, "dBc")


PILOT_HEAD = ["Record", "Channel", "Verdict", "What the pilots found"]
PILOT_WORDS = ("confirmed", "not shown", "cannot tell", "failed")


def pilot_rows(f: Dict[str, Any]) -> List[List[str]]:
    """Continuity's evidence: each part played between pilots, what its pilots found ([design 7.3, 8.5]; the check's
    figures.parts, a map by part or, older, a list of parts by name), a row each: the part, the channel, the word and
    the words after it, as the page has always drawn them under the check."""
    parts = f.get("parts") if isinstance(f, dict) else None
    items = (list(parts.items()) if isinstance(parts, dict) else
             [(p.get("name"), p) for p in parts if isinstance(p, dict)] if isinstance(parts, list) else [])
    out = []
    for name, x in items:
        pl = x.get("pilots") if isinstance(x, dict) else None
        if not isinstance(pl, dict):
            continue
        word = pl.get("word") if pl.get("word") in PILOT_WORDS else None
        text = str(pl.get("text") or "").strip()
        if word and text.lower().startswith(word + ": "):
            text = text[len(word) + 2:]
        ch = pl.get("channel") if pl.get("channel") in ("L", "R") else "L R"
        out.append([str(name), ch, word or _text.DASH, text if word else "came back without one of the four words"])
    return out


def reading_name(key: str, labels: Optional[Dict[str, str]] = None) -> str:
    """A reading's plain name by its key's codes: its first code's name, a part as its level never named ("k1Thdn:t0"
    reads "THD+N"); a key the registry doesn't know: the label the run kept for that reading (`labels`, by its key's
    first code), its method's words left out, else "a reading of this run"."""
    code = str(key).split(":")[0]
    if code in READINGS:
        return READINGS[code]
    m = re.fullmatch(r"repeat:(\w+):(\d+)", str(key))            # one of the repeats, by what it read and its place
    if m:
        return f"{reading_name(m.group(1), labels)}, reading {int(m.group(2)) + 1}"
    m = re.fullmatch(r"k\d+([A-Z]\w*)", code)
    if m:
        inner = m.group(1)[0].lower() + m.group(1)[1:]
        got = READINGS.get(inner, CHECK_READINGS.get(inner, READINGS.get(inner.lower())))
        if got:
            return got
    if labels and labels.get(code):
        from app import terms as _TM                  # (a label kept under a retired name, as the list names it today)
        return _TM.shown_label(re.sub(r"\s*\((?:by the method of|a reading of|after the method of)[^()]*\)", "", str(labels[code])).strip()) or "a reading of this run"
    return "a reading of this run"


# -- what a check's result says to a person: its label, and for each reason why, and what to do where that is true -----
# A check's word is one of the producer's four; what the window says of it is one of these labels, chosen from the word
# and the reason the producer recorded beside it (the mark beside the word: never a colour alone).
LABELS = {
    "confirmed": ("✓", "confirmed"), "failed": ("✗", "failed"),
    "missing": ("○", "not checked"), "unusable": ("○", "not checked"),
    "inconclusive": ("?", "inconclusive"), "limited": ("◐", "limited by the analyzer"),
    "signal": ("◐", "limited by the test signal"),
    "noted": ("•", "noted"), "unrecorded": ("◇", "reason not recorded"), "none": ("–", "does not apply"),
}
# the labels from the most to the least that needs the person
LABEL_ORDER = ("failed", "unrecorded", "missing", "unusable", "inconclusive", "limited", "signal", "noted", "confirmed", "none")
# limits on what the table below holds, so a cell and a row stay short (tests/test_check_reasons.py)
CELL_MAX, WHY_MAX, DO_MAX = 24, 150, 100


def _r(label: str, cell: str, tip: str, why: str = "", do: str = "") -> Dict[str, str]:
    return {"label": label, "cell": cell, "tip": tip, "why": why, "do": do}


# Every reason a producer records (dac.meas.checks, dac.clock.turnback, dac.pathcheck, app.dacanalyse, app.engine): the
# label it gives a check that is not "confirmed", a few words for a cell (read cold, beside the check's name), its hover
# line (at most HOVER_MAX words), and why and what to do only where those words are true at every place the code is
# written (the producer's own words, kept with the check, say the rest). What a failure means for the readings is
# never said here: the page counts it from the figures.
REASONS = {
    # not checked: something it needs is missing
    "no-characterisation": _r("missing", "no characterisation", "No usable saved characterisation of the analyzer for "
                              "these inputs.", "The run had no usable characterisation of the analyzer for these inputs.",
                              "Characterise the analyzer for these inputs, then measure again."),
    "no-own-figure": _r("missing", "no analyzer figure", "The characterisation holds no figure of the analyzer's own here.",
                        "The analyzer's characterisation holds no figure of its own here."),
    "no-loopback": _r("missing", "no loopback figure", "The analyzer's own harmonic is not known at this level.",
                      "The analyzer's own harmonic in loopback is not known at this level."),
    "no-figure": _r("missing", "nothing to judge", "No figure was read for this check to judge.",
                    "No figure was read for this check to judge."),
    "not-read-up": _r("missing", "not read one range up", "The tone was not read again on the next input range.",
                      "The tone was not read one range up."),
    "one-side-only": _r("missing", "read one way only", "Read with the low-pass or without it, not both.",
                        "A figure was read with or without the low-pass, not both."),
    "not-comparable": _r("missing", "not comparable", "The two figures could not be put on the same footing.",
                         "The two figures could not be compared."),
    "low-line-short-record": _r("inconclusive", "line under 40 Hz", "The two methods differ only because of a line under 40 Hz.",
                                "The two methods differ only because of a line under 40 Hz. The recording is too short for "
                                "both methods to measure that line in full.", "Raise Acquisition length to 3 s or more, then measure again."),
    "few-phases": _r("missing", "too few phases", "Fewer than three phase steps of the added harmonic were read.",
                     "A circle needs three phases or more of the known harmonic."),
    "no-sent-level": _r("missing", "level sent unknown", "The level the added harmonic was sent at is not known.",
                        "The level the harmonic was sent at is not known."),
    "no-reference": _r("missing", "no maker's figure", "Rated full-scale output was not entered.", "",
                       "Enter Rated full-scale output under DUT specifications, on the DAC page."),
    "no-l2-now": _r("missing", "no level this run", "This run has no full-scale output to hold against earlier runs.",
                    "This run gives no maximum output level to hold against the earlier run's."),
    "no-tone-sent": _r("missing", "no tone sent", "No tone was sent on this channel.", "No tone was sent on this channel."),
    "averaged": _r("missing", "averaged, not split", "Read by averaging its periods, not harmonic by harmonic.",
                   "The signal was read by averaging its periods, not as lines."),
    "untimed": _r("missing", "nothing could time it", "No tone, timing tone or repeating period in this record to time.",
                  "Nothing in the records could show a slip."),
    "left-out": _r("missing", "never heard", "A signal played was never heard, so it was left out.",
                   "A part was left out of the run: it was never heard."),
    # (0.52.0) test files played by hand where the capture cannot tell the new set from an older one written with other
    # settings (app.dacanalyse; one found played from the older set stops the run: app.dacsource.older_found)
    "older-files": _r("inconclusive", "can't tell which files", "The capture does not show whether the new test files were played.",
                      "The test files written for your player hold this signal with other settings, and the capture "
                      "does not show which set was played.",
                      "If you played an older set, write the test files again and play the new ones."),
    "not-measured": _r("missing", "not measured", "Nothing was measured for this check in this run.",
                       "Nothing was measured for this check."),
    "not-built": _r("missing", "not in this version", "This version does not make these results yet.",
                    "This version does not make these results yet."),
    "off-bin": _r("missing", "tone off an FFT bin", "Synchronous averaging needs the tone on an FFT bin.",
                  "Synchronous averaging needs the tone on an FFT bin.", "Turn Round to FFT bin on."),
    "l1-moved": _r("missing", "maximum level moved", "The maximum input level differs from the earlier run's.",
                   "The maximum input level differs from the earlier run's, and no gain at a linear drive was given."),
    "channel-unseen": _r("missing", "channel not seen", "A channel did not stand clear of the noise.",
                         "A channel was not seen over the noise."),
    # not checked: the recording was unusable
    "overloaded": _r("unusable", "input overloaded", "The analyzer's input was overloaded during this capture.",
                     "The analyzer's input was overloaded on this capture."),
    "not-on-grid": _r("unusable", "DAC clock not timed", "The DAC's clock was not timed, so this record was not read.",
                      "The capture was not brought onto the DAC's grid."),
    "no-split": _r("unusable", "tones not separated", "The capture could not be split into tones and noise.",
                   "The capture could not be split into lines and noise."),
    "no-tone-found": _r("unusable", "no tone found", "The tone was not found in the capture.",
                        "The tone was not found in the capture.", "Check the connection and the level, then measure again."),
    "empty-band": _r("unusable", "nothing in the band", "Nothing was read in the band.", "Nothing was read in the band."),
    "no-harmonic-line": _r("unusable", "harmonic not fitted", "The harmonic was not among the lines fitted.",
                           "The harmonic was not among the lines fitted."),
    "no-raw-span": _r("unusable", "raw capture not found", "The matching stretch of the raw capture was not found.",
                      "The stretch of the raw capture could not be found."),
    "too-short": _r("unusable", "capture too short", "The capture is shorter than one analysis block.",
                    "The capture is shorter than one block.", "Use a longer acquisition (Acquisition length, on the DAC page)."),
    "few-periods": _r("unusable", "too few periods", "The record holds fewer than two periods of the signal.",
                      "The record holds fewer than two of the signal's periods.",
                      "Use a longer acquisition (Acquisition length, on the DAC page)."),
    "no-circle": _r("unusable", "no circle fitted", "No circle could be fitted through the phases read.",
                    "No circle could be fitted through the phases read."),
    "unreadable": _r("unusable", "unusable for this check", "The capture could not be read for this check.",
                     "The capture could not be read for this check."),
    "part-unreadable": _r("unusable", "signal not analysed", "A signal played could not be analysed and is left out.",
                          "A part could not be analysed and is left out."),
    "part-missing": _r("unusable", "capture missing", "A signal's capture is missing from the run's recording.",
                       "A part's capture is not in the run's recording."),
    "clipped-level": _r("unusable", "input clipped", "The input clipped, so the output's level is not known.",
                        "The input clipped, so the level the output reached is not known.",
                        "Choose a higher input range and measure again."),
    "digest-differs": _r("unusable", "signal not as played", "The signal made again does not match what was played.",
                         "A part's signal made again does not match what was played."),
    # inconclusive
    "under-noise": _r("inconclusive", "harmonics below noise", "No harmonic rose far enough above the noise to compare.",
                      "No harmonic stood far enough over the noise to compare."),
    "bound": _r("inconclusive", "upper bound only", "The figure is known only as an upper bound.",
                "The figure is known only as a bound."),
    "weak-phase": _r("inconclusive", "a phase step in noise", "A phase step of the added harmonic did not clear the noise.",
                     "A phase step did not stand clear of the noise."),
    "moved": _r("inconclusive", "DAC drifted", "The first range read again differs: the DAC changed between captures.",
                "The range read again differs: the DAC moved between captures."),
    "range-step-unknown": _r("inconclusive", "on two input ranges", "The step between the two input ranges is not characterised.",
                             "The two levels were measured on different input ranges, and the step between those ranges is "
                             "not characterised.",
                             "Characterise the analyzer for these inputs, then measure again."),
    "range-not-saved": _r("inconclusive", "input range not saved", "The last DAC check did not save its input range.",
                          "At least one of the levels compared comes from a DAC check made with an earlier version, which "
                          "did not save its input range.",
                          "Run the DAC check again, then measure again."),
    "in-doubt-band": _r("inconclusive", "within repeatability", "The difference is within what repeat readings resolve.",
                        "The difference is within what the repeat can resolve."),
    "one-method-only": _r("inconclusive", "one method only", "A harmonic was found by one method only.",
                          "A harmonic was read by one method only."),
    "pilots-unclear": _r("inconclusive", "timing tones unclear", "The timing tones round a record could not decide.",
                         "The pilots or the block check could not tell."),
    "partial-records": _r("inconclusive", "not every record", "Not every record could show a slip of one sample.",
                          "Not every record could show a slip of one frame."),
    "coarse-slip": _r("inconclusive", "one-sample slip unseen", "The smallest slip it could see is over one sample.",
                      "The smallest slip it could show is over one frame."),
    "pilots-depart": _r("inconclusive", "timing tones moved", "The timing tones round a record are not where expected.",
                        "The pilots round a record depart from where they were expected."),
    "set-aside": _r("inconclusive", "not timed by design", "A record this program does not time, without timing tones.",
                    "A record the program does not time, played without pilots."),
    "glitch": _r("inconclusive", "a block unlike the rest", "A block unlike those round it, with no slip in the stream.",
                 "The block check flagged a glitch with no slip in the stream."),
    "mute-suspected": _r("inconclusive", "may mute on silence", "Digital silence reads quieter than the DAC's own noise.",
                         "The DAC may mute on silence."),
    "gated": _r("inconclusive", "held for clock timing", "Results the clock could not time are shown as dashes.",
                "The clock's gate held back results it could not time."),
    "skirt-past-notch": _r("inconclusive", "tone spreads past notch", "The tone's skirt reaches past THD+N's notch.",
                           "The tone's skirt reaches past THD+N's notch."),
    "tone-wanders": _r("inconclusive", "tone wanders", "The tone's frequency wanders within the analysis block.",
                       "The tone wanders within the block."),
    "leakage": _r("inconclusive", "window leakage", "The tone's leakage through the window nears the noise floor.",
                  "The tone's leakage through the window reaches near the noise."),
    "harmonics-unresolved": _r("inconclusive", "harmonics not resolved", "Harmonics too close to the tone or each other to read.",
                               "The harmonics could not be told apart."),
    "unsettled": _r("inconclusive", "range not settled", "The tone had not settled after the input range changed.",
                    "The tone had not settled after the range changed."),
    "mains-near": _r("inconclusive", "tone near mains hum", "The tone sits on or near the mains frequency.",
                     "The tone sits on or near the mains."),
    "mains-other": _r("inconclusive", "other mains frequency", "Hum is at another mains frequency than the one set.",
                      "The input hums at another mains frequency than the one set.",
                      "Set Mains frequency to the frequency found, then run again."),
    "band-reach": _r("inconclusive", "band cut short", "The band asked for is wider than this sample rate reaches.",
                     "The band asked for is wider than this sample rate reaches."),
    "out-of-band": _r("inconclusive", "energy above the band", "Strong energy above the audio band reaches the input.",
                      "Strong energy above the audio band reaches the input."),
    "device-in-loop": _r("inconclusive", "device in the loop?", "Nothing is said to be connected, yet the gain reads a device.",
                         "Nothing is said to be connected, but the gain reads like a device."),
    "device-missing": _r("inconclusive", "device missing?", "A device is named, but this reads like a bare loopback.",
                         "A device is named, but this reads like a bare loopback."),
    # limited by the analyzer or the signal
    "analyzer-limited": _r("limited", "near the analyzer's own", "Within about 9.5 dB of what the analyzer may add.",
                           "Within about 9.5 dB of what the analyzer may add."),
    "signal-limited": _r("signal", "near the test signal's", "Less than about 9.5 dB clear of the test signal's own figure.",
                         "Less than about 9.5 dB clear of the test signal's own figure."),
    "near-analyzer": _r("limited", "within a range", "Near the analyzer's own: the figure lies within a range.",
                        "Near the analyzer's own: the figure lies in a range."),
    # what a failed check records beside its word (its first step: what to look at after is the page's, from the run's
    # own record of what played the signal)
    "slip": _r("failed", "samples lost", "Samples were lost or repeated in the stream.",     # (an earlier run's)
               "A slip in the stream: samples were lost or repeated.", "Measure again."),
    "flagged": _r("failed", "dropout found", "Something in a record shows a dropout: a break in the stream.",
                  "Something in a record shows a dropout: a break in the stream.", "Measure again."),
    "stream-reported": _r("failed", "counted by the stream", "The stream itself counted an underrun or overload.",
                          "The stream counted an underrun or overload.", "Measure again."),
    "disagree": _r("failed", "do not agree", "The two results differ by more than allowed.",
                   "The two results differ by more than they may.", "Measure again."),
    "power-only": _r("failed", "line not locked", "Part of a harmonic is not locked to the tone.",
                     "The power average shows more than the vector average: part of the line is not locked to the signal."),
    "vector-only": _r("failed", "averages differ", "The synchronous average holds more than the power average.",
                      "The vector average shows more than the power average holds."),
    "level-moved": _r("failed", "level changed", "Full-scale output differs from its maker's figure or earlier runs.",
                      "The level differs from its reference."),
    "channel-gone": _r("failed", "no output", "A channel's output is gone.", "A channel's output is gone."),
    "procedure-failed": _r("failed", "stopped with an error", "A step of the analysis stopped with an error.",
                           "A procedure failed while it ran."),
    "low-tone-on-mains": _r("inconclusive", "low tone on the mains", "The low tone sits on the mains or a multiple of it.",
                            "The low tone sits on the mains: hum and ripple read as IMD."),
    "product-on-mains": _r("inconclusive", "a product on the mains", "A product counted lies on a multiple of the mains.",
                           "A product counted lies on a multiple of the mains."),
    "sidebands-on-mains": _r("inconclusive", "sidebands on the mains", "Sidebands counted lie on multiples of the mains.",
                             "Sidebands counted lie on multiples of the mains."),
    "bins-coarse": _r("inconclusive", "bins too coarse", "The FFT's bins are too coarse for the tones' spacing.",
                      "The bins are too coarse to space the lowest tones as planned.", "Raise FFT size, then measure again."),
    "hum-unread": _r("noted", "hum level not known", "A hum line could not be fitted: its level is not given."),
    "hum-left": _r("inconclusive", "hum line left in", "A hum line could not be taken out of the gaps.",
                   "A hum line could not be taken out of the gaps it reaches."),
    "not-given": _r("inconclusive", "TD+N not given", "TD+N not given: hum on a tone, or left in.",
                    "TD+N is not given where a hum line lies on a tone's bin or is left in the gaps it reaches."),
    "line-in-notch": _r("inconclusive", "a line fills a notch", "A line, not distortion, fills a notch: its figure is a bound.",
                        "A line fills a notch, so its figure is a bound."),
    "notch-near-mains": _r("inconclusive", "notch near the mains", "A notch's bins lie near the mains' multiples.",
                           "Hum in a notch can't be told from distortion.", "Raise FFT size, then measure again."),
    "product-shared": _r("noted", "a product left out", "A product lies on another line and is left out."),
    "product-unread": _r("noted", "an order not read", "No product of this order could be read apart."),
    "ungraded": _r("missing", "not judged", "A channel could not be held against the limit.",
                   "A channel could not be held against the IMD limit."),
    "stopped-overload": _r("noted", "stopped at an overload", "The sweep stopped where the input overloaded."),
    "stopped-at-limit": _r("noted", "stopped at its limit", "The sweep stopped once IMD passed the level set to stop at."),
    "short-of-target": _r("noted", "ends short of target", "The sweep ends short of the output asked for."),
    "stopped-by-hand": _r("missing", "stopped early", "The steps so far are saved.", "The steps so far are saved.",
                          "Run it again for the whole sweep."),
    "trend-stopped": _r("missing", "stopped early", "The samples so far are saved.",
                        "The samples so far are saved.", "Run it again for the whole of it."),
    # (Frequency response, Output & input impedance, Impedance and CMRR: a warning is inconclusive, as the run stored it)
    "right-ref-missing": _r("failed", "no L over R", "The right input could not serve as the reference.",
                            "The right input could not serve as the reference: the results are of L against the generator.",
                            "Set Reference signal to Generator, or put IN R on the device's input."),
    "tones-clipped": _r("inconclusive", "tones clipped", "Tones that clipped the input are left out of the curve.",
                        "Tones that clipped the input are left out of the curve, the flatness and the verdict.",
                        "Choose a higher Input range, then measure again."),
    "late-top": _r("failed", "response arrived late", "The device's response outlasted the recording.",
                   "The top of the response arrived after the recording stopped: the curve is left out there.",
                   "Measure with the Stepped method, which waits for each tone."),
    "late-averages": _r("inconclusive", "fewer averages", "Fewer of the noise's averages were in the record than asked.",
                        "A device this late leaves fewer averages in the record than asked.",
                        "Ask for more averages, then measure again."),
    "phase-unfollowed": _r("inconclusive", "phase not followed", "The phase turns too far between two tones to follow.",
                           "The phase turns too far between two tones to follow: the delays there are left out.",
                           "Choose a finer Steps setting, then measure again."),
    "short-sweep": _r("inconclusive", "sweep too short", "Too short to gate the harmonics out of the response.",
                      "The sweep is too short to gate its harmonics out: they may ripple the low end.",
                      "Choose a longer Sweep length, then measure again."),
    "cal-missing": _r("inconclusive", "no calibration stored", "Path calibration is on, but none is stored.",
                      "Path calibration is on, but none is stored: nothing was taken out.",
                      "Measure the path without the device, then store that run as the calibration."),
    "cal-other": _r("inconclusive", "calibration differs", "The calibration was made otherwise than this run.",
                    "The calibration was made at another rate, wiring or span than this run, or looks like a curve.",
                    "Store a calibration made as this run is."),
    "cal-range": _r("noted", "another input range", "The calibration was read on another input range."),
    "corr-missing": _r("inconclusive", "no curve imported", "Correction is on, but no curve is imported.",
                       "Correction is on, but no curve is imported: nothing was taken out.",
                       "Import the correction curve, then analyse again."),
    "corr-cancels": _r("inconclusive", "curve cancels", "The curve, on both inputs, cancels in L over R.",
                       "The correction curve is on both inputs, so it cancels in L over R.",
                       "Set the curve to the input whose path it belongs to."),
    "ref-outside": _r("inconclusive", "reference not reached", "The sweep did not reach the reference frequency.",
                      "The sweep did not reach the reference frequency: flatness has nothing to read against.",
                      "Sweep across the reference frequency, or choose one inside the sweep."),
    "fr-stopped-early": _r("inconclusive", "stopped early", "The sweep stopped before its last tone.",
                           "The sweep stopped before its last tone: what it reached is saved.", "Run it again for the whole sweep."),
    "drop-small": _r("inconclusive", "level barely fell", "The level barely fell with the resistor in.",
                     "The level barely fell with the resistor in: was it in, or is the input far above it?",
                     "Check the resistor is in series, or use a larger one, then measure again."),
    "drop-large": _r("inconclusive", "level fell far", "The level fell a great deal with the resistor in.",
                     "The level fell a great deal with the resistor in: what is left is read near the noise.",
                     "Use a smaller series resistor, then measure again."),
    "speaker-missing": _r("inconclusive", "no loudspeaker curve", "No loudspeaker's impedance is imported.",
                          "No loudspeaker's impedance is imported: nothing is predicted into it.",
                          "Import one: a file, or an Impedance run of this project."),
    "speaker-cover": _r("inconclusive", "curve covers part", "The loudspeaker's curve covers only part of the sweep.",
                        "The loudspeaker's curve covers only part of the sweep's tones.",
                        "Import a curve that covers the sweep."),
    "speaker-ref": _r("inconclusive", "not against 1 kHz", "The response into it is read against another frequency.",
                      "1 kHz lies outside, so the response into the loudspeaker is against another frequency.",
                      "Sweep across 1 kHz, or import a curve that reaches it."),
    "cap-untyped": _r("inconclusive", "capacitance not typed", "A shunt both loads share may read as the output's.",
                      "Over 5 kΩ at the top of the band, with no input or cable capacitance typed.",
                      "Type the capacitance under Analysis, then analyse again."),
    "load-unchanged": _r("inconclusive", "level barely moved", "The level barely moved between the two loads.",
                         "The level barely moved between the loads: not swapped, or too small to read with them.",
                         "Swap the load between the passes, or use loads further apart."),
    "loads-reversed": _r("failed", "moved the wrong way", "The level moved the wrong way for the second load.",
                         "The level moved the wrong way: the loads swapped round, or a cable moved.",
                         "Check the loads and the cables, then measure again."),
    "cap-untyped-node": _r("inconclusive", "capacitance not typed", "A shunt at the node may read as the part.",
                           "Over 5 kΩ at the top of the band, with no capacitance typed for the node.",
                           "Type the capacitance under Analysis, then analyse again."),
    "far-from-rs": _r("inconclusive", "far from the resistor", "The part runs far from the series resistor's value.",
                      "The part runs far from the resistor's value in places: less precise there.",
                      "Choose a series resistor nearer the part's impedance, then measure again."),
    "cm-nothing-through": _r("noted", "nothing came through", "Nothing came through clear of the floor: every figure a bound."),
    "cm-hum": _r("inconclusive", "hum in tones", "Hum beside some tones was in their result.",
                 "Hum beside some common-mode tones was in their result: those are bounds.",
                 "Raise the level, then measure again."),
    "not-rewired": _r("inconclusive", "input rewired?", "The second pass read about what the first did.",
                      "The second pass read about what the first did: was the input rewired for common mode?",
                      "Rewire the input for common mode between the passes."),
    "iec-method": _r("noted", "IEC's method", "10 Ω in each leg in turn, the lower rejection reported."),
    "clipped": _r("failed", "input clipped", "The analyzer's input clipped during the acquisition.",
                  "The analyzer's input clipped.", "Choose a higher input range and measure again."),
    "over-rating": _r("failed", "over a part's rating", "The output went past a part's rating.",
                      "The output went over a part's rating.", "Lower the level."),
    "unheard": _r("failed", "no signal", "An input heard no tone.", "An input heard no tone.",
                  "Check the connection, then measure again."),
    "input-peak": _r("failed", "input peak too high", "An input took more than the peak this program allows.",
                     "An input read more than the peak this program lets it take.",
                     "Lower the level, or put a divider before the inputs."),
    "retaken": _r("noted", "taken again", "A missed peak clipped the input; the acquisition was retaken.",
                  "A peak the first look missed clipped the input: the acquisition was taken again."),
    # the stepped sweeps' (app.engine, app.xtalk, app.outside): each said of the steps the check names
    "point-retaken": _r("noted", "read again", "The first acquisition missed the tone; the second is kept.",
                        "The first acquisition missed the tone; the second acquisition is kept."),
    "points-left-out": _r("missing", "steps left out", "Steps that missed the tone even when read again.",
                          "These steps missed the tone even when read again, and are left out.",
                          "Give the device a longer Dwell time, then measure again."),
    "never-settled": _r("inconclusive", "never settled", "Its acquisitions' levels never agreed within the Settling tolerance.",
                        "The levels of the step's acquisitions never agreed within the Settling tolerance."),
    "beyond-reach": _r("inconclusive", "harmonic out of reach", "A harmonic lies above what this sample rate reads.",
                       "A harmonic lies above 0.45 of the sample rate: THD and THD+N leave it out.",
                       "A higher Analyzer sample rate, on the Analyzer page, reads it."),
    "past-band": _r("inconclusive", "harmonic above the band", "A harmonic lies above the band THD+N reads.",
                    "A harmonic lies above the top of the band THD+N reads.",
                    "A wider Band, where the sample rate allows one, takes it in."),
    "too-few-bins": _r("inconclusive", "too few FFT bins", "Too few FFT bins between the tone and its harmonics.",
                       "Too few FFT bins lie between the tone and its harmonics to tell them apart.",
                       "Raise FFT size, then measure again."),
    "skirt-over-harmonics": _r("inconclusive", "skirt over harmonics", "The tone's skirt through the window covers its harmonics.",
                               "The tone's skirt through the window stands over its harmonics' bins.",
                               "Hann or Blackman-Harris, under Window, reads them."),
    "hum-in-harmonics": _r("inconclusive", "hum on harmonics", "A harmonic falls on a mains multiple, where hum adds to it.",
                           "A harmonic falls on a mains multiple, where hum reads as distortion."),
    "on-mains": _r("noted", "tone on the mains", "THD+N at these steps leaves out any hum with the tone."),
    "thdn-dip": _r("inconclusive", "dip on a mains step", "THD+N dips where the tone hides the hum: hum is elsewhere.",
                   "THD+N dips at a step on the mains: hum is a part of THD+N at the other steps.",
                   "The Noise & hum page shows which line it is."),
    "louder-line": _r("noted", "stronger line heard", "Another line was stronger than the tone, which was still read."),
    "moved-off-mains": _r("noted", "moved off the mains", "Tones were moved a few bins off a mains multiple."),
    "left-off-mains": _r("missing", "left out: on the mains", "No bin clear of the mains' multiples was found for these tones.",
                         "No bin between their neighbours is clear of the mains' multiples.",
                         "Raise FFT size, then measure again."),
    "output-held": _r("noted", "output held", "How many steps held the output at its target."),
    "held-at-ceiling": _r("inconclusive", "generator at its ceiling", "The generator reached its ceiling before the output its target.",
                          "The generator reached its ceiling before the output reached its target."),
    "played-at-ceiling": _r("inconclusive", "played at the ceiling", "The generator played at its ceiling for some acquisitions.",
                            "The generator played at its ceiling for some acquisitions."),
    "held-short": _r("inconclusive", "held short of target", "The output was held short so that no input passed its limit.",
                     "The output was held short of its target so that no input passed its limit."),
    "not-held": _r("inconclusive", "not within tolerance", "The output did not come within tolerance at these steps.",
                   "The output did not come within tolerance of its target."),
    "held-lost": _r("inconclusive", "held input heard nothing", "The held input heard no tone on an acquisition.",
                    "The held input heard no tone on an acquisition."),
    "top-held": _r("noted", "top step held", "The top step was held under the level ceiling."),
    "stopped-early": _r("missing", "stopped early", "The sweep was stopped before its last step.",
                        "The sweep was stopped before its last step.", "Run it again for the whole sweep."),
    "floor-stopped": _r("noted", "floor left out", "Stopped during the noise floor, after every step was read.",
                        "Every step was read; the stop came during the noise floor, which is left out."),
    "overload-left-out": _r("noted", "overloaded, set aside", "Steps that overloaded the input are left out of the figures."),
    "gain-near-noise": _r("noted", "steps too near noise", "Steps too near the noise to read their gain to 0.1 dB."),
    "nothing-below-stop": _r("missing", "nothing below the stop", "No step below the one that stopped the sweep was read.",
                             "No step below the one that stopped the sweep was read."),
    "range-changed": _r("inconclusive", "input range changed", "The input range changed, moving the analyzer's own floor.",
                        "The input range changed over the sweep, and the analyzer's own floor with it.",
                        "Set the Analyzer input range to the loudest step's range."),
    "calibrated": _r("noted", "calibration taken out", "The stored loopback calibration is taken out of gain and phase."),
    "outside-curve": _r("noted", "not read: outside source", "THD normalised to frequency is not read for an outside source."),
    "listened": _r("noted", "listened", "How long it listened and how many tones it recorded."),
    "range-raised": _r("inconclusive", "range raised", "The input clipped and its range went up while it listened.",
                       "The input clipped and its range went up while it listened.",
                       "Start on that input range to be sure of every tone."),
    "blocks-lost": _r("inconclusive", "blocks lost", "Blocks were lost while it streamed: a tone may be missing.",
                      "Blocks were lost while it streamed."),
    "out-of-order": _r("noted", "tones out of order", "The tones did not all rise in frequency."),
    "not-steady": _r("noted", "unsteady looks", "Some looks at the inputs were not one steady tone."),
    "too-late": _r("inconclusive", "response too late", "The device's response reached its input outside the sweep's gate.",
                   "The device's response reached its input outside the sweep's gate.", "Use the Stepped method."),
    "not-heard-there": _r("missing", "no tone heard there", "The driven input heard no tone at some frequencies.",
                          "The driven input heard no tone at these frequencies."),
    "lone-bands": _r("inconclusive", "lone bands as bounds", "Bands over the floor with no neighbour that did, kept as bounds.",
                     "Bands stood over the floor with no neighbour that did: kept as bounds."),
    "below-floor": _r("noted", "all below the floor", "No crosstalk stood clear of the floor either way."),
    "hum-bound": _r("inconclusive", "hum read as a bound", "Tones read no more than the hum beside them: bounds.",
                    "These tones read no more than the hum beside them, so they are bounds."),
    "drive-short": _r("inconclusive", "level not reached", "The right output missed the level set at the device.",
                      "The right output missed the level set at the device."),
    "bound-straddles-limit": _r("inconclusive", "bound across the limit", "A bound over the limit settles no grade either way.",
                                "A bound over the limit settles no grade either way."),
    # the path checks' (dac.pathcheck), which keep no reason of their own: read from their own figures (path_reason),
    # on the check page only; each with what to do where there is something to do
    "no-readback": _r("missing", "no read-back here", "Test files have no read-back: nothing reports what played.",
                      "On the test-file route nothing reports the rate, format or volume that played.",
                      "Use the audio-device route to have the device report what it plays."),
    "readback-differs": _r("failed", "device reports otherwise", "The device reports another rate, format or volume than sent.",
                           "The device's read-back differs from what was sent.",
                           "Set the device to the rate, format and volume sent, then run again."),
    "resampled": _r("failed", "path resampled", "The tone's image sits where another rate puts it.",
                    "The rate-check tone's image sits where a converter at another rate puts it.",
                    "Turn off resampling in the playing software or system mixer, then run again."),
    "image-filtered": _r("failed", "no image of the tone", "No image of the rate-check tone at its expected frequency.",
                         "The path filtered or resampled the signal: no image of the rate-check tone was detected at the "
                         "frequency expected for the sample rate sent.",
                         "Turn off resampling. If the player always converts, set Player conversion to Resampled or converted."),
    # a player that converts the files, as the person states it (dac.conversion): what reads the player and the DAC
    # together is given and not judged (dac.pathcheck.converting), said so in place of "not checked"
    "player-converts": _r("missing", "player converts files", "Measures the player and the DAC together, so it is not judged.",
                          "Player conversion is set to Resampled or converted, so this check measures the player and "
                          "the DAC together."),
    "player-tones": _r("inconclusive", "possibly player's tones", "The flagged block may be the converting player's own tones.",
                       "The flagged block may be a break in the stream, or come from other lines in the record or the player's "
                       "filter settling at the record's start or end."),
    "small-departure": _r("inconclusive", "small period difference", "Two periods differ, with no slip of 100 ns or more found.",
                          "Successive periods differ, but no slip of 100 ns or more was found. A short disturbance or "
                          "a smaller slip can cause this."),
    "slip-unseen": _r("inconclusive", "100 ns slip unseen", "The smallest slip it could see is over 100 ns.",
                      "The record could not show a slip of 100 ns. With a converting player, a slip of that size or more fails the check."),
    "line-unexplained": _r("failed", "unexplained line", "A strong line at a frequency where no image is expected.",
                           "There is a strong line at a frequency that is not an image of the tone at any standard "
                           "sample rate.",
                           "Turn off resampling and stop all other sound on the playing system, then run again."),
    "nothing-through": _r("failed", "nothing came through", "Neither the rate-check tone nor the 997 Hz reference came through.",
                          "Neither the rate-check tone nor the 997 Hz reference came through.",
                          "Check the DAC is chosen, unmuted and wired to the analyzer's inputs."),
    "reference-missing": _r("failed", "997 Hz reference missing", "The 997 Hz reference did not come through.",
                            "The 997 Hz reference tone did not come through.",
                            "Check the DAC is chosen, unmuted and wired to the analyzer's inputs."),
    "image-ambiguous": _r("inconclusive", "a line near the image", "A line where another rate's image falls stands over the noise.",
                          "Beside the image, a line stands where a resampled path's image would fall.",
                          "Run again; a line that stays may be the computer's own (a USB line)."),
    "tone-past-reach": _r("missing", "tone past the capture", "The rate-check tone lies above what this capture rate reads.",
                          "The rate-check tone lies past what this capture rate reads, so its image can't be seen.",
                          "Capture at a higher rate, 384 kHz where allowed, to read the tone and its image."),
    "image-past-reach": _r("missing", "image past the capture", "The tone's image lies above what this capture rate reads.",
                           "The rate-check tone is read, but its image lies past what this capture rate reads.",
                           "Capture at a higher rate, 384 kHz where allowed, to read the image."),
    "image-later": _r("inconclusive", "only a later image", "No first image, but one near a multiple of the rate.",
                      "The first image is missing and one near a multiple of the rate stands out.",
                      "Capture at a higher rate to read the first image."),
    "rate-tone-missing": _r("inconclusive", "rate-check tone missing", "The rate-check tone did not come through, so no image shows.",
                            "The rate-check tone did not come through, so where its image falls can't be seen.",
                            "Check the playing software sends the full band at this rate, then run again."),
    "no-image": _r("missing", "no image seen", "The tone came through but no image of it was seen.",
                   "The rate-check tone came through but no image of it was seen: the DAC's filter may remove it."),
    "bits-unproven": _r("inconclusive", "later bits not shown", "The toggles past the bits shown could not be told in use.",
                        "The bits after those shown could not be checked. Noise or a USB frame-rate line hides them."),
    "dithered-word-fits": _r("inconclusive", "a shorter word could fit", "A shorter word with dither would read the same.",
                             "A path that dithers to a shorter word reads the same past the bits shown."),
    "bits-short": _r("failed", "fewer bits in use", "Fewer bits move the output than the word sent.",
                     "Fewer bits move the output than the word sent.",
                     "Check the playing software, mixer and device format for a shorter word."),
    "clean-not-proof": _r("inconclusive", "clean, not proof alone", "A clean tone also passes a path dithering to fewer bits.",
                          "A clean tone below one bit also passes a path that dithers to a shorter word."),
    "lowest-bits-changed": _r("failed", "lowest bits changed", "The tone below one bit came out gone, squared, distorted or moved.",
                              "The tone below one bit came out gone, squared, distorted or at another level.",
                              "Check for a volume control, resampling or a 16-bit format in the path."),
    "faint-harmonics": _r("inconclusive", "harmonics barely seen", "The tone's harmonics stand just over the noise.",
                          "The tone below one bit came through with harmonics just over the noise.",
                          "Run again with longer acquisitions to lower the noise."),
    "level-unsure": _r("inconclusive", "level off, within noise", "The tone's level is off by less than the noise moves it.",
                       "The tone below one bit came out off its level by less than the noise could move it.",
                       "Run again with longer acquisitions to lower the noise."),
    "tone-level-unknown": _r("inconclusive", "tone's level not known", "The tone came through, but its level can't be checked.",
                             "The tone below one bit came through, but this channel's full-scale output is not known.",
                             "Run all the path checks to measure this channel's full-scale output."),
    "tone-unseen": _r("inconclusive", "tone under the noise", "The tone sent could not be seen over the noise.",
                      "The tone sent could not be seen over the noise.",
                      "Run again with longer acquisitions to lower the noise."),
    "dither-floor": _r("inconclusive", "noise of a dithered word", "Idle noise at a 16-bit dithered word's level: path or DAC?",
                       "The idle noise sits at a 16-bit dithered word's level: the path's dither, or the DAC's own noise."),
    "rounds-words": _r("failed", "path shortens words", "The low-level tones match one rule that shortens words.",
                       "The low-level tones match one rule by which a path shortens words.",
                       "Check the playing software and system for a shorter word or a volume control."),
    "several-rules": _r("inconclusive", "more than one rule fits", "The low-level tones agree with more than one rule.",
                        "The low-level tones agree with more than one way of shortening words."),
    "no-rule-fits": _r("inconclusive", "no rule fits", "The low-level tones agree with no rule, nor show none.",
                       "The low-level tones agree with no way of shortening words, nor show none.",
                       "Check the path for processing (an equaliser, a volume control), then run again."),
    "signals-unread": _r("missing", "a signal not read", "Some of the low-level signals could not be read.",
                         "Some of the low-level signals could not be read.", "Run again."),
    "no-room": _r("missing", "no room in the word", "This word has no room below its last bit to test.",
                  "The test needs a tone one bit finer than the word; this stream's word has no room for it.",
                  "Run the check with 24-bit words to test the path's rounding."),
    "channels-crossed": _r("failed", "each on the other input", "Each tone arrived on the other channel's input.",
                           "The left tone arrived on the right input and the right tone on the left.",
                           "Swap the leads at the DAC's outputs or the analyzer's inputs, then run again."),
    "one-crossed": _r("failed", "one on the other input", "One tone arrived on the other channel's input.",
                      "One channel's tone arrived on the other channel's input.",
                      "Check that channel's lead and any routing or balance setting in the path."),
    "channels-mixed": _r("failed", "tone on both inputs", "A tone sent on one channel arrived on both inputs.",
                         "A tone sent on one channel arrived on both inputs, less than 20 dB apart.",
                         "Check for a mono switch, a balance or crossfeed setting in the path."),
    "no-lock": _r("failed", "not locked to DoP", "A DSD tone was not decoded, or lost lock for a moment.",
                  "A DSD tone was not decoded, or lost lock for a moment.",
                  "Play DoP untouched: no volume, mixing or resampling in the path."),
    # (the same of a player that converts the files, as stated: what came out of it and the DAC, nothing of a lock)
    "dsd-hiss": _r("failed", "hiss or no tone", "A DSD tone came out as a hiss, or not at all.",
                   "The DAC's output for a DSD tone was hiss, the tone with a burst of hiss, or no tone.",
                   "Check that the player plays DSD files, then run again."),
    "decode-unproven": _r("missing", "over the stream's noise", "The decoded noise stands over the stream's own: cause not shown.",
                          "The decoded tone has more noise than the DSD stream itself. The check can't show where it comes from."),
    "decode-distorted": _r("missing", "THD+N above the stream's", "Decoded THD+N is higher than the stream's own. The noise is not.",
                           "The decoded tone has a higher THD+N than the DSD stream but no more noise, so distortion was added."),
    "decode-differs": _r("missing", "below the stream's own", "The decoded THD+N or noise is lower than the stream's own.",
                         "The decoded tone has a lower THD+N or less noise than the DSD stream itself. Added noise or "
                         "distortion can't explain that."),
    "decode-own-unknown": _r("missing", "stream's own not known", "The stream's own THD+N or noise is not known here.",
                             "The stream's own THD+N or noise is not known, so the decoded tone's can't be compared with it."),
    "dop-level-off": _r("inconclusive", "decoded off its level", "Decoded, but at neither level a DSD-to-PCM offset gives.",
                        "The decoded tone is at neither level a DSD-to-PCM offset gives: 0 or about −6 dB.",
                        "Check the DAC's DSD volume or gain setting, then run again."),
    "dop-level-estimated": _r("inconclusive", "full scale not measured", "PCM full scale was estimated or entered, not measured.",
                              "PCM full scale was estimated or entered, not measured, so the tone's expected level is not certain.",
                              "Run the DAC check with a PCM format. It measures full scale if the maximum input level is 0 dBFS."),
    "dop-level-unknown": _r("missing", "expected level not known", "No full-scale output here, so its expected level is unknown.",
                            "The decoded tone matched the stream, but with no full-scale output its level is not known.",
                            "Run the PCM check of this DAC first, so its full-scale output is known."),
    "deemph-applied": _r("failed", "de-emphasis applied", "The response follows CD de-emphasis: something in the path applies it.",
                         "The response follows 50/15 µs de-emphasis.",
                         "Turn off de-emphasis in the playing software or the DAC, then run again."),
    "deemph-unclear": _r("inconclusive", "follows no known curve", "The response is neither flat nor CD de-emphasis.",
                         "The response is neither flat nor 50/15 µs de-emphasis.",
                         "Check the path for an equaliser or a filter setting."),
    "few-points": _r("missing", "no point where it shows", "No point of the response lies where de-emphasis shows.",
                     "No point of the response lies where de-emphasis would show.",
                     "Run the full set of path checks."),
    "no-word": _r("inconclusive", "came back with no word", "The check came back without one of its four words.",
                  "The check came back without one of its four words: no answer the program knows.",
                  "Run again; if it stays, keep the run and report it."),
    "no-lowpass-run": _r("missing", "no low-pass comparison", "No measurement was made through a low-pass in this run.",
                         "No measurement was made through a low-pass in this run.",
                         "Measure again with a low-pass between the DAC and the analyzer."),
    "not-played": _r("missing", "not played with this set", "The shorter set of path checks does not play this check.",
                     "The shorter set of path checks was chosen: this check was not played. Not a fault of the DAC.",
                     "Set Path checks to All to play what the shorter set leaves out."),
}


def channel_sides(f: Any) -> Dict[str, str]:
    """Where each channel's tone arrived, by the channels check's own rule (dac.pathcheck._channels: a tone on its own
    input stands CHANNEL_APART_DB over the other, or alone): {"left"|"right": "own" | "other" | "both" | "unseen"}."""
    import math as _m
    from dac.pathcheck import CHANNEL_APART_DB
    out = {}
    for side in ("left", "right"):
        x = f.get(side) if isinstance(f, dict) and isinstance(f.get(side), dict) else None
        if x is None:
            continue
        so, sx = bool(x.get("ownSeen")), bool(x.get("otherSeen"))
        apart = x.get("apartDb")
        if not isinstance(apart, (int, float)):
            own, other = x.get("ownV"), x.get("otherV")          # (an older record: from the two amplitudes)
            apart = (20 * _m.log10(own / other) if isinstance(own, (int, float)) and isinstance(other, (int, float))
                     and own > 0 and other > 0 else None)
        if so and (not sx or (apart is not None and apart >= CHANNEL_APART_DB)):
            out[side] = "own"
        elif sx and (not so or (apart is not None and -apart >= CHANNEL_APART_DB)):
            out[side] = "other"
        elif so and sx:
            out[side] = "both"
        else:
            out[side] = "unseen"
    return out


def toggle_count_words(info: Dict[str, Any]) -> str:
    """One channel's count of bits in use, from its entry in dac.pathcheck.wordlength_toggle's figures: "21", or "at
    least 21" where the noise or a later toggle's doubt ended it, not the path (the noise proves no more than that)."""
    ended = info.get("word") in ("confirmed", "failed") and info.get("ditheredFrom") is None
    return ("" if ended else "at least ") + str(int(info["bitsInUse"]))


def path_reason(family: Optional[str], word: str, f: Any) -> Optional[str]:
    """Why a path check that keeps no reason of its own (dac.pathcheck: the read-back, rate, word length, channels,
    DoP and de-emphasis checks) is not confirmed, read from its own figures, each the branch of its producer that
    made the word (a code of REASONS); None where its figures do not say (its own words, in its evidence, say why).
    The check page's alone (app.present._dac_checks): the word stays the one the run stored."""
    if word in ("confirmed", "noted", "not applicable") or not isinstance(f, dict):
        return None
    chans = [x for x in (f.get("channels") or {}).values() if isinstance(x, dict)] if isinstance(f.get("channels"), dict) else []
    every = [f] + chans

    def has(k: str) -> bool:
        return any(x.get(k) not in (None, [], {}) for x in every)
    if family == "readback":
        return "no-readback" if f.get("route") == "files" else "readback-differs" if word == "failed" else None
    if family == "rate":
        if f.get("beyondReach"):
            if f.get("referenceSeen") is False:
                return "reference-missing"
            tone, reach = f.get("toneHz"), f.get("reachHz")
            past_tone = isinstance(tone, (int, float)) and isinstance(reach, (int, float)) and tone >= reach
            return "tone-past-reach" if past_tone or not isinstance(reach, (int, float)) else "image-past-reach"
        if word == "failed":
            bad = [x for x in chans if x.get("word") == "failed"] or every
            moved = any(x.get("displacedHz") or (x.get("elsewhereHz") and not x.get("unexplained")) for x in bad)
            return ("line-unexplained" if any(x.get("unexplained") for x in bad) and not moved else
                    "resampled" if has("elsewhereHz") or has("displacedHz") else
                    "nothing-through" if any(x.get("toneSeen") is False and x.get("referenceSeen") is False for x in every) else
                    "reference-missing" if any(x.get("referenceSeen") is False for x in every) else None)
        if word == "cannot tell":
            return ("image-later" if has("laterImageHz") else
                    "image-ambiguous" if has("displaced") or has("usbLineHz") or has("elsewhereHz") else
                    "rate-tone-missing" if any(x.get("toneSeen") is False for x in every) else None)
        return "no-image" if word == "not shown" and any(x.get("imageSeen") is False for x in every) else None
    if family == "wordlength":
        if word == "not shown" and set(f) == {"bitsInUse"}:
            return "not-measured"
        if word == "failed":
            return "bits-short"
        if word == "cannot tell":
            return "dithered-word-fits" if any(x.get("ditheredFrom") is not None for x in chans) else "bits-unproven"
        return None
    if family == "sublsb":
        ways = {str(x.get("way")) for x in every if x.get("way")}
        if word == "failed":
            return "lowest-bits-changed"
        if word == "cannot tell":
            unplaced = next((x["rangeWhy"] for x in every if x.get("rangeWhy")), None)
            if unplaced:
                return unplaced
            for way, code in (("faint harmonics", "faint-harmonics"), ("level unsure", "level-unsure"),
                              ("level not known", "tone-level-unknown"),
                              ("reduced with dither", "dither-floor"), ("clean", "clean-not-proof")):
                if way in ways:
                    return code
            return "tone-unseen" if ways else None
        return None
    if family == "dither":
        if word == "failed":
            return "rounds-words"
        if word in ("cannot tell", "not shown"):
            seen = f.get("seen") if isinstance(f.get("seen"), dict) else {}
            if any(x.get("ditherFloor") for x in every):
                return "dither-floor"
            if f.get("noRoom"):
                return "no-room"
            if not set(seen) >= {"harmonics", "shift", "offset", "plain", "sublsb"}:
                return "signals-unread"
            return "several-rules" if len(f.get("matches") or []) > 1 else "no-rule-fits"
        return None
    if family == "channels":
        sides = channel_sides(f)
        if word == "failed":
            if "both" in sides.values():
                return "channels-mixed"
            return "channels-crossed" if list(sides.values()).count("other") == 2 else "one-crossed"
        if word == "cannot tell":
            return "tone-unseen"
        return "not-measured" if word == "not shown" else None
    if family in ("dop", "dsdlock"):
        if word == "failed":
            return "no-lock"
        from dac.pathcheck import DOP_MATCH_DB, DSD_PCM_OFFSETS_DB
        if word == "cannot tell":
            # (off its level on any channel, else where an estimated full scale puts it, which is no witness)
            off = any(isinstance(x.get("offsetDb"), (int, float))
                      and min(abs(float(x["offsetDb"]) - o) for o in DSD_PCM_OFFSETS_DB) > DOP_MATCH_DB for x in chans)
            guess = any(x.get("fullScaleMeasured") is False for x in chans)
            unplaced = next((x["rangeWhy"] for x in chans if x.get("rangeWhy")), None)
            return "dop-level-off" if off else "dop-level-estimated" if guess else unplaced or "dop-level-off"
        # (not shown: a figure unlike the stream's own, or matched with no full-scale output to place the tone)
        near = lambda x, a, b: (isinstance(x.get(a), (int, float)) and isinstance(x.get(b), (int, float))   # noqa: E731
                                and abs(float(x[a]) - float(x[b])) <= DOP_MATCH_DB)
        matched = [x for x in chans if near(x, "thdnDb", "ownThdnDb") and near(x, "noiseDb", "ownNoiseDb")]
        if chans and len(matched) == len(chans):
            return "dop-level-unknown"
        over = lambda x, a, b: (isinstance(x.get(a), (int, float)) and isinstance(x.get(b), (int, float))    # noqa: E731
                                and float(x[a]) - float(x[b]) > DOP_MATCH_DB)
        # what was seen, the most telling first; the comparison that could not be made only where nothing else was
        if not chans or any(over(x, "noiseDb", "ownNoiseDb") for x in chans):
            return "decode-unproven"
        if any(over(x, "thdnDb", "ownThdnDb") for x in chans):
            # (said to be distortion only where the noise was compared)
            return "decode-own-unknown" if any(x.get("ownNoiseDb") is None for x in chans) else "decode-distorted"
        return "decode-differs" if any(over(x, "ownThdnDb", "thdnDb") or over(x, "ownNoiseDb", "noiseDb") for x in chans) \
            else "decode-own-unknown"
    if family == "deemphasis":
        return {"failed": "deemph-applied", "cannot tell": "deemph-unclear", "not shown": "few-points"}.get(word)
    if family == "lowpass" and word == "not shown" and not f:
        return "no-lowpass-run"
    return None


# A check's outcome that is quiet (the owner's decision of 11 December 2026): it looked and found nothing to compare, so
# it is listed as noted, in its own words, and claims nothing either way: no notice, not counted as inconclusive, no
# flag, no caveat. Only the two-ranges check is so, and only where its kept evidence shows it (ranges_outcome): never by
# its reason code alone, which the producer gives where the first range shows no harmonic, whatever the range above.
QUIET = {("ranges", "under-noise"): _r("noted", "nothing above the noise", "No harmonic stood above the noise to compare.",
                                       "No harmonic stood above the noise, so there was nothing to compare.")}


def quiet(family: Optional[str], reason: Optional[str]) -> bool:
    """Whether a check of this family that fell short for this reason may be a quiet outcome (QUIET): its words. Whether
    it is one is ranges_outcome's."""
    return (family, reason) in QUIET


def _over(level: Any, noise: float) -> Optional[bool]:
    """Whether a level kept in dBc stands over the noise kept beside it by the margin the producer's own test of a
    harmonic seen over its noise takes (dac.meas.checks.SEEN_OVER_NOISE_DB); None where it isn't a figure."""
    from dac.meas.checks import SEEN_OVER_NOISE_DB
    if not isinstance(level, (int, float)) or isinstance(level, bool) or level != level or level == math.inf:
        return None
    return level >= noise + SEEN_OVER_NOISE_DB


def _nothing_over_noise(row: Any) -> bool:
    """Whether a channel's kept harmonics show none over the noise on either range: each not seen over the noise on the
    first range, its difference between the ranges not seen, and its level on each range not standing the producer's
    margin over the noise kept for the pair (the two ranges' noise in that bin, added as powers: the record keeps no
    other for the range above). False where the record cannot show it."""
    hs = row.get("harmonics") if isinstance(row, dict) else None
    if not isinstance(hs, dict) or not hs:
        return False
    for e in hs.values():
        d = (e or {}).get("difference") if isinstance(e, dict) else None
        if not isinstance(d, dict) or e.get("seen") is not False or e.get("differs") is not False:
            return False
        n = d.get("noiseDbc")
        if not isinstance(n, (int, float)) or isinstance(n, bool) or not math.isfinite(n):
            return False
        if _over(d.get("lowDbc"), n) is not False or _over(d.get("upDbc"), n) is not False:
            return False
    return True


def ranges_outcome(c: Any) -> Optional[str]:
    """The two-ranges check (a kept check: name, word, reason, reasons, figures) as its evidence reads, where its word
    is "not shown" for "under-noise": "noted" where no channel had a harmonic over the noise on either range (nothing
    to compare: quiet), "confirmed" where every channel was confirmed but those with nothing to compare; None for any
    other check, word or outcome, and where its record cannot show it (no members kept, no harmonics): as kept."""
    if not isinstance(c, dict) or c.get("word") != "not shown" or c.get("reason") != "under-noise":
        return None
    if family(c.get("name"))[0] != "ranges":
        return None
    reasons, f = c.get("reasons"), c.get("figures")
    chans = f.get("channels") if isinstance(f, dict) else None
    if not isinstance(reasons, dict) or not reasons or not isinstance(chans, dict) or not chans or set(reasons) - set(chans):
        return None
    confirmed = 0
    for ch, row in chans.items():
        if ch not in reasons:
            confirmed += 1                             # (a member is kept for every channel not confirmed)
            continue
        if _codes(reasons[ch]) != ["under-noise"] or not _nothing_over_noise(row):
            return None
    return "confirmed" if confirmed else "noted"


def read_word(c: Any) -> Optional[str]:
    """A kept check's word as the program reads it now: the two-ranges check's by its evidence (ranges_outcome), any
    other's as kept."""
    return ranges_outcome(c) or (c.get("word") if isinstance(c, dict) else None)


def quiet_lines(results: Any) -> Dict[str, str]:
    """{the run's line of a check, as its checks keep it: the word its evidence gives now}: the lines of the run's checks
    (results.checks) that are a two-ranges check read otherwise from its evidence (ranges_outcome), found by the words
    the run keeps for it ("K2 two ranges (t0) not shown: …")."""
    out: Dict[str, str] = {}
    d = results.get("dac") if isinstance(results, dict) else None
    for p in (d.get("results") if isinstance(d, dict) else None) or []:
        for k in (p.get("checks") if isinstance(p, dict) else None) or []:
            q = ranges_outcome(k)
            if q:
                n = str(k.get("name") or "")
                out[_text.minus(f"{n[:1].upper() + n[1:]} {k.get('word')}: {k.get('detail')}")] = q
    return out


# the hover line of a label said without a reason of its own
LABEL_TIPS = {"confirmed": "The check found what it should.", "failed": "The check found a fault.",
              "noted": "Noted after the run; it claims nothing either way.",
              "unrecorded": "This run was saved before reasons were recorded.",
              "none": "This check is not made for this tone or record.",
              "several": "Its steps fell short for different reasons: each cell says its own."}
NOT_RECORDED = "reason not recorded"
SEVERAL = "several"


def _codes(v: Any) -> List[str]:
    """A member's reasons: one code, or a list of them."""
    return [str(x) for x in v] if isinstance(v, (list, tuple)) else [str(v)] if v else []


NOT_JUDGED = {"player-converts": "not judged", "acquisition-lost-here": "not judged"}    # a reason whose result is given and not judged: its word in place of its label's


def describe(family: Optional[str], word: str, reason: Optional[str], reasons: Optional[Dict[str, Any]] = None
             ) -> Dict[str, Any]:
    """What the window says of a check's result: {label, mark, word, cell, tip, why, do, reason}, from the producer's word
    and the reason it recorded beside it; "several" (its members differ) takes the weakest of its members' labels. A
    check kept with no reason (a run kept before reasons were recorded) says "reason not recorded" unless it failed."""
    if word == "confirmed":
        label, r = "confirmed", {"cell": "confirmed", "why": "", "do": "", "tip": LABEL_TIPS["confirmed"]}
    elif word == "noted" and quiet(family, reason):
        label, r = "noted", dict(QUIET[(family, reason)])   # (looked, and nothing to compare: ranges_outcome's)
    elif word == "noted":
        label, r = "noted", (dict(REASONS[reason]) if reason in REASONS else
                             {"cell": "noted", "why": "", "do": "", "tip": LABEL_TIPS["noted"]})
    elif word == "not applicable":
        label, r = "none", {"cell": "–", "why": "", "do": "", "tip": LABEL_TIPS["none"]}
    elif reason == SEVERAL:
        labels = [REASONS[c]["label"] for v in (reasons or {}).values() for c in _codes(v) if c in REASONS]
        label = "failed" if word == "failed" else min((x for x in labels if x != "failed"), key=LABEL_ORDER.index,
                                                      default="inconclusive")
        r = {"cell": "several reasons", "why": "", "do": "", "tip": LABEL_TIPS["several"]}
    elif reason in REASONS:
        r = dict(REASONS[reason])
        label = "failed" if word == "failed" else (r["label"] if r["label"] != "failed" else "inconclusive")
    elif word == "failed":
        label, r = "failed", {"cell": "failed", "why": "", "do": "", "tip": LABEL_TIPS["failed"]}
    else:
        label, r = "unrecorded", {"cell": "not recorded", "why": "", "do": "", "tip": LABEL_TIPS["unrecorded"]}
    mark, said = LABELS[label]
    if label != "failed":
        said = NOT_JUDGED.get(reason or "", said)
    return {"label": label, "mark": mark, "word": said, "cell": r["cell"], "why": r["why"], "do": r["do"],
            "tip": r["tip"], "reason": reason if reason in REASONS or reason == SEVERAL else None}


REASONS_SINCE = (0, 9, 0)        # the version that began recording why a check is not confirmed


def predates_reasons(version: Any) -> bool:
    """Whether a run was made before reasons were recorded, by the version it records (none recorded: an older run)."""
    try:
        return tuple(int(x) for x in str(version).split(".")[:3]) < REASONS_SINCE
    except (TypeError, ValueError):
        return True


def describe_for(family: Optional[str], word: str, reason: Optional[str], reasons: Optional[Dict[str, Any]] = None,
                 version: Any = None) -> Dict[str, Any]:
    """describe(), with a check of a run made since reasons were recorded that has none said in its own word."""
    d = describe(family, word, reason, reasons)
    return describe_unreasoned(word) if d["label"] == "unrecorded" and not predates_reasons(version) else d


def describe_unreasoned(word: str) -> Dict[str, Any]:
    """A check a version that records reasons wrote without one (a test file's read-back): its own word as the window
    says it, its words in its evidence saying why; never "reason not recorded"."""
    label = {"failed": "failed", "not shown": "missing", "cannot tell": "inconclusive"}.get(word, "missing")
    mark, said = LABELS[label]
    return {"label": label, "mark": mark, "word": said, "cell": said, "why": "", "do": "",
            "tip": "Its own words, in its evidence, say why.", "reason": None}


# the analogue rows that appear only when their fault happened: named by the fault, never "… failed"
FAULT_NOTES = FAULT_IS_NAME                     # (a row that exists only because its fault happened: named by it)


def guards(family: Optional[str]) -> str:
    """What a check does, in a few words: its hover line."""
    return hover(family)


def scope(family: Optional[str]) -> str:
    """The scope a family's producer makes its check at: "run", "tone" or "channel"."""
    return FAMILIES[family][2] if family in FAMILIES else "run"


CONTINUITY_HEAD = ["Record", "Channel", "Result", "What was found"]
# what a record that kept the run from confirmed is said to be, by its reason, in its row
RECORD_WORDS = {"untimed": "nothing in it could show a slip: no tone to time, no pilots round it and no periods to compare",
                "coarse-slip": "it could not show a slip of one frame", "set-aside": "not judged for continuity: a record the "
                "program does not time, played without pilots", "pilots-depart": "the pilots round it depart from where the "
                "first predicts the second", "left-out": "left out of the run",
                "acquisition-lost-here": "part of its recording may be missing"}


def _parts_of(f: Dict[str, Any]) -> Dict[str, Any]:
    """A continuity check's records by name: its map, or an older record's list of them."""
    parts = f.get("parts") if isinstance(f, dict) else None
    if isinstance(parts, list):
        return {str(x.get("name")): x for x in parts if isinstance(x, dict) and x.get("name")}
    return parts if isinstance(parts, dict) else {}


def _continuity_records(f: Dict[str, Any], reasons: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """Each record of a continuity check: its label, channels, result (mark and word), what was found in the producer's
    own words, and the smallest slip it could show (seconds, or None)."""
    parts = _parts_of(f)
    reasons = reasons or {}
    lists = {code: set(f.get(key) or []) for key, code in (("notTimed", "untimed"), ("notChecked", "coarse-slip"),
                                                         ("setAside", "set-aside"), ("pilotDeparts", "pilots-depart"))}
    checked = set(f.get("checked") or [])
    out = []
    for label, x in parts.items():
        if not isinstance(x, dict):
            continue
        pl = x.get("pilots") if isinstance(x.get("pilots"), dict) else {}
        ch = pl.get("channel") if pl.get("channel") in ("L", "R") else "L R"
        flags = [str(w) for w in x.get("flags") or []]
        codes = _codes(reasons.get(label)) or [c for c, ls in lists.items() if label in ls]
        text = str(pl.get("text") or "").strip()
        for w in PILOT_WORDS:
            if text.lower().startswith(w + ": "):
                text = text[len(w) + 2:]
        slip = x.get("smallestSlipS") if not pl else pl.get("smallestSlipS", x.get("smallestSlipS"))
        slip = float(slip) if isinstance(slip, (int, float)) and math.isfinite(slip) else None
        if flags:
            row = ("failed", "; ".join(flags))
        elif x.get("doubts"):
            row = ("cannot tell", "; ".join(str(w) for w in x["doubts"]))
        elif pl and pl.get("word") not in PILOT_WORDS:
            # (a word that is none of the four: no answer the program knows, never read as confirmed)
            row = ("cannot tell", f"the timing tones around {label} came back with no word the program knows")
        elif pl.get("word") in PILOT_WORDS and pl.get("word") != "confirmed":
            row = ("failed" if pl["word"] == "failed" else "cannot tell", f"the pilots around {label}: {text}")
        elif codes:
            # (a DSD record is held to one DoP frame, not to one of its samples)
            row = ("cannot tell", "it could not show a slip of one DoP frame, 16 DSD samples"
                   if codes[0] == "coarse-slip" and x.get("frameDsdSamples") else RECORD_WORDS.get(codes[0]) or REASONS.get(codes[0], {}).get("why", "").rstrip("."))
        elif label in checked or pl.get("word") == "confirmed":
            row = ("confirmed", (f"the pilots around {label}: {text}" if pl.get("word") == "confirmed" else "nothing flagged")
                   + (f"; the smallest slip it could show {_slip_words(slip)}" if not pl and slip is not None else "")
                   + (f"; the block check did not read the {_unread_words(x['unreadS'])}" if not pl and x.get("unreadS") else ""))
        else:
            row = ("unrecorded", "")
        if x.get("notes"):                                 # (a change of DC, a converting player's record: said, not judged)
            row = (row[0], "; ".join([w for w in (row[1],) if w] + [str(w) for w in x["notes"]]))
        d = (describe("continuity", row[0], codes[0] if codes else None) if row[0] != "unrecorded"
             else {"mark": LABELS["unrecorded"][0], "word": NOT_RECORDED})
        out.append({"label": str(label), "ch": ch, "said": f"{d['mark']}\u00a0{d['word']}", "words": row[1],   # (mark
                    "slip": slip if row[0] == "confirmed" else None})                                # and word together)
    return out


def continuity_rows(f: Dict[str, Any], reasons: Optional[Dict[str, Any]] = None) -> List[List[str]]:
    """Continuity's evidence as the run keeps it, a row a finding: the records it was found in (a part's own, one range
    up, read again), the channels, the result with its mark, and what was found in the producer's own words. A record
    is confirmed only where the run recorded it among those checked; a run kept before reasons were recorded gives a
    record its status from the lists it kept, else "reason not recorded". What failed comes first; records with the
    same finding are one row."""
    found: Dict[tuple, List[str]] = {}
    for r in _continuity_records(f, reasons):
        found.setdefault((r["ch"], r["said"], r["words"]), []).append(r["label"])
    out = [["; ".join(labels), ch, said, words] for (ch, said, words), labels in found.items()]   # (a name may hold a comma)
    out.sort(key=lambda r: 0 if r[2].startswith(LABELS["failed"][0]) else 1)
    return out


CONTINUITY_SHOWN = ["Tone", "Input range", "Channel", "Result", "Smallest slip it could show", "What was found"]


def continuity_shown(f: Dict[str, Any], reasons: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Continuity's evidence as the window tables it: a row a record (its label in the first cell, for the page to name
    as its tone and the input range it was read on), the smallest slip it could show as a figure of its own, what was
    found in a few words, and the producer's whole finding beside it where it says more ({head, rows, numeric, more:
    [whole finding or None, a row each], tips: [{column: words} or None, a row each]}: a dash where no slip was worked
    out says why when pointed at). What failed comes first, then what could not tell, then the rest in the order played."""
    rows, more = [], []
    for r in _continuity_records(f, reasons):
        few = short_finding(r["words"])
        rows.append([r["label"], "", r["ch"], r["said"], _slip_fixed(r["slip"]), few])
        more.append(r["words"] if len(r["words"]) > SHORT_FINDING and _says_more(r["words"]) else None)
    rank = lambda i: 0 if rows[i][3].startswith(LABELS["failed"][0]) else 1 if rows[i][3].startswith(LABELS["inconclusive"][0]) else 2  # noqa: E731
    order = sorted(range(len(rows)), key=lambda i: (rank(i), i))
    tips = [({"4": SLIP_NOT_WORKED_OUT[rank(i) == 0]} if rows[i][4] == _text.DASH else None) for i in order]
    return {"head": CONTINUITY_SHOWN, "numeric": [4], "rows": [rows[i] for i in order], "more": [more[i] for i in order], "tips": tips}


# a record's smallest slip not worked out: why, on its dash (one that failed, one that didn't)
SLIP_NOT_WORKED_OUT = {True: "Not worked out for a record that failed", False: "Not worked out for this record"}


def _says_more(words: str) -> bool:
    """Whether a producer's finding holds more than its few words and its slip figure: a figure of its own beyond the
    smallest slip, or a clause no rule shortens."""
    w = re.sub(r";? ?the smallest slip it could show [^;]*", "", words)
    return bool(re.search(r"\d", w)) or any(not any(rx.match(c.strip()) for rx, _ in _FINDINGS) for c in w.split("; ") if c.strip())


def _slip_fixed(s: Optional[float]) -> str:
    """The smallest slip a record could show, one decimal, in the unit that suits it; a dash where it has none."""
    if s is None:
        return _text.DASH
    return _fixed(s * 1e9, "ns") if s < 1e-6 else _fixed(s * 1e6, "µs") if s < 1e-3 else _fixed(s * 1e3, "ms")


# a continuity finding in a few words by what the producer wrote (dac.pathcheck._continuity_long), each saying what was
# seen, never more: a block or period unlike its neighbours, a splice, a slip between the timing tones, a count
_FINDINGS = (
    (re.compile(r"^the block check flagged a block\b.*"), "a block unlike those round it"),
    (re.compile(r"^(?:The other lines and the noise in this record can shift a block|The player's filter is still settling)\b.*"),
     "disturbed block or player's own tones"),
    (re.compile(r"^a period departs from the periods beside it (\S+ \S+) into the record.*"), r"a period unlike its neighbours at \1"),
    (re.compile(r"^Successive periods differ\b.*? into the record \((L|R)\).*"), r"a small difference between periods (\1)"),
    (re.compile(r"^from (\S+ \S+) into the record, the tone is shifted by (\S+ \S+).*"), r"a lasting shift of \2 at \1"),
    (re.compile(r"^it could not show a slip of 100 ns\b.*"), "could not show a slip of 100 ns"),
    (re.compile(r"^the DC offset changes by (\S+ \S+) (?:between two periods|\S+ \S+ into the record)\b.*"), r"a DC offset change of \1"),
    (re.compile(r"^the predictor finds a splice\b.*"), "a splice in the samples"),
    (re.compile(r"^the pilots show a slip between them\b.*"), "a slip between the timing tones"),
    (re.compile(r"^the stream reported (.*)"), r"the stream counted \1"),
    (re.compile(r"^the pilots can't tell\b.*"), "timing tones could not be read"),
    (re.compile(r"^the block check can't tell\b.*"), "blocks could not be compared"),
    (re.compile(r"^the pilots around [^:]+: (.*)"), r"timing tones: \1"),
    (re.compile(r"^nothing flagged\b.*"), "nothing found"),
    (re.compile(r"^nothing in it could show a slip\b.*"), "nothing in it could be timed"),
    (re.compile(r"^it could not show a slip of one frame\b.*"), "could not see a one-sample slip"),
    (re.compile(r"^it could not show a slip of one DoP frame\b.*"), "could not see a slip of one DoP frame"),
    (re.compile(r"^not judged for continuity\b.*"), "not timed by design"),
    (re.compile(r"^the pilots round it depart\b.*"), "timing tones moved"),
    (re.compile(r"^part of its recording may be missing\b.*"), "part may be missing"),
)
SHORT_FINDING = 60         # a finding this long or shorter says all it has in its few words: nothing more on demand


def short_finding(text: str) -> str:
    """What a continuity record's row found, in a few words: each clause a rule knows mapped; one no rule knows kept
    whole (its diagnosis and channel as stored)."""
    out = []
    for clause in str(text or "").split("; "):
        c = clause.strip()
        if c.startswith("the smallest slip it could show"):
            continue                                        # (its figure has a column of its own)
        m = re.search(r"\s*\((L|R|L, R)\)$", c)          # (the channels it was found on, kept)
        body = c[:m.start()] if m else c
        for rx, put in _FINDINGS:
            if rx.match(body):
                c = rx.sub(put, body) + (f" ({m.group(1)})" if m else "")
                break
        if c:
            out.append(c)
    # (one kind found at several places: said once, with how many; the whole finding says where)
    return "; ".join(c + (f" ({out.count(c)} places)" if out.count(c) > 1 else "") for c in dict.fromkeys(out))


def _unread_words(ends: Any) -> str:
    """The ends of a record its block check left unread, in words (dac.pathcheck.unread_ends)."""
    from dac.pathcheck import unread_ends
    return unread_ends(ends)


def _slip_words(s: float) -> str:
    return _text.num(s * 1e9, "ns") if s < 1e-6 else _text.num(s * 1e6, "µs") if s < 1e-3 else _text.num(s * 1e3, "ms")


def own_rows(f: Dict[str, Any], labels: Optional[Dict[str, str]] = None) -> List[tuple]:
    """The analyzer's own margin's evidence, a row a figure and channel: (its key, [reading, channel, standing]); a
    reading the registry doesn't name, by the label the run kept for it (`labels`, by key)."""
    st = f.get("standings") if isinstance(f.get("standings"), dict) else {}
    said = f.get("standingWords") if isinstance(f.get("standingWords"), dict) else {}
    return [(k, [reading_name(k.split("|")[0], labels) + _part_of(k), k.split("|")[1] if "|" in k else "", said.get(k) or v])
            for k, v in st.items()]


def reading_labels(res: Any) -> Dict[str, str]:
    """The label a DAC run kept for each reading, by its key's first code (the first one kept for that code)."""
    out: Dict[str, str] = {}
    for p in (((res or {}).get("dac") or {}).get("results") or []) if isinstance(res, dict) else []:
        for r in (p or {}).get("readings") or []:
            if isinstance(r, dict) and r.get("key") and r.get("label"):
                out.setdefault(str(r["key"]).split(":")[0], str(r["label"]))
    return out


def _part_of(key: str) -> str:
    """The part a reading's key names after its code ("k1H3:t1|L": " · t1"), put as its level by the page."""
    bits = key.split("|")[0].split(":")
    return (" · " + bits[1]) if len(bits) > 1 and bits[1] else ""


SHORT_WORDS = 200          # a check's words printed whole up to this long; longer, a run kept before they were short


_CONVERTING_SAID = re.compile(r"\b[Tt]he player(?:'s filter|'s own tones| converts the files| resamples the files)")


def said_words(text: str) -> str:
    """A check's stored words as a person reads them: the window's word for the producer's "cannot tell"."""
    t = re.sub(r"\b([Cc])annot tell\b", lambda m: ("I" if m.group(1) == "C" else "i") + "nconclusive", str(text or ""))
    t = t.replace("the player applies it", "something in the path applies it")
    if _CONVERTING_SAID.search(t):                         # (the person's own player, as they state it: named)
        return t
    return re.sub(r"\b(?:[Aa]|[Tt]he) player('s)?\b", lambda m: "the source" + (m.group(1) or ""), t)


def check_said(c: Dict[str, Any]) -> tuple:
    """A kept check (its JSON) as the record and the report print it: (its plain name, its label's word and its words,
    the rows of what fell short). Its words whole where short (a run made now); a run kept before, whose words list
    its members, said in counts from its figures, the members then rows."""
    fam, plain = family(c.get("name"))
    d = describe(fam, read_word(c), c.get("reason"), c.get("reasons"))
    words = said_words(c.get("detail") or "")
    f = c.get("figures") if isinstance(c.get("figures"), dict) else {}
    short = []
    if fam == "own":
        st = f.get("standings") if isinstance(f.get("standings"), dict) else {}
        short = [[f"{row[0]}, {row[1]}" if row[1] else row[0], row[2]] for k, row in own_rows(f) if st.get(k) != "verified"]
        if len(words) > SHORT_WORDS:
            # an older run's list of figures, said in counts by standing (each figure is a row below)
            by: Dict[str, int] = {}
            for v in st.values():
                if v != "verified":
                    by[{"bound": "a bound", "interval": "between"}.get(v, v)] = by.get({"bound": "a bound", "interval": "between"}.get(v, v), 0) + 1
            words = f"Of {len(st)} figures beside the analyzer's own: " + ", ".join(f"{n} {w}" for w, n in by.items()) + "."
    elif fam == "continuity" and len(words) > SHORT_WORDS and c.get("word") != "failed":
        # (a failed check keeps its own words: they name the record that broke and what broke it)
        parts = _parts_of(f)
        words = (f"{len(f.get('checked') or [])} of {len(parts)} records could show a slip of one frame, and none was "
                 f"flagged; {len(f.get('notChecked') or []) + len(f.get('notTimed') or [])} could not."
                 + (f" {len(f['slipUnseen'])} could not show a slip of 100 ns." if f.get("slipUnseen") else ""))
    elif len(words) > SHORT_WORDS and c.get("word") != "failed":
        # (cut at a sentence's end, else at a word's with an ellipsis: never inside a word)
        head = words[:SHORT_WORDS]
        cut = head.rsplit(". ", 1)[0] if ". " in head else head.rsplit(" ", 1)[0].rstrip(",;:") + "…"
        words = cut + ("." if not cut.endswith((".", "…")) else "") + " (shortened: the whole is saved in the run's record)"
    head = d["word"] + (f" ({d['cell']})" if d["label"] not in ("confirmed", "failed", "unrecorded", "noted") and d["cell"] else "")
    return plain if fam else str(c.get("name") or "check"), head + (f": {words}" if words else ""), short


# the reasons the checks of Square & triangle, Maximum output, Switching transients, the Signal generator and Wow &
# flutter record beside their word (UNNAMED_CHECKS above names each)
REASONS.update({
    # cross-correlation's same-signal check (app.engine xcorr_check_entry)
    "levels-differ": _r("failed", "the inputs differ", "The two inputs do not read the same level.",
                        "The two inputs do not read the same level.", "Feed one device output to both inputs."),
    "phases-differ": _r("failed", "the phases differ", "The two inputs' signals are not in phase.",
                        "The two inputs' signals are not in phase.", "Feed one device output to both inputs."),
    "agrees": _r("noted", "agrees with the splitter", "The signal agrees with the splitter acknowledged at the start."),
    "nothing-shared": _r("inconclusive", "rests on the splitter", "Nothing shared stood clear: the figures rest on the splitter.",
                         "Nothing the inputs share stood clear of their own noise, so the signal could not show the splitter.",
                         "Nothing needed if the splitter is fitted: the figures rest on it."),
    "no-splitter": _r("missing", "no splitter at its start", "This run was not made with the splitter acknowledged.",
                      "This run was not made with the splitter acknowledged at its start.",
                      "Measure again with Cross-correlation chosen, and continue at the splitter's stop."),
    "live": _r("noted", "read once the run ends", "Continuous mode shows the ordinary average alone."),
    "wave-inverted": _r("noted", "inverted, or late", "The output falls where the stimulus rises."),
    "square-on-mains": _r("inconclusive", "harmonics on the mains", "Low harmonics of the square sit on mains multiples.",
                          "Hum on those harmonics is reduced by the averaging, not removed, and reads into the tilt.",
                          "Choose a square frequency off the mains multiples, then measure again."),
    "stimulus-edge": _r("noted", "the stimulus's edge", "A rise time near the stimulus's own is the stimulus's."),
    "not-settled": _r("inconclusive", "not settled", "Over 1 % from the flat top when the next edge came.",
                      "Not settled by the next edge: settling is a bound and tilt is not read.", "A lower square frequency gives it room."),
    "top-rises": _r("noted", "top rises", "The flat top rises towards the next edge rather than sagging."),
    "peaks-flat": _r("inconclusive", "flat peaks", "The peaks stay flat longer than the stimulus's.",
                     "The peaks stay flat longer than the stimulus's: clipping or slew limiting.",
                     "Lower the level, then measure again."),
    "acquisition-lost": _r("inconclusive", "parts may be missing", "Part of a recording in this run may be missing.",
                           "Part of a recording may be missing.", "Run the measurement again. Closing other programs may help."),
    # (Impulse & step response: the marks round its sweeps, dac.meas.response)
    "mark-missing": _r("unusable", "mark not found", "A mark of the test file was not found in the recording.",
                       "The test file's start or end mark was not found in the recording.",
                       "Play the whole file, from its beginning to its end, with nothing else playing."),
    "mark-noisy": _r("unusable", "mark in the noise", "A mark in the test file is too close to the noise.",
                     "The test file's start or end mark is too close to the recording's noise to be timed.",
                     "Raise the DAC peak level, then measure again."),
    "timing-coarse": _r("inconclusive", "timing too coarse", "The timing is not accurate enough to detect a one-sample loss.",
                        "Because of noise or an unstable DAC clock, the loss of one sample could not be detected.",
                        "Raise the DAC peak level or choose a longer sweep, then measure again."),
    "timing-step": _r("failed", "loss or clock shift", "Samples were lost in a silence, or the clock shifted.",
                      "The signal after a silence arrived early or late. Samples were lost or repeated, or the DAC's clock shifted.",
                      "Measure again. If it happens again, check what plays the file, and check the DAC's clock."),
    "ends-early": _r("inconclusive", "filter or mute", "One sweep can't tell a filter from a mute.",
                     "The response ends below the sweep's highest frequency. With one sweep, a filter and a mute look the same.",
                     "Set Sweep averages to 2 or more, then measure again."),
    "acquisition-lost-here": _r("missing", "parts may be missing", "Part of its recording may be missing, so it is not judged.",
                                "Part of the recording that this check uses may be missing.",
                                "Run the measurement again. Closing other programs may help."),
    "pop-blocks-lost": _r("inconclusive", "parts missing", "Part of the recording is missing or may be missing.",
                          "Any pop in a missing part was missed.", "Run the measurement again. Closing other programs may help."),
    "pop-blocks-maybe": _r("inconclusive", "parts may be missing", "Part of the recording is missing or may be missing.",
                           "Any pop in a missing part was missed.", "Run the measurement again. Closing other programs may help."),
    "not-stopped": _r("inconclusive", "not stopped", "The recording is complete, but the stream could not be stopped.",
                      "The recording is complete, but the analyzer's stream could not be stopped after it.",
                      "If the next run fails, unplug the analyzer, plug it back in and connect again."),
    "no-pop": _r("inconclusive", "nothing stood out", "Nothing stood out of the noise while it listened.",
                 "Nothing stood out of the noise while it listened.",
                 "Switch the device while it listens; a small pop may need a more sensitive range."),
    "listen-stopped": _r("inconclusive", "stopped early", "Stopped before the time set; what was read is saved.",
                         "Stopped before the time set: what was read is saved.", "Run it again for the whole of it."),
    "no-tone": _r("failed", "no steady tone", "No steady tone near the test tone was heard.",
                  "No steady tone near the test tone was heard on either input.",
                  "Check the leads and that the test tone plays, then measure again."),
    "tone-stretch": _r("noted", "only a stretch read", "The tone was there for part of the recording only."),
    "other-tone": _r("inconclusive", "the other test tone?", "The tone heard looks like the other test tone.",
                     "The tone heard is near the other test tone, not the one chosen.", "Set Carrier frequency to the one played, then measure again."),
    "speed-far-off": _r("inconclusive", "speed far off", "The tone is more than 5 % from the test tone.",
                        "The tone is more than 5 % from the test tone: the speed is far off, or the tone is another.",
                        "Set Carrier frequency to the tone played, then measure again."),
    "flutter-played": _r("noted", "a check played", "The analyzer added a flutter of its own, as a check."),
    "played-moved": _r("inconclusive", "played elsewhere", "A frequency played more than 1 % from the one asked.",
                       "A frequency played more than 1 % from the one asked.",
                       "Type a frequency the check's words say plays as typed."),
    "no-tone-signal": _r("noted", "no tone in it", "No tone in this signal: THD, THD+N and SNR don't apply."),
    "not-one-tone": _r("noted", "not one steady tone", "Not one steady tone: THD, THD+N and SNR don't apply."),
    "little-back": _r("inconclusive", "little came back", "Little of the noise played came back on this input.",
                      "Little of what was played came back: the level is mostly the input's own.",
                      "Check the lead to that input and that the device is on."),
    "recovery-unread": _r("inconclusive", "recovery not read", "The recovery after the burst could not be read.",
                          "The block must hold two burst periods, and the burst must come back.",
                          "Choose a shorter burst period or a longer block, then measure again."),
    "recovery-unsettled": _r("inconclusive", "not settled in time", "The device had not settled before the next burst.",
                             "Not settled before the next burst: recovery, release and compression read short.",
                             "Lengthen the period between bursts."),
    "ansi-step": _r("noted", "another step", "The criteria of ANSI S3.22 applied to another step than its own."),
    "gain-fell": _r("inconclusive", "gain fell first", "The gain fell before the distortion reached the target.",
                    "The gain fell before the distortion reached the target: the maximum is at most the figure.",
                    "Set a lower target, where the gain holds, then measure again."),
    "thd-floor": _r("inconclusive", "THD's floor too high", "THD's floor lay over the target.",
                    "THD's floor lay over the target, so where THD passed it isn't known.",
                    "Choose THD+N under Target metric, then measure again."),
    "thd-near-floor": _r("inconclusive", "THD near its floor", "THD read over the target near its own floor.",
                         "THD read over the target near its floor, so where it passed the target isn't known.",
                         "Choose THD+N under Target metric, then measure again."),
    "output-collapsed": _r("inconclusive", "output collapsed", "The output fell as the level rose.",
                           "The output fell as the level rose: the maximum is more than the last clean output.",
                           "Set At most below where the output fell, then measure again."),
    "input-range-short": _r("inconclusive", "input range reached", "The analyzer's input clipped before the target.",
                            "The analyzer's input clipped before the target: the maximum is more than the figure.",
                            "Choose a higher Input range, then measure again."),
    "target-not-reached": _r("inconclusive", "target not reached", "The search stopped before the distortion reached the target.",
                             "The search stopped before the distortion reached the target: the maximum is more than the figure.",
                             "Raise what stopped it, as the check names it, then measure again."),
    "no-signal-search": _r("inconclusive", "no signal", "No signal at any level tried.", "No signal at any level tried on this input.",
                           "Check the lead to that input, then measure again."),
    "freq-left-out": _r("inconclusive", "frequencies left out", "Frequencies whose harmonics lie past the reading's reach.",
                        "Frequencies whose second harmonic lies past the reading's reach were left out.",
                        "A higher sample rate with a wider band reaches them."),
    "third-out-of-reach": _r("inconclusive", "third harmonic unseen", "The third harmonic lies past the reading's reach.",
                             "The third harmonic lies past the reading's reach: symmetrical clipping can't be seen there.",
                             "A higher sample rate with a wider band reaches it."),
    "judged-by-thdn": _r("inconclusive", "judged by THD+N", "THD could not be resolved, so THD+N judged the search.",
                         "THD could not be resolved there, so THD+N judged the search.",
                         "Read THD+N's figure there, or leave out the lowest frequencies."),
    "held-fell": _r("inconclusive", "fell when held", "Held longer, the output fell.",
                    "Held longer, the output fell: the maximum found is a short-term figure.", "Raise Dwell time to rate it."),
    "held-metric": _r("inconclusive", "distortion rose held", "Held longer, the distortion rose over the target.",
                      "Held longer, the distortion rose over the target: the held maximum is lower.", "Raise Dwell time to rate it."),
    "held-ok": _r("noted", "held", "Held longer, the output stayed within the allowance."),
    "short-term": _r("noted", "short-term", "Each level played under a second, one block of it read."),
    "held-each": _r("noted", "held first", "Each level was held before it was read."),
})
