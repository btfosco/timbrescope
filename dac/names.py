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
    "thdn": "THD+N", "thdnRemovedBins": "THD+N, brick-wall notch", "thdnNarrow": "THD+N, narrow notch",
    "thdnClose": "Close to the tone", "thdnWide": "THD+N, wide band", "thdnUp": "THD+N one range up",
    "thdnAgain": "THD+N read again", "thdn22k4": "THD+N to 22.4 kHz", "thdnReach": "THD+N to the analyzer's reach",
    "thdnFull": "THD+N, the whole band", "dynamicRange": "Dynamic range", "dynamicRangeRemovedBins": "Dynamic range, brick-wall notch",
    "dynamicRangeNoNotch": "Dynamic range, no notch", "dynamicRangeUnweighted": "Dynamic range, unweighted",
    "drA": "Dynamic range, A-weighted", "drUnweighted": "Dynamic range, unweighted", "dr468Qp": "Dynamic range, ITU-R 468 quasi-peak",
    "gainMatching": "Channel match", "polarityBurst": "Polarity, burst", "polarityTwoTone": "Polarity, two tones",
    "sinad": "SINAD", "snr": "SNR", "enob": "ENOB", "sfdr": "SFDR", "excessNoise": "Excess noise",
    "floor": "Noise floor", "floorDensity": "Noise density", "foldCandidates": "Folded harmonics",
    "crosstalkFull": "Crosstalk, the whole band", "fullScaleV": "Full-scale output", "smallestSlipNs": "Smallest slip seen",
    "repeatSpread": "Spread over the repeats", "repeatSd": "Standard deviation over the repeats", "repeatMean": "Mean of the repeats",
}
for _h in range(2, 11):
    READINGS[f"h{_h}"] = f"H{_h}"
# a check's own readings with no plain name of their own above ("k1Noise", "k1IdleNoise")
CHECK_READINGS = {"noise": "Residual's level", "idleNoise": "Idle channel noise"}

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
# the run's own checks, by the id they are kept under, and the family each is a member of (a slip in the stream is
# continuity's own evidence: one check, never two rows)
# the reason each of the run's own checks stands for, where a run kept before reasons were recorded holds its id alone
RUN_REASONS = {"stream.slip": "slip", "stream.glitch": "glitch", "procedure.failed": "procedure-failed",
               "dac.mute": "mute-suspected", "clock.gate": "gated", "not.built": "not-built",
               "part.unreadable": "part-unreadable", "part.left": "left-out"}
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
RUN_CHECKS = {"stream.slip": "continuity", "stream.glitch": "continuity", "procedure.failed": "procedure",
              "reading.limited": "limited", "dac.mute": "mute", "clock.gate": "gate", "not.built": "notbuilt",
              "part.unreadable": "parts", "part.left": "parts"}
# each family: its plain name, its hover line (what the check does, at most HOVER_MAX words) and the scope its producer
# makes it at: the whole run, a tone (one check per part played), a channel. Each name and line is written from what
# the producer compares (the function named beside it), never from its code; INFO says it in two or three sentences
FAMILIES = {
    # dac.meas.checks.k1_analyzer
    "own": ("Analyzer's share of each reading", "Is each reading 9.5 dB or more clear of the analyzer's own?", "run"),
    # dac.meas.checks.k2_ranges (_k2_part)
    "ranges": ("Same harmonics on two input ranges", "Harmonics read again on the analyzer's next input range should match.",
               "tone"),
    # dac.meas.checks.k3_lowpass
    "lowpass": ("Same readings through a low-pass", "Readings with and without a low-pass filter should agree.", "run"),
    # dac.meas.checks.k4_known
    "known": ("Known distortion read back", "A harmonic added on purpose should read back at its sent level.",
              "channel"),
    # dac.meas.checks.k5_chain
    "methods": ("Figures by a second method", "THD+N and noise worked out again by time-domain filters.", "tone"),
    # dac.meas.checks.k5_split
    "split": ("Tones plus noise equal the total", "Fitted tones plus leftover noise should match the raw capture's power.",
              "tone"),
    # dac.meas.checks.k8_averages
    "averages": ("Harmonics locked to the tone", "Power and synchronous averages should agree on each harmonic.", "tone"),
    # dac.clock.turnback.k5_methods (_part_result)
    "clock": ("Harmonics without resampling", "Harmonics read on the analyzer's own clock should match the reported ones.",
              "tone"),
    # dac.pathcheck.readback
    "readback": ("Device reports the format sent", "The device says it runs at the rate, depth and volume sent.",
                 "run"),
    # dac.pathcheck._ratecheck_read
    "rate": ("DAC runs at the rate sent", "A tone's image near half the rate shows the rate played.", "run"),
    # dac.pathcheck._level
    "level": ("Full-scale output as expected", "Full-scale output against the maker's figure and earlier runs.", "run"),
    # dac.pathcheck.wordlength_toggle
    "wordlength": ("Bits in use, by toggling", "Each low bit toggled in turn should still move the output.", "run"),
    # dac.pathcheck._sublsb_ch
    "sublsb": ("Tone smaller than one bit", "A tone below the last 16-bit step should come through clean.", "run"),
    # dac.pathcheck._dither_way_ch
    "dither": ("How the path shortens words", "Low-level tones show whether the path dithers, rounds or truncates.",
               "run"),
    # dac.pathcheck._continuity_long, and the run's stream.slip and stream.glitch (app.dacanalyse)
    "continuity": ("No dropouts", "No samples lost, repeated or spliced anywhere in the stream.", "run"),
    # dac.pathcheck._channels
    "channels": ("Left and right not swapped", "A tone on one channel should arrive on its own input only.", "run"),
    # dac.pathcheck._dop
    "dop": ("DSD arrives whole (DoP)", "The decoded DSD tone at its level, with the stream's own noise.", "run"),
    # dac.pathcheck._deemphasis
    "deemphasis": ("No de-emphasis applied", "The response stays flat where CD de-emphasis would cut treble.", "run"),
    # (dac.model.PATH_CHECKS names it; no producer makes it in this version)
    "bitforbit": ("Codes pass unchanged", "The codes sent should reach the DAC unchanged.", "run"),
    # dac.meas.lowlevel (the staircase check)
    "staircase": ("Smallest steps rise in order", "Each one-step rise of a slow staircase should raise the output.",
                  "run"),
    # dac.dsd.checks (the profile's checks)
    "dsdprofile": ("DSD modulator behaves", "Checks on the DSD modulator that made the test signals.", "run"),
    # app.dacanalyse (procedure.failed)
    "procedure": ("Every measurement ran", "Each step of the analysis ran to its end without error.", "run"),
    # app.dacanalyse._checks (reading.limited)
    "limited": ("Readings close to a limit", "Readings less than 9.5 dB clear of what limits them.", "run"),
    # app.dacanalyse._checks (dac.mute)
    "mute": ("DAC mutes on silence?", "Digital silence reads quieter than the DAC's own noise.", "run"),
    # app.dacanalyse._checks (clock.gate)
    "gate": ("Readings held for clock timing", "Readings shown as dashes because the DAC's clock was not timed.",
             "run"),
    # app.dacanalyse._checks (not.built)
    "notbuilt": ("Readings not made yet", "Readings this version of the program does not make yet.", "run"),
    # app.dacanalyse (part.unreadable, part.left)
    "parts": ("Every test signal analysed", "Each signal played was heard, matched and analysed.", "run"),
}
# what each check compares, what each result means and what to do, two or three sentences (behind its (i))
INFO = {
    "own": "Each reading (THD+N, the residual, every harmonic, dynamic range, idle noise) is set beside the analyzer's own "
           "figure for the same input range and sample rate, from its saved characterisation: its noise with the inputs "
           "shorted and its harmonics in loopback. A reading 9.5 dB or more clear of it is verified (AES17's three-times "
           "rule); closer, it is limited by the analyzer, an upper bound or a range; with no figure to set it beside, it "
           "is not judged. Where readings are not judged, characterise the analyzer for these inputs and levels on the "
           "Analyzer page, then measure again.",
    "ranges": "Each tone is read on its analyzer input range and again one range up, where the analyzer's own distortion "
              "differs, and each harmonic is compared between the two as a vector; a difference counts only when it "
              "stands 9.5 dB or more over its own noise. Confirmed: every harmonic seen stands 9.5 dB clear of both the "
              "difference and the analyzer's loopback figure, so the analyzer is not making it. Under the noise: no "
              "harmonic rose far enough to compare, which is normal for a clean DAC.",
    "lowpass": "The same measurement is made with and without a passive low-pass filter between the DAC and the "
               "analyzer, and the filter's own response is taken off the readings made through it. Confirmed when "
               "every pair agrees within 0.5 dB: nothing above the audio band upsets the analyzer's input. Failed: "
               "energy above the band reaches the reading, or the filter is not as described.",
    "known": "A tone is played with a harmonic of known level added, its phase stepped through a full turn; a circle "
             "fitted to the readings gives the added harmonic (its radius) and the DAC's and analyzer's own (its "
             "centre). Confirmed when the radius, and the extra tone that is no harmonic, read within 0.5 dB of what "
             "was sent. Failed: distortion readings are off by about the difference shown.",
    "methods": "THD+N, the noise under the −60 dB tone, dynamic range and idle noise are worked out a second time by a "
               "chain of time-domain filters (band limit, notch, weighting, RMS) that shares no code with the FFT band "
               "sums that give the reported figure. Confirmed when the two agree within 0.1 dB. Failed: the reported "
               "figure is in doubt; measure again, and keep the run if it repeats.",
    "split": "Each tone is read by fitting its lines (the tone and its harmonics) and taking what is left as noise. Here "
             "the power of those lines plus what is left is held against the raw capture's own power, a Hann average "
             "made before any resampling, over the whole band and away from the tone. Confirmed within 0.1 dB; a "
             "difference means power was lost or added, and THD+N, SINAD, SNR and ENOB are in doubt.",
    "averages": "Each harmonic is read from a power average, which keeps everything, and from an average over the "
                "signal's periods, which keeps only what is locked to the tone. Where both show a line they must agree "
                "within 1 dB; a line only the power average shows is hum, an idle tone or the analyzer's, not the "
                "DAC's harmonic, and fails. Under the noise: no harmonic rose above the noise in either average.",
    "clock": "The reported harmonics come from resampling the capture onto the DAC's clock. Here they are read a second "
             "way, on the analyzer's own clock, each block turned back by its own fundamental's phase; every harmonic "
             "20 dB or more over the noise must agree within 0.5 dB. Under the noise: no harmonic stood high enough to "
             "compare; no lines to compare: the signal was read by averaging its periods.",
    "readback": "Where the route allows, the device is asked what it is doing while the stream runs: its sample rate, "
                "an integer format wide enough, volume at unity and unmuted, sole use, the transport. Confirmed when "
                "every condition holds; failed names the one that does not. Test files have no read-back, so it is not "
                "checked there.",
    "rate": "A tone 50 Hz under half the sample rate is played: a DAC running at the rate sent puts its image 100 Hz "
            "above it, and a path that resamples puts it elsewhere. Confirmed when the image is where the rate sent "
            "puts it; failed when something in the path changed the rate.",
    "level": "Each channel's full-scale output is held against the maker's figure (within 1 dB) and against the same "
             "DAC's earlier runs (within 0.05 dB). Failed: a volume, balance or gain setting changed, or the DAC did, "
             "and every level given re full scale moves with it; check the DAC's settings, then measure again.",
    "wordlength": "Tones made by toggling one bit at a time, from bit 12 down, are played; each bit in use moves the "
                  "tone by 3 to 9 dB from the bit before. The bits shown in use are the path's word length: fewer than "
                  "were sent means the path shortens the words.",
    "sublsb": "A tone at −110 dBFS, smaller than the last step of a 16-bit word, is played. A path that keeps the full "
              "word passes it at its level with no harmonics; one that rounds or truncates to a shorter word loses it, "
              "squares it or distorts it, and fails. A clean tone is never confirmed on its own: a path that dithers "
              "to a shorter word passes it too.",
    "dither": "Low-level tones, with and without an offset, and the −110 dBFS tone are read against a table of what each "
              "way of shortening a word (dither, rounding, flooring, truncating) does to them. Confirmed names the rule "
              "the path follows; failed is a rule that damages low-level signal; under the noise it cannot say.",
    "continuity": "Every record of the run is searched for a break in the stream: the stream's own underrun and "
                  "overload flags, a block unlike the blocks round it, a period unlike its neighbours, a splice found "
                  "in the samples, and the pilot tones round each record. Failed: samples were lost, repeated or "
                  "spliced, and readings from that record are withheld or flagged; measure again, and if it fails at "
                  "the same tone again, look at the source that played it and its cable. Inconclusive: a record could not "
                  "show a slip as small as one sample.",
    "channels": "A quiet tone is played on the left only, then on the right only. Confirmed when each arrives on its "
                "own input and stands 20 dB over the other; failed when it arrives on the other input (swapped) or on "
                "both (mixed).",
    "dop": "A DSD tone is sent as DoP and the decoded tone is read: it must come out at its expected level, with the "
           "noise and THD+N of the stream as sent. Confirmed when both hold; a hiss means the DAC did not lock to the "
           "DoP markers. Without the full-scale output it cannot check the level.",
    "deemphasis": "The response is read where CD de-emphasis (50/15 µs) would cut it by 0.3 dB or more. Confirmed when it "
                  "stays flat there; failed when it follows the de-emphasis curve: something in the path applies it.",
    "bitforbit": "It would compare the codes sent with those the DAC receives. This version does not make this check, so "
                 "no run shows it.",
    "staircase": "A slow staircase of the smallest steps (one LSB at a time) is played and each step's level read. "
                 "Confirmed when every step rises; failed when one falls (the DAC is not monotonic there); "
                 "inconclusive when a rise is within the scatter of the reading.",
    "dsdprofile": "The DSD modulator that made the test signals is checked on its own: no repeating patterns, idle "
                  "tones where theory puts them, harmonics falling with level, noise against level, no overloads. "
                  "Failed: that profile is not fit to test a DAC with; choose another.",
    "procedure": "Each step of the analysis runs on its own; one that stops with an error leaves its readings as "
                 "dashes with the error beside them, and the rest of the run stands. Failed names the step: measure "
                 "again, and keep the run if it repeats.",
    "limited": "Each reading whose standing is limited by the analyzer or by the test signal is listed here: it is less "
               "than 9.5 dB clear of what limits it, so part of the reading is the analyzer's or the signal's. It is "
               "not a fault of the DAC; a quieter analyzer range, a characterisation nearer this level or a cleaner "
               "signal reads further.",
    "mute": "Digital silence is held against the noise under the −60 dBFS tone, with the test signal's own dither taken "
            "out. If silence reads quieter, the DAC may mute on all-zero codes, and its idle-noise reading flatters it.",
    "gate": "A reading that needs the DAC's clock timed is shown as a dash when the clock could not be timed well "
            "enough on that record. A longer reading, or a stronger tone, lets the clock be timed.",
    "notbuilt": "Some readings of this measurement are not made by this version of the program. They are shown as "
                "dashes and named here; nothing else of the run depends on them.",
    "parts": "Every signal played must be heard, match what was sent and be analysed. A signal never heard is left out "
             "of the run; one whose recording does not match, or that could not be analysed, is named. Measure again "
             "to read the missing signals.",
}
# the name each check had before this version, so the help's search finds it by either
FORMERLY = {
    "own": "Analyzer's own margin", "ranges": "Range consistency", "lowpass": "With and without the low-pass",
    "known": "Known distortion", "methods": "Two methods agree", "split": "Lines and noise add up",
    "averages": "Two averages agree", "clock": "Two clock methods agree", "readback": "What the device plays",
    "rate": "Sample rate", "level": "Level", "wordlength": "Word length", "sublsb": "Below the last bit",
    "dither": "Word length, by dither", "continuity": "Continuity", "channels": "Left and right", "dop": "DSD over PCM",
    "deemphasis": "De-emphasis", "bitforbit": "Bit for bit", "staircase": "Staircase rises", "dsdprofile": "DSD profile",
    "procedure": "Each procedure ran", "limited": "Readings at a limit", "mute": "Silence played",
    "gate": "The clock's gate", "notbuilt": "Not built yet", "parts": "Every part read",
    "clipped": "Input headroom", "thdthdn": "THD against THD+N", "window": "Window", "settled": "Tone settled",
    "notch": "Notch", "leakage": "Leakage", "apart": "Harmonics apart", "range": "Range settled", "tone": "A tone to read",
    "bin": "Tone on a bin", "connected": "What is connected", "gain": "Gain", "heard": "Each input hears",
    "ratings": "Parts' ratings", "band": "The band read", "oob": "Above the band", "inpeak": "Input peak",
}
# the analogue after-run checks, by their id: the family each is a member of, its plain name and its hover line
# (app.engine, the function that writes each id)
_CLIPPED = ("clipped", "Input not clipped", "The analyzer's input range held the signal without clipping.")
_THDTHDN = ("thdthdn", "THD read beyond THD+N's band", "THD counts harmonics past the band THD+N stops at.")
_WINDOW = ("window", "Window used for distortion", "Which window the distortion readings were taken through.")
_SETTLED = ("settled", "Tone steady", "The tone stays put within each block, through THD+N's notch.")
_NOTCH = ("notch", "THD+N's notch as stated", "THD+N's notch width and shape, against AES17's.")
_LEAK = ("leakage", "Window leakage under the noise", "The tone's leakage through the window stays under the noise.")
_APART = ("apart", "Harmonics resolved", "Each harmonic read apart from the tone and the others.")
_RANGE = ("range", "Input range settled", "The tone settled after the analyzer's attenuator changed range.")
_TONE = ("tone", "Tone found", "A tone stands clear of the noise to read against.")
_BIN = ("bin", "Tone on an FFT bin", "Whether the tone sits on an FFT bin, as asked.")
_CONNECTED = ("connected", "Matches what is connected", "The gain and delay match what the Project page says.")
_GAIN = ("gain", "Device gain", "The device's gain at the tone, as read.")
_HEARD = ("heard", "Signal on each input", "Each input hears the tone played to it.")
_RATINGS = ("ratings", "Within the parts' ratings", "The output stays within the ratings of the parts named.")
_STEP = ("step", "Recipe step", "How this run was taken within its recipe.")
_MAINS = ("mains", "Clear of mains hum", "The tone and its harmonics stay off the mains frequency.")
_BAND = ("band", "Band reached", "The band asked for is the band read at this rate.")
_OOB = ("oob", "Nothing strong above the band", "No tone or noise far above the audio band at the input.")
_INPEAK = ("inpeak", "Input within its peak", "Each input stays under the peak this program allows.")
ANALOGUE = {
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
    "band.reach": _BAND, "input.out_of_band": _OOB, "input.peak": _INPEAK,       # engine.band_check, input checks
}
# an analogue check made before checks carried an id (an older run): one row of its own, its words kept
ANALOGUE_UNNAMED = ("note", "After-run note", "Something the run noticed after it ended, in its own words.")
INFO.update({
    "clipped": "The analyzer's input is watched for clipping on every block read. Failed: the input clipped, so the "
               "level, THD, THD+N and SNR are not the device's; choose a higher input range and measure again. Noted: "
               "a peak the first look missed clipped it, and the reading was taken again on a higher range.",
    "thdthdn": "THD counts each harmonic up to the order set wherever it falls, while THD+N stops at the top of its band, "
               "so THD can read above THD+N. Harmonics counted: All in band keeps both to the same band.",
    "window": "When the window chosen leaks too much for a distortion reading, THD, the harmonics, THD+N and SNR are taken "
              "through Hann from the same blocks instead; the spectrum keeps the window chosen. This only notes it.",
    "settled": "The tone's frequency is watched within each block: one that wanders (wow, drift, modulation) spreads its "
               "harmonics past their lobes, or its skirt past THD+N's notch. Inconclusive: part of THD or THD+N may be "
               "the tone's own spread; a steadier source or a smaller FFT reads it better.",
    "notch": "THD+N's notch is said as applied: widened where the tone needs it, or departing from the Q AES17 allows. "
             "Noted: THD+N and SNR leave out what lies within the notch, and a departure is named on the THD+N card.",
    "leakage": "The tone's leakage through the window is modelled and taken off before THD+N and SNR are read. "
               "Inconclusive: that leakage comes within 10 dB of what is read, so those figures are only as good as "
               "the model; a window with lower side lobes or a tone on a bin reads them better.",
    "apart": "Each harmonic must be read apart from the tone's skirt and from its neighbours. Inconclusive: the tone is "
             "too few FFT bins up, or spread too wide, for its harmonics to be told apart; a larger or smaller FFT, as "
             "the row says, reads them.",
    "range": "After the analyzer leaves its +42 dBV range, its attenuator takes time to release. Confirmed when the tone "
             "settled within the time allowed; inconclusive when it had not, and a longer wait after a range change is "
             "safer.",
    "tone": "A tone must stand clear of the noise in the band for THD, THD+N and SNR to be read against it. "
            "Inconclusive: no tone was found (or none near the frequency typed); check the signal, its level and the "
            "frequency.",
    "bin": "Synchronous averaging and some windows need the tone exactly on an FFT bin. Noted: the tone was moved onto "
           "a bin; inconclusive: synchronous averaging was asked with the tone off a bin, so the blocks were "
           "power-averaged instead.",
    "connected": "After each run the gain (and, where read, the delay) is held against what the Project page says is "
                 "connected: a loopback reads the wiring's own gain and the analyzer's own delay. Inconclusive: they "
                 "disagree; look at What's connected on the Project page, then at the cables.",
    "gain": "The device's gain at the tone, as this run read it, said beside the readings. It notes the figure and "
            "claims nothing either way.",
    "heard": "Each input played to must hear its tone. Failed: an input read no signal, so its readings are left out; "
             "check its cable, then measure again.",
    "ratings": "The output reached is held against the ratings of the parts named on the Project page (a load, a "
               "transformer). Failed: it went past one; let the part cool, lower the level or fit a part rated for it. "
               "Inconclusive: the input clipped, so the level reached is not known.",
    "step": "A recipe's step can hold the level to a ceiling, refer a reading to another round or add its own note. "
            "Noted: the readings are as the step took them, said here.",
    "mains": "THD+N's notch weights anything at the tone's frequency down, so a tone on or near the mains reads its hum "
             "low, and a harmonic on the mains reads hum as distortion. Inconclusive: move the tone clear of the "
             "mains, or set Mains to the frequency found.",
    "band": "At a given sample rate the analyzer sees only so high. Inconclusive: the band asked for reaches past it, "
            "so it was read to the highest frequency it reaches; a higher rate reaches it.",
    "oob": "The input is searched above the audio band for a tone or broad energy that is not a harmonic of the signal. "
           "Inconclusive: something strong is there; the device may be oscillating, or a switching supply or a "
           "transmitter is getting in.",
    "inpeak": "Each input's peak is held under the limit this program sets below the analyzer's rating. Failed: an "
              "input read more; lower the level, or put a divider before the input.",
    "note": "An older run kept its after-run notes without saying which check made them. Its words are shown as they "
            "were kept.",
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


def check_topics() -> Dict[str, Dict[str, Any]]:
    """Every check's help topic, as app/ui/help.json holds them (a test holds the two the same): its name, its
    paragraph, and the name it had before, so the Guide's search finds it by either."""
    names = {fam: v[0] for fam, v in FAMILIES.items()}
    names.update({fam: name for fam, name, _ in list(ANALOGUE.values()) + [ANALOGUE_UNNAMED]})
    out = {}
    for fam, name in names.items():
        paras = [INFO[fam]]
        if FORMERLY.get(fam) and FORMERLY[fam] != name:
            paras.append(f"Earlier versions called this check “{FORMERLY[fam]}”.")
        out[topic(fam)] = {"title": name, "paras": paras}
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
    return _text.minus(f"{v:g}") + " " + unit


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
        c.evidence = {"family": fam, "name": plain, "part": part,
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


def evidence_table(fam: Optional[str], f: Dict[str, Any]) -> Dict[str, Any]:
    """A check's evidence as the window tables it: {head, rows, numeric (the columns that hold figures)}."""
    f = f if isinstance(f, dict) else {}
    ch = f.get("channels") if isinstance(f.get("channels"), dict) else {}
    if fam == "level":
        return {"head": ["Channel", "Full-scale output, this run", "Earlier run", "Difference", "Within tolerance"],
                "numeric": [1, 2, 3],
                "rows": [[c, _fixed(x.get("nowL2V") or x.get("l2V"), "V", 3),
                          _fixed(x.get("earlierV"), "V", 3) if x.get("earlierV") else _text.DASH,
                          _fixed(x.get("earlierDb"), "dB", 2, signed=True),
                          "yes" if x.get("earlierOk") else "no" if x.get("earlierOk") is False else _text.DASH]
                         for c, x in sorted(ch.items())]}
    if fam == "methods":
        return {"head": ["Channel", "Time-domain filters", "FFT band sums (reported)", "Difference"], "numeric": [1, 2, 3],
                "rows": [[c, _fixed(x.get("chain")), _fixed(x.get("bands")), _fixed(x.get("diff"), dp=3, signed=True)]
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
        return {"head": ["Harmonics flagged as not locked to the tone"], "numeric": [0], "rows": [[str(n)]]}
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


def reading_name(key: str) -> str:
    """A reading's plain name by its key's codes: its first code's name, a part as its level never named ("k1Thdn:t0"
    reads "THD+N"); a key the registry doesn't know: "a reading of this run"."""
    code = str(key).split(":")[0]
    if code in READINGS:
        return READINGS[code]
    m = re.fullmatch(r"repeat:(\w+):(\d+)", str(key))            # one of the repeats, by what it read and its place
    if m:
        return f"{reading_name(m.group(1))}, reading {int(m.group(2)) + 1}"
    m = re.fullmatch(r"k\d+([A-Z]\w*)", code)
    if m:
        inner = m.group(1)[0].lower() + m.group(1)[1:]
        return READINGS.get(inner, CHECK_READINGS.get(inner, READINGS.get(inner.lower(), "a reading of this run")))
    return "a reading of this run"


# -- what a check's result says to a person: its label, and for each reason why, and what to do where that is true -----
# A check's word is one of the producer's four; what the window says of it is one of these labels, chosen from the word
# and the reason the producer recorded beside it (the mark beside the word: never a colour alone).
LABELS = {
    "confirmed": ("✓", "confirmed"), "failed": ("✗", "failed"),
    "missing": ("○", "not checked"), "unusable": ("○", "not checked"),
    "inconclusive": ("?", "inconclusive"), "limited": ("◐", "limited by the analyzer"),
    "signal": ("◐", "limited by the test signal"),
    "noted": ("i", "noted"), "unrecorded": ("◇", "reason not recorded"), "none": ("–", "does not apply"),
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
    "few-phases": _r("missing", "too few phases", "Fewer than three phase steps of the added harmonic were read.",
                     "A circle needs three phases or more of the known harmonic."),
    "no-sent-level": _r("missing", "level sent unknown", "The level the added harmonic was sent at is not known.",
                        "The level the harmonic was sent at is not known."),
    "no-reference": _r("missing", "no maker's figure", "The maker's full-scale output was not given.", "",
                       "Give the maker's full-scale output on the DAC page."),
    "no-l2-now": _r("missing", "no level this run", "This run has no full-scale output to hold against earlier runs.",
                    "This run gives no L2 at L1 to hold against the earlier run's."),
    "no-tone-sent": _r("missing", "no tone sent", "No tone was sent on this channel.", "No tone was sent on this channel."),
    "averaged": _r("missing", "no lines to compare", "Read by averaging its periods, so it has no lines to compare.",
                   "The signal was read by averaging its periods, not as lines."),
    "untimed": _r("missing", "nothing could time it", "No tone, pilot or repeating period in this record to time.",
                  "Nothing in the records could show a slip."),
    "left-out": _r("missing", "never heard", "A signal played was never heard, so it was left out.",
                   "A part was left out of the run: it was never heard."),
    "not-measured": _r("missing", "not measured", "Nothing was measured for this check in this run.",
                       "Nothing was measured for this check."),
    "not-built": _r("missing", "not in this version", "This version does not make these readings yet.",
                    "This version does not make these readings yet."),
    "off-bin": _r("missing", "tone off an FFT bin", "Synchronous averaging needs the tone on an FFT bin.",
                  "Synchronous averaging needs the tone on an FFT bin.", "Turn Round to the FFT on."),
    "l1-moved": _r("missing", "maximum level moved", "The maximum usable level differs from the earlier run's.",
                   "L1 differs from the earlier run's, and no gain at a linear drive was given."),
    "channel-unseen": _r("missing", "channel not seen", "A channel did not stand clear of the noise.",
                         "A channel was not seen over the noise."),
    # not checked: the recording was unusable
    "overloaded": _r("unusable", "input overloaded", "The analyzer's input was overloaded during this capture.",
                     "The analyzer's input was overloaded on this capture."),
    "not-on-grid": _r("unusable", "clock not found", "The DAC's clock could not be timed; this record went unread.",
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
                    "The capture is shorter than one block.", "Use longer readings (Each reading lasts, on the DAC page)."),
    "few-periods": _r("unusable", "too few periods", "The record holds fewer than two periods of the signal.",
                      "The record holds fewer than two of the signal's periods.",
                      "Use longer readings (Each reading lasts, on the DAC page)."),
    "no-circle": _r("unusable", "no circle fitted", "No circle could be fitted through the phases read.",
                    "No circle could be fitted through the phases read."),
    "unreadable": _r("unusable", "capture unreadable", "The capture could not be read for this check.",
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
    "under-noise": _r("inconclusive", "under the noise", "No harmonic rose far enough above the noise to compare.",
                      "No harmonic stood far enough over the noise to compare."),
    "bound": _r("inconclusive", "upper bound only", "The figure is known only as an upper bound.",
                "The figure is known only as a bound."),
    "weak-phase": _r("inconclusive", "a phase step in noise", "A phase step of the added harmonic did not clear the noise.",
                     "A phase step did not stand clear of the noise."),
    "moved": _r("inconclusive", "DAC drifted", "The first range read again differs: the DAC changed between captures.",
                "The range read again differs: the DAC moved between captures."),
    "in-doubt-band": _r("inconclusive", "within repeatability", "The difference is within what repeat readings resolve.",
                        "The difference is within what the repeat can resolve."),
    "one-method-only": _r("inconclusive", "one method only", "A harmonic was found by one method only.",
                          "A harmonic was read by one method only."),
    "pilots-unclear": _r("inconclusive", "pilots could not time", "The pilot tones or the block check could not decide.",
                         "The pilots or the block check could not tell."),
    "partial-records": _r("inconclusive", "not every record", "Not every record could show a slip of one sample.",
                          "Not every record could show a slip of one frame."),
    "coarse-slip": _r("inconclusive", "one-sample slip unseen", "The smallest slip it could see is over one sample.",
                      "The smallest slip it could show is over one frame."),
    "pilots-depart": _r("inconclusive", "pilots out of place", "The pilot tones round a record are not where expected.",
                        "The pilots round a record depart from where they were expected."),
    "set-aside": _r("inconclusive", "not timed by design", "A record this program does not time, played without pilots.",
                    "A record the program does not time, played without pilots."),
    "glitch": _r("inconclusive", "glitch, no slip", "A block was lost or zeroed, with no slip in the stream.",
                 "The block check flagged a glitch with no slip in the stream."),
    "mute-suspected": _r("inconclusive", "may mute on silence", "Digital silence reads quieter than the DAC's own noise.",
                         "The DAC may mute on silence."),
    "gated": _r("inconclusive", "held for clock timing", "Readings the clock could not time are shown as dashes.",
                "The clock's gate held back readings it could not time."),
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
                      "Set Mains to the frequency found, then run again."),
    "band-reach": _r("inconclusive", "band cut short", "The band asked for is wider than this sample rate reaches.",
                     "The band asked for is wider than this sample rate reaches."),
    "out-of-band": _r("inconclusive", "energy above the band", "Strong energy above the audio band reaches the input.",
                      "Strong energy above the audio band reaches the input."),
    "device-in-loop": _r("inconclusive", "device in the loop?", "Nothing is said to be connected, yet the gain reads a device.",
                         "Nothing is said to be connected, but the gain reads like a device."),
    "device-missing": _r("inconclusive", "device missing?", "A device is named, but this reads like a bare loopback.",
                         "A device is named, but this reads like a bare loopback."),
    # limited by the analyzer or the signal
    "analyzer-limited": _r("limited", "near the analyzer's own", "Within 9.5 dB of what the analyzer itself may add.",
                           "Within 9.5 dB of what the analyzer itself may add."),
    "signal-limited": _r("signal", "near the test signal's", "Less than 9.5 dB clear of the test signal's own figure.",
                         "Less than 9.5 dB clear of the test signal's own figure."),
    "near-analyzer": _r("limited", "within a range", "Near the analyzer's own: the figure lies within a range.",
                        "Near the analyzer's own: the figure lies in a range."),
    # what a failed check records beside its word (its first step: what to look at after is the page's, from the run's
    # own record of what played the signal)
    "slip": _r("failed", "samples lost", "Samples were lost or repeated in the stream.",     # (an earlier run's)
               "A slip in the stream: samples were lost or repeated.", "Measure again."),
    "flagged": _r("failed", "dropout found", "Samples were lost, repeated or spliced in a record.",
                  "Samples were lost, repeated or spliced in a record.", "Measure again."),
    "stream-reported": _r("failed", "underruns reported", "The stream itself reported underruns or overloads.",
                          "The stream reported underruns or overloads.", "Measure again."),
    "disagree": _r("failed", "do not agree", "The two readings differ by more than allowed.",
                   "The two readings differ by more than they may."),
    "power-only": _r("failed", "line not locked", "Part of a harmonic is not locked to the tone.",
                     "The power average shows more than the vector average: part of the line is not locked to the signal."),
    "vector-only": _r("failed", "averages differ", "The synchronous average holds more than the power average.",
                      "The vector average shows more than the power average holds."),
    "level-moved": _r("failed", "level changed", "Full-scale output differs from its maker's figure or earlier runs.",
                      "The level differs from its reference."),
    "channel-gone": _r("failed", "no output", "A channel's output is gone.", "A channel's output is gone."),
    "procedure-failed": _r("failed", "stopped with an error", "A step of the analysis stopped with an error.",
                           "A procedure failed while it ran."),
    "clipped": _r("failed", "input clipped", "The analyzer's input clipped during the reading.",
                  "The analyzer's input clipped.", "Choose a higher input range and measure again."),
    "over-rating": _r("failed", "over a part's rating", "The output went past a part's rating.",
                      "The output went over a part's rating.", "Lower the level."),
    "unheard": _r("failed", "no signal", "An input heard no tone.", "An input heard no tone.",
                  "Check the connection, then measure again."),
    "input-peak": _r("failed", "input peak too high", "An input took more than the peak this program allows.",
                     "An input read more than the peak this program lets it take.",
                     "Lower the level, or put a divider before the inputs."),
    "retaken": _r("noted", "taken again", "A missed peak clipped the input; the reading was retaken.",
                  "A peak the first look missed clipped the input: the reading was taken again."),
}
# the hover line of a label said without a reason of its own
LABEL_TIPS = {"confirmed": "The check found what it should.", "failed": "The check found a fault.",
              "noted": "Noted after the run; it claims nothing either way.",
              "unrecorded": "This run was kept before reasons were recorded.",
              "none": "This check is not made for this tone or record.",
              "several": "Its parts fell short for different reasons; select one for each."}
NOT_RECORDED = "reason not recorded"
SEVERAL = "several"


def _codes(v: Any) -> List[str]:
    """A member's reasons: one code, or a list of them."""
    return [str(x) for x in v] if isinstance(v, (list, tuple)) else [str(v)] if v else []


def describe(family: Optional[str], word: str, reason: Optional[str], reasons: Optional[Dict[str, Any]] = None
             ) -> Dict[str, Any]:
    """What the window says of a check's result: {label, mark, word, cell, tip, why, do, reason}, from the producer's word
    and the reason it recorded beside it; "several" (its members differ) takes the weakest of its members' labels. A
    check kept with no reason (a run kept before reasons were recorded) says "reason not recorded" unless it failed."""
    if word == "confirmed":
        label, r = "confirmed", {"cell": "confirmed", "why": "", "do": "", "tip": LABEL_TIPS["confirmed"]}
    elif word == "noted":
        label, r = "noted", {"cell": "noted", "why": "", "do": "", "tip": LABEL_TIPS["noted"]}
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
    return {"label": label, "mark": mark, "word": said, "cell": r["cell"], "why": r["why"], "do": r["do"],
            "tip": r["tip"], "reason": reason if reason in REASONS or reason == SEVERAL else None}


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
                "first predicts the second", "left-out": "left out of the run"}


def _parts_of(f: Dict[str, Any]) -> Dict[str, Any]:
    """A continuity check's records by name: its map, or an older record's list of them."""
    parts = f.get("parts") if isinstance(f, dict) else None
    if isinstance(parts, list):
        return {str(x.get("name")): x for x in parts if isinstance(x, dict) and x.get("name")}
    return parts if isinstance(parts, dict) else {}


def continuity_rows(f: Dict[str, Any], reasons: Optional[Dict[str, Any]] = None, short: bool = False) -> List[List[Any]]:
    """Continuity's evidence, a row a finding: the records it was found in (a part's own, one range up, read again),
    the channels, the result with its mark, and what was found in the producer's own words. A record is confirmed only
    where the run recorded it among those checked; a run kept before reasons were recorded gives a record its status
    from the lists it kept (not timed, could not show one frame, set aside), else "reason not recorded". What failed
    comes first; records with the same finding are one row."""
    parts = _parts_of(f)
    reasons = reasons or {}
    lists = {code: set(f.get(key) or []) for key, code in (("notTimed", "untimed"), ("notChecked", "coarse-slip"),
                                                         ("setAside", "set-aside"), ("pilotDeparts", "pilots-depart"))}
    checked = set(f.get("checked") or [])
    found: Dict[tuple, List[str]] = {}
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
        if flags:
            row = ("failed", "; ".join(flags))
        elif x.get("doubts"):
            row = ("cannot tell", "; ".join(str(w) for w in x["doubts"]))
        elif pl.get("word") in PILOT_WORDS and pl.get("word") != "confirmed":
            row = ("failed" if pl["word"] == "failed" else "cannot tell", f"the pilots around {label}: {text}")
        elif codes:
            row = ("cannot tell", RECORD_WORDS.get(codes[0]) or REASONS.get(codes[0], {}).get("why", "").rstrip("."))
        elif label in checked or pl.get("word") == "confirmed":
            slip = x.get("smallestSlipS") if not pl else pl.get("smallestSlipS", x.get("smallestSlipS"))
            row = ("confirmed", (f"the pilots around {label}: {text}" if pl.get("word") == "confirmed" else "nothing flagged")
                   + (f"; the smallest slip it could show {_slip_words(slip)}"
                      if not pl and isinstance(slip, (int, float)) and math.isfinite(slip) else ""))
        else:
            row = ("unrecorded", "")
        d = (describe("continuity", row[0], codes[0] if codes else None) if row[0] != "unrecorded"
             else {"mark": LABELS["unrecorded"][0], "word": NOT_RECORDED})
        found.setdefault((ch, f"{d['mark']}\u00a0{d['word']}", row[1]), []).append(str(label))   # (mark and word kept together)
    out = [["; ".join(labels), ch, said, words] for (ch, said, words), labels in found.items()]   # (a name may hold a comma)
    out.sort(key=lambda r: 0 if r[2].startswith(LABELS["failed"][0]) else 1)
    if short:
        # what was found, a few words, its whole finding on demand
        for r in out:
            few = short_finding(r[3])
            r[3] = {"text": few, "more": r[3]} if few != r[3] and len(r[3]) > SHORT_FINDING else few
    return out


# a continuity finding in a few words, by what the producer wrote (dac.pathcheck._continuity_long): the rest on demand
_FINDINGS = (
    (re.compile(r"^the block check flagged a block\b.*"), "a block lost or zeroed"),
    (re.compile(r"^a period departs from the periods beside it (\S+ \S+) into the record.*"), r"a broken period at \1"),
    (re.compile(r"^the predictor finds a splice\b.*"), "a splice in the samples"),
    (re.compile(r"^the pilots show a slip between them\b.*"), "a slip between the pilots"),
    (re.compile(r"^the stream reported (.*)"), r"the stream reported \1"),
    (re.compile(r"^the pilots can't tell\b.*"), "pilots could not be timed"),
    (re.compile(r"^the block check can't tell\b.*"), "block check undecided"),
    (re.compile(r"^the pilots around [^:]+: (.*)"), r"pilots: \1"),
    (re.compile(r"^nothing flagged; the smallest slip it could show (.*)"), r"nothing found; sees slips down to \1"),
    (re.compile(r"^nothing flagged$"), "nothing found"),
    (re.compile(r"^nothing in it could show a slip\b.*"), "nothing could time it"),
    (re.compile(r"^it could not show a slip of one frame\b.*"), "could not see a one-sample slip"),
    (re.compile(r"^not judged for continuity\b.*"), "not timed by design"),
    (re.compile(r"^the pilots round it depart\b.*"), "pilots out of place"),
)


SHORT_FINDING = 60         # a finding this long or shorter says all it has in its few words: nothing more on demand


def short_finding(text: str) -> str:
    """What a continuity record's row found, in a few words each: its clauses mapped one by one, a clause no rule
    knows cut at its first colon."""
    m = re.match(r"^nothing flagged; the smallest slip it could show (.*)$", str(text or ""))
    if m:
        return f"nothing found; sees slips down to {m.group(1)}"
    out = []
    for clause in str(text or "").split("; "):
        c = re.sub(r"\s*\((?:L|R|L, R)\)$", "", clause.strip())
        for rx, put in _FINDINGS:
            if rx.match(c):
                c = rx.sub(put, c)
                break
        else:
            c = c.split(": ")[0]
        if c and c not in out:
            out.append(c)
    return "; ".join(out)


def _slip_words(s: float) -> str:
    return _text.num(s * 1e9, "ns") if s < 1e-6 else _text.num(s * 1e6, "µs") if s < 1e-3 else _text.num(s * 1e3, "ms")


def own_rows(f: Dict[str, Any]) -> List[tuple]:
    """The analyzer's own margin's evidence, a row a figure and channel: (its key, [reading, channel, standing])."""
    st = f.get("standings") if isinstance(f.get("standings"), dict) else {}
    said = f.get("standingWords") if isinstance(f.get("standingWords"), dict) else {}
    return [(k, [reading_name(k.split("|")[0]) + _part_of(k), k.split("|")[1] if "|" in k else "", said.get(k) or v])
            for k, v in st.items()]


def _part_of(key: str) -> str:
    """The part a reading's key names after its code ("k1H3:t1|L": " · t1"), put as its level by the page."""
    bits = key.split("|")[0].split(":")
    return (" · " + bits[1]) if len(bits) > 1 and bits[1] else ""


SHORT_WORDS = 200          # a check's words printed whole up to this long; longer, a run kept before they were short


def said_words(text: str) -> str:
    """A check's stored words as a person reads them: the window's word for the producer's "cannot tell"."""
    return re.sub(r"\b([Cc])annot tell\b", lambda m: ("I" if m.group(1) == "C" else "i") + "nconclusive", str(text or ""))


def check_said(c: Dict[str, Any]) -> tuple:
    """A kept check (its JSON) as the record and the report print it: (its plain name, its label's word and its words,
    the rows of what fell short). Its words whole where short (a run made now); a run kept before, whose words list
    its members, said in counts from its figures, the members then rows."""
    fam, plain = family(c.get("name"))
    d = describe(fam, c.get("word"), c.get("reason"), c.get("reasons"))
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
                 f"flagged; {len(f.get('notChecked') or []) + len(f.get('notTimed') or [])} could not.")
    elif len(words) > SHORT_WORDS and c.get("word") != "failed":
        cut = words[:SHORT_WORDS].rsplit(". ", 1)[0]
        words = cut + ("." if not cut.endswith(".") else "") + " (shortened: the run's record keeps it whole)"
    head = d["word"] + (f" ({d['cell']})" if d["label"] not in ("confirmed", "failed", "unrecorded", "noted") and d["cell"] else "")
    return plain if fam else str(c.get("name") or "check"), head + (f": {words}" if words else ""), short
