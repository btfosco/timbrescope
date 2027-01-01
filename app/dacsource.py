"""Acquisition for digital runs [design 12.4, 12.3, 12.9, 4.3, 7.1]: the measurement plays its signals through a sink
to a DAC, the analyzer records with its outputs silent, and the run keeps every capture as a Raw, the form
app.dacanalyse reads back.

Where the signal comes from (the `dac` settings group) [design 12.2]:

- "Audio device": a stream on a device of the sink. In demo (the analyzer is the simulated one) the sink holds the
  demo's simulated DACs (dac.sim.presets.demo_sink): opening a device attaches its DAC as the simulated analyzer's
  source. On a real analyzer it plays to the computer's own audio devices (dac.sink.device.DeviceSink), and is
  refused only where the program has no audio layer; no real DAC has been tried yet [design 15.2].
- "Test files": each part is written as a numbered file with its audible header (dac.sink.files). With dac.player
  "This computer" the program plays each one itself (ctx.dac_player, app.dacplayer: to the audio device chosen, or
  the demo's simulated player; afplay to the computer's sound output only where there is no audio layer), started
  just after the analyzer's record of it has begun on the range for the pilot's known level, so the record holds the
  whole pilot; a play that isn't heard is played again at once with a longer lead-in (LEAD_INS), nobody asked. With "I play them" the person is asked to play each one (ctx.pause), and
  the program listens for the onset of the header's pilot and records the span on the range the onset was heard on
  (or on the one it asks for, where the analyzer's wait for its relays leaves the pilot whole). Either way the header
  and the reading are recorded in one span, the header read (dac.files.header.read_header) and the part cut from the
  span [design 4.3]; a reading that belongs on a lower range than the pilot's [design 7.2 item 1], or that the span
  doesn't hold whole, is a further record of the same play, placed by estimate. A part never heard is left out of the
  run, said in one line (meta "leftOut"), and the rest taken; a run in which nothing is heard ends. How the files are
  played and heard, and the span laid out, is the program's own method.
- "Analyzer outputs": no digital source. A DAC-capable measurement doesn't come here; a DAC-only one is refused.

plans(meas, s) lists the parts a measurement plays, by the part names app.dacanalyse's procedures read, each a
dac.run.Plan; each plan cites the clause that sets its levels, frequencies and parts ([AES17 6.x.y] for the standard's
measurements, [design 10.2 Xn] and [design 10.3 Sn] for the others, and the design's errata where the plan follows
them). acquire(ctx, meas) plays and captures them (dac.run.Runner on the direct route: the first capture on the
highest range [design 12.3], two ranges at every level harmonics are reported from [design 7.2 item 2], pilots for
parts with no tone to time [design 8.5]) and returns the Raw. Playback is stopped in a finally; a stream the
controller lent (ctx.sink) stays open for it to release, one opened here is closed here [design 4.1]. Nothing here
plays from the analyzer's outputs [design 2.1].
"""
from __future__ import annotations

import dataclasses
import inspect
import math
import shutil
import tempfile
import time
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, Union

import numpy as np

from dac import capture as _CP
from dac import grid as _G
from dac import levels as _LV
from dac import model as _M
from dac import text as _X
from dac import thresholds as _T
from dac.errors import NotBuilt, OpenRefused, Refused
from dac import run as _RUN
from dac.dsd.watch import asking as _asking
from dac.run import Plan
from dac.sink.base import DOP_CARRIER_MAX_HZ
from dac.signals import exact as _EX
from dac.signals import tones as _TN
from qa403.acquisitions import acquiring, lossy, recount, replaced

from . import engine as E
from . import dsdfiles as DF
from . import settings as ST

__all__ = ["acquire", "plans", "plan_notes", "sink_for", "sink_from_settings", "demo_player", "dac_settings",
           "format_words", "input_word_length", "stated_bits", "lowmod_levels", "full_scale_volts", "offset_dc_words",
           "Refusal", "SOURCE_NEEDED_WORDS", "NOT_BUILT_WORDS", "DAC_ONLY", "DAC_CAPABLE"]

# ---------------------------------------------------------------------------------------------------------------------
# Words and names

ROUTES = ("Analyzer outputs", "Audio device", "Test files")
# The measurement keys that need a digital source, and those that take one [design 12.4]. The settings module
# publishes the same two lists (ST.DAC_ONLY, ST.DAC_CAPABLE); these are the fallback where it does not.
DAC_ONLY = tuple(getattr(ST, "DAC_ONLY", ("dac", "nmod", "oob", "lowlevel", "jtest", "impulse")))
DAC_CAPABLE = tuple(getattr(ST, "DAC_CAPABLE", ("thd", "noise", "tvf", "tvl", "xtalk", "imd", "trend")))

SOURCE_NEEDED_WORDS = ("{title} measures a DAC fed a digital signal: under Signal source, choose "
                       "Audio device or File playback (the analyzer's own outputs play nothing in it).")
# a measurement whose signal is played once, from end to end (dac.signals.response): a file, never a stream that repeats
FILES_NEEDED_WORDS = ("{title} needs a test file that is played once. Under Signal source, choose File playback. This "
                      "computer can play the file to the same device, or you can play it on any player.")
NOT_BUILT_WORDS = ("Playing through the computer's audio output waits for its bench trial with a real DAC "
                   "(specification 15.2): it is not built yet. File playback works now: choose File playback under Signal "
                   "source, and the program plays each test file to this computer's sound output itself (or you "
                   "play them on the DAC's own player when asked, with Playback mode set to Manual).")
FORMAT_NOT_OFFERED_WORDS = ("Timbrescope does not send DSD to {device}, because it is not known to accept DSD over DoP. Choose "
                            "PCM, or set Signal source to File playback and Playback mode to Manual.")
NO_PERSON_WORDS = ("Test files are played by someone at the bench, file by file, when asked: this run has no one to "
                   "ask, so it can't use them.")
PLAY_FILE_WORDS = "Play track {number}, {name}, on the player now"
# asked again: a play that begins while the file before still plays a 997 Hz tone at the pilot's level has no onset
# to hear, so the person stops the player first
PLAY_AGAIN_WORDS = "Stop the player, then play track {number}, {name}, from its start"
# what a play that was not heard is said as, in the prompt that asks for it again (the file it was, and its part, are
# the log's: the prompt names the track and the test)
NOT_HEARD_AGAIN_WORDS = "Track {number}, {name}, was not heard: {why}"
# ... and one that was heard, but gave no whole reading (its kind: _Again.kind), each said as what happened
HEARD_AGAIN_WORDS = {"short": "Track {number}, {name}, was heard, but {why}",
                     "header": "Track {number}, {name}, was heard, but its header was not read: {reason}",
                     "ended": "Track {number}, {name}, was heard, but {reason}",
                     "player": "Track {number}, {name}, was not heard whole: {reason}"}
WRONG_TRACK_WORDS = "Track {heard} was heard where track {number}, {name}, was asked for"
NOT_HEARD_WORDS = ("File {number}, {name}, was not heard: {why} Check that the player plays it from the start, and "
                   "that the DAC's outputs reach the analyzer's inputs.")
WRONG_FILE_WORDS = "File {heard} was heard where file {number}, {name}, was asked for"
PLAYED_ONCE_WORDS = ("Each part is played once: there is no wait for a steady tone; the reading begins "
                     "{lead} after the header.")
# docs/api.md, the rules, item 3: a record past what the analyzer's inputs take ends a digital run there, as it ends one
# the analyzer plays (the controller then withdraws the hookup)
INPUT_OVER_DIRECT_WORDS = ("{read}, more than the {limit:g} V peak this app lets the analyzer's inputs take: the DAC's "
                           "stream was stopped, and nothing more plays to it.")
INPUT_OVER_FILES_WORDS = ("{read}, more than the {limit:g} V peak this app lets the analyzer's inputs take: stop the "
                          "player now; no other file is asked for.")
ESTIMATED_WORDS = ("Where this record starts in the signal is estimated from the header's fit at the end of the record "
                   "before it: the time between two records is not known on this route.")

# The error codes a refusal here carries, each naming its cause [design 12.6] (the controller and the API map them to
# their statuses).
CODE_SOURCE_NEEDED = "dac_source_needed"
CODE_NOT_BUILT = "dac_not_built"
CODE_FORMAT = "dac_format_not_offered"
CODE_PATH = "dac_path_not_exact"
CODE_BUSY = "dac_device_busy"
CODE_GONE = "dac_device_gone"
CODE_NOT_HEARD = "dac_file_not_heard"
CODE_NO_PERSON = "dac_no_person"
CODE_PEAK = "dac_peak_over_limit"

# ---------------------------------------------------------------------------------------------------------------------
# What the parts play: each constant cites the clause or design section that sets it. Levels "re L1" are relative to
# the maximum input level found by the last dac run [AES17 6.2.1; design 9.1] (0 dBFS when it is not known); levels
# "dBFS" are absolute [AES17 3.12.3].

REF_HZ = _G.AES17_REF_HZ               # [AES17 3.12.1]: 997 Hz, the frequency of full-scale level and of most tests
QUIET_DBFS = -20.0                     # [design 12.3]: the quiet tone, left then right (an assumption: the pilot's
                                       # level of [design 4.3])
LADDER_DBFS = (-20.0, -10.0, -6.0, -3.0, -1.0, 0.0)   # [AES17 6.2.1, 6.2.6; design 9.1]: the levels L1 is sought
                                       # on (the steps are the program's choice; the clause says only "increased
                                       # until")
THD_LEVELS = (0.0, -1.0, -20.0, -60.0, -90.0)          # t0, t1, t20, t60, t90, dB re L1: X1's 0, -1, -60 and -90
                                       # [design 10.2 X1; design Decision 7]; -20 for gain matching [AES17 6.2.4]; -60
                                       # for dynamic range [AES17 6.4.1]
TVF_LEVELS = (-1.0, -20.0)             # [AES17 6.2.3, 6.3.2]: -20 dB re L1 for the response, -1 and -20 for THD+N,
                                       # the -1 dB sweep played first and "then repeated" at -20 [AES17 6.3.2]
TVL_LEVELS = tuple(float(-10 * k) for k in range(9))   # [AES17 6.3.3]: L1 down 80 dB in 10 dB steps (6.3.4 reads the
                                       # same steps against the output level [design errata E1])
XTALK_DB = -20.0                       # [AES17 6.5.2]: one channel at -20 dB re L1
# [AES17 6.3.7]: the gain non-linearity's steps go on down until the tone is within 5 dB of the idle channel noise;
# where that is is known only once read, so the steps go this far under L1 by word length (an assumption) and the
# procedure stops by the rule.
LIN_DOWN_TO_DB = {16: -100.0, 24: -125.0}
# [AES17 6.4.5; design errata E2]: the 41 Hz tone from -40 dB re L1 down in 10 dB steps until it is under the idle
# channel noise, measured first. The plan plays digital zero (the part "zero", the idle noise of [AES17 6.4.2]) and
# then every level from -40 dB re L1 down to this floor by the word length the tones are dithered at (lowmod_levels:
# -40 to -100 dB, 7 levels, at 16 bits; -40 to -130 dB, 10 levels, at 24 bits). It can't stop at the first level
# under the idle noise: that noise is read in the same run, after the plan is made, so the plan plays down to a floor
# any DAC's idle noise lies over at that word length (an assumption, as LIN_DOWN_TO_DB's), and the levels past the
# first one under the noise are played too, one reading (dac.acquisitionS) each. The analysis (aes17more.noise_mod_low)
# reads the levels down to and including the first whose tone is under the idle noise and no further, and prints a
# departure when no level played falls under it.
LOWMOD_DOWN_TO_DB = {16: -100.0, 24: -130.0}
FILTER_FROM_SHARE, FILTER_TO_SHARE, FILTER_STEP_SHARE = 0.40, 0.47, 0.005   # [design 10.2 X10]: fine steps to 0.47 of
                                       # the rate (where they start, and the step, are the program's choice)
FILTER_DBFS = -20.0                    # [design 10.2 X10]: the pass band's stepped tones at -20 dBFS
WIDE_HZ = 19100.0                      # [design 10.2 X9]: one high tone seen wide, 19.1 kHz
PEAKS_DIVISORS = (4, 6, 8)             # [design 5.3, 10.2 X12]: the quarter-rate tone at 45 degrees and the +1.25 and
                                       # +0.69 dB forms
PEAKS_REF_DBFS = 0.0                   # [design 10.2 X12; design errata E14]: the divisor-4 tone 3.01 dB lower (its
                                       # default is +3.01 dBFS)
PEAKS_REF_UNDER_DB = 20.0 * math.log10(math.sqrt(2.0))   # [design errata E14]: each form against the same tone
                                       # 3.01 dB lower, at its own frequency (peaks:ref:<d>): a reference at another
                                       # frequency would put the DAC's response between the two into the shortfall
T60_QP_SETTLES = 2.0                   # [design 10.2 X3]: t60 in the thd run reads at least this many quasi-peak
                                       # settling times (the program's choice)
XTALK_FULL_DB = 0.0                    # [design 10.2 X3]: crosstalk at full level, xt:<hz>:<ch>:0 at L1 beside the
                                       # -20 dB parts of [AES17 6.5.2]
HEADROOM_FRACTIONS = (0.5, 1.0)        # [design 5.3, 10.2 X12; Dunn AN-5 pp. 98-101]: the headroom square wave and
                                       # sequence (an assumption: two sizes)
SWEEP_LEVELS = (0.0, -20.0)            # [design 10.2 X25]: a 0 dBFS sweep and a -20 dBFS sweep, octave steps
# [design 10.2 X8; design errata, "Decisions made after version 1.12"; AP 2700 p. 106]: offsets as fractions of full
# scale, -1.0 to +1.0, common to both channels, as the 2700's Sine+Offset has them; by default 1/2, 1/4 and 1/8 of
# full scale in turn (dac.signals.exact's list), or the one lowlevel.offset
OFFSET_FRACTIONS = _EX.OFFSET_TONE_FRACTIONS
OFFSET_PLANS = tuple(getattr(ST, "LOWLEVEL_OFFSET_PLANS", ("1/2, 1/4 and 1/8 of full scale", "One offset")))
# [design 10.2 X6]: the low-level tone at 1 kHz as [design 5.3] defines it (the default), or at the frequency nearest
# 1 kHz whose loop keeps the mains' multiples and the USB frame rates clear of its bins [design 5.1]
LOWTONE_AT = tuple(getattr(ST, "LOWLEVEL_TONE_AT", ("1 kHz", "Near 1 kHz, clear of mains and USB lines")))
LOWTONE_HZ = _EX.LOWLEVEL_HZ
FLOOR_HZ = 1000.0                      # [design 10.2 X8]'s floor: 1 kHz at lowlevel.FLOOR_DBFS (-80 dBFS), dithered,
                                       # with pilots
TRUNC_DBFS = -60.0                     # [design 10.2 X27; Dunn AN-5 p. 67]: 997 Hz at -60 dBFS, dithered
JITTER_HI_HZ, JITTER_MID_HZ = 20000.0, 10000.0         # [design 10.2 X15]: a high tone and a mid-band tone
JITTER_LOWER_DB = -20.0                # [design 10.2 X15]: the high tone again this much lower (hi:<hz>:-20): do its
                                       # sidebands scale with level? (the step is the program's choice)
# [design 5.1]: a signal averaged over its period needs a period clear of the mains in the record it is averaged over;
# a reading too short to hold one is lengthened, doubling at most this many times (the part then reads longer than
# dac.acquisitionS)
AVERAGED_LONGER_TRIES = 5              # ... so the shortest reading the settings allow (0.25 s) reaches 8 s; the staircase
                                       # needs over 4.8 s for a period clear of the mains at every rate
# [design 5.2; MT-013 p. 6]: an undithered tone the library would refuse is moved by at most this share, inside the
# 0.05 % of [AES17 5.1.4] for a generator (the move dac.grid makes on top of it is nil: the tone is put on a co-prime
# bin of a loop)
TONE_MOVE_MOST = 4e-4
TONE_STEP = 1e-5                       # ... in steps of this share (a fifth of dac.grid's tolerance for its own move)
STAB_MOST = 120                       # trend: at most this many stab parts in one run (each capture stays in the Raw;
                                      # the program's limit)
PAIRS_IMD = ("hf", "mod")              # [AES17 6.3.5, 6.3.6]: dac.signals.AES17_PAIRS keys
PAIRS_X16 = ("60-7k", "19-20k", "700-1700")   # [design 10.2 X16] ([design 5.3]'s other pairs), at dac.level as the
                                       # jitter tones are
# (0.50.0) Three-tone: three equal tones (dac.signals.tones' "three-tone"), the set chosen under Three-tone frequencies
# (dac.threeTones, dac.signals.THREE_TONES), their peaks meeting at a fixed -1 dBFS (each tone -10.54 dBFS), the level
# rule of the pairs; played last, so every part played before it is played as it was
THREE_PART = "threetone"
THREE_DBFS = -1.0
# Parts added to a measurement's set after sets of test files were first written, and the version that added each: a
# set written for a player before then holds every other part, and is played without it (the run says so) rather than
# written again
ADDED_PARTS = {THREE_PART: "0.50.0"}
NOT_IN_SET_WORDS = ("Not in these test files, which were written before Three-tone was added: write the test files "
                    "again to measure it.")
# (0.52.0) Test files played by hand after a setting of the dac group was changed. The header holds the file's number
# alone, so a set written for the player with other settings (the set _exported_set did not take) gives the same
# numbers as the run's own: each part of it is told from what the capture holds against the two signals it may be
# (_FileListener.older_played, older_found). The level shows: the part's strongest tone against the header's pilot of
# the same play (the pilot is at PILOT_DBFS in every file, so the DAC's gain cancels), compared only where that tone lies
# within OLDER_BAND_HZ of the pilot, where a DAC's own response is flat to well within OLDER_TOL_DB (the cabling check's
# tolerance: a non-oversampling DAC at 44.1 kHz is 0.18 dB down at 5 kHz, an output coupling capacitor 3 dB down under
# 5 Hz), so a filter that is 3 dB down at 20 kHz is never read as an older, quieter file. A part is the old set's only
# where its level lies within OLDER_TOL_DB of the old set's and nearer it than the new set's by OLDER_MARGIN_DB; the new
# set's likewise. Where the two sets' levels lie closer than twice OLDER_TOL_DB, where the pilot clipped, for DSD, for a
# part with no tone to compare or none near the pilot, where dither, word length or the seed alone differ (none shows
# in a capture at a tone's level), and where the level lies between the two, the run says it cannot tell
# (OLDER_CANNOT_WORDS, the check part.olderFiles) and the readings stand. A part found played from the old set stops the
# run there, whatever the signal (OLDER_STOP_WORDS): nothing more is asked for or played and nothing of it is saved; a
# louder old file would also have played past the peak worked out before play.
OLDER_TOL_DB = 1.5
OLDER_MARGIN_DB = 0.5
OLDER_BAND_HZ = (50.0, 5000.0)
CODE_OLDER = "dac_older_test_files"
OLDER_STOP_WORDS = ("The test file played for {part} was written with other settings ({said}). The run was stopped. "
                    "Write the test files again and play the new ones.")
OLDER_STOP_PLAYER = "Stop your player now."
OLDER_CANNOT_WORDS = ("The run cannot tell whether the test file played for {part} is a new one or one of an older set: "
                      "{cause}.")


def older_found(seen: Dict[str, Tuple[float, Optional[float], str]], gap: float) -> Tuple[str, str]:
    """(0.52.0) Which set a part was played from, by its strongest tone's level against its file's pilot: seen {channel:
    (that level less the setting's, dB, or None, the tone's frequency in Hz or None, the pilot's state: "pilot",
    "pilot-clipped" or "signal")}, gap the old set's level less the setting's, dB. ("asked", ""), ("other", "") or
    ("cannot tell", the cause in words)."""
    from dac.files.header import PILOT_HZ
    if abs(gap) < 2.0 * OLDER_TOL_DB:
        return "cannot tell", (f"the two sets' levels lie {abs(gap):.1f} dB apart, closer than the {2.0 * OLDER_TOL_DB:g} dB "
                               f"a capture can tell apart")
    if not seen:
        return "cannot tell", "it has no tone to compare with its file's pilot tone"
    ways, causes = [], []
    for c, (x, hz, pilot) in sorted(seen.items()):
        if pilot != "pilot":
            causes.append("its file's pilot tone clipped the input range")
            continue
        if x is None or hz is None:
            causes.append("it has no tone to compare with its file's pilot tone")
            continue
        if not OLDER_BAND_HZ[0] <= hz <= OLDER_BAND_HZ[1]:
            causes.append(f"its tone at {_X.num(hz / 1000.0, 'kHz', n=3) if hz >= 1000 else _X.num(hz, 'Hz', n=3)} lies "
                          f"too far from the pilot tone's {_X.num(PILOT_HZ, 'Hz', n=3)} for the DAC's own response to be "
                          f"left out of the comparison")
            continue
        new, old = abs(x), abs(x - gap)
        if old <= OLDER_TOL_DB and new - old >= OLDER_MARGIN_DB:
            ways.append("other")
        elif new <= OLDER_TOL_DB and old - new >= OLDER_MARGIN_DB:
            ways.append("asked")
        else:
            causes.append(f"its level, {_X.minus(f'{x:+.1f}')} dB from the setting's, lies between the two sets'")
    if ways and not causes and all(w == "other" for w in ways):
        return "other", ""
    if ways and not causes and all(w == "asked" for w in ways):
        return "asked", ""
    if "other" in ways and "asked" not in ways:
        return "other", ""
    return "cannot tell", (causes[0] if causes else "its channels disagree")
# what of a signal's description must match for the old set's file to be the same signal with other settings (a tone's
# frequency and a part's frequencies within the move an undithered tone may be given, TONE_MOVE_MOST)
_OLDER_SAME = ("kind", "rate", "channels", "fmt", "profile")       # (`zero` follows the dither)


def _older_near(a: Any, b: Any) -> bool:
    if isinstance(a, bool) or isinstance(b, bool) or not (isinstance(a, (int, float)) and isinstance(b, (int, float))):
        if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
            return len(a) == len(b) and all(_older_near(x, y) for x, y in zip(a, b))
        return a == b
    return abs(float(a) - float(b)) <= 2.0 * TONE_MOVE_MOST * max(abs(float(a)), abs(float(b)), 1e-12)


def older_said(new: _M.SignalSpec, old: _M.SignalSpec) -> Tuple[str, bool]:
    """How the old set's signal differs from the setting's, in words (the old value first), and whether the level is
    among the differences (the one a capture shows); ("", False) where the old file holds another signal altogether, or
    the same one."""
    from dac import names as _NM
    if any(getattr(new, k) != getattr(old, k) for k in _OLDER_SAME) or not _older_near(new.freq, old.freq) \
            or dict(new.params).keys() != dict(old.params).keys() \
            or not all(_older_near(v, dict(old.params)[k]) for k, v in dict(new.params).items()):
        return "", False
    bits: List[str] = []
    level = new.level is not None and old.level is not None and abs(float(new.level) - float(old.level)) > 1e-6
    if level:
        bits.append(f"{_NM.level_name(old.level, old.fmt)} where the setting gives {_NM.level_name(new.level, new.fmt)}")
    if int(old.bits) != int(new.bits):
        bits.append(f"{int(old.bits)}-bit words where the setting gives {int(new.bits)}-bit")
    if old.dither != new.dither:
        said = {"tpdf": "TPDF dither", "off": "no dither"}
        bits.append(f"{said.get(old.dither, old.dither)} where the setting gives "
                    + ("none" if new.dither == "off" else said.get(new.dither, new.dither)))
    if int(old.seed) != int(new.seed):
        bits.append(f"random seed {int(old.seed)} where the setting gives {int(new.seed)}")
    return "; ".join(bits), level


def _older_files(folders: Sequence[Any], ps: Sequence[Plan], written: Sequence[Tuple[Any, Any]]) -> Dict[str, Dict[str, Any]]:
    """(0.52.0) Each part of the run's own set whose number a set written for the player (`folders`, as _exported_set
    reads them) gives to a file of the same part with another signal: {part: {"number", "spec"}} (the first set that
    has it)."""
    from dac.errors import Refused as _Refused
    from dac.sink.files import earlier_set, folder_lock
    out: Dict[str, Dict[str, Any]] = {}
    for folder in folders:
        if folder is None or not Path(folder).is_dir():
            continue
        try:
            with folder_lock(folder):
                man = earlier_set(folder)
        except (_Refused, OSError):
            continue
        if man is None:
            continue
        for plan, (entry, _sent) in zip(ps, written):
            if plan.name in out:
                continue
            e = next((f for f in man.files if f.name == plan.name), None)
            if e is None or e.spec is None or int(e.number) != int(entry.number) or e.digest == entry.digest:
                continue
            out[plan.name] = {"number": int(e.number), "spec": dict(e.spec)}
    return out
# [design 10.4 K4; AP 2700 p. 105], only with dac.checks "All": the known-distortion signal [design 5.3] with its
# harmonic's phase stepped through a turn, the tone kept at its own level (level_of "tone"). Its figures are not given
# by the design (an assumption each): the thd run's first level, harmonic 2 at -100 dBc (near a DAC's own, so the
# circle's centre, the DAC's and analyzer's harmonic together, stands clear of its radius), and the other tone at
# 2.5 kHz, no harmonic of 997 Hz, at the same ratio
KNOWN_LEVEL_DB = -1.0                  # dB re L1
KNOWN_H = 2
KNOWN_RATIO_DBC = -100.0
KNOWN_OTHER_HZ = 2500.0
KNOWN_PHASES_DEG = (0.0, 90.0, 180.0, 270.0)            # at least dac.meas.checks.KNOWN_MIN_PHASES (3)

# The file route [design 4.3]. How the pilot's onset is heard, and every figure below, are the program's own.
LISTEN_PROBE_S = 0.1                   # the pilot is listened for in probes this long ...
LISTEN_ONCE_MOST_S = 40.0              # ... and for a signal played once (a player over a network may start 25 s late)
LISTEN_MOST_S = 20.0                   # ... for at most this long after the person is asked (wall time)
PILOT_SEEN_HALF_HZ = 30.0              # the pilot counts as heard when the band this wide either side of it ...
PILOT_SEEN_SHARE = 0.5                 # ... holds at least this share of a probe's power in 20 Hz to 20 kHz
READ_LEAD_S = 0.25                     # the reading starts this long after the header (the DAC's filter settles)
FILE_TRIES = 3                         # the person is asked again at most this many times for one file
# The pilot's onset: a probe holding it after one that didn't, or with its 997 Hz level more than this from the probe
# before's (the file before, still playing a 997 Hz tone at another level). A tone held within a probe reads steady
# to a few hundredths of a decibel; a play that replaces another part way through a probe moves it by less than the
# step between the two levels.
PILOT_ONSET_DB = 3.0
# A pilot that clipped gives a lower bound of the DAC's full scale only where it reached the record's full scale on both
# polarities in at least this share of its cycles (_FileListener._clipped_bound; the program's own figure): a transient
# on a crest clips a cycle or a few, an offset one polarity only, and the pilot's fade in and out stays well inside the
# rest.
PILOT_CLIPPED_SHARE = 0.75
SPAN_PILOT_GUARD_S = 0.03              # the pilot's level is read in the span this far clear of its falling edge ...
SPAN_PILOT_LEAST_S = 0.05              # ... over this much of it at least (else the onset's peak stands for it)
SAME_TONE_WORDS = ("a 997 Hz tone played throughout {secs} of listening at one level, with no start of a pilot in it "
                   "(the file before may still be playing): stop the player first.")
LATE_HEADER_WORDS = ("The header came later in the record than its pilot was first heard: the reading was taken as a "
                     "further record of the same play.")
LOWER_RANGE_WORDS = ("The header was recorded on the {span} range that holds its pilot, and the reading on the "
                     "{rng} range, the lowest that holds the signal (7.2 item 1), as a further record of the same "
                     "play.")
FURTHER_WORDS = ("The pilot's onset suggested a lower range for the reading than the pilot's own; the header's pilot "
                 "showed the reading belongs on the span's range after all, and it was taken as a further record of "
                 "the same play.")
FILE_ENDED_WORDS = "File {number} would end before its reading could be taken whole"
UNKNOWN_LEVEL_WORDS = ("The DAC's level was not known before this play (no DAC check has measured it, and no part "
                       "before it in the run), so the header was recorded on the highest range and the reading taken "
                       "after it as a further record of the same play.")
STAB_FILE_TIME_WORDS = ("Its time from the first reading is from the computer's clock, as each reading was taken: on the "
                        "test-file route the person plays each file, and no stream counts the time between plays.")
STAB_FILE_DEMO_TIME_WORDS = ("Its time from the first reading is from the simulated analyzer's time base, on which the "
                             "demo's DAC plays the parts, as each reading was taken: no stream counts the time between "
                             "plays on the test-file route.")
# [design 8.5]: a part with no tone to time the DAC's clock by is timed by a pilot straight before and straight after it;
# on the test-file route the header's pilot and the file's closing pilot (dac.sink.files)
CLOSING_PILOT_S = 0.15                 # the closing pilot is fitted this far clear of each end of where it is heard
CLOSING_LATE_S = 0.5                   # and recorded until this long after the header's fit places its end (the
                                       # records' placement is an estimate: ESTIMATED_WORDS)
CLOSING_PILOT_WORDS = ("Timed by the header's pilot and the closing pilot after the part: the ratio interpolated "
                       'between them; it moved by {moved} from one to the other, which bounds the drift over the '
                       'part.')
NO_CLOSING_PILOT_WORDS = ("The file has no closing pilot (it was written before files carried one), and the header's "
                          "pilot alone can't bound the DAC's drift over the part: write the test files again")
# a part not planned between pilots whose tone proves too weak to time: its file is written with the header's pilot alone
WEAK_TONE_NO_CLOSING_PILOT_WORDS = ("Its tone was too weak to time the DAC's clock, and its file has no closing pilot"
                                    " (on the test-file route a part with a tone is written with the header's pilot "
                                    "alone), and the header's pilot alone can't bound the DAC's drift over the part")
CLOSING_PILOT_MISSED_WORDS = ("The closing pilot after the part could not time the DAC's clock ({why}), and the "
                              "header's pilot alone can't bound the drift over the part")
# [design 4.3]: a further record of the play is taken only when it ends within the file's signal, placed at the earliest
# it can start (ESTIMATED_WORDS: a gap between two records only makes it later)
NOT_TAKEN_WORDS = ("{what} was not taken: it could not be placed whole inside the part's settled signal (it would "
                   "have run past its end).")
OVERLOAD_REPLAY_WORDS = ("An earlier play of this part overloaded the {rng} range, and its retake one range up would "
                         "have run past the end of its signal: the reading is from this play, on the {up} range.")

# Who plays the files (dac.player) [design 4.3]: this computer, to its current sound output (app.dacplayer), started by
# the program as it begins to listen; or the person, file by file when asked. How the program plays them, and every
# figure below, are the program's own.
PLAYERS = tuple(getattr(ST, "DAC_PLAYERS", ("This computer", "I play them")))
# Each play of a file the program plays, in turn: a lead-in before the file (app.dacplayer.with_lead), longer, then of
# another kind, for a DAC that mutes or locks late when a stream starts (quiet noise first; then a quiet low tone far
# from the pilot and the header's tones; never digital zero)
LEAD_INS: Tuple[Tuple[str, float], ...] = (("", 0.0), ("noise", 1.5), ("noise", 3.0), ("tone", 3.0), ("tone", 5.0))
PLAYED_TRIES = len(LEAD_INS)           # a file the program plays is played at most this many times, nobody asked
PLAY_AFTER_S = 0.1                     # the player is started this long after the analyzer's record has begun
PLAY_START_S = 0.75                    # the record allows the player this long again to start sounding ...
PLAY_START_MOST_S = 4.0                # ... grown, where plays start late, up to this
NOTHING_HEARD_PARTS = 2                # a run whose first parts, this many, gave no pilot at all in any play ends there
DIAG_MOST = 20                         # failed plays' records kept to a run, at most (_FileListener._keep_failed) ...
DIAG_RUN_BYTES = 256 * 2 ** 20         # ... and at most this many bytes of samples (before compression) ...
DIAG_FOLDER_BYTES = 512 * 2 ** 20      # ... and the folder at most this many on disk, its oldest dropped
# The person's plays: the onset is heard in a probe, and the span recorded after it. A change of range between the two
# waits for the analyzer's input relays (qa403.analyzer settle_s) while the DAC plays on, so it is made only when the
# pilot left after it still holds what the header reader needs (dac.files.header STEADY_BEFORE_S) with this to spare;
# otherwise the span is recorded on the range the onset was heard on, and the reading on its own range after the header.
ROUND_TRIP_S = 0.1                     # what a record takes beyond its frames (the program's estimate)
TIMING_SLACK_S = 0.005                 # a record's timestamp may be out by a chunk and this much more (_slack_frames)
PILOT_SPARE_S = 0.1
PILOT_HELD_LEAST_S = 0.4               # a record holding less pilot than this before its end can't be read (the
                                       # header reader's STEADY_BEFORE_S[0])
# The wait for the input to settle on this route (files_settle_s; the program's own figures): a reading's record holds
# at most WAIT_PIECE_S of the wait in front of it, the rest spent recording and dropping pieces of at most that long, so
# no record grows past what the analyzer takes and a Stop is heard between them; the span that reads the header holds
# the wait and the reading only while the wait is at most WAIT_IN_SPAN_MOST_S (the setting's default), else the
# reading is a further record of the same play
WAIT_PIECE_S = 0.5
WAIT_IN_SPAN_MOST_S = 2.0
WAIT_TOO_LONG_WORDS = ("A reading of {secs} with the wait for the input to settle can't be recorded at {rate}: one "
                       "record holds at most {most}. Make Each reading last less, or capture at a lower rate.")
NOTHING_HEARD_WORDS = ("Nothing was heard from the DAC in {plays} plays of {parts} parts: no 997 Hz pilot in any "
                       "record. Check that the DAC is this computer's sound output, that its volume and the DAC's are "
                       "at full, and that the DAC's outputs reach the analyzer's inputs.")
LEFT_OUT_WORDS = "{part} was left out: it was not heard in {plays} plays ({why})."
PLAYER_STUCK_WORDS = ("The player of an earlier run could not be stopped and may still be playing: nothing more is "
                      "played until it has ended. Quit the app if it goes on.")
PLAYER_FAILED_WORDS = ("This computer's player played nothing: {why}. Choose Manual under Playback mode to "
                       "play them on another player.")
COMPUTER_NO_DSD_WORDS = ("This computer's player plays PCM only. For DSD, choose Manual under Playback mode and use a player "
                         "that sends the DSD untouched.")
INPUT_OVER_PLAYED_WORDS = ("{read}, more than the {limit:g} V peak this app lets the analyzer's inputs take: the "
                           "player was stopped, and nothing more plays.")
# docs/api.md, the rules, item 3: before a part plays, the peak it will put on each of the analyzer's inputs, worked out
# from the DAC's full scale as best known then (peak_check); a part past the point where a record of it would be
# stopped (input_over_of's) is refused, and the run with it. One string wherever it shows: the run's notice, the job's
# error, the API's code CODE_PEAK, the log. {least} is "at least " where the figure is a lower bound (a pilot that
# clipped the input range).
PEAK_WORDS = ("{part} would put {least}{volts} V peak on IN {channel}. The limit is {limit:g} V peak. The figure comes "
              "from the DAC's full-scale voltage as {source} measured it. {then} Lower the DAC's output level, or put an "
              "attenuator after the DAC and enter its loss under Probe / preamp gain on the Signal path page. Then run "
              "the DAC check again.")
PEAK_SOURCE_WORDS = {"check": "the DAC check of {when}", "check-undated": "the last DAC check",
                     "pilot": "this file's pilot tone", "earlier-pilot": "an earlier file's pilot tone in this run",
                     "part": "an earlier signal of this run", "signal": "an earlier signal of this run",
                     "pilot-clipped": "this file's pilot tone, which clipped the input range,",
                     "earlier-pilot-clipped": "an earlier file's pilot tone in this run, which clipped the input range,"}
# the sources whose figure is a lower bound of the full scale: "at least"
PEAK_LEAST = ("pilot-clipped", "earlier-pilot-clipped")
PEAK_THEN_WORDS = {"before": "Nothing played.",
                   "direct": "The signal was not played, and the stream to the DAC was stopped.",
                   "computer": "The file was not played, and no other file plays.",
                   "person": "Do not play this file or any file after it.",
                   # the pilot is read with the span that holds it, which ends after the signal has begun
                   "computer-pilot": "The file had started to play, and the player was stopped at once. The inputs may "
                                     "have had more than the limit on them.",
                   "person-pilot": "Stop your player now: the file has started to play. The inputs may have had more "
                                   "than the limit on them."}
# the endings that come after the signal has started: the refusal then does what the record's own stop does (the
# hookup withdrawn, the input-limit alert, the job ended), as the analyzer's latch (qa.input_over) carries it
PEAK_STARTED = ("computer-pilot", "person-pilot")
PEAK_STARTED_READ = "IN {channel} was due {least}{volts} V peak from a file that had started to play"
# the input-limit alert's heading for such a refusal (worked out, not read; the file that started may be a quieter part
# than the one refused)
PEAK_STARTED_HEAD = "Playback had started. The pilot tone shows that {part} would exceed the input limit."
STAB_PLAYED_TIME_WORDS = ("Its time from the first reading is from the computer's clock, as each reading was taken: no "
                          "stream counts the time between the parts' plays.")
# A play that gave no reading, by what went wrong: its words in the run's record
MISS_WORDS = {
    "nothing": "no 997 Hz pilot at all was heard in the record",
    "short": ("the record held only {held} of the pilot, where {need} is needed (the DAC sounded it late, or muted "
              "its start)"),
    "header": "the pilot was heard but the header was not read: {reason}",
    "wrong": "{reason}",
    "ended": "{reason}",
    "player": "{reason}",
    "listen": "{reason}",
}


def _db_words(x: Any) -> str:
    v = float(x)
    if v == 0:
        return "0"
    return ("+" if v > 0 else "−") + f"{abs(v):g}"


def _hz_words(x: Any) -> str:
    v = float(x)
    return f"{v / 1000.0:g} kHz" if v >= 1000.0 else f"{v:g} Hz"


def _pair_hz_words(x: str) -> str:
    x = str(x).strip()
    return _hz_words(float(x[:-1]) * 1000.0) if x.lower().endswith("k") else _hz_words(float(x))


_SIMPLE_PART_WORDS = {
    "left": "Left channel", "right": "Right channel", "ratecheck": "Rate check", "zero": "Silence (idle noise)",
    "zero:codes": "Silence (all-zero codes)", "silence": "Silence (DSD silence pattern)",
    "sublsb": "Tone under one LSB", "n1": "Word length, dithered at N + 1 bits", "n": "Word length, dithered at N bits",
    "lowbits:offset": "Low bits, on an offset", "lowbits:plain": "Low bits", "sigmod": "Signal modulation noise",
    "noise:periodic": "Out-of-band noise", "wide": "One high tone, seen wide", "peaks:ref": "Peaks between samples, "
    "reference", "impulse": "Impulse", "square": "Square wave", "over": "Over full scale", "lowtone": "Low-level tone",
    "staircase": "Staircase", "slow": "Slow sweep", "slow:under": "Slow sweep under a tone", "floor": "Noise floor "
    "under a tone", "trunc": "Truncation", "jtest": "J-test", "jtest:control": "J-test, its control",
    "pol": "Polarity", "pol:two-tone": "Polarity, two tones", "pol:burst": "Polarity, burst", "multitone": "Multitone",
    "irsweep": "Impulse and step sweep",
    "pair:hf": "Two tones, high-frequency pair", "pair:mod": "Two tones, modulation pair", "threetone": "Three tones",
}


def _plain_title(name: str) -> str:
    """A part's name for the person who plays it: its plain words (part_words), or "the test signal" where they are
    none (a name part_words doesn't know comes back as its own code)."""
    leaf = str(name)
    while leaf.partition(":")[0] in ("dsd", "pcm", "profile2") and leaf.partition(":")[2]:
        leaf = leaf.partition(":")[2]              # a part behind a format's prefix: the part itself
    if part_words(leaf).replace(" ", "") == leaf.replace(":", ""):
        return "the test signal"
    return part_words(name)


def part_words(name: str) -> str:
    """A part of a measurement named in plain words, as the window's progress line says it while the part plays: its
    plan name (dac.run.Plan.name: "ladder:-20", "toggle:17", "xt:20:L") turned into "Level step −20 dBFS", "Word
    length, bit 17", "Crosstalk 20 Hz, left driven". A name it doesn't know comes back with its colons as spaces."""
    nm = str(name)
    if nm in _SIMPLE_PART_WORDS:
        return _SIMPLE_PART_WORDS[nm]
    head, _, rest = nm.partition(":")
    bits = rest.split(":") if rest else []
    try:
        if head == "dsd" and rest:
            # (a DSD part's level is in dB SA-CD, as the stream is: "dsd:t20" is a tone at −20 dB SA-CD)
            if len(rest) > 1 and rest[0] == "t" and rest[1:].isdigit():
                return f"Tone at {_db_words(-float(rest[1:]))} dB SA-CD"
            if rest.startswith("lvl:") and len(rest.split(":")) == 2:
                return f"Level {_db_words(rest.split(':')[1])} dB SA-CD"
            return part_words(rest)
        if head == "pcm" and rest:
            w = part_words(rest)
            return "PCM, " + w[:1].lower() + w[1:]
        if head == "profile2" and rest:
            w = part_words(rest)
            return "Second modulator, " + w[:1].lower() + w[1:]
        if not rest and len(nm) > 1 and nm[0] == "t" and nm[1:].isdigit():
            return f"Tone at {_db_words(-float(nm[1:]))} dB"
        if head == "ladder" and len(bits) == 1:
            return f"Level step {_db_words(bits[0])} dBFS"
        if head == "toggle" and len(bits) == 1:
            return f"Word length, bit {int(bits[0])}"
        if head == "lowmod" and len(bits) == 1:
            return f"Noise modulation {_db_words(bits[0])} dB"
        if head == "image" and len(bits) == 1:
            return f"Images {_hz_words(bits[0])}"
        if head == "filter" and len(bits) == 1:
            return f"Filter {_hz_words(bits[0])}"
        if head == "peaks" and len(bits) == 1:
            return f"Peaks between samples, rate ÷ {int(bits[0])}"
        if head == "peaks" and len(bits) == 2 and bits[0] == "ref":
            return f"Peaks between samples, reference for rate ÷ {int(bits[1])}"
        if head == "headroom" and len(bits) == 2:
            return f"Headroom, {'square wave' if bits[0] == 'square' else 'sequence'} at {float(bits[1]):g}"
        if head in ("sweep0", "sweep20") and len(bits) == 1:
            return f"Sweep at {'0' if head == 'sweep0' else '−20'} dBFS, {_hz_words(bits[0])}"
        if head == "offset" and len(bits) == 1:
            return "Tone on an offset"
        if head == "hi" and len(bits) in (1, 2):
            return f"High tone {_hz_words(bits[0])}" + (f" at {_db_words(bits[1])} dB" if len(bits) == 2 else "")
        if head == "mid" and len(bits) == 1:
            return f"Mid-band tone {_hz_words(bits[0])}"
        if head == "known" and len(bits) == 1:
            return f"Known distortion, {float(bits[0]):g}°"
        if head == "f" and len(bits) in (1, 2):
            return f"Frequency {_hz_words(bits[0])}" + (f" at {_db_words(bits[1])} dB" if len(bits) == 2 else "")
        if head == "lvl" and len(bits) == 1:
            return f"Level {_db_words(bits[0])} dB"
        if head == "lin" and len(bits) == 1:
            return f"Gain linearity {_db_words(bits[0])} dB"
        if head == "xt" and len(bits) in (2, 3):
            side = {"L": "left", "R": "right"}.get(bits[1], bits[1])
            return f"Crosstalk {_hz_words(bits[0])}, {side} driven" + (", at full level" if len(bits) == 3 else "")
        if head == "pair" and len(bits) == 1 and "-" in bits[0]:
            a, b = bits[0].split("-", 1)
            # (a pair's kHz written once, at its end, for both where the first is the lower: "19-20k" is 19 and 20 kHz;
            # "60-7k" is 60 Hz and 7 kHz)
            if b.lower().endswith("k") and not a.lower().endswith("k") and float(a) <= float(b[:-1]):
                a = a + "k"
            return f"Two tones, {_pair_hz_words(a)} and {_pair_hz_words(b)}"
        if head == "stab" and len(bits) == 1:
            return f"Stability, reading {int(bits[0]) + 1}"
        if head == "c384" and len(bits) == 1:
            return f"384 kHz check, tone {_hz_words(bits[0])}"
        if head == "c384" and len(bits) == 2 and bits[1] == "L":
            return f"384 kHz check, tone {_hz_words(bits[0])} on the left only"
    except ValueError:
        pass
    return nm.replace(":", " ")

# Demo player: a written file starts this long after it is asked to play (the simulated sink's own play delay).
DEMO_PLAY_DELAY_S = 0.01

# The settings the dac group holds [design 12.2]: used only for keys the schema in force doesn't define.
_DAC_FALLBACK: Dict[str, Any] = {
    "source": "Analyzer outputs", "device": "", "format": "PCM", "rate": 48000, "bits": 24, "dsdRate": 2822400,
    "transport": "DoP", "dither": "Triangular", "zero": "Both", "profile": "Quiet", "modDither": "As profiled",
    "seed": 1, "level": -1.0, "bandEdge": _T.UPPER_BAND_EDGE_HZ, "capture": _T.CAPTURE_RATE_DEFAULT,
    "acquisitionS": _T.ACQUISITION_S_DEFAULT, "checks": "All", "fullScaleV": 0.0, "output": "Unbalanced",
    "control": "No volume control", "shows": "", "shownFilter": "", "shownMode": "", "shownFirmware": "", "shownRate": "", "shownFormat": "Not asked", "volume": "",
    "supply": "", "mainsV": 0.0, "computer": "Not stated", "warmupMin": 0.0, "notchQ": _T.AES17_NOTCH_Q,
    "gateExcessNs": _T.GATE_EXCESS_MAX_S * 1e9, "gateMarginDb": _T.GATE_MARGIN_DB, "formats": "", "view": "Checks"}
_GROUP_FALLBACK = {"nmod": {"what": "Both"}, "oob": {"what": "Out-of-band noise"}, "lowlevel": {"what": "Low-level tone"},
                   "jtest": {"bits": 24},
                   "impulse": {"window": 1.0, "levels": "-40, -60, -80, -100", "sweeps": 1, "direction": "Up",
                               "start": 20.0, "level": -20.0, "length": 0.0}}
PROFILE_NAMES = {"Quiet": "quiet", "High level": "high-level"}


class Refusal(E.MeasureError):
    """A digital run refused before or while it plays: the engine's MeasureError (its words are what a person reads)
    with the error code the API answers with [design 12.6], and the dac refusal behind it when there is one."""

    def __init__(self, code: str, words: str, refused: Optional[Refused] = None, **details: Any):
        super().__init__(words)
        self.code, self.words, self.refused, self.details = code, words, refused, details


def dac_settings(s: dict) -> Dict[str, Any]:
    """The dac group as the run uses it [design 12.2]: the schema's defaults under what the settings hold."""
    out = dict(_DAC_FALLBACK)
    try:
        out.update(ST.defaults().get("dac") or {})
    except Exception:
        pass
    out.update(ST.renamed_keys(s or {}).get("dac") or {})        # (a run an earlier version kept: today's keys)
    return out


def _group(s: dict, name: str) -> Dict[str, Any]:
    g = dict(_GROUP_FALLBACK.get(name, {}))
    g.update((s or {}).get(name) or {})
    return g


CHECK384 = "check384"                  # the 384 kHz check's part with a DAC: not a measurement, played by these routes
CHECK384_TITLE = "The 384 kHz check with a DAC"
CHECK384_PCM_WORDS = ("The 384 kHz check plays two PCM tones to the DAC: choose PCM under the DAC's format for it, "
                      "then run it again.")


def _title(meas: str) -> str:
    if meas == CHECK384:
        return CHECK384_TITLE
    return str(getattr(ST, "TITLES", {}).get(meas) or meas)


def format_words(d: Dict[str, Any]) -> str:
    """'PCM 48 kHz 24-bit', 'DSD64 (2.8224 MHz) over DoP', or 'DSD64 (2.8224 MHz)' for test files, whose player decides
    how the DSD reaches the DAC, and for DSD1024, which is never sent over DoP."""
    if d.get("format") == "DSD":
        rate = int(d["dsdRate"])
        base = 44100 if rate % 44100 == 0 else 48000
        mhz = f"{rate / 1e6:.4f}".rstrip("0").rstrip(".")
        return (f"DSD{rate // base} ({mhz} MHz)"
                + ("" if d.get("source") == "Test files" or rate / 16 > DOP_CARRIER_MAX_HZ else f" over {d.get('transport') or 'DoP'}"))
    khz = f"{int(d['rate']) / 1000.0:.1f}".rstrip("0").rstrip(".")
    return f"PCM {khz} kHz {int(d['bits'])}-bit"


def files_folders(d: Dict[str, Any]) -> List[str]:
    """The names, in a project's recordings, of the folder its test files for this format are written to: today's, the
    only one written, then for DSD the one of versions before 0.79.0 ("... over DoP"), where a set written then is still
    found."""
    now = format_words(dict(d, source="Test files"))
    return [f"DAC test files, {w}" for w in ([now, now + DF.OVER_DOP] if d.get("format") == "DSD" else [now])]


def _nm(x: float) -> str:
    """A number as a part's name carries it: whole numbers without a point, else to two decimals."""
    x = float(x)
    if abs(x - round(x)) < 1e-6:
        return str(int(round(x)))
    return f"{x:.2f}".rstrip("0").rstrip(".")


# ---------------------------------------------------------------------------------------------------------------------
# The plans: one function per measurement; each says which clause or design section sets what its parts play

@dataclass
class _Pcm:
    """What every PCM part of a run shares."""
    rate: int
    bits: int
    dither: str
    seed: int
    acquisition_s: float
    l1: float
    edge: float
    word: Optional[int] = None        # the DAC's input word length where it is under the stream's
                                      # [AES17 3.7, 5.1.3; design errata E8]

    def spec(self, kind: str, *, level=None, freq=None, channels="LR", bits=None, dither=None, zero=None,
             **params) -> _M.SignalSpec:
        dith = self.dither if dither is None else dither
        z = zero if zero is not None else ("dither" if dith == "tpdf" else "codes")
        if bits is None:
            bits = self.bits_for(kind, dith)
        if (kind in _EDGE_KINDS and "band_edge_hz" not in params
                and abs(self.edge - _T.UPPER_BAND_EDGE_HZ) > 1e-9 * _T.UPPER_BAND_EDGE_HZ):
            # a tone asked at the band-edge set is never moved past it (dac.grid.loop_length's edges); at the
            # default 20 kHz the library holds it already, so a default description (and its digest) is unchanged
            params["band_edge_hz"] = float(self.edge)
        return _M.spec(kind, self.rate, bits=int(bits or self.bits), channels=channels,
                       level=None if level is None else float(level), freq=None if freq is None else float(freq),
                       dither=dith, zero=z, seed=self.seed, params=params)

    def bits_for(self, kind: str, dither: Optional[str] = None) -> int:
        """The word length a part of this kind is made at: the DAC's input word length where it is known and under
        the stream's and the part is dithered [AES17 5.1.3, 3.7; design 5.2, 5.3; design errata E8] (the multitone,
        periodic noise, the slow offset sweep and the tone on an offset alike), the runner playing it with the
        stream's lower bits zero; else the stream's. Parts with a word length of their own (n1, n, sublsb, jtest)
        give it, and the signals defined by their codes (_AT_INPUT_WORD leaves them out) keep the stream's."""
        dith = self.dither if dither is None else dither
        if self.word is not None and dith == "tpdf" and kind in _AT_INPUT_WORD:
            return int(self.word)
        return int(self.bits)

    def tone_hz(self, f: float, dither: Optional[str] = None) -> float:
        """A tone's frequency as asked; when the tone is undithered and the library would refuse it
        [design 5.2; MT-013 p. 6] (the frequency asked, or the one dac.grid.loop_length makes of it, an exact
        sub-multiple of the rate), moved to the nearest frequency it makes as asked that is none, by less than the
        0.05 % of [AES17 5.1.4]."""
        f = float(f)
        if (self.dither if dither is None else dither) != "off":
            return f
        return _undithered_hz(self.rate, f)

    def plan(self, part: str, kind: str, *, ranges: str = "one", pilots: bool = False, **kw) -> Plan:
        return Plan(part, self.spec(kind, **kw), seconds=self.acquisition_s, ranges=ranges, pilots=pilots)

    def averaged(self, part: str, kind: str, *, ranges: str = "one", pilots: bool = False, **kw) -> Plan:
        """A part whose signal is averaged over its period in step [design 8.3] (staircase, impulse, multitone,
        periodic noise: the library takes params record_s, the reading's length, for them). Where the reading is too
        short for a period clear of the mains [design 5.1] it is made longer, doubling (AVERAGED_LONGER_TRIES at
        most), and the part reads that long."""
        from dac import signals as _S
        secs = self.acquisition_s
        for k in range(AVERAGED_LONGER_TRIES + 1):
            spec = self.spec(kind, record_s=secs, **kw)
            try:
                _S.make(spec)
            except ValueError as e:
                if k == AVERAGED_LONGER_TRIES:
                    # a refusal the person can act on, not a failure of the program
                    raise E.MeasureError(f"{part}: {e}") from None
                secs *= 2.0
                continue
            return Plan(part, spec, seconds=secs, ranges=ranges, pilots=pilots)
        raise AssertionError("unreachable")

    def sine(self, name: str, level: float, freq: float = REF_HZ, **kw) -> Plan:
        return self.plan(name, "sine", level=level, freq=self.tone_hz(freq, kw.get("dither")), **kw)


# The kinds made at the DAC's input word length when dithered: every tonal kind, and the exact module's dithered
# kinds ([design 5.2]: the device's input word length; [design 5.3]: the slow sweep at its full word length). The
# exact module's other kinds are defined by their codes ([design 5.2]'s list, after [AP 2700 pp. 120-121]: word-length
# checks, the undithered low-level tone, the staircase, the J-test, the peaks family; and the headroom forms, the
# impulse and the square, which it never dithers).
_AT_INPUT_WORD = tuple(_TN.KINDS) + ("multitone", "noise", "slow-sweep", "offset-tone")
_EDGE_KINDS = tuple(k for k in _TN.KINDS if k not in ("zero", "pilot"))   # the tonal kinds a band-edge moves


def _undithered_hz(rate: int, f: float) -> float:
    """The frequency nearest f, f itself first, at which the library makes an undithered tone: neither it nor the
    frequency dac.grid.loop_length moves it to is an exact sub-multiple of the rate [design 5.2]. loop_length takes the
    shortest loop with a co-prime bin within its tolerance, so a tone near a bin of one cycle (a low tone at a high
    rate: 20 Hz at 96 kHz) is made there whatever is asked within that tolerance; it is moved clear of it. Steps of
    TONE_STEP up to TONE_MOVE_MOST either way; f itself when none serves (the library's refusal then names it)."""
    for i in range(int(round(TONE_MOVE_MOST / TONE_STEP)) * 2 + 1):
        g = f * (1.0 + TONE_STEP * ((i + 1) // 2) * (1 if i % 2 else -1))
        try:
            n, k = _G.loop_length(rate, g)
        except ValueError:
            return f                           # outside the band: the library's own refusal says so
        if not (_G.is_exact_submultiple(rate, g) or _G.is_exact_submultiple(rate, _G.bin_freq(rate, n, k))):
            return g
    return f


def _zero_plans(P: _Pcm, d: Dict[str, Any]) -> List[Plan]:
    """Digital zero as dac.zero asks [design Decision 17]: dither alone [AES17 3.14], all-zero codes
    [design 5.3; Dunn AN-5 p. 105], or both. Neither has a tone to time the DAC's clock by, so both play between pilots
    [design 8.5]."""
    out = []
    z = str(d.get("zero", "Both"))
    if z in ("Dither alone (AES17)", "Both"):
        out.append(P.plan("zero", "zero", dither="tpdf", zero="dither", pilots=True))
    if z in ("All-zero codes", "Both"):
        out.append(P.plan("zero:codes", "zero", dither="off", zero="codes", pilots=True))
    return out


def _idle_zero(P: _Pcm) -> Plan:
    """Digital zero as [AES17 3.14] defines it, dither alone between pilots, whatever dac.zero and dac.dither say: the
    idle channel noise [AES17 6.4.2] that [AES17 6.3.7] and [AES17 6.4.5] measure first."""
    return P.plan("zero", "zero", dither="tpdf", zero="dither", pilots=True)


def _points(g: dict, kind: str, P: _Pcm) -> List[float]:
    """The stepped tones of a group (engine.step_points), each under the band-edge and well under half the rate."""
    top = min(P.edge * 1.001, 0.49 * P.rate)
    return [float(f) for f in E.step_points(g, kind) if 0 < float(f) <= top]


SWEEP_STEPS = {"ISO": "octave", "ISO3": "third"}        # the points' choice that is AES17's own sweep, by its steps


def _sweep(g: dict, kind: str, P: _Pcm, *, ref: bool) -> List[float]:
    """The tones of a clause that sweeps from 20 Hz to the upper band-edge ([AES17 6.2.3, 6.3.2]: steps of an octave
    at most, 997 Hz among them; [AES17 6.5.2] alike): with the points' choice 'ISO', dac.grid.aes17_sweep by octaves,
    with 'ISO3' by third octaves ([AES17 5.4] Table 3, with 20 Hz and the band-edge as its ends [design errata E5]),
    the page's From and To aside (a digital source sweeps the band the clause names); any other choice keeps the
    person's points (within the band-edge and 0.49 of the rate, _points) with 20 Hz, the sweep's top
    (dac.grid.aes17_top) and, with ref, 997 Hz added where missing [design errata E5]."""
    step = SWEEP_STEPS.get(str(g.get("pts")))
    if step is not None:
        return [float(f) for f in _G.aes17_sweep(step, P.edge, P.rate)]
    pts = _points(g, kind, P)
    top = _G.aes17_top(P.edge, P.rate)
    slack = _G.AES17_SWEEP_SLACK
    add = []
    if not any(f <= _G.AES17_LOW_HZ * (1.0 + slack) for f in pts):
        add.append(_G.AES17_LOW_HZ)
    if not any(f >= top * (1.0 - slack) for f in pts):
        add.append(top)
    if ref and not any(abs(f - REF_HZ) <= _G.AES17_REF_SLACK * REF_HZ for f in pts):
        add.append(REF_HZ)
    return sorted(set(pts) | set(add))


def _dac_plans(P: _Pcm, d, s) -> List[Plan]:
    """The device check [design 12.3, 6.2, 9.1]: the quiet tone on each channel alone [design 12.3]; the rate-check tone
    [design 5.3, 6.2]; 997 Hz at -20 dB re L1 for the gain [design 9.1; Dunn AN-5 pp. 84-85]. The tone is -20 dB re L1,
    the level of [AES17 6.2.4]'s gain matching, which shares the part; the gain is scaled by the tone's own level, so it
    equals [design 9.1]'s -20 dBFS reading when L1 is full scale. The ladder L1 and L2 are found on
    [AES17 6.2.1, 6.2.6]; digital zero [design Decision 17]; with dac.checks "All", the word-length checks of
    [design 6.2]: the toggle from 12 bits a bit at a time [AES17 6.7.3 b], the sub-LSB tone, the low-level tone dithered
    for N + 1 and N bits [design Appendix B; Dunn AN-5 pp. 124-125] and the low-bits pair [Dunn AN-5 p. 137]."""
    out = [P.sine("left", QUIET_DBFS, channels="L"), P.sine("right", QUIET_DBFS, channels="R"),
           P.plan("ratecheck", "ratecheck"), P.sine("t20", P.l1 - 20.0)]
    out += [P.sine(f"ladder:{_nm(x)}", x) for x in LADDER_DBFS]
    out += _zero_plans(P, d)
    if str(d.get("checks", "All")) == "All":
        out += [P.plan(f"toggle:{n}", "toggle", n_bits=n) for n in range(_T.WORDLEN_FROM_BITS, P.bits + 1)]
        if P.bits >= 24:                       # the sub-LSB tone is defined at 24 bits [design 5.3]
            out.append(P.plan("sublsb", "sublsb", bits=24, pilots=True))
        n = 16 if P.bits > 16 else P.bits - 1  # [design Appendix B]'s truncation rows: N + 1 bits dithered, the path
                                               # keeping N
        out.append(P.plan("n1", "lowlevel-dithered", bits=n + 1, dither="tpdf", n_bits=n, pilots=True))
        out.append(P.plan("n", "lowlevel-dithered", bits=n, dither="tpdf", pilots=True))
        # the low-bits pair [Dunn AN-5 p. 137] in the four bits under the N a path keeps, so that its rounding to N
        # shows [design 6.2, Appendix B]; in the bottom of a longer word every sample would lie under half an N-bit LSB
        low = min(n + _EX.LOWBITS_DEFAULT, P.bits)
        out.append(P.plan("lowbits:offset", "lowbits", bits=low, offset=True, pilots=True))
        out.append(P.plan("lowbits:plain", "lowbits", bits=low, offset=False, pilots=True))
    return out


def _thd_plans(P: _Pcm, d, s) -> List[Plan]:
    """Level & distortion [design 12.4]: 997 Hz at THD_LEVELS re L1 for THD+N [AES17 6.3.1], dynamic range
    [AES17 6.4.1], gain matching [AES17 6.2.4] and X1 to X3 [design 10.2]; the polarity signals [AES17 6.2.8]; and
    with dac.checks "All", K4's known-distortion parts [design 10.4 K4]."""
    from qa403 import measure as _QM
    # [design 10.2 X3]: the 468-weighted quasi-peak reading of t60 [BS.468-4 §2] starts a second in
    # (qa403.measure.QP_SETTLE_S) and needs as long again after it, so t60 reads that long at least, whatever
    # dac.acquisitionS is
    qp_s = T60_QP_SETTLES * _QM.QP_SETTLE_S
    out = []
    # [design 7.2 item 2]: a second reading one range up (and the first again) at every level harmonics are reported
    # from
    for db in THD_LEVELS:
        p = P.sine(f"t{_nm(-db)}", P.l1 + db, ranges="two")
        if db == -60.0 and p.seconds < qp_s:
            p = dataclasses.replace(p, seconds=qp_s)
        out.append(p)
    out.insert(0, out.pop(1))                  # t1 first: on the first range chosen [design 12.3]
    from dac.meas import aes17 as _A
    # [AES17 6.2.8; design errata E7]: every polarity signal at -20 dB re L1: the two-tone signal (method b), and the
    # burst, 5 cycles on and 20 off (method a), between pilots, since a gated tone is no sine to fit the DAC's clock
    # or check its blocks by [design 8.5]
    out.append(P.plan("pol:two-tone", "polarity-two-tone", level=P.l1 + _A.POLARITY_LEVEL_DB))
    out.append(P.plan("pol:burst", "polarity-burst", level=P.l1 + _A.POLARITY_LEVEL_DB, pilots=True))
    if str(d.get("checks", "All")) == "All":
        # [design 10.4 K4]: the known-distortion parts, read by dac.meas.checks.k4_known (its circle needs
        # KNOWN_MIN_PHASES)
        out += [P.plan(f"known:{_nm(deg)}", "known-distortion", level=P.l1 + KNOWN_LEVEL_DB, freq=REF_HZ, h=KNOWN_H,
                       ratio_db=KNOWN_RATIO_DBC, phase_deg=float(deg), level_of="tone", other_hz=KNOWN_OTHER_HZ)
                for deg in KNOWN_PHASES_DEG]
    return out


@dataclass
class _Stab:
    """The trend's readings [AES17 6.2.5]: how many, how far apart, and the time they span against the time asked
    (the span is the readings less one times the interval [design errata E9])."""
    count: int
    step_s: float
    asked_s: float

    @property
    def covered_s(self) -> float:
        return (self.count - 1) * self.step_s

    def to_json(self) -> Dict[str, Any]:
        return {"readings": self.count, "stepS": self.step_s, "durationAskedS": self.asked_s,
                "durationCoveredS": self.covered_s}


STAB_SPREAD_WORDS = ("{n} readings at most fit in one run: they are taken {step} apart, not {every}, so that they "
                     "span the {asked} asked.")
STAB_TOO_LONG_WORDS = ('Data logging takes {n} readings at most, at most {gap} apart: a run spans {longest} at '
                       'most at this spacing. Shorten Measurement duration to {longest} or less.')


def _stab(s: dict, acquisition_s: float) -> _Stab:
    """The stab parts' count and spacing: readings `every` apart (at least a reading's length), spread wider where
    STAB_MOST of them would not span the duration asked, but never wider than the minute of [AES17 6.2.5] (or
    `every`, when that is set wider); a duration no spacing allowed spans is refused, naming the longest."""
    g = _group(s, "trend")
    asked = max(0.0, float(g.get("duration") or 0.0))
    every = float(g.get("every") or 0.0)
    from dac.meas import aes17more as _AM
    base = max(every, acquisition_s)
    widest = max(base, _AM.STAB_GAP_S)
    longest = (STAB_MOST - 1) * widest
    if asked > longest * (1 + 1e-9):
        raise E.MeasureError(STAB_TOO_LONG_WORDS.format(n=STAB_MOST, gap=_X.num(widest, "s"),
                                                        longest=_X.num(longest, "s")))
    step = max(base, asked / (STAB_MOST - 1))
    count = max(2, int(math.ceil(asked / step - 1e-9)) + 1)
    return _Stab(int(min(STAB_MOST, count)), float(step), asked)


def _oob_plans(P: _Pcm, d, s, l1_known: Optional[float]) -> List[Plan]:
    """Out of band [design 12.4], by oob.what: digital zero for out-of-band noise [AES17 6.4.3, 3.14]; the reference
    and the swept tones for images [AES17 6.6.7]; the filter's response [design 10.2 X10]; one high tone seen wide
    [design 10.2 X9]; peaks between samples and headroom [design 10.2 X12], with the tone 3 dB over L1 where L1 leaves
    room [AES17 6.6.8; design 10.1]; impulse and step [design 10.2 X11]; compression against frequency
    [design 10.2 X25]."""
    from dac.meas import aes17more as _AM
    what = str(_group(s, "oob").get("what"))
    every = what == "All"
    out: List[Plan] = []
    if every or what == "Out-of-band noise":
        out += [p for p in _zero_plans(P, d) if p.name == "zero"] or [P.plan("zero", "zero", dither="tpdf",
                                                                             zero="dither", pilots=True)]
    if every or what == "Images":
        out.append(P.sine("t20", P.l1 + _AM.IMAGES_LEVEL_DB))
        # [AES17 6.6.7; design errata E5]: from 20 Hz to the upper band-edge, both ends added to Table 3's
        # third-octave series, in steps of a third of an octave at most
        for f in _G.aes17_sweep("third", P.edge, P.rate):
            out.append(P.sine(f"image:{_nm(f)}", P.l1 + _AM.IMAGES_LEVEL_DB, freq=f))
    if every or what == "Filter response":
        out.append(P.sine(f"filter:{_nm(REF_HZ)}", FILTER_DBFS))
        k = 0
        while FILTER_FROM_SHARE + k * FILTER_STEP_SHARE <= FILTER_TO_SHARE + 1e-9:
            f = round((FILTER_FROM_SHARE + k * FILTER_STEP_SHARE) * P.rate, 1)
            out.append(P.sine(f"filter:{_nm(f)}", FILTER_DBFS, freq=f))
            k += 1
        out.append(P.averaged("noise:periodic", "noise", level=FILTER_DBFS, periodic=True, hi_hz=0.5 * P.rate,
                              pilots=True))
    if every or what == "One high tone":
        out.append(P.sine("wide", float(d.get("level", -1.0)), freq=WIDE_HZ))
    if every or what == "Peaks and headroom":
        out += [P.plan(f"peaks:{k}", "peaks-between", divisor=k) for k in PEAKS_DIVISORS]
        out.append(P.plan("peaks:ref", "peaks-between", divisor=4, level=PEAKS_REF_DBFS))
        out += [P.plan(f"peaks:ref:{k}", "peaks-between", divisor=k, level=_peaks_over_db(k) - PEAKS_REF_UNDER_DB)
                for k in PEAKS_DIVISORS if k != 4]
        out += [P.plan(f"headroom:square:{_nm(fr)}", "headroom-square", fraction=fr) for fr in HEADROOM_FRACTIONS]
        out += [P.plan(f"headroom:mls:{_nm(fr)}", "headroom-mls", fraction=fr, pilots=True) for fr in HEADROOM_FRACTIONS]
        if l1_known is not None and l1_known <= -_AM.OVERLOAD_MIN_UNDER_FS_DB:
            out.append(P.sine("over", l1_known + _AM.OVERLOAD_OVER_DB))
    if every or what == "Impulse and step":
        out.append(P.averaged("impulse", "impulse", pilots=True))
        # the square between pilots as the impulse is [design 8.5; design errata E19]: it is no sine, so its
        # continuity is judged by its pilots and its periods, not by a block check made for a sine; about 2.3 s more
        # to play
        out.append(P.plan("square", "square", pilots=True))
    if every or what == "Compression against frequency":
        for f in _G.aes17_frequencies("octave", top_hz=P.edge):
            if f < 0.49 * P.rate:
                for db in SWEEP_LEVELS:
                    out.append(P.sine(f"sweep{_nm(-db)}:{_nm(f)}", db, freq=f))
    return _unique(out)


def _peaks_over_db(d: int) -> float:
    """The peaks-between form's peak at divisor d, dB over full scale, its largest samples on the highest code
    [design 5.3]: 20 log10(1 / cos(pi / d)), +3.01, +1.25 and +0.69 dB at 4, 6 and 8."""
    return 20.0 * math.log10(1.0 / math.cos(math.pi / d))


def _lowlevel_plans(P: _Pcm, d, s) -> List[Plan]:
    """Low level [design 12.4], by lowlevel.what: the low-level tone [design 10.2 X6, 5.3]; the staircase
    [design 10.2 X7; AP 2700 pp. 113-114]; tones on offsets and the idle-tone sweep with its floor [design 10.2 X8];
    truncation inside the DAC [design 10.2 X27; Dunn AN-5 p. 67]."""
    from dac.meas import lowlevel as _LL
    g = _group(s, "lowlevel")
    what = str(g.get("what"))
    every = what == "All"
    out: List[Plan] = []
    if every or what == "Low-level tone":
        if str(g.get("toneAt", LOWTONE_AT[0])) == LOWTONE_AT[1]:
            f, secs = _lowtone_clear(P.rate, P.acquisition_s)
            out.append(Plan("lowtone", P.spec("lowlevel-undithered", freq=f), seconds=secs, ranges="one",
                            pilots=True))
        else:
            out.append(P.plan("lowtone", "lowlevel-undithered", pilots=True))
    if every or what == "Staircase":
        # [design 10.2 X7] is a period average on the DAC's grid: the staircase has no tone to fit the clock by, so
        # pilots [design 8.5]
        out.append(P.averaged("staircase", "staircase", pilots=True))
    if every or what == "Tone on an offset":
        for asked, lsb in _offset_lsbs(P, g):
            out.append(P.plan(f"offset:{lsb}", "offset-tone", offset_lsb=lsb))
    if every or what == "Idle tones":
        out.append(P.plan("slow", "slow-sweep", under_tone=False, pilots=True))
        out.append(P.plan("slow:under", "slow-sweep", under_tone=True))
        # [design 10.2 X8]'s floor, quoted with a tone playing so that no mute is involved
        out.append(P.sine(_LL.FLOOR_PART, _LL.FLOOR_DBFS, freq=FLOOR_HZ, dither="tpdf", pilots=True))
    if every or what == "Truncation":
        out.append(P.sine("trunc", TRUNC_DBFS, dither="tpdf"))
    return _unique(out)


def _offset_fractions(g: Dict[str, Any]) -> List[float]:
    """The offsets asked, fractions of full scale: lowlevel.offsetPlan's three (1/2, 1/4, 1/8), or lowlevel.offset."""
    if str(g.get("offsetPlan", OFFSET_PLANS[0])) == OFFSET_PLANS[1]:
        x = float(g.get("offset", OFFSET_FRACTIONS[0]))
        lo, hi = _EX.OFFSET_TONE_RANGE
        return [min(max(x, lo), hi)]
    return [float(x) for x in OFFSET_FRACTIONS]


def _offset_lsbs(P: _Pcm, g: Dict[str, Any]) -> List[Tuple[int, int]]:
    """(asked, played) offsets in LSBs of the stream's word, asked = round(x 2^(bits-1)): played is asked, or where the
    sum of the offset, the tone's peak and the dither's 1 LSB would pass full scale (the sum is held within full scale
    [design errata, "Decisions made after version 1.12"; AP 2700 p. 106]), the largest offset that fits, as
    dac.signals.exact.offset_limits gives it, in whole LSBs, a further LSB in while the tone's true peak still passes
    it. Each played offset once."""
    from dac.errors import SignalRefused
    from dac import signals as _S
    bits = P.bits_for("offset-tone")       # the DAC's input word length when dithered at it [design 5.2; errata E8]
    fs = float(2 ** (bits - 1))
    amp = 10.0 ** (_EX.OFFSET_TONE_DBFS / 20.0) * fs
    dithered = P.dither == "tpdf"
    lo, hi = _EX.offset_limits(bits, amp, dithered)
    out, seen = [], set()
    for x in _offset_fractions(g):
        asked = int(round(x * fs))
        lsb = min(max(asked, int(math.ceil(lo))), int(math.floor(hi)))
        for _ in range(_EX.OFFSET_TONE_TRIES):
            if lsb == asked:
                break
            try:
                _S.make(P.spec("offset-tone", offset_lsb=lsb))
                break
            except SignalRefused as e:
                if e.code != "over_full_scale":
                    raise
                lsb += -1 if lsb > 0 else 1
        if lsb not in seen:
            seen.add(lsb)
            out.append((asked, lsb))
    return out


LOWTONE_MOST_PERIODS = 1 << 20         # the exact loop's longest (dac.signals.exact holds a tone exactly under this)


def _lowtone_clear(rate: int, read_s: float) -> Tuple[float, float]:
    """(frequency, seconds): the low-level tone's frequency nearest 1 kHz whose exact loop (k cycles in N frames, k
    and N co-prime) keeps [design 5.1]'s list (50 and 60 Hz to the fifth harmonic, the USB frame rates) more than
    MAINS_CLEAR_BINS bins of the averaged record clear of its own bins (dac.grid.mains_clear), in a reading of
    dac.acquisitionS, doubled (AVERAGED_LONGER_TRIES at most) where none fits, as averaged parts are. Candidates nearest 1 kHz
    are tried first; a MeasureError (the person can lengthen dac.acquisitionS) when none fits even at the longest reading."""
    secs = float(read_s)
    for _ in range(AVERAGED_LONGER_TRIES + 1):
        most = min(LOWTONE_MOST_PERIODS, int(secs * rate // (2 * _T.MAINS_CLEAR_BINS + 2)))
        if most >= 2:
            n = np.arange(2, most + 1, dtype=np.int64)
            k0 = np.floor(LOWTONE_HZ * n / rate).astype(np.int64)
            cands = []
            for k in (k0, k0 + 1):
                ok = (k >= 1) & (2 * k < n) & (np.gcd(k, n) == 1)
                cands.append(np.stack([k[ok], n[ok]], axis=1))
            kn = np.concatenate(cands)
            f = kn[:, 0] * float(rate) / kn[:, 1]
            order = np.lexsort((kn[:, 1], np.abs(f - LOWTONE_HZ)))
            for i in order:
                k, nn = int(kn[i, 0]), int(kn[i, 1])
                f_k = k * float(rate) / nn
                # the frequency as a description carries it (a float) must give this loop back: the library finds the
                # exact loop from it as dac.signals.exact does, a fraction of denominator up to 2^40
                if Fraction(f_k).limit_denominator(1 << 40) / rate != Fraction(k, nn):
                    continue
                if _G.mains_clear(rate, nn, record_s=secs):
                    return f_k, secs
        secs *= 2.0
    raise E.MeasureError(f"The low-level tone: no frequency near {_X.num(LOWTONE_HZ, 'Hz')} keeps the mains and USB lines clear "
                         f"of its bins in a reading of {_X.num(secs / 2.0, 's')}")


def _jtest_plans(P: _Pcm, d, s) -> List[Plan]:
    """J-test [design 12.4]: the J-test and its control
    [design 5.3, 10.2 X14; Dunn & Dennis 1994 §2.6; Dunn AN-5 p. 32], and the high and mid-band tones read as jitter
    [design 10.2 X15]."""
    bits = min(int(_group(s, "jtest").get("bits") or 24), P.bits)
    lvl = float(d.get("level", -1.0))
    hi = min(JITTER_HI_HZ, 0.45 * P.rate)
    # [design 10.2 X15]: the high tone again JITTER_LOWER_DB lower (named hi:<hz>:<dB>, as lowlevel.x15_jitter reads it)
    # to see the sidebands scale with level, and digital zero (dither alone) so that a line that stays there is not
    # called jitter
    return [P.plan("jtest", "jtest", bits=bits), P.plan("jtest:control", "jtest-control", bits=bits),
            P.sine(f"hi:{_nm(JITTER_HI_HZ)}", lvl, freq=hi),
            P.sine(f"hi:{_nm(JITTER_HI_HZ)}:{_nm(JITTER_LOWER_DB)}", lvl + JITTER_LOWER_DB, freq=hi),
            P.sine(f"mid:{_nm(JITTER_MID_HZ)}", lvl, freq=JITTER_MID_HZ),
            _idle_zero(P)]


RESPONSE_PART = "irsweep"                 # (no plain word: a part's name is worded wherever a sentence holds it)
RESPONSE_BITS = 24


def _response_plans(P: _Pcm, d, s) -> List[Plan]:
    """The impulse and step response (dac.signals.response): one part, the whole of it one reading. 24 bits and dithered
    whatever the DAC page's format says, for the floor under the envelope is this signal's own."""
    from dac import signals as _S
    from dac.signals import response as _SR
    g = _group(s, "impulse")
    p = P.plan(RESPONSE_PART, _SR.KIND, level=float(g["level"]), bits=RESPONSE_BITS, dither="tpdf",
               windowS=float(g["window"]), sweeps=int(g["sweeps"]), f1=float(g["start"]), lengthS=float(g["length"]),
               direction=str(g["direction"]))
    try:
        lay = _SR.layout(p.spec)
    except ValueError as e:
        raise E.MeasureError(f"{_title('impulse')}: {e}.") from None
    return [dataclasses.replace(p, seconds=lay.reading_s(READ_LEAD_S))]


def _plays_once(sent: Any) -> bool:
    """Whether a signal is played and read once from end to end (dac.signals.response)."""
    return bool(getattr(sent, "once", False))


CODE_ONCE_TOO_LONG = "dac_file_too_long"
# (what is recorded, from the start mark to the end mark: shorter than the file, whose whole length the page gives)
ONCE_TOO_LONG_WORDS = ("The sweeps, marks and silences of the test file last {secs}, but one recording at {rate} holds {most}. "
                       "{fit}Choose {ways}.")
ONCE_FIT_WORDS = "With this time window and sweep length, up to {n} sweeps fit. "
ONCE_FIT_ONE_WORDS = "With this time window and sweep length, only one sweep fits. "
ONCE_WAYS = ("fewer sweep averages", "a shorter time window", "a shorter sweep", "an analyzer sample rate of 192 kHz")


def _once_room_s(fs: int) -> float:
    """The longest reading of a signal played once that one recording at fs holds, s: a recording that begins on its header
    holds the header, the longest wait for a player and its lead-in too."""
    from dac.files import header as _H
    return _RUN.MAX_FRAMES / float(fs) - (PLAY_AFTER_S + PLAY_START_MOST_S + max(x[1] for x in LEAD_INS)
                                          + _H.header_seconds() + READ_LEAD_S + 1.0)


def _once_most_sweeps(plan: Plan, fs: int) -> int:
    """The most sweep averages the page offers that fit in one recording at fs with this plan's window and sweep; 0 where not
    even one does."""
    from dac.signals import response as _SR
    room = _once_room_s(fs)
    fit = [n for n in ST.SCHEMA["impulse"]["sweeps"].choices
           if _SR.layout(plan.spec.with_(params=dict(plan.spec.params, sweeps=int(n)))).reading_s(READ_LEAD_S) <= room]
    return int(max(fit, default=0))


def _once_too_long(plan: Plan, fs: int) -> str:
    """Why a signal played once cannot be recorded whole at fs, or ""."""
    room = _once_room_s(fs)
    if float(plan.seconds) <= room:
        return ""
    n = _once_most_sweeps(plan, fs)
    ways = ONCE_WAYS[0 if n else 1:4 if fs > _T.CAPTURE_RATE_DEFAULT else 3]
    return ONCE_TOO_LONG_WORDS.format(secs=_X.num(float(plan.seconds), "s"), rate=_X.num(fs / 1000.0, "kHz"),
                                      most=_X.num(room, "s"), fit="" if n < 1 else ONCE_FIT_ONE_WORDS if n == 1 else ONCE_FIT_WORDS.format(n=n),
                                      ways=", ".join(ways[:-1]) + " or " + ways[-1])


def _unique(ps: Sequence[Plan]) -> List[Plan]:
    seen, out = set(), []
    for p in ps:
        if p.name not in seen:
            seen.add(p.name)
            out.append(p)
    return out


PCM_T0_DBFS = 0.0                      # [design 9.2]: the DSD-to-PCM offset is read against the output at PCM full
                                       # scale


def _dsd_levels_up(top: float) -> List[float]:
    """[design 10.3 S2]: the levels above 0 dB SA-CD, in steps of dac.meas.dsd.S2_STEP_DB up to the profile's measured
    highest level (render refuses above it), that highest itself last."""
    from dac.meas import dsd as _D
    out, x = [], _D.S2_STEP_DB
    while x < top - 1e-6:
        out.append(round(x, 2))
        x += _D.S2_STEP_DB
    if top > 1e-6:
        out.append(round(top, 2))
    return out


def _dsd_plans(meas: str, d: Dict[str, Any], s: dict) -> List[Plan]:
    """The dsd: parts for a run in DSD, as dac.meas.dsd's procedures read them [design 10.3]: levels in dB SA-CD
    (0 dB SA-CD, a sine peaking at half the maximum DSD level, is the reference [SA-CD Part 2 D.2; design 5.4, 9.2]),
    tones at 1 kHz ([design 9.2]'s reference frequency, where AES17 uses 997 Hz), the profile from dac.profile. On the
    audio-device route the device check and thd also play pcm:t0, PCM full scale on the same DoP stream as plain PCM
    words (a receiver leaves DSD mode on one missing marker [DoP 1.1 §4; design 4.4]), for the DSD-to-PCM offset
    [design 10.3 S1]; a test file holds one format, so the file route has no pcm:t0 (S1 then takes PCM full scale
    from L2 at L1 or dac.fullScaleV)."""
    from dac.dsd import profiles as _PR
    from dac.files import dop as _DOP
    from dac.meas import dsd as _D
    rate = int(d["dsdRate"])
    prof = PROFILE_NAMES.get(str(d.get("profile")), "quiet")
    other = "high-level" if prof == "quiet" else "quiet"
    seed, acquisition_s = int(d.get("seed", 1)), float(d.get("acquisitionS", _T.ACQUISITION_S_DEFAULT))
    ref = float(_D.REF_HZ)

    def sp(part, kind, level=None, freq=None, profile=None, **params):
        spec = _M.spec(kind, rate, bits=1, fmt="dsd", profile=profile or prof, seed=seed, dither="tpdf",
                       zero="dither", level=None if level is None else float(level),
                       freq=None if freq is None else float(freq), params=params)
        return Plan(part, spec, seconds=acquisition_s, ranges="one")

    t = {db: sp(f"dsd:t{_nm(-db)}", "sine", db, ref) for db in (0.0, -20.0, -60.0)}
    zero, silence = sp("dsd:zero", "zero"), sp("dsd:silence", "silence")
    pol = sp("dsd:pol", "polarity-two-tone", -1.0, ref)      # f and 2f at 1 kHz: a short period
    pcm: List[Plan] = []
    if str(d.get("source")) == "Audio device":
        pcm = [Plan("pcm:t0", _M.spec("sine", _DOP.carrier_rate(rate), bits=24, level=PCM_T0_DBFS, freq=ref,
                                      dither="tpdf", zero="dither", seed=seed), seconds=acquisition_s, ranges="one")]
    edge = float(d.get("bandEdge", _T.UPPER_BAND_EDGE_HZ))
    # [design 10.3 S2, 9.2, 5.5]: up to +3.10 dB SA-CD, the format's highest peak level [SA-CD Part 2 D.3.1]; the levels
    # above the chosen profile's measured highest are played with the other profile where it reaches higher (a quiet
    # profile stops short of +3.10, the high-level one reaches it)
    own_top = float(_PR.profile(prof, rate).highest_db_sacd)
    other_top = float(_PR.profile(other, rate).highest_db_sacd)
    top = min(max(own_top, other_top), _D.TOP_DB_SACD)

    def lvl_profile(db: float) -> str:
        return prof if db <= own_top + 1e-9 else other

    # [design 10.3 S7, S3] against frequency (by the method of [AES17 6.2.3]): 20 Hz to the band-edge in octaves, under
    # the PCM family's half rate the renderer describes a tone on (dac.grid.aes17_sweep), 1 kHz ([design 9.2]'s
    # reference) in place of 997 Hz
    from dac.dsd.render import family_rate
    freqs = sorted({ref if abs(f - _G.AES17_REF_HZ) < 5.0 else float(f)
                    for f in _G.aes17_sweep("octave", top_hz=edge, rate=family_rate(rate))})
    table = {
        "dac": [t[0.0], t[-20.0], t[-60.0], zero, silence, pol] + pcm,
        "thd": [t[0.0], t[-20.0], t[-60.0], pol] + pcm,
        "noise": [zero, silence, t[-60.0], t[0.0]],
        "tvf": [sp(f"dsd:f:{_nm(f)}", "sine", _D.S3_FREQ_LEVEL_DB, f) for f in freqs] + [t[-20.0]],
        "tvl": [sp(f"dsd:lvl:{_nm(db)}", "sine", db, ref, profile=lvl_profile(db))
                for db in sorted(set(TVL_LEVELS) | set(_dsd_levels_up(top)), reverse=True)],
        "imd": [sp(f"dsd:pair:{n}", "pair", -1.0, name=n) for n in PAIRS_IMD],
        "oob": [zero, silence, t[0.0]],
        "lowlevel": [t[0.0], sp("dsd:profile2:t0", "sine", 0.0, ref, profile=other)] +
                    [sp(f"dsd:lvl:{_nm(db)}", "sine", db, ref) for db in _D.S14_LEVELS_DB],
    }
    if meas not in table:
        raise Refusal(CODE_NOT_BUILT, f"{_title(meas)} has no DSD form yet: choose PCM for it.")
    return _unique(table[meas])


def three_hz(d: Dict[str, Any]) -> Tuple[float, float, float]:
    """The three tones asked under Three-tone frequencies (dac.threeTones), dac.signals.THREE_TONES's first set where
    it names none of them."""
    from dac.signals import THREE_TONES
    return tuple(THREE_TONES.get(str(d.get("threeTones")), next(iter(THREE_TONES.values()))))


def stated_bits(d: Dict[str, Any]) -> Optional[int]:
    """dac.inputBits as stated, a whole number over 0; None when 0 (not stated) or absent."""
    try:
        n = int(d.get("inputBits") or 0)
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def input_word_length(s: dict, levels: Optional[Dict[str, Any]] = None) -> Tuple[Optional[int], str]:
    """The DAC's input word length in force [AES17 3.7] and where it came from: dac.inputBits as stated ("stated"), else
    the bits in use the toggle of [AES17 6.7.3 b] found in the last device check, levels["bitsInUse"] (ctx.dac_levels;
    "toggle"); (None, "") when neither is known."""
    n = stated_bits(dac_settings(s))
    if n is not None:
        return n, "stated"
    try:
        used = int((levels or {}).get("bitsInUse") or 0)
    except (TypeError, ValueError, AttributeError):
        used = 0
    return (used, "toggle") if used > 0 else (None, "")


def _word(d: Dict[str, Any], input_bits: Optional[int]) -> Optional[int]:
    """The word length dithered parts are made at where it is not the stream's: the DAC's input word length when known
    and under the stream's [AES17 5.1.3; design errata E8]; a stated length over the stream's is not used (aes17 departs
    for it)."""
    n = input_bits if input_bits is not None else stated_bits(d)
    try:
        n = int(n) if n is not None else None
    except (TypeError, ValueError):
        n = None
    return n if n is not None and _TN_MIN_BITS <= n < int(d["bits"]) else None


_TN_MIN_BITS = 4                       # the tonal signals need a word of at least this many bits


def lowmod_levels(bits: int) -> List[float]:
    """The levels of [AES17 6.4.5; design errata E2], dB re L1: from aes17more.NOISE_MOD_TOP_DB (-40) down in
    NOISE_MOD_STEP_DB (10 dB) steps to LOWMOD_DOWN_TO_DB for the word length (24 bits' for any other)."""
    from dac.meas import aes17more as _AM
    down = LOWMOD_DOWN_TO_DB.get(int(bits), LOWMOD_DOWN_TO_DB[24])
    out, db = [], float(_AM.NOISE_MOD_TOP_DB)
    while db >= down - 1e-9:
        out.append(db)
        db -= float(_AM.NOISE_MOD_STEP_DB)
    return out


def plans(meas: str, s: dict, *, l1_dbfs: Optional[float] = None, input_bits: Optional[int] = None) -> List[Plan]:
    """What a run of `meas` plays: _parts_of's parts. The entry a run (and the test files written for one) goes
    through; the plan shown before Run (plan_summary) goes through _parts_of itself, so what watches the parts a run
    plays never sees a preview, which builds specifications only and opens and plays nothing."""
    return _parts_of(meas, s, l1_dbfs=l1_dbfs, input_bits=input_bits)


def _parts_of(meas: str, s: dict, *, l1_dbfs: Optional[float] = None, input_bits: Optional[int] = None) -> List[Plan]:
    """The parts measurement `meas` plays, each a dac.run.Plan, from the settings: the dac group's
    rate and word length (or DSD rate and profile), dither, digital zero, reading length and band-edge; the group of
    the measurement itself where it chooses (tvf and xtalk points, tvl, trend, nmod/oob/lowlevel 'what', jtest bits).
    l1_dbfs: the maximum input level found by the last dac run, which levels "re L1" are relative to (None: not
    known, and they are relative to 0 dBFS). input_bits: the DAC's input word length in force (input_word_length;
    None: dac.inputBits as stated, if it is): where it is under the stream's, every dithered tonal part made at the
    stream's length is made at it instead [AES17 5.1.3, 3.7; design errata E8]."""
    d = dac_settings(s)
    if meas == CHECK384 and d.get("format") == "DSD":
        raise E.MeasureError(CHECK384_PCM_WORDS)
    if d.get("format") == "DSD":
        return _dsd_plans(meas, d, s)
    l1 = float(l1_dbfs) if l1_dbfs is not None else 0.0
    P = _Pcm(rate=int(d["rate"]), bits=int(d["bits"]), dither="tpdf" if d.get("dither") == "Triangular" else "off",
             seed=int(d.get("seed", 1)), acquisition_s=float(d.get("acquisitionS", _T.ACQUISITION_S_DEFAULT)), l1=l1,
             edge=float(d.get("bandEdge", _T.UPPER_BAND_EDGE_HZ)), word=_word(d, input_bits))
    if meas == CHECK384:
        # the analyzer's own 384 kHz check, its part with a DAC (app.check384): a 997 Hz tone and a 19.1 kHz tone, each
        # read at 192 kHz and then at 384 kHz by the same plans played again
        from . import check384 as _CK
        return [P.sine(_CK.PART_ID["t1k"], l1 + _CK.TONE_DB_RE_L1, _CK.TONE_HZ),
                P.sine(_CK.PART_ID["t1kL"], l1 + _CK.TONE_DB_RE_L1, _CK.TONE_HZ, channels="L"),
                P.sine(_CK.PART_ID["t20k"], l1 + _CK.HIGH_DB_RE_L1, _CK.HIGH_HZ)]
    if meas == "dac":
        return _dac_plans(P, d, s)
    if meas == "thd":
        return _thd_plans(P, d, s)
    if meas == "noise":
        # idle channel noise [AES17 6.4.2] in the kinds of digital zero asked [design Decision 17], power-line
        # products [AES17 6.5.1], and the -60 dB tone the DAC's own noise is read under [design 10.2 X26]
        return _zero_plans(P, d) + [P.sine("t60", l1 - 60.0)]
    if meas == "tvf":
        # [AES17 6.2.3, 6.3.2; design errata E5]: 20 Hz to the upper band-edge, an octave at most between steps,
        # 997 Hz among them
        pts = _sweep(_group(s, "tvf"), "tvf", P, ref=True)
        from dac.meas import aes17 as _A
        out = []
        for db in TVF_LEVELS:
            fs = list(pts)
            # [AES17 6.2.3]: one of the response's frequencies is 997 Hz, the reference every point is read against;
            # the ISO third-octave points have 1000 Hz, so 997 Hz is played beside them unless a point is within reach
            if db == _A.RESPONSE_LEVEL_DB and not any(abs(f - REF_HZ) <= _A.REF_TOL_HZ for f in fs):
                fs = sorted(fs + [REF_HZ])
            out += [P.sine(f"f:{_nm(f)}:{_nm(db)}", l1 + db, freq=f) for f in fs]
        return out
    if meas == "tvl":
        # [AES17 6.3.7]: the idle channel noise [AES17 6.4.2] first; then [AES17 6.3.3]'s steps, at each of which
        # harmonics are reported with a second reading one range up [design 7.2 item 2]
        out = [_idle_zero(P)] + [P.sine(f"lvl:{_nm(db)}", l1 + db, ranges="two") for db in TVL_LEVELS]
        from dac.meas import aes17more as _AM
        # the floor by the word the tones are dithered at (the DAC's input word length where it is under the
        # stream's): the idle noise the steps go down to is that dither's [AES17 5.1.3]
        down = LIN_DOWN_TO_DB.get(P.bits_for("sine"), LIN_DOWN_TO_DB[24])
        db = _AM.LIN_REF_DB
        while db >= down - 1e-9:
            out.append(P.sine(f"lin:{_nm(db)}", l1 + db))
            db -= _AM.LIN_STEP_DB
        return out
    if meas == "xtalk":
        # [AES17 6.5.2]: 20 Hz to the upper band-edge, an octave at most between steps ([design 10.2 X3]'s full-level
        # parts alike)
        pts = _sweep(_group(s, "xtalk"), "xtalk", P, ref=False)
        # [AES17 6.5.2, 3.14; design 10.1]: the undriven channel carries dither, never all-zero codes, whatever
        # dac.dither says (a DAC that mutes a channel on its own zeros would read impossibly well)
        return [P.sine(f"xt:{_nm(f)}:{ch}", l1 + XTALK_DB, freq=f, channels=ch, dither="tpdf", zero="dither")
                for f in pts for ch in ("L", "R")] + \
               [P.sine(f"xt:{_nm(f)}:{ch}:{_nm(XTALK_FULL_DB)}", l1 + XTALK_FULL_DB, freq=f, channels=ch, dither="tpdf",
                       zero="dither")
                for f in pts for ch in ("L", "R")]
    if meas == "imd":
        from dac.meas import aes17more as _AM
        # [AES17 6.3.5, 6.3.6; design errata E6]: each pair's peak that of a sine at L1; [design 10.2 X16]'s other
        # pairs at dac.level; [AES17 6.8.3]: the multitone ([AES17 A.3; design 10.2 X17]) at -20 dB re L1
        return [P.plan(f"pair:{n}", "pair", level=l1 + _AM.PAIR_LEVEL_DB, name=n) for n in PAIRS_IMD] + \
               [P.plan(f"pair:{n}", "pair", level=float(d.get("level", -1.0)), name=n) for n in PAIRS_X16] + \
               [P.averaged("multitone", "multitone", level=l1 + _AM.PHASE_LEVEL_DB)] + \
               [P.plan(THREE_PART, "three-tone", level=THREE_DBFS, **dict(zip(("f1", "f2", "f3"), three_hz(d))))]
    if meas == "trend":
        from dac.meas import aes17more as _AM
        # [AES17 6.2.5]: 997 Hz at -6 dB re L1, read at most a minute apart
        return [P.sine(f"stab:{k}", l1 + _AM.STAB_LEVEL_DB) for k in range(_stab(s, P.acquisition_s).count)]
    if meas == "nmod":
        from dac.meas import aes17more as _AM
        what = str(_group(s, "nmod").get("what"))
        out = []
        if what in ("Signal modulation (6.4.4)", "Both"):
            # [AES17 6.4.4]: 0.4999 of the upper band-edge, 5 dB under full scale (the signal library's sigmod)
            out.append(P.plan("sigmod", "sigmod", band_edge_hz=P.edge))
        if what in ("Low-level noise modulation (6.4.5)", "Both"):
            # [AES17 6.4.5; design errata E2]: the idle channel noise measured first, then the levels on down
            # (lowmod_levels)
            out.append(_idle_zero(P))
            # the floor by the word the tone is dithered at, as tvl's (the idle noise is that dither's)
            out += [P.sine(f"lowmod:{_nm(db)}", l1 + db, freq=_AM.NOISE_MOD_FREQ_HZ)
                    for db in lowmod_levels(P.bits_for("sine"))]
        return out
    if meas == "oob":
        return _oob_plans(P, d, s, l1_dbfs)
    if meas == "lowlevel":
        return _lowlevel_plans(P, d, s)
    if meas == "jtest":
        return _jtest_plans(P, d, s)
    if meas == "impulse":
        return _response_plans(P, d, s)
    raise ValueError(f"{meas!r} plays no digital signal: it is not one of {', '.join(DAC_ONLY + DAC_CAPABLE)}")


PLANNED = ("tvf", "xtalk", "trend", "impulse", "lowlevel")      # the converter runs whose plan the window shows before Run (plan_summary)


def plan_summary(meas: str, s: dict, *, input_bits: Optional[int] = None,
                 levels: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """What a converter run of `meas` will play under settings `s`, for the window before Run, worked out by plans()
    itself (never a second copy of its arithmetic): {"points": n, "parts": k} for a sweep (tvf, xtalk), the tones it plays
    (the sweep's points with what the standard adds, 997 Hz at the response level among them) and the parts played;
    {"samples": n, "spacingS": s, "parts": k} for Data logging; {"sweepS", "fileS", "parts", "captureHz", "mostSweeps", "tooLong", "secondEchoS"}
    for the impulse and step response: its one test file's sweep and its whole length, header and all, the most sweep
    averages that fit in one recording at the analyzer's sample rate, why it fits in none (words, or None), and how far from
    the peak the second harmonic's echo lies; {"offsets": [{"asked", "played", "lowered", "volts",
    "from"}]} for Low-level signals, the DC offsets of its tones (none where the test chosen, or DSD, plays none);
    {"refused": words} where plans() refuses, in its own words; None for any other measurement. input_bits: the DAC's input
    word length in force, as plans() takes it; levels: the last DAC check's L1 and L2, as the run has them (ctx.dac_levels)."""
    if meas not in PLANNED:
        return None
    if meas == "lowlevel":
        return {"offsets": _offsets_planned(s, input_bits, levels)}
    try:
        ps = _parts_of(meas, s)                         # (specifications only: nothing opened, nothing played)
    except (E.MeasureError, ValueError) as e:
        return {"refused": str(getattr(e, "words", None) or e)}
    if meas == "trend":
        d = dac_settings(s)
        st = _stab(s, float(d.get("acquisitionS", _T.ACQUISITION_S_DEFAULT)))
        return {"samples": sum(1 for p in ps if p.name.startswith("stab:")), "spacingS": float(st.step_s), "parts": len(ps)}
    if meas == "impulse":
        from dac.signals import response as _SR
        from dac.files import header as _H
        lay, fs = _SR.layout(ps[0].spec), int(dac_settings(s).get("capture") or _T.CAPTURE_RATE_DEFAULT)
        return {"sweepS": lay.sweep_s, "fileS": _H.header_seconds() + lay.seconds, "parts": len(ps), "captureHz": fs,
                "mostSweeps": _once_most_sweeps(ps[0], fs), "tooLong": _once_too_long(ps[0], fs) or None,
                "secondEchoS": lay.echo_s(2)}
    head = ("f:", "dsd:f:") if meas == "tvf" else ("xt:",)
    # (parts: how many the run plays, each a file or a play of its own: the window's time beside the sweep is that many)
    fs = sorted({float(p.spec.freq) for p in ps if p.name.startswith(head) and p.spec.freq is not None})
    # (0.39.0: its first and last tone too, for the window to say the plan it will play)
    return {"points": len(fs), "parts": len(ps), "firstHz": fs[0] if fs else None, "lastHz": fs[-1] if fs else None}


def _offsets_planned(s: dict, input_bits: Optional[int], levels: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """Each DC offset that a Low-level signals run plays a tone on: as asked, and as played, both as fractions of full scale;
    whether that is lower than asked (more than the rounding to a whole LSB); and the volts DC of the one played at the DAC's
    output, with where they are from ("levels", "maker"), both None where the run states none (offset_volts). As played: what
    _offset_lsbs gives and, within a few LSBs of the largest that fits, what the signal made for it sits on (dac.signals.exact
    takes a last LSB off there where the tone's true peak needs it), as the result reads it."""
    from dac import signals as _S
    d, g = dac_settings(s), _group(s, "lowlevel")
    if d.get("format") == "DSD" or str(g.get("what")) not in ("Tone on an offset", "All"):
        return []
    P = _offset_pcm(d, _word(d, input_bits))
    fs = float(2 ** (P.bits_for("offset-tone") - 1))
    lo, hi = _EX.offset_limits(P.bits_for("offset-tone"), 10.0 ** (_EX.OFFSET_TONE_DBFS / 20.0) * fs, P.dither == "tpdf")
    out = []
    for x, (asked, lsb) in zip(_offset_fractions(g), _offset_lsbs(P, g)):
        if not lo + _EX.OFFSET_TONE_TRIES < lsb < hi - _EX.OFFSET_TONE_TRIES:
            lsb = int(round(float(np.mean(_S.make(P.spec("offset-tone", offset_lsb=lsb)).ideal))))
        v, how = offset_volts(lsb / fs, d, levels)
        out.append({"asked": x, "played": lsb / fs, "lowered": asked != lsb, "volts": v, "from": how or None})
    return out


def _offset_pcm(d: Dict[str, Any], word: Optional[int]) -> _Pcm:
    """What the tone on an offset shares with every PCM part of the run, for its offsets alone."""
    return _Pcm(rate=int(d["rate"]), bits=int(d["bits"]), dither="tpdf" if d.get("dither") == "Triangular" else "off",
                seed=int(d.get("seed", 1)), acquisition_s=1.0, l1=0.0, edge=float(d.get("bandEdge", _T.UPPER_BAND_EDGE_HZ)),
                word=word)


XTALK_DITHER_WORDS = ("Crosstalk keeps dither on in both channels although dither is off for the run: the standard's "
                      'undriven channel carries dither, never all-zero codes, which a DAC could mute on.')
MOVED_WORDS = "{part} plays at {got}: {want} lies over 0.45 of the {rate} rate."
RESPONSE_BITS_WORDS = ("The test file is always 24-bit with triangular dither, so its own noise is below the result. "
                       "The Word length and Dither settings do not apply.")
SHORT_PATH_WORDS = ('At {bits} bits, the two dithered word-length parts ask whether the path keeps {less} bits: a '
                    "{bits}-bit stream can't carry the {more}-bit word that asks whether it keeps all {bits} (the "
                    "standard's table is for 16 bits kept).")
CAPTURE_DEPARTS_WORDS = ('Captured at {got}, not the {asked} DAC work is captured at: the analyzer was at another '
                         'rate when the run began.')
SWEEP_WHOLE_WORDS = ("From a digital source the sweep is AES17 {clause}'s, 20 Hz to {top} by {steps}: the page's Start "
                     "frequency and Stop frequency ({lo} to {hi}) do not narrow it.")
SWEEP_ADDED_WORDS = ("{added} played beside the points chosen: AES17 {clause} sweeps from 20 Hz to the upper band-edge "
                     "in steps of an octave at most{ref}.")
INPUT_WORD_WORDS = ("Dithered at {n} bits, the DAC's input word length ({how}), not the stream's {w}: each dithered "
                    "part was made at {n} bits and played with the stream's lowest {k} bits zero; parts with a word "
                    'length of their own, and the signals defined by their codes, keep theirs.')
INPUT_WORD_OVER_WORDS = ("The DUT input word length, {n} bits as stated, is over the stream's {w}: the stimulus is "
                         "dithered at the stream's {w} bits.")
INPUT_WORD_HOW = {"stated": "as stated", "toggle": "as the 6.7.3 toggle found it in the last device check"}
OFFSET_LOWERED_WORDS = ("The offset asked, {asked} of full scale, with the tone's peak{dith} would pass full scale: "
                        "{part} plays {got} of full scale, the largest that fits.")
LOWTONE_CLEAR_WORDS = ("The low-level tone plays at {f}, the frequency nearest 1 kHz whose loop keeps the mains' "
                       'multiples (50 and 60 Hz to the fifth) and the USB frame rates (1 and 8 kHz) clear of its bins'
                       ' in a reading of {secs}.')
LOWTONE_1K_WORDS = ('The low-level tone plays at 1 kHz, as this test defines it: 1 kHz is also a USB frame rate, so '
                    'interference there averages in step with the tone.')


def _fs_words(x: float) -> str:
    """A fraction of full scale, signed: '+0.5', '−1'."""
    return _X.minus(_X.sig(x, 4, signed=True))


def _sweep_notes(meas: str, s: dict, d: Dict[str, Any], ps: Sequence[Plan]) -> List[str]:
    """tvf's and xtalk's sweep from a digital source: the page's From and To aside where they would have narrowed it,
    or the end points (and 997 Hz) added to points of the person's own."""
    g = _group(s, meas)
    rate, edge = int(d["rate"]), float(d.get("bandEdge", _T.UPPER_BAND_EDGE_HZ))
    top = _G.aes17_top(edge, rate)
    clause = "6.2.3 and 6.3.2" if meas == "tvf" else "6.5.2"
    step = SWEEP_STEPS.get(str(g.get("pts")))
    slack = _G.AES17_SWEEP_SLACK
    if step is not None:
        lo, hi = float(g.get("start") or _G.AES17_LOW_HZ), float(g.get("stop") or top)
        if lo > _G.AES17_LOW_HZ * (1.0 + slack) or hi < top * (1.0 - slack):
            return [SWEEP_WHOLE_WORDS.format(clause=clause, top=_X.num(top, "Hz", n=4),
                                             steps="octaves" if step == "octave" else "third octaves",
                                             lo=_X.num(lo, "Hz", n=4), hi=_X.num(hi, "Hz", n=4))]
        return []
    P = _Pcm(rate=rate, bits=int(d["bits"]), dither="tpdf", seed=1, acquisition_s=1.0, l1=0.0, edge=edge)
    own = set(_points(g, meas, P))
    added = [f for f in _sweep(g, meas, P, ref=meas == "tvf") if f not in own]
    if not added:
        return []
    words = ", ".join(_X.num(f, "Hz", n=4) for f in added)
    return [SWEEP_ADDED_WORDS.format(added=words[0].upper() + words[1:], clause=clause,
                                     ref=", with 997 Hz among them" if meas == "tvf" else "")]


def plan_notes(meas: str, s: dict, ps: Sequence[Plan], *, input_bits: Optional[int] = None) -> List[str]:
    """What a run's parts play otherwise than their names or the settings say, in words for its result. input_bits:
    the DAC's input word length in force, as plans() took it (None: dac.inputBits as stated, if it is)."""
    d = dac_settings(s)
    if d.get("format") == "DSD":
        return _dsd_plan_notes(meas, d, ps)
    out = []
    by = {p.name: p for p in ps}
    if meas == "xtalk" and d.get("dither") != "Triangular":
        out.append(XTALK_DITHER_WORDS)
    hi = by.get(f"hi:{_nm(JITTER_HI_HZ)}")
    if hi is not None and abs(float(hi.spec.freq) - JITTER_HI_HZ) > 1.0:
        out.append(MOVED_WORDS.format(part=hi.name, got=_X.num(float(hi.spec.freq), "Hz", n=5),
                                      want=_X.num(JITTER_HI_HZ, "Hz", n=5), rate=_X.num(int(d["rate"]), "Hz", n=5)))
    n = by.get("n")
    if n is not None and int(n.spec.bits) == int(d["bits"]) - 1:      # no N + 1 bits to spare over the format's
        b = int(d["bits"])
        out.append(SHORT_PATH_WORDS.format(bits=b, less=b - 1, more=b + 1))
    if meas == "trend":
        st = _stab(s, float(d.get("acquisitionS", _T.ACQUISITION_S_DEFAULT)))
        g = _group(s, "trend")
        base = max(float(g.get("every") or 0.0), float(d.get("acquisitionS", _T.ACQUISITION_S_DEFAULT)))
        if st.step_s > base * (1 + 1e-9):
            out.append(STAB_SPREAD_WORDS.format(n=STAB_MOST, step=_X.num(st.step_s, "s"), every=_X.num(base, "s"),
                                                asked=_X.num(st.asked_s, "s")))
    w = int(d["bits"])
    if meas == "impulse":                      # (one file of its own word length, dithered: nothing below is of it)
        return out + ([RESPONSE_BITS_WORDS] if w != RESPONSE_BITS or d.get("dither") != "Triangular" else [])
    word = _word(d, input_bits)
    stated = stated_bits(d)
    if word is not None:
        how = "stated" if stated == word and input_bits in (None, word) else "toggle"
        out.append(INPUT_WORD_WORDS.format(n=word, how=INPUT_WORD_HOW[how], w=w, k=w - word))
    elif stated is not None and stated > w and input_bits in (None, stated):
        out.append(INPUT_WORD_OVER_WORDS.format(n=stated, w=w))
    if meas in ("tvf", "xtalk"):
        out += _sweep_notes(meas, s, d, ps)
    if "lowtone" in by:
        lt = by["lowtone"].spec
        f = float(lt.freq) if lt.freq is not None else LOWTONE_HZ
        out.append(LOWTONE_1K_WORDS if abs(f - LOWTONE_HZ) < 1e-9 else
                   LOWTONE_CLEAR_WORDS.format(f=_X.num(f, "Hz", n=6), secs=_X.num(by["lowtone"].seconds, "s")))
    if any(nm.startswith("offset:") for nm in by):
        P = _offset_pcm(d, word)
        fs = float(2 ** (P.bits_for("offset-tone") - 1))
        for asked, lsb in _offset_lsbs(P, _group(s, "lowlevel")):
            if asked != lsb:
                out.append(OFFSET_LOWERED_WORDS.format(asked=_fs_words(asked / fs), part=f"offset:{lsb}",
                                                       got=_fs_words(lsb / fs),
                                                       dith=" and the dither's 1 LSB" if P.dither == "tpdf" else ""))
    return out


PCM_ON_DOP_WORDS = ('The PCM full-scale tone plays PCM full scale on the same DoP stream, as plain 24-bit PCM words '
                    "without DoP's markers, which a DAC plays as PCM: the DSD-to-PCM offset's reference.")
NO_PCM_T0_WORDS = ('A test file holds one format, so this run plays no PCM full scale: the DSD-to-PCM offset takes it'
                   " from the device check's maximum output level, or from the maker's full-scale output as the DAC page"
                   ' gives it.')
MOD_DITHER_WORDS = ("The modulator's dither is played as each profile was measured: Modulator dither “Off” is not "
                    'applied yet, since the DSD renderer runs every profile with its own dither.')
NO_OFFSET_PARTS_WORDS = ('Whose artefact compares the tone from two profiles; no tone with a small DC offset is '
                         'played, as the DSD renderer takes no offset on a tone yet.')


PROFILE_CHANGE_WORDS = ('The maximum input level (DSD) is sought up to +3.10 dB SA-CD: the levels from {lo} to {hi} are '
                        "played with the {other} profile, above the {chosen} profile's measured highest level.")


def _dsd_plan_notes(meas: str, d: Dict[str, Any], ps: Sequence[Plan]) -> List[str]:
    out = []
    names = {p.name for p in ps}
    if "pcm:t0" in names:
        out.append(PCM_ON_DOP_WORDS)
    elif meas in ("dac", "thd"):
        out.append(NO_PCM_T0_WORDS)
    if meas == "lowlevel":
        out.append(NO_OFFSET_PARTS_WORDS)
    if meas == "tvl":
        chosen = PROFILE_NAMES.get(str(d.get("profile")), "quiet")
        moved = sorted(float(p.spec.level) for p in ps if p.spec.fmt == "dsd" and p.spec.profile != chosen
                       and p.spec.level is not None)
        if moved:
            out.append(_X.minus(PROFILE_CHANGE_WORDS.format(
                lo=_X.db(moved[0], "dB SA-CD", signed=True), hi=_X.db(moved[-1], "dB SA-CD", signed=True),
                other=next(p.spec.profile for p in ps if p.spec.fmt == "dsd" and p.spec.profile != chosen),
                chosen=chosen)))
    if str(d.get("modDither", "As profiled")) == "Off":
        out.append(MOD_DITHER_WORDS)
    return out


# ---------------------------------------------------------------------------------------------------------------------
# Sinks

def _fake_of(qa: Any):
    """The simulated analyzer behind qa (a QA403 or the transport itself), or None for a real one."""
    from qa403.fake import FakeAnalyzer
    t = getattr(qa, "transport", qa)
    return t if isinstance(t, FakeAnalyzer) else None


def files_fmt(d: Dict[str, Any]) -> str:
    """The container test files are written in, from the dac group (dac.sink.files.FMTS): WAV for PCM; DSD as DSF or
    DSDIFF as dac.dsdFile chooses [design 4.3, 5.5]."""
    if d.get("format") != "DSD":
        return "wav"
    return "dsdiff" if str(d.get("dsdFile")) == "DSDIFF" else "dsf"


def files_settle_s(d: Dict[str, Any]) -> float:
    """The wait for the analyzer's input to settle on the test-file route, seconds, from the dac group (dac.settleS):
    each reading starts at least this long after the signal starts in its file and after the input range last
    changed, and each PCM file holds that much more signal for every reading taken from one play of it
    (dac.sink.files.play_seconds). Where this computer plays the files only: the person's own copy of a set can't be
    told from a newer one (a file's header carries only its number), so files the person plays are written and read
    as without the wait; and DSD files are as they were. 0 there. The rule is the program's own (dac.run.SETTLE_S)."""
    if d.get("format") == "DSD" or str(d.get("player") or PLAYERS[0]) != PLAYERS[0]:
        return 0.0
    return max(0.0, float(d.get("settleS", ST.DAC_SETTLE_S) or 0.0))


def source_refused(meas: str, s: dict) -> str:
    """Why the source the settings name cannot play a measurement only a DAC plays, or ""."""
    route = str(dac_settings(s).get("source"))
    if meas in getattr(ST, "DAC_FILES_ONLY", ()):
        return "" if route == "Test files" else FILES_NEEDED_WORDS.format(title=_title(meas))
    if meas in DAC_ONLY and route not in ("Audio device", "Test files"):
        return SOURCE_NEEDED_WORDS.format(title=_title(meas))
    return ""


def files_weak_pilots(d: Dict[str, Any]) -> bool:
    """Whether a PCM part too weak to time the DAC's clock by its own lines (dac.sink.files.weak_tone) has its test
    file end with a closing pilot [design 8.5]: where this computer plays the files only. The person's copy of a set
    is as it was written before (no new closing pilot to wait for), and its weak parts give no figure, as before."""
    return d.get("format") != "DSD" and str(d.get("player") or PLAYERS[0]) == PLAYERS[0]


def relay_s(qa: Any) -> float:
    """The analyzer's wait for its relays in force after a change of range, seconds (qa403.analyzer settle_s, and its
    wait on the way into 0 dBV, via6_s): what a file written for the wait for the input to settle reckons with
    (dac.sink.files.play_seconds), as the reader meets it."""
    from dac.sink.files import RELAY_S_DEFAULT
    if qa is None:
        return RELAY_S_DEFAULT
    return max(0.0, float(getattr(qa, "settle_s", RELAY_S_DEFAULT) or 0.0)) + max(0.0, float(getattr(qa, "via6_s", 0.0) or 0.0))


def sink_from_settings(s: dict, qa: Any, state_dir: Path, *, guard: bool = False, layer: Any = None,
                       expect_source: Optional[str] = None) -> Any:
    """The sink the settings name. "Audio device": in demo (qa's transport is the simulated analyzer) the demo's
    simulated DACs (dac.sim.presets.demo_sink: opening a device attaches its DAC as the analyzer's source, closing
    the stream detaches it; guard: run the restore guard per stream, as a real device would); on a real analyzer the
    computer's audio devices through the audio layer `layer` (dac.sink.device.DeviceSink), or NotBuilt with
    NOT_BUILT_WORDS where the program has none. "Test files": a FileSink writing into state_dir. "Analyzer outputs":
    ValueError (no sink)."""
    d = dac_settings(s)
    src = str(d.get("source"))
    if src == "Audio device":
        if _fake_of(qa) is None:
            if layer is not None:
                from dac.sink.device import DeviceSink
                return DeviceSink(layer, Path(state_dir), guard=bool(guard), expect_source=expect_source)
            raise NotBuilt(NOT_BUILT_WORDS)
        from dac.sim.presets import demo_sink
        return demo_sink(Path(state_dir), qa, guard=bool(guard))
    if src == "Test files":
        from dac.sink.files import FileSink
        return FileSink(Path(state_dir), fmt=files_fmt(d), replace=True)
    raise ValueError(f"the signal comes from {src!r}: there is no sink for it")


def _request(d: Dict[str, Any], device_id: str) -> Any:
    from dac.sink.base import OpenRequest
    if d.get("format") == "DSD":
        return OpenRequest(device_id, int(d["dsdRate"]), 1, carrier="dop")
    return OpenRequest(device_id, int(d["rate"]), int(d["bits"]))


CHOOSE_DEVICE_WORDS = "Choose the playback device: under Signal source, choose the output the DAC is on."


def _device_id(sink: Any, d: Dict[str, Any]) -> str:
    want = str(d.get("device") or "")
    if want:
        return want
    if getattr(sink, "kind", "") == "device":
        # a device of this computer's is never chosen for the person: only the simulation chooses for itself
        raise Refusal(CODE_GONE, CHOOSE_DEVICE_WORDS)
    devs = sink.list_devices()
    if not devs:
        raise Refusal(CODE_GONE, "The sink lists no device to play to.")
    return devs[0].id


def _check_format(device: Any, d: Dict[str, Any]) -> None:
    if d.get("format") == "DSD" and not bool(getattr(device, "dop", False)):
        raise Refusal(CODE_FORMAT, FORMAT_NOT_OFFERED_WORDS.format(device=getattr(device, "name", "The device")))
    if d.get("format") == "DSD":
        from dac.sink.base import check_dop_rate
        try:
            check_dop_rate(int(d["dsdRate"]))
        except OpenRefused as e:
            raise _refusal_of(e) from None


def _refusal_of(e: Refused) -> Refusal:
    if isinstance(e, NotBuilt):
        return Refusal(CODE_NOT_BUILT, e.words or NOT_BUILT_WORDS, e)
    if isinstance(e, OpenRefused):
        code = {"busy": CODE_BUSY, "sole_use": CODE_BUSY, "in_use": CODE_BUSY, "gone": CODE_GONE,
                "not_offered": CODE_FORMAT}.get(e.code, CODE_PATH)
        return Refusal(code, e.words or str(e), e, condition=e.code)
    return Refusal(e.code, e.words or str(e), e)


FAULT_WORDS = "The device did not play cleanly: {why}. Nothing more was played on it; run again."
CHANGED_WORDS = ("The device changed while the program held it: {changes} Nothing more was played on it; release the "
                 "DAC and run again.")


def live_refusal(stream: Any, readback: Any = None) -> Optional[Refusal]:
    """[design 4.2, steps 8 and 9]: an open stream's device read back now, with the stream running (or `readback`, one
    just taken), against the conditions of [design 6.1], then the changes the device has announced since it was
    opened. A Refusal naming the first that fails (a failed condition with its code: sole use lost is dac_device_busy),
    or None when all hold. A read-back that can't be had (Refused) is a refusal too: nothing then shows the conditions
    hold. (The test-file route, whose stream reads nothing back, never comes here.)"""
    device, req = getattr(stream, "device", None), getattr(stream, "req", None)
    rb = readback
    if rb is None:
        try:
            rb = stream.readback()
        except Refused as e:
            return _refusal_of(e)
    if rb is not None and device is not None and req is not None:
        from dac.sink.base import refuse_unless
        try:
            refuse_unless(device, req, rb)
        except OpenRefused as e:
            return _refusal_of(e)
    try:
        st = stream.status()
        changes = [str(c) for c in (st.changes or [])]
    except Exception:                              # noqa: BLE001  a status that can't be read announces nothing
        st, changes = None, []
    if changes:
        return Refusal(CODE_PATH, CHANGED_WORDS.format(changes=" ".join(changes)))
    # (a device stream's own: a callback handed another buffer layout, or a feed that failed, is no clean play)
    faults, err = int(getattr(st, "faults", 0) or 0), getattr(st, "error", None)
    if faults or err is not None:
        why = (f"its callback was handed another buffer layout than it was started for ({faults} time"
               f"{'' if faults == 1 else 's'}: silence was played)" if faults else f"its samples stopped ({err})")
        return Refusal(CODE_PATH, FAULT_WORDS.format(why=why))
    return None


def _live_or_refuse(stream: Any, readback: Any = None) -> None:
    refused = live_refusal(stream, readback)
    if refused is not None:
        raise refused


def _is_stream(x: Any) -> bool:
    return hasattr(x, "play") and hasattr(x, "status") and not hasattr(x, "list_devices")


def _open(ctx: Any, d: Dict[str, Any]) -> Tuple[Any, Any, bool, Optional[Path]]:
    """(sink, stream, opened here, temporary folder made here). ctx.sink when the controller lent one (an open
    stream, or a sink this opens a stream on); else the settings' sink."""
    lent = getattr(ctx, "sink", None)
    tmp = None
    if lent is not None and _is_stream(lent):
        sink = getattr(lent, "sink", None)
        device = getattr(lent, "device", None)
        if device is not None:
            _check_format(device, d)
        return sink, lent, False, None
    sink = lent
    if sink is None:
        state = getattr(ctx, "dac_state_dir", None)
        if state is None:
            tmp = Path(tempfile.mkdtemp(prefix="timbrescope-dac-"))
            state = tmp
        try:
            sink = sink_from_settings(ctx.settings, ctx.qa, Path(state))
        except Refused as e:
            _remove(tmp)
            raise _refusal_of(e) from None
    try:
        dev_id = _device_id(sink, d)
        try:
            device = sink.device(dev_id)
        except Refused as e:
            raise _refusal_of(e) from None
        _check_format(device, d)
        try:
            stream = sink.open(_request(d, dev_id))
        except Refused as e:
            raise _refusal_of(e) from None
    except BaseException:
        _remove(tmp)
        raise
    return sink, stream, True, tmp


def sink_for(ctx: Any) -> Tuple[Any, Any]:
    """(sink, open stream) for a run: ctx.sink when the controller set one (an open stream is used as it is; a sink
    has a stream opened on the device the settings name), else from the settings (sink_from_settings; demo:
    simulated). The caller closes a stream it didn't lend."""
    d = dac_settings(ctx.settings)
    sink, stream, _, _ = _open(ctx, d)
    return sink, stream


def _remove(p: Optional[Path]) -> None:
    if p is not None:
        shutil.rmtree(p, ignore_errors=True)


# ---------------------------------------------------------------------------------------------------------------------
# The demo's player (stands in for the person who plays test files)

def demo_player(folder: Path, sim_dac: Any, *, qa: Any = None, now: Optional[Callable[[], float]] = None,
                delay_s: Optional[float] = None, stop_first: bool = False) -> Callable[[int], None]:
    """play(number[, where]): file `number` of the test-file set in `folder` (or `where`) (its manifest) played from its start through the
    simulated DAC sim_dac, as a person pressing play would, delay_s after it is asked (default DEMO_PLAY_DELAY_S); a
    play replaces the one before, which plays on until then unless stop_first (the person stops the player when
    asked). With qa (a QA403 or the simulated analyzer) the DAC is attached as the analyzer's source and plays start
    on its source time; `now` gives the time otherwise (default the DAC's own: the end of the span last rendered)."""
    from dac.files.manifest import Manifest
    folder = Path(folder)
    fake = _fake_of(qa) if qa is not None else None
    if fake is not None:
        fake.source = sim_dac
        clock = (lambda: float(fake.source_time_s))
    else:
        clock = now or (lambda: float(getattr(sim_dac, "now_s", 0.0)))

    def play(number: int, where: Optional[Path] = None) -> None:
        # where: the set's folder, when it is another (a set written for a player, the run's files taken from it)
        from .dacplayer import play_through
        here = Path(where) if where is not None else folder
        man = Manifest.read(here)
        e = man.entry(int(number))
        t = clock()
        if stop_first:
            sim_dac.stop(t)
        # a DSD file plays as DoP words, or as its own bits where it is too fast for DoP, the silence pattern after it
        # (app.dacplayer.play_through)
        play_through(sim_dac, here / e.path, t + (DEMO_PLAY_DELAY_S if delay_s is None else float(delay_s)),
                     container=e.container)
    return play


def file_player(s: dict, qa: Any, folder: Optional[Path] = None, *, sim_dac: Any = None, sink: Any = None,
                sim_device: Any = None) -> Any:
    """The player that plays the test files for the program under settings s (dac.player), or None when the person
    plays them ("I play them"). "This computer": in demo (qa's transport is the simulated analyzer) the demo's
    simulated player, through sim_dac (sim_device: the Device it is, for the run's record); else, with the computer's audio devices (`sink`, a dac.sink.device.DeviceSink),
    the program's own player, to the device dac.device names with sole use of it (app.dacplayer.DevicePlayer); where
    the program has no audio layer, macOS's player (afplay, to the computer's current sound output). `folder` holds
    the lead-in copies (a temporary folder of the player's own when None). Making one plays nothing and opens
    nothing."""
    from . import dacplayer as _DP
    d = dac_settings(s)
    if str(d.get("player") or PLAYERS[0]) != PLAYERS[0]:
        return None
    if _fake_of(qa) is not None:
        if sim_dac is None:
            from dac.sim.presets import files_dac
            sim_dac = files_dac("", d.get("format") == "DSD")[1]()
        return _DP.SimulatedPlayer(sim_dac, qa, folder=folder, device=sim_device)
    if sink is not None:
        return _DP.DevicePlayer(sink, str(d.get("device") or ""), folder=folder)
    return _DP.ComputerPlayer(folder=folder)


# ---------------------------------------------------------------------------------------------------------------------
# Acquisition

def _bits_in_use(levels: Any) -> Optional[int]:
    """The 6.7.3 toggle's bits in use carried from the last device check (ctx.dac_levels["bitsInUse"]), or None."""
    try:
        n = int((levels or {}).get("bitsInUse") or 0) if isinstance(levels, dict) else 0
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


DC_WORDS = "It plays a DC offset of {fs} of full scale{volts}."
DC_RUN_WORDS = "This run plays tones on DC offsets. {parts}"
DC_VOLTS_WORDS = ", {v} DC at the DAC's output ({how})"
DC_FROM = {"levels": "from the device check's L1 and L2", "maker": "from the maker's full scale"}


def full_scale_volts(d: Dict[str, Any], levels: Optional[Dict[str, Any]]) -> Tuple[Optional[float], str]:
    """(RMS volts of a full-scale sine at the DAC's output, where it came from), in the order X8's own "DC level at the
    output" takes it (dac.meas.lowlevel._fs_output_v), so the volts told before an offset plays are the volts its
    result shows: L2 raised by L1, else the maker's dac.fullScaleV; (None, "") when neither is known."""
    lv = levels or {}
    try:
        l1, l2 = lv.get("l1Dbfs"), lv.get("l2V")
        if l1 is not None and l2 is not None and float(l2) > 0:
            return float(l2) * 10.0 ** (-float(l1) / 20.0), "levels"
        fsv = float(d.get("fullScaleV") or 0.0)
    except (TypeError, ValueError):
        return None, ""
    return (fsv, "maker") if fsv > 0 else (None, "")


def fit_full_scale(d: Dict[str, Any], levels: Optional[Dict[str, Any]]) -> Union[None, float, Dict[str, float]]:
    """The DAC's RMS volts of a full-scale sine the clock fit is given (dac.run.Runner's full_scale_v), so a sent line
    on a USB frame rate or mains multiple is told from that line alone by its level [design 8.3, 8.5]: each channel's
    L2 raised by L1 where the last device check gave L2 per channel, else full_scale_volts (L2 raised by L1, else the
    maker's dac.fullScaleV); None when neither is known."""
    lv = levels if isinstance(levels, dict) else {}
    by, l1 = lv.get("l2VByChannel"), lv.get("l1Dbfs")
    if isinstance(by, dict) and l1 is not None:
        try:
            out = {str(c): float(v) * 10.0 ** (-float(l1) / 20.0) for c, v in by.items()
                   if v is not None and float(v) > 0}
        except (TypeError, ValueError):
            out = {}
        if out:
            return out
    return full_scale_volts(d, lv)[0]


def offset_volts(x: float, d: Dict[str, Any], levels: Optional[Dict[str, Any]]) -> Tuple[Optional[float], str]:
    """(volts DC at the DAC's output of an offset of x of full scale, where the full scale's volts came from: full_scale_volts):
    x times sqrt(2) times the full-scale sine's RMS volts; (None, "") where they are not known."""
    v, how = full_scale_volts(d, levels)
    return (None if v is None else x * math.sqrt(2.0) * v), how


def offset_dc_words(plan: Plan, d: Dict[str, Any], levels: Optional[Dict[str, Any]] = None) -> str:
    """For a tone on an offset (offset:<lsb>), its DC level in words, told before it plays
    [design errata, "Decisions made after version 1.12"]: the
    offset in fractions of full scale and, where the full scale's volts are known, in volts at the output (offset_volts).
    '' for any other part."""
    if plan.spec.kind != "offset-tone" or plan.spec.p("offset_lsb") is None:
        return ""
    x = float(plan.spec.p("offset_lsb")) / float(2 ** (int(plan.spec.bits) - 1))
    v, how = offset_volts(x, d, levels)
    volts = "" if v is None else DC_VOLTS_WORDS.format(v=_X.minus(_X.num(v, "V", signed=True)), how=DC_FROM[how])
    return DC_WORDS.format(fs=_fs_words(x), volts=volts)


# ---------------------------------------------------------------------------------------------------------------------
# The peak a part will put on the analyzer's inputs, worked out before it plays (docs/api.md, the rules, item 3)

def over_stop_point(volts: float) -> bool:
    """Whether a peak on an input is past the point where a record of it is stopped (qa403.analyzer.input_over_of: more
    than INPUT_PEAK_LIMIT_V by more than INPUT_OVER_DB), compared as that test compares it, unrounded."""
    from qa403.analyzer import INPUT_OVER_MARGIN
    return float(volts) > E.INPUT_PEAK_LIMIT_V * INPUT_OVER_MARGIN


def _peak_ratio(sent: Any) -> Optional[float]:
    """A part's signal peak against its format's full-scale peak, as _FileListener._range_for charges it: PCM, the
    larger of its true peak and its peak by formula (a fraction of full scale; a part of several tones by the sum of
    their peaks; 0 for digital silence); a DSD stream, its peak in dB SA-CD (the pilot's level where it has none), on the
    run's own pilot alone. None where the signal gives no figure."""
    try:
        if isinstance(sent, _M.DsdStream):
            pk_db = (sent.figures or {}).get("peakDbSacd")
            r = 10 ** (float(pk_db) / 20.0) if pk_db is not None else 10 ** (_T.PILOT_DBFS / 20.0)
        else:
            fig = sent.figures
            r = max(float(fig.true_peak), float(fig.peak_formula))
    except (AttributeError, TypeError, ValueError):
        return None
    if not math.isfinite(r) or r < 0:
        return None
    return r


def check_full_scale(ctx: Any, d: Dict[str, Any], meas: str) -> Optional[Dict[str, float]]:
    """The DAC's full-scale peak in volts at each analyzer input, from the saved DAC check (L2 raised by L1, per channel
    where it kept L2 per channel: fit_full_scale; a channel's own where the check kept no L2 for both together), the gain
    before each input (Signal path) put on as on the recordings it divides: {channel: V}, or None. Not the maker's
    stated figure (never measured), nor for the DAC check itself (it measures the figure anew, and the DAC may have been
    turned down since), nor in DSD (the check's volts are PCM's)."""
    levels = getattr(ctx, "dac_levels", None)
    if meas == "dac" or d.get("format") == "DSD" or not isinstance(levels, dict):
        return None
    v, how = full_scale_volts(d, levels)
    whole = float(v) if v is not None and how == "levels" else None
    by = fit_full_scale(d, levels)
    by = by if isinstance(by, dict) else {}
    g = getattr(ctx.qa, "ext_db", None) or (0.0, 0.0)
    out = {}
    for k, c in enumerate("LR"):
        rms = float(by[c]) if by.get(c) else whole
        if rms is not None and rms > 0:
            out[c] = rms * math.sqrt(2.0) * 10 ** (float(g[k] or 0.0) / 20.0)
    return out or None


def peak_on_inputs(plan: Plan, sent: Any, full: Dict[str, Tuple[float, str]], *, pilot: bool = False) \
        -> Optional[Tuple[str, float, str, bool]]:
    """(input, peak volts, where its full scale came from, whether the pilot sets it) of the highest peak the part puts
    on an input: its signal (_peak_ratio) on the inputs its channels play (plan.spec's), and, where the part plays a
    pilot (`pilot`: the file's header; plan.pilots: the pilots around it on the audio-device route), the pilot at
    PILOT_DBFS on both inputs, where it plays whatever the part's channels or level; each times the full scale known for
    that input (full: {channel: (peak volts at the input, source)}). None where nothing is known."""
    sig = _peak_ratio(sent)
    pil = 10 ** (_T.PILOT_DBFS / 20.0) if (pilot or plan.pilots) else None
    best = None
    for c in "LR":
        if c not in full:
            continue
        for r, by_pilot in ((sig if c in str(plan.spec.channels) else None, False), (pil, True)):
            if r is None:
                continue
            v = float(full[c][0]) * r
            if best is None or v > best[1]:
                best = (c, v, full[c][1], by_pilot)
    return best


def peak_part_words(plan: Plan, by_pilot: bool = False) -> str:
    """The part named as a person would, at the head of a sentence: a tone by its frequency and level ("The 997 Hz tone
    at −1 dBFS", on one channel "..., left channel only"), any other signal by its plain name; where the pilot's peak is
    the one refused, the pilot tone that plays with it."""
    sp = plan.spec
    dsd = str(getattr(sp, "fmt", "pcm")) == "dsd"
    unit = "dB SA-CD" if dsd else "dBFS"
    if sp.kind == "sine" and sp.freq and sp.level is not None:
        side = {"L": ", left channel only", "R": ", right channel only"}.get(str(sp.channels), "")
        what = f"the {_hz_words(sp.freq)} tone at {_db_words(round(float(sp.level), 2))} {unit}{side}"
    else:
        w = part_words(plan.name)
        what = f"the signal “{w}”"
    if by_pilot:
        return (f"The {_hz_words(_T.PILOT_HZ)} pilot tone at {_db_words(_T.PILOT_DBFS)} {unit} that plays with "
                f"{what}")
    return what[:1].upper() + what[1:]


def peak_refusal(plan: Plan, got: Tuple[Any, ...], then: str, when: Optional[str] = None) -> Refusal:
    """The refusal of a part whose peak on an input (peak_on_inputs) is past the stop point, in PEAK_WORDS: "at least"
    where its full scale is a lower bound (PEAK_LEAST)."""
    c, v, source = got[0], got[1], got[2]
    by_pilot = bool(got[3]) if len(got) > 3 else False
    if source == "check" and not when:
        source = "check-undated"
    volts = f"{v:.0f}" if v >= 999.5 else f"{v:.3g}"
    least = "at least " if source in PEAK_LEAST else ""
    words = PEAK_WORDS.format(part=peak_part_words(plan, by_pilot), least=least, volts=volts, channel=c,
                              limit=E.INPUT_PEAK_LIMIT_V, source=PEAK_SOURCE_WORDS[source].format(when=when or ""),
                              then=PEAK_THEN_WORDS[then])
    r = Refusal(CODE_PEAK, words, part=plan.name, channel=c, peakV=round(v, 3), source=source,
                limitV=E.INPUT_PEAK_LIMIT_V, started=then in PEAK_STARTED, atLeast=bool(least))
    if then in PEAK_STARTED:
        r.read = PEAK_STARTED_READ.format(channel=c, least=least, volts=volts)
        part = peak_part_words(plan, by_pilot)
        r.head = PEAK_STARTED_HEAD.format(part=part[:1].lower() + part[1:])
    return r


def latch_started(qa: Any, refusal: Refusal) -> None:
    """A refusal that came after the signal had started (PEAK_STARTED): the analyzer's own latch set as a record past the
    limit sets it (qa403.analyzer's input_over, said in the refusal's words), where nothing is latched yet, so that what
    the record's stop does follows (the outputs refused until the hookup is confirmed again; the controller's
    _input_limit_hit: the hookup withdrawn, the input-limit alert, the log)."""
    if qa is None or getattr(qa, "input_over", None) is not None:
        return
    det = refusal.details or {}
    try:
        qa.ceiling_dbv = None
    except AttributeError:
        pass
    qa.input_over = {"channel": det.get("channel"), "peakV": det.get("peakV"), "predicted": True,
                     "read": getattr(refusal, "read", "") or refusal.words, "words": refusal.words}
    if getattr(refusal, "head", None):
        qa.input_over["head"] = refusal.head          # (the input-limit alert's heading)


def _merged(measured: Dict[str, Tuple[float, str]], check: Optional[Dict[str, float]]) -> Dict[str, Tuple[float, str]]:
    """Each input's full scale as best known: the larger of this run's own figure and the saved check's (a part the
    DAC's filter rolls off reads its full scale low), with where that larger came from."""
    out = {c: (float(v), "check") for c, v in (check or {}).items()}
    for c, (v, source) in measured.items():
        if c not in out or float(v) > out[c][0]:
            out[c] = (float(v), source)
    return out


def _peaks_before(ps_sent: Sequence[Tuple[Plan, Any]], check: Optional[Dict[str, float]], when: Optional[str],
                  *, pilot: bool = False) -> None:
    """Before the run's first part plays: every part's peak from the saved check's full scale; the run refused, naming
    the part with the highest peak past the stop point, where any is (the person never plays half a set)."""
    if not check:
        return
    worst = None
    for plan, sent in ps_sent:
        got = peak_on_inputs(plan, sent, _merged({}, check), pilot=pilot)
        if got is not None and over_stop_point(got[1]) and (worst is None or got[1] > worst[1][1]):
            worst = (plan, got)
    if worst is not None:
        raise peak_refusal(worst[0], worst[1], "before", when)


def acquire(ctx: Any, meas: str) -> E.Raw:
    """Play and capture measurement `meas` through the digital source the settings name, and return the run's Raw (as
    app.dacanalyse reads it). Refusals are Refusal (an engine.MeasureError with its code); a stop is
    engine.Cancelled."""
    s = ctx.settings
    d = dac_settings(s)
    route = str(d.get("source"))
    refused = source_refused(meas, s)
    if refused:
        raise Refusal(CODE_SOURCE_NEEDED, refused)
    if route not in ("Audio device", "Test files"):
        raise Refusal(CODE_SOURCE_NEEDED, f"{_title(meas)} plays from the analyzer's own outputs with these settings: "
                                          "there is no digital signal to acquire.")
    levels = getattr(ctx, "dac_levels", None) or {}
    l1 = levels.get("l1Dbfs") if isinstance(levels, dict) else None
    l2 = levels.get("l2V") if isinstance(levels, dict) else None
    # AES17 5.1.3, 3.7: dithered at the DAC's input word length, as stated or as the last device check's toggle found it
    in_bits, _how = input_word_length(s, levels if isinstance(levels, dict) else None)
    kw: Dict[str, Any] = {"l1_dbfs": l1}
    if in_bits is not None and "input_bits" in inspect.signature(plans).parameters:
        kw["input_bits"] = in_bits          # (a stand-in for plans, as tests make, may take l1_dbfs alone)
    ps = plans(meas, s, **kw)
    if not ps:
        raise E.MeasureError(f"{_title(meas)} has nothing to play with these settings.")
    ch_json = getattr(ctx, "characterisation", None)
    characterisation = _CP.Characterisation.from_json(ch_json) if ch_json is not None else None
    mains = float((s.get("noise") or {}).get("mains", 50))
    asked_fs = int(d.get("capture") or _T.CAPTURE_RATE_DEFAULT)
    meta: Dict[str, Any] = {"source": "dac", "route": route, "format": format_words(d), "l1Dbfs": l1, "l2V": l2,
                            "characterisation": ch_json, "plans": [p.to_json() for p in ps],
                            "captureAsked": asked_fs, "mainsHz": mains}
    if ch_json is None and getattr(ctx, "characterisation_why", None):
        meta["characterisationWhy"] = ctx.characterisation_why     # none, or none current: why
    if isinstance(levels, dict) and isinstance(levels.get("l2VByChannel"), dict) and levels["l2VByChannel"]:
        # [AES17 6.4.1, 6.3.4]: each channel's own L2 from the last device check; "l2V" alone is the lower channel's
        meta["l2VByChannel"] = dict(levels["l2VByChannel"])
    if isinstance(levels, dict) and isinstance(levels.get("l2BasisRange"), dict):
        # [design 7.2 item 7]: the range whose basis that L2 is on (aes17.max_levels), so a level read on another range
        # is put on it by the steps between those two (aes17.l2_on_range)
        meta["l2BasisRange"] = dict(levels["l2BasisRange"])
    for k in ("gainDbVfs", "gainDbVfsByChannel", "gainSource", "gainBasisRange"):
        # [design 9.1]: the last device check's measured gain, so a later run's full scale in volts comes from it as the
        # window's does, with where it was read (app.dacanalyse reads them from the meta into the record)
        if isinstance(levels, dict) and levels.get(k) is not None:
            meta[k] = levels[k]
    if isinstance(levels, dict) and levels.get("levelsLost"):
        meta["levelsLost"] = True           # that check's recordings of them may have lost frames
    used = _bits_in_use(levels)
    if used is not None:
        meta["bitsInUse"] = used            # the bits in use [AES17 6.7.3 b] the last device check found, for the
                                            # record [AES17 3.7]
    from . import dacanalyse as _DA
    meta["system"] = _DA._system_words()        # [design 11.1]'s playing system, as it was when played: not the
                                                # analysing host's
    if int(ctx.qa.sample_rate) != asked_fs:
        # [design 7.1]: DAC work captures at the rate dac.capture names, and the controller switches the analyzer to it;
        # a run that finds the analyzer at another rate (a direct call, a demo) says so on its result
        meta["captureWords"] = CAPTURE_DEPARTS_WORDS.format(got=_X.num(int(ctx.qa.sample_rate) / 1000.0, "kHz"),
                                                            asked=_X.num(asked_fs / 1000.0, "kHz"))
    rates = getattr(ctx, "dac_dsd_rates", None)
    if d.get("format") == "DSD" and isinstance(rates, dict) and rates:
        meta["dsdRates"] = rates            # [design 10.3 S10]: the project's earlier DSD runs at other rates (the
                                            # controller's)
    notes = plan_notes(meas, s, ps, input_bits=kw.get("input_bits"))
    if notes:
        meta["planNotes"] = notes
    dc = {p.name: w for p in ps for w in [offset_dc_words(p, d, levels if isinstance(levels, dict) else None)] if w}
    if dc:
        meta["dcWords"] = dc                # each offset's DC level, said before the part plays (a decision made
                                            # after version 1.12 [design errata])
    if meas == "trend" and d.get("format") != "DSD":
        meta["trend"] = _stab(s, float(d.get("acquisitionS", _T.ACQUISITION_S_DEFAULT))).to_json()
    # docs/api.md, the rules, item 3: the analyzer plays nothing here, so its silent records are held to the inputs'
    # limit for the run (qa403.analyzer's limit_silent); one past it ends the run
    was = getattr(ctx.qa, "limit_silent", False)
    ctx.qa.limit_silent = True
    _streams_are_in(getattr(ctx, "dac_cache_dir", None))
    try:
        # (a DSD signal takes up to minutes to make: a Stop is heard between its pieces too)
        with _asking(ctx.check):
            if route == "Test files":
                parts = _acquire_files(ctx, meas, d, ps, meta, characterisation, mains)
            else:
                parts = _acquire_direct(ctx, meas, d, ps, meta, characterisation, mains)
    except _RUN.InputOver as e:
        words = INPUT_OVER_FILES_WORDS if route == "Test files" else INPUT_OVER_DIRECT_WORDS
        if route == "Test files" and getattr(ctx, "dac_player", None) is not None:
            words = INPUT_OVER_PLAYED_WORDS     # the program's player is halted: nothing more plays on it
            try:
                ctx.dac_player.halt()
            except Exception:                   # noqa: BLE001  a player already gone: nothing plays
                pass
        raise E.MeasureError(words.format(read=e.over.get("read", ""), limit=E.INPUT_PEAK_LIMIT_V)) from None
    finally:
        ctx.qa.limit_silent = was
    return _raw(meas, int(ctx.qa.sample_rate), parts, meta)


def _inputs_held(qa: Any, rec: Any) -> Any:
    """rec, after a record: one past what the analyzer's inputs take (rec.over_input) raises dac.run.InputOver."""
    over = getattr(qa, "input_over", None)
    if getattr(rec, "over_input", False) and isinstance(over, dict):
        raise _RUN.InputOver(over)
    return rec


def _held_record(qa: Any, n: int) -> Any:
    """A record of n frames between a run's readings, held to the inputs' limit (_inputs_held), with the look on a range
    that shows the limit after one that clipped where it can't (dac.run.limit_look)."""
    with acquiring(kept=False):
        rec = _inputs_held(qa, qa.record(n))
    _RUN.limit_look(qa, rec, lambda got: _inputs_held(qa, got))
    return rec


def _acquire_direct(ctx, meas, d, ps, meta, characterisation, mains) -> List[Tuple[Plan, _M.Part]]:
    from dac import run as _RUN
    sink, stream, owned, tmp = _open(ctx, d)
    at = [0]                      # the part under way: the runner's own steps are told within its slot
    dc_words = dict(meta.get("dcWords") or {})

    def told(k: int, n: int, words: str) -> None:
        # [design errata, "Decisions made after version 1.12"]: an offset part's DC level stays in every word told while
        # it plays, not only in the first (the runner's own "Playing ..." would otherwise replace it as the stream
        # starts)
        dc = dc_words.get(ps[at[0]].name) if at[0] < len(ps) else None
        if words == _RUN.MAKING_WORDS and at[0] < len(ps):
            words = f"{words}: {part_words(ps[at[0]].name)}"
        ctx.progress(at[0], len(ps), f"{words.rstrip('.')}. {dc}" if dc else words)
    out: List[Tuple[Plan, _M.Part]] = []
    stab0: Optional[float] = None    # the first stab reading's first frame, on the stream's count
    stab_prev = 0.0                  # the last stab reading's first frame
    stab_at0 = 0.0
    lates: List[float] = []          # frames from each wait's end to its reading's first frame
    early = 0.0                      # frames before the next reading is due that its wait ends
    learnt: Dict[str, float] = {}    # what the wait's records take of the stream (_wait_until)
    run0: Optional[float] = None
    rate = float(_request(d, str(d.get("device") or "")).device_rate)
    block = 2048.0 / float(ctx.qa.sample_rate) * rate      # one record block of the analyzer's, in stream frames
    try:
        # inside the try: whatever the read-back raises, a stream opened here is stopped and closed [design 4.1]
        device = getattr(stream, "device", None)
        meta["device"] = device.to_json() if device is not None else None
        try:
            rb0 = stream.readback()
        except Refused as e:
            meta["readback"], meta["readbackWords"] = None, e.words
            raise _refusal_of(e) from None
        meta["readback"] = rb0.to_json()
        # [design 4.2] step 8: read back with the stream running, a mismatch a refusal: a stream held from an earlier
        # run is judged again here, before anything plays on it (on the read-back just recorded); then before every
        # play (the runner's live) and at the end of every reading (step 9, below)
        _live_or_refuse(stream, rb0)
        clock = run_clock(ctx, sink)
        played = _DsdStreamFor(stream) if d.get("format") == "DSD" else stream
        # the peak each part will put on the analyzer's inputs, before it plays: the larger of this run's own figure of
        # the same format, where its parts have shown the DAC's full scale, and the saved check's (PCM only)
        check = check_full_scale(ctx, d, meas)
        when = getattr(ctx, "dac_check_when", None)
        g = getattr(ctx.qa, "ext_db", None) or (0.0, 0.0)

        def before_play(plan: Plan, sent: Any, measured: Dict[str, float]) -> None:
            dsd = plan.spec.fmt == "dsd"
            # a DSD part shows the volts of a sine at full modulation; its peak is said in dB SA-CD, whose 0 dB is a sine
            # of half that peak (dac.levels.SACD_REF_AMP)
            ref = _LV.SACD_REF_AMP if dsd else 1.0
            seen = {c: (float(v) * ref * math.sqrt(2.0) * 10 ** (float(g[0 if c == "L" else 1] or 0.0) / 20.0), "part")
                    for c, v in measured.items() if c in ("L", "R")}
            got = peak_on_inputs(plan, sent, _merged(seen, None if dsd else check))
            if got is not None and over_stop_point(got[1]):
                raise peak_refusal(plan, got, "direct", when)
        runner = _RUN.Runner(ctx.qa, played, characterisation=characterisation, progress=told,
                             should_stop=ctx.should_stop, mains_hz=mains,
                             dsd_cache_dir=getattr(ctx, "dac_cache_dir", None),
                             gate=getattr(ctx, "play_gate", None), live=lambda: _live_or_refuse(stream),
                             full_scale_v=fit_full_scale(d, getattr(ctx, "dac_levels", None)),
                             settle_s=float(d.get("settleS", ST.DAC_SETTLE_S)), clock=clock,
                             before_play=before_play)
        if check:
            # before the first part plays, every part from the saved check (made now, as the runner would make it)
            sents = []
            for plan in ps:
                if plan.spec.fmt == "dsd":
                    continue
                try:
                    sents.append((plan, runner.sent(plan.spec)))
                except Exception:               # noqa: BLE001  a part that can't be made is refused as it comes
                    continue
            _peaks_before(sents, check, when)
        every = (_stab(ctx.settings, float(d.get("acquisitionS", _T.ACQUISITION_S_DEFAULT))).step_s
                 if any(p.name.startswith("stab:") for p in ps) else 0.0)
        if dc_words:
            # [design errata, "Decisions made after version 1.12"]: every DC level the run will play, said before its
            # first part plays
            ctx.progress(0, len(ps), DC_RUN_WORDS.format(
                parts=" ".join(w.replace("It plays", f"{n} plays", 1) for n, w in dc_words.items())))
        for i, plan in enumerate(ps):
            ctx.check()
            at[0] = i
            words = f"Part {i + 1} of {len(ps)}: {plan.name}"
            if dc_words.get(plan.name):
                words += ". " + dc_words[plan.name]       # the DC level, said before it plays [design errata]
            ctx.progress(i, len(ps), words)
            if plan.name.startswith("stab:"):
                # [AES17 6.2.5; design errata E9]: readings no more than `every` apart, first frame to first frame.
                # The wait ends at or short of `early` frames before the next is due after the last, `early` being
                # the most frames any reading yet took from the wait's end to its record's first frame (the steady
                # check and the record's start) and one block over it (the program's own method)
                going = getattr(runner, "_playing", None) == plan.spec.key()   # else its count starts with it
                if stab0 is not None:
                    _wait_until(ctx, stream, stab_prev, rate, every - early / rate, learnt)
                before = float(stream.status().frames_played)
            try:
                part = runner.part(plan)
            except ValueError as e:
                raise E.MeasureError(f"{plan.name}: {e}") from None
            _live_or_refuse(stream)                  # [design 4.2] step 9: read back at the end of every reading
            if isinstance(part.sent, _M.DsdStream):
                part.capture.meta["dsdMade"] = _dsd_made(plan.seconds, plan.ranges)
                _keep_sent(part.sent)
                part.sent = _RUN.let_bits_go(part.sent)      # (the run is analysed from the kept ones, or made again)
            if plan.name.startswith("stab:"):
                start = _first_frame(part, rate)
                if stab0 is None:
                    stab0 = start
                    # the first reading placed on the run's clock, as every other part is, so X18 reads one time
                    # base when a plan holds both (with stab parts alone this is 0, as before)
                    got = part.capture.meta.get("acquiredS")
                    t = float(got) if got is not None else float(clock()) - _captured_s(part)
                    run0 = t if run0 is None else run0
                    stab_at0 = t - run0
                    # the first's own time to its record, the most the next can take: from where the count stood when
                    # the signal was already playing, else from the signal's start (the count starts with it)
                    # the signal's start; less the wait for the input to settle after it, which the readings after it,
                    # the same signal played on, do not have
                    settled = float((part.capture.meta.get("settle") or {}).get("waitedS") or 0.0) * rate
                    early = max((start - before if going and before <= start else start) - settled, 0.0) + block
                else:
                    lates.append(start - before)
                    early = max(lates) + block
                stab_prev = start
                # [AES17 6.2.5]: each reading's time from the first, at its capture's first frame, from the frames the
                # stream played (never the machine's clock): the stab parts are one signal, played on without a break
                part.capture.meta["atS"] = stab_at0 + (start - stab0) / rate
            else:
                # [design 10.2 X18]: every other part's time from the run's first, at its first record's first frame,
                # where its clock fit gives its offset. The stream's count can't time a run: it starts again with each
                # signal played, and stops at the end of one played once (a part between pilots) while the run goes on
                # (a demo DAC check counted 19 s of the 59 s it played). So the sink's own clock, the analyzer's time
                # base in demo (run_clock)
                # stamped when its first record was acquired (a later wait, for its range up or read again, must not
                # move it); a capture without the stamp, from its end less its records' lengths
                got = part.capture.meta.get("acquiredS")
                t = float(got) if got is not None else float(clock()) - _captured_s(part)
                run0 = t if run0 is None else run0
                part.capture.meta["atS"] = t - run0
            out.append((plan, part))
        ctx.progress(len(ps), len(ps), "Captured")
    except _RUN.Stopped:
        raise E.Cancelled("cancelled") from None
    except Refused as e:
        raise _refusal_of(e) from None
    finally:
        try:
            stream.stop()
        except Exception:
            pass
        try:
            meta["status"] = stream.status().to_json()
        except Exception:
            meta["status"] = None
        if owned:
            try:
                stream.close()
            finally:
                _remove(tmp)
    return out


def _keep_sent(sent: Any) -> None:
    """A DSD stream played, kept for the run's analysis in this process (app.dacanalyse.keep_sent)."""
    if isinstance(sent, _M.DsdStream):
        from . import dacanalyse as _DA
        _DA.keep_sent(sent)


def _streams_are_in(folder: Any) -> None:
    """Tells the run's analysis in this process where the run's DSD streams are cached (app.dacanalyse.look_in)."""
    if folder is not None:
        from . import dacanalyse as _DA
        _DA.look_in(folder)


class _PcmOnDop:
    """A PCM feed played on a stream opened for DoP (pcm:t0): the same 24-bit words, carried as the stream's own, so
    the DAC plays them as PCM for want of DoP's markers [DoP 1.1 §4; design 4.4]. Everything else is the feed's."""

    carrier = "dop"

    def __init__(self, feed: Any):
        self._feed = feed

    def __getattr__(self, name: str) -> Any:
        return getattr(self._feed, name)

    def frames(self, start: int, n: int) -> np.ndarray:
        return self._feed.frames(start, n)


class _DsdStreamFor:
    """The stream the runner plays a DSD run on: a PCM part (pcm:t0) goes out as PCM words on the DoP stream; the rest
    is the stream itself."""

    def __init__(self, stream: Any):
        self._stream = stream

    def __getattr__(self, name: str) -> Any:
        return getattr(self._stream, name)

    def play(self, feed: Any, loop: bool = False) -> None:
        req = getattr(self._stream, "req", None)
        if (getattr(req, "carrier", "pcm") == "dop" and str(getattr(feed, "carrier", "pcm")) == "pcm"
                and int(getattr(feed, "bits", 0)) <= _T.DOP_WORD_BITS):
            feed = _PcmOnDop(feed)
        return self._stream.play(feed, loop)


def run_clock(ctx: Any, sink: Any) -> Callable[[], float]:
    """The clock a direct run's parts are timed on, in seconds ([design 10.2 X18]; the stab parts keep the
    stream's count, [AES17 6.2.5]):
    the sink's own (a simulated sink's runs on the simulated analyzer's time base, as its DACs do), else ctx.clock,
    else the computer's monotonic clock, which on a stream played in real time keeps the same seconds."""
    now = getattr(sink, "now", None)
    if callable(now):
        return now
    return getattr(ctx, "clock", None) or time.monotonic


def file_clock(ctx: Any) -> Tuple[Callable[[], float], str]:
    """(the clock a test-file run's parts are timed on, in seconds ([AES17 6.2.5; design 10.2 X18]), the words that say
    which): ctx.clock
    when set; on the simulated analyzer its source time, the time base the demo's DAC plays the files on (the
    computer's clock there counts compute time, and read a planted drift of 0.05 ppm/s as 0.94); else the computer's
    monotonic clock, which keeps a person's seconds."""
    given = getattr(ctx, "clock", None)
    if given is not None:
        return given, STAB_FILE_TIME_WORDS
    fake = _fake_of(getattr(ctx, "qa", None))
    if fake is not None:
        return (lambda: float(fake.source_time_s)), STAB_FILE_DEMO_TIME_WORDS
    return time.monotonic, STAB_FILE_TIME_WORDS


def _captured_s(part: _M.Part) -> float:
    """Seconds of the part's records, every range's taken together: the time from its first record's first frame to
    the end of its last, the gaps between them aside."""
    c = part.capture
    out = len(c.left) / float(c.fs)
    for other in (getattr(part, "up", None), getattr(part, "again", None)):
        oc = getattr(other, "capture", None)
        if oc is not None:
            out += len(oc.left) / float(oc.fs)
    return out


def _first_frame(part: _M.Part, rate: float) -> float:
    """The stream's frame at the part's capture's first frame: the runner's estimate ("playedFrom", [design 8.5]), or
    where it gives none (a DSD stream) the frames played at the record's end less the record's length."""
    m = part.capture.meta
    if m.get("playedFrom") is not None:
        return float(m["playedFrom"])
    played = int((m.get("status") or {}).get("framesPlayed") or 0)
    return played - len(part.capture.left) / float(part.capture.fs) * rate


def _wait_until(ctx: Any, stream: Any, frames0: float, rate: float, at_s: float,
                learnt: Optional[Dict[str, float]] = None) -> None:
    """Wait, by recording and dropping what is recorded (the analyzer's clock, never the machine's), until the stream
    has played at_s seconds past frames0, or as near short of it as whole records allow, never past it: the trend's
    readings at most `every` apart [AES17 6.2.5]. A record takes more of the stream than its own length; the most it
    took past it is learnt as the wait goes, and kept in `learnt` from one wait to the next (the program's own
    method)."""
    if at_s <= 0:
        return
    fs = int(ctx.qa.sample_rate)
    learnt = {} if learnt is None else learnt
    for _ in range(100000):
        ctx.check()
        now = int(stream.status().frames_played)
        left = at_s - (now - frames0) / rate
        n = int((min(left, 1.0) * fs - learnt.get("extra", 0.0)) // 2048 * 2048)
        if n < 2048:
            return
        _held_record(ctx.qa, n)
        took = (int(stream.status().frames_played) - now) / rate * fs
        learnt["extra"] = max(learnt.get("extra", 0.0), took - n)


def _raw(meas: str, fs: int, parts: List[Tuple[Plan, _M.Part]], meta: Dict[str, Any]) -> E.Raw:
    """The Raw app.dacanalyse reads: every capture float32 under '<part>:L', '<part>:R' (and '@up', '@again'), and 'L',
    'R' as blocks of the first part's capture (the run's WAV)."""
    arrays: Dict[str, np.ndarray] = {}
    rows = []
    for plan, part in parts:
        cap = part.capture
        arrays[f"{part.name}:L"] = np.asarray(cap.left, dtype=np.float32)
        arrays[f"{part.name}:R"] = np.asarray(cap.right, dtype=np.float32)
        row = {"name": part.name, "spec": part.spec.to_json(), "digest": cap.digest, "range": int(cap.input_range),
               "overloaded": bool(cap.overloaded), "up": part.up is not None, "again": part.again is not None,
               "sinceChangeS": cap.meta.get("sinceChangeS"), "meta": _meta_of(cap)}
        for tag, sub in (("up", part.up), ("again", part.again)):
            if sub is not None:
                arrays[f"{part.name}@{tag}:L"] = np.asarray(sub.capture.left, dtype=np.float32)
                arrays[f"{part.name}@{tag}:R"] = np.asarray(sub.capture.right, dtype=np.float32)
                row[f"{tag}Meta"] = _meta_of(sub.capture)
                row[f"{tag}Range"] = int(sub.capture.input_range)
        rows.append(row)
    if parts:
        first = parts[0][1].capture
        arrays["L"] = _blocks(first.left)
        arrays["R"] = _blocks(first.right)
    meta = dict(meta)
    meta["parts"] = rows
    return E.Raw(meas, int(fs), arrays, meta)


RAW_BLOCK = 2048                       # the 'L' and 'R' arrays: the first part's capture in blocks this long


def _blocks(x: np.ndarray) -> np.ndarray:
    x = np.asarray(x, dtype=np.float32)
    k = max(1, len(x) // RAW_BLOCK)
    if len(x) < RAW_BLOCK:
        x = np.concatenate([x, np.zeros(RAW_BLOCK - len(x), dtype=np.float32)])
    return x[:k * RAW_BLOCK].reshape(k, RAW_BLOCK)


def _meta_of(cap: _M.Capture) -> Dict[str, Any]:
    m = cap.to_json()["meta"]
    m.pop("analysis", None)
    return m


# ---------------------------------------------------------------------------------------------------------------------
# The test-file route [design 4.3]

def _sent_of(plan: Plan, cache_dir) -> Any:
    """The signal as sent for a file: the PcmSignal, or the DsdStream dac.sink.files.write_set would render."""
    if plan.spec.fmt == "dsd":
        from dac.sink.files import dsd_stream
        return dsd_stream(plan.spec, plan.seconds, plan.ranges, cache_dir=cache_dir)
    from dac import signals as _S
    return _S.make(plan.spec)


def _let_go(out: List[Any]) -> None:
    """A set's DSD streams in hand, [(entry, sent)] or None for a part it lacks: the latest as far as the analysis keeps
    them (dac.run.STREAMS_KEEP_BYTES), the ones before without their bits, which are in their files. The analysis' own
    store, which holds eight times as many, has each before its bits go."""
    sents = [None if x is None else x[1] for x in out]
    for i in _RUN.streams_past(sents):
        _keep_sent(sents[i])
        out[i] = (out[i][0], _RUN.let_bits_go(sents[i]))


def _making(ctx: Any, ps: Sequence[Plan]) -> Callable[[Plan], None]:
    """Told of each DSD part of a set before its stream is rendered (up to minutes at DSD1024), the run's progress line
    says which signal is being made: nothing plays yet."""
    def told(plan: Plan) -> None:
        if plan.spec.fmt == "dsd":
            ctx.check()
            ctx.progress(0, len(ps), f"Making test signal {list(ps).index(plan) + 1} of {len(ps)}: {part_words(plan.name)}")
    return told


def _write_files(folder: Path, d: Dict[str, Any], ps: Sequence[Plan], cache_dir,
                 relay: Optional[float] = None, making: Optional[Callable[[Plan], None]] = None) -> Tuple[Any, List[Tuple[Any, Any]]]:
    """Each plan written as a numbered file with its header (dac.sink.files: a FileSink stream's play); the files hold
    play_seconds of signal (with the wait for the input to settle, files_settle_s), so the readings of one play lie
    within them; a closing pilot where the part is timed by pilots, or where this computer plays the files and the part
    is too weak to time itself (files_weak_pilots, dac.sink.files.weak_tone). `making` is told of each before it is made.
    (the sink, [(entry, sent)])."""
    from dac.sink.base import OpenRequest, signal_feed
    from dac.sink.files import DEVICE_ID, BitsFeed, FileSink, check_room, folder_lock, weak_tone
    fmt = files_fmt(d)
    settle = files_settle_s(d)
    weak = files_weak_pilots(d)
    capture = int(d.get("capture") or _T.CAPTURE_RATE_DEFAULT)
    out = []
    with folder_lock(folder):                  # no other writer of this folder between its check and the last file
        # [design 4.3]: the whole set checked before the earlier one is removed, so a name in the way of a later file
        # leaves the earlier set as it was
        earlier = check_room(folder, ps, fmt)
        # the earlier set moved aside until the new one is whole, and put back if it fails (dac.sink.files.write_set's way)
        sink = FileSink(folder, fmt=fmt, replace=True, _earlier=earlier, aside=True)
        try:
            for plan in ps:
                if making is not None:
                    making(plan)
                sent = _sent_of(plan, cache_dir)
                if plan.spec.fmt == "dsd":
                    feed = BitsFeed(sent)
                    req = OpenRequest(DEVICE_ID, int(plan.spec.rate), 1, carrier=feed.carrier)
                else:
                    feed, req = signal_feed(sent), OpenRequest(DEVICE_ID, int(plan.spec.rate), int(plan.spec.bits))
                with sink.open(req) as st:
                    entry = st.play(feed, seconds=plan.seconds, name=plan.name, ranges=plan.ranges,
                                    pilots=plan.pilots or (weak and plan.spec.fmt != "dsd"
                                                           and weak_tone(sent, plan.seconds, capture)),
                                    settle_s=0.0 if plan.spec.fmt == "dsd" else settle,
                                    relay_s=relay_s(None) if relay is None else relay)
                out.append((entry, sent))
                _let_go(out)
        except BaseException:
            sink.rollback()
            raise
        sink.commit()
    return sink, out


def _dsd_made(seconds: float, ranges: str) -> Dict[str, Any]:
    """What a DSD part's record says of the stream that played (its capture's meta, "dsdMade"): the reading it was
    rendered for, which is a longer one than the part's own where the files are a set written earlier. A stream's bits
    depend on its length, so app.dacanalyse renders it again by this."""
    return {"seconds": float(seconds), "ranges": str(ranges)}


def _exported_set(folders: Sequence[Any], d: Dict[str, Any], ps: Sequence[Plan], cache_dir, relay: Optional[float] = None,
                  made: Optional[Dict[str, Dict[str, Any]]] = None, making: Optional[Callable[[Plan], None]] = None
                  ) -> Optional[Tuple[Path, Any, List[Tuple[Any, Any]]]]:
    """A set written for a player (POST /dac/testfiles) that holds every part of `ps` as the run plays it: the first of
    `folders` whose manifest is this program's set, its files as written (dac.sink.files.earlier_set), with an entry of
    each part's name in this route's container, the same signal (its digest), written for the same wait for the input to
    settle (files_settle_s; a set written for another is written again), at least play_seconds of it for the part's
    reading, and a closing pilot where the part is timed by pilots or its plan asks for one [design 4.3, 8.5]. (folder,
    the manifest, [(entry, sent)]), or None: the run then writes its own set. `made`, when given, is told what each DSD
    part's stream was rendered for (_dsd_made); `making` is told of each before it is rendered. The method is the program's own."""
    from dac.errors import Refused as _Refused
    from dac.sink.files import dsd_stream, earlier_set, folder_lock, play_seconds, weak_tone
    fmt = files_fmt(d)
    settle = files_settle_s(d)
    weak = files_weak_pilots(d)
    capture = int(d.get("capture") or _T.CAPTURE_RATE_DEFAULT)
    for folder in folders:
        if folder is None or not Path(folder).is_dir():
            continue
        try:
            with folder_lock(folder):
                man = earlier_set(folder)
        except (_Refused, OSError):
            continue
        if man is None:
            continue
        out = []
        for plan in ps:
            dsd = plan.spec.fmt == "dsd"
            e = next((f for f in man.files if f.name == plan.name), None)
            if e is None and plan.name in ADDED_PARTS and not dsd:
                out.append(None)         # (a part added after the set was written: played without it, said so)
                continue
            if e is None or e.container != (fmt if dsd else "wav"):
                break
            if dsd and making is not None:
                making(plan)
            if dsd:                      # rendered for the reading the file was written for (any ranges it took)
                sent, ranges = next(((st, r) for st, r in ((dsd_stream(plan.spec, e.seconds, r, cache_dir=cache_dir), r)
                                                           for r in dict.fromkeys((plan.ranges, "two")))
                                     if (st.digest or _M.digest(st.spec, st.bits)) == e.digest), (None, ""))
                if made is not None and sent is not None:
                    made[plan.name] = _dsd_made(e.seconds, ranges)
            else:
                sent = _sent_of(plan, cache_dir)
                sent = sent if (sent.digest or _M.digest(sent.spec, sent.codes)) == e.digest else None
            wait = 0.0 if dsd or _plays_once(sent) else settle
            if abs(float(getattr(e, "settle_s", 0.0) or 0.0) - wait) > 1e-9:
                break
            if sent is None:
                break                    # (not the same signal: the run writes its own set)
            need = play_seconds(plan.seconds, sent, plan.ranges, wait, relay_s(None) if relay is None else relay)
            if e.signal_frames < need * int(e.rate) - 1:
                break
            # a closing pilot exactly where this run's files carry one (who plays them and the capture rate decide the
            # weak parts': a set written for this computer's playing is not the person's set)
            if not dsd and (e.closing_pilot_at is not None) != bool(
                    plan.pilots or (weak and weak_tone(sent, plan.seconds, capture))):
                break
            out.append((e, sent))
            _let_go(out)
        else:
            if not any(x is not None for x in out):
                continue
            return Path(folder), man, out
    return None


def _acquire_files(ctx, meas, d, ps, meta, characterisation, mains) -> List[Tuple[Plan, _M.Part]]:
    from dac.files.manifest import header_layout
    player = getattr(ctx, "dac_player", None)
    # who really plays the files decides how they are written and read (the wait to settle and the weak parts' closing
    # pilot are this computer's alone: files_settle_s, files_weak_pilots), whatever the setting was left at
    d = dict(d, player=PLAYERS[0] if player is not None else PLAYERS[1])
    if player is None and ctx.pause is None:
        raise Refusal(CODE_NO_PERSON, NO_PERSON_WORDS)
    if player is not None and files_fmt(d) != "wav" and not getattr(player, "plays_dsd", False):
        raise Refusal(CODE_FORMAT, COMPUTER_NO_DSD_WORDS)
    if player is not None:
        # a player that can't play at all (not on this computer) is said at once, before anything is written,
        # copied or recorded
        missing = player.check() if hasattr(player, "check") else ""
        if missing:
            # (the program's own player says which device is missing: dac_device_gone; macOS's, not_built)
            raise Refusal(getattr(player, "check_code", CODE_NOT_BUILT), missing)
    for p in ps:                                 # (before a file is made, before anyone is asked, before anything plays)
        why = _once_too_long(p, int(ctx.qa.sample_rate)) if p.name == RESPONSE_PART else ""
        if why:
            raise Refusal(CODE_ONCE_TOO_LONG, why)
    folder = getattr(ctx, "dac_files_dir", None)
    lent = getattr(ctx, "sink", None)
    if folder is None and lent is not None:
        folder = getattr(lent, "folder", None) or getattr(getattr(lent, "sink", None), "folder", None)
    tmp = None
    if folder is None:
        tmp = Path(tempfile.mkdtemp(prefix="timbrescope-testfiles-"))
        folder = tmp
    folder = Path(folder)
    try:
        # [design 4.3]: the set written for a player, where it holds every part as this run plays it, is the one asked
        # for and listened for (its numbers, its files); else the run's own set
        made: Dict[str, Dict[str, Any]] = {}
        found = _exported_set(getattr(ctx, "dac_export_dirs", None) or (), d, ps, getattr(ctx, "dac_cache_dir", None),
                              relay_s(ctx.qa), made, _making(ctx, ps))
        if found is None:
            made = {p.name: _dsd_made(p.seconds, p.ranges) for p in ps if p.spec.fmt == "dsd"}
        older: Dict[str, Dict[str, Any]] = {}
        try:
            if found is not None:
                from dac.sink.files import FileSink
                folder, kept, written = found
                if any(w is None for w in written):
                    # [0.50.0] a set written before a part was added to the measurement: played without it, the run's
                    # record naming it (its page says what to do)
                    meta["notInSet"] = [{"name": p.name, "part": part_words(p.name), "since": ADDED_PARTS[p.name],
                                         "words": NOT_IN_SET_WORDS} for p, w in zip(ps, written) if w is None]
                    ps = [p for p, w in zip(ps, written) if w is not None]
                    written = [w for w in written if w is not None]
                sink = FileSink(folder, fmt=files_fmt(d), _earlier=kept)
            else:
                sink, written = _write_files(folder, d, ps, getattr(ctx, "dac_cache_dir", None), relay_s(ctx.qa),
                                             _making(ctx, ps))
                if player is None:
                    # (0.52.0) a set written for the player with other settings: its tracks carry this set's numbers
                    older = _older_files(getattr(ctx, "dac_export_dirs", None) or (), ps, written)
        except Refused as e:
            raise _refusal_of(e) from None
        from dac.sink.files import NO_READBACK_WORDS
        meta["device"] = sink.list_devices()[0].to_json()
        meta["readback"], meta["readbackWords"], meta["status"] = None, NO_READBACK_WORDS, None
        # a folder made here for want of one is removed after the run: the Raw keeps every capture. The files' layout
        # is kept, not where on the computer they were: the raw record goes into the archives a run is shared in
        # [design 11.1]
        meta["header"] = {"manifest": "manifest.json", "reads": {}, "layout": header_layout()}
        fl = _FileListener(ctx, characterisation, mains, folder, player=player)
        fl.dc = dict(meta.get("dcWords") or {})
        fl.full_scale_v = fit_full_scale(d, getattr(ctx, "dac_levels", None))
        fl.levels = getattr(ctx, "dac_levels", None)
        fl.d = d
        fl.settle_s = files_settle_s(d)
        if fl.settle_s > 0:
            meta["settleS"] = fl.settle_s       # the wait this run kept (a run without the key waited for nothing)
            # one record holds a reading and at most WAIT_PIECE_S of the wait before it: said before anything plays
            from dac.run import record_frames
            fs = int(ctx.qa.sample_rate)
            for plan, (entry, sent) in zip(ps, written):
                if isinstance(sent, _M.DsdStream) or _plays_once(sent):
                    continue
                try:
                    n = record_frames(plan.seconds, sent, fs)
                except Refused:
                    n = _RUN.MAX_FRAMES + 1
                if _chunks(n + WAIT_PIECE_S * fs) > _RUN.MAX_FRAMES:
                    raise E.MeasureError(WAIT_TOO_LONG_WORDS.format(
                        secs=_X.num(float(plan.seconds), "s"), rate=_X.num(fs / 1000.0, "kHz"),
                        most=_X.num((_RUN.MAX_FRAMES - WAIT_PIECE_S * fs) / float(fs), "s", n=3)))
        # the peak each part will put on the analyzer's inputs (its header's pilot with it), before anyone is asked or
        # anything plays: every part from the saved check's full scale; then each before it plays, and again from its
        # own pilot as the span reads it (_FileListener.part, _after_span)
        fl.check_fs, fl.check_when = check_full_scale(ctx, d, meas), getattr(ctx, "dac_check_when", None)
        fl.to_play = [(p, sent) for p, (_, sent) in zip(ps, written)]
        _peaks_before(fl.to_play, fl.check_fs, fl.check_when, pilot=True)
        # the lead-in that worked for this DAC in its last check is where this run's plays start [design 4.3]
        was = (fl.levels or {}).get("leadIn") if isinstance(fl.levels, dict) else None
        if player is not None and isinstance(was, (list, tuple)) and len(was) == 2:
            fl._lead_from = next((i for i, (k, sec) in enumerate(LEAD_INS)
                                  if k == str(was[0]) and abs(sec - float(was[1])) < 1e-9), 0)
        log = getattr(ctx, "dac_log", None)
        every = (_stab(ctx.settings, float(d.get("acquisitionS", _T.ACQUISITION_S_DEFAULT))).step_s
                 if player is not None and any(p.name.startswith("stab:") for p in ps) else 0.0)
        stab_first: Optional[float] = None       # the first stab reading's first frame, on the run's clock
        stab_n = 0
        stab_late = 0.0                          # the most a reading yet came after its wait ended
        waited_at: Optional[float] = None
        clock, time_words = file_clock(ctx)
        if player is not None and time_words == STAB_FILE_TIME_WORDS:
            time_words = STAB_PLAYED_TIME_WORDS
        fl.clock = clock
        stab0: Optional[float] = None
        out = []
        left: List[Dict[str, Any]] = []
        plays = {"tries": 0, "retried": {}, "leftOut": 0}
        meta["plays"] = plays
        heard = False                   # a pilot was heard in some play of the run
        try:
            for i, (plan, (entry, sent)) in enumerate(zip(ps, written)):
                ctx.check()
                words = part_words(plan.name)
                if player is not None:
                    # [design errata, "Decisions made after version 1.12"]: a part's DC level is told as it plays
                    dc = fl.dc.get(plan.name)
                    ctx.progress(i, len(ps), f"{words}. {dc}" if dc else words)
                else:
                    ctx.progress(i, len(ps), f"File {entry.number} of the set: {words}")
                if every > 0 and plan.name.startswith("stab:") and stab_first is not None:
                    # [AES17 6.2.5]: the readings over time keep their step, first frame to first frame, the wait
                    # ending as far ahead of the next as a reading has yet come after its part began (never past it)
                    _wait_clock(ctx, clock, stab_first + stab_n * every - stab_late)
                waited_at = float(clock()) if every > 0 and plan.name.startswith("stab:") else None
                try:
                    # (the player plays the file on: no record of it is the same over again)
                    with acquiring(what={"part": plan.name}, again=False):
                        part, hr = fl.part(plan, entry, sent)
                except _NotHeard as e:
                    # [design 4.3]: a part never heard is left out, the rest of the measurement taken; a run in which
                    # nothing at all is heard ends (the DAC, or its connections, are not as the hookup says)
                    tries = len(e.missed)
                    plays["tries"] += tries
                    if tries > 1:
                        plays["retried"][plan.name] = tries - 1
                    heard = heard or e.heard
                    left.append({"name": plan.name, "part": words, "number": int(entry.number), "plays": tries,
                                 "missed": e.missed, "why": e.why.rstrip(".") + ".",
                                 "words": LEFT_OUT_WORDS.format(part=words, plays=tries,
                                                                why=e.missed[-1]["why"] if e.missed else "")})
                    plays["leftOut"] = len(left)
                    meta["leftOut"] = left
                    if log is not None:                 # (each play was logged as it missed: _log_miss)
                        try:
                            log(left[-1]["words"])
                        except Exception:                # noqa: BLE001  a log that can't be written never stops it
                            pass
                    if player is not None:
                        player.stop()
                    # (0.50.0) counted over the parts the set held before ADDED_PARTS, played first: a run refused
                    # without them is refused before them, in the same words, whatever they would give
                    names = {p.name for p in ps if p.name not in ADDED_PARTS} or {p.name for p in ps}
                    olds = [x for x in left if x["name"] in names]
                    if (not heard and len(olds) >= NOTHING_HEARD_PARTS) or (not out and len(olds) == len(names)):
                        # the parts and their plays go with the refusal (the job's record) as well as the log
                        if player is None:              # the person is told which file, as they were asked
                            first = left[0]
                            raise Refusal(CODE_NOT_HEARD, NOT_HEARD_WORDS.format(
                                number=first["number"], name=first["name"], why=first["why"]), leftOut=left)
                        last = (left[-1]["missed"] or [{}])[-1]
                        if not heard and last.get("kind") == "player":
                            raise Refusal(CODE_NOT_HEARD, PLAYER_FAILED_WORDS.format(why=last.get("why", "")),
                                          leftOut=left)
                        if not heard:
                            raise Refusal(CODE_NOT_HEARD, NOTHING_HEARD_WORDS.format(
                                plays=sum(x["plays"] for x in left), parts=len(left)), leftOut=left)
                        raise Refusal(CODE_NOT_HEARD, " ".join(x["words"] for x in left), leftOut=left)
                    continue
                heard = True
                if plan.name in older:
                    # (0.52.0) the part's capture against the signal the old set holds under the same number
                    got = fl.older_played(plan, part, older[plan.name])
                    if got is not None:
                        meta.setdefault("olderFiles", []).append(got)
                    if got is not None and got["found"] == "other":
                        # (O2) played from the old set: the run stops here, whatever the signal; nothing of this part
                        # is saved and nothing more is asked for or played; with I play them, the person is told to
                        # stop the player
                        if player is not None:
                            player.stop()
                        raise Refusal(CODE_OLDER, got["words"] + ("" if player is not None else " " + OLDER_STOP_PLAYER),
                                      olderFiles=[got])
                tries = int(part.capture.meta.get("play", {}).get("tries", 1))
                plays["tries"] += tries
                if tries > 1:
                    plays["retried"][plan.name] = tries - 1
                # [AES17 6.2.5; design 10.2 X18]: every part's time from the run's first, at its first record's first
                # frame (as on the direct route, where its clock fit gives its offset). The person plays each file when
                # asked, and nothing on this route counts the time between plays but a clock (no stream plays here)
                # the accepted reading's own first frame on the acquisition clock, where it is known and the run's
                # clock is that clock (no clock of the caller's own); else from the end of its records
                if fl.first_t is not None and getattr(ctx, "clock", None) is None:
                    now = float(fl.first_t)
                else:
                    now = float(fl.read_at if fl.read_at is not None else clock()) - _captured_s(part)
                if every > 0 and plan.name.startswith("stab:"):
                    if stab_first is None:
                        stab_first = now
                    if waited_at is not None:
                        stab_late = max(stab_late, now - waited_at)
                    stab_n += 1
                stab0 = now if stab0 is None else stab0
                part.capture.meta["atS"] = now - stab0
                part.capture.meta["atSWords"] = time_words
                if plan.name in made:
                    part.capture.meta["dsdMade"] = made[plan.name]
                _keep_sent(sent)
                meta["header"]["reads"][plan.name] = hr.to_json()
                out.append((plan, part))
            if fl._lead_from > 0:
                # the lead-in this DAC needed, kept with the run's record: the next run starts with it
                plays["leadIn"] = list(LEAD_INS[fl._lead_from])
            # the device this computer played the files to, with each rate and format set and read back before the
            # files at it played (app.dacplayer.DevicePlayer; a run without the key was played otherwise)
            got = player.played_to() if player is not None and hasattr(player, "played_to") else None
            if got:
                meta["playedTo"] = got
            ctx.progress(len(ps), len(ps), "Captured")
        except Refused as e:
            raise _refusal_of(e) from None
        except ValueError as e:
            raise E.MeasureError(f"The test files could not be read back: {e}") from None
        return out
    finally:
        if player is not None:
            try:
                player.stop()                   # nothing plays on once the run has ended, however it ended
            except Exception:                   # noqa: BLE001  a player already gone: nothing plays
                pass
        _remove(tmp)


def _wait_clock(ctx: Any, clock: Callable[[], float], due: float) -> None:
    """Wait until the run's clock reads `due`, or as near short of it as whole records allow, never past it, by
    recording and dropping what is recorded (so the simulated analyzer's time moves on as the real one's does): each
    record's length less what a record takes beyond its frames, as the wait has seen it; a Stop ends it (the program's
    own method)."""
    fs = int(ctx.qa.sample_rate)
    # a record takes more of the clock than its frames (its lead-in and tail, the gap after it): reckoned from the
    # estimate (ROUND_TRIP_S, at least the analyzer's lead-in and tail) before the first, then the most any record of
    # the wait took past its frames
    from qa403 import signals as _QS
    extra = max(ROUND_TRIP_S, 2.0 * _QS.lead_frames(fs) / float(fs))
    for _ in range(100000):
        ctx.check()
        t0 = float(clock())
        left = float(due) - t0
        n = int(min(left - extra, 1.0) * fs) // 2048 * 2048
        if n < 2048:
            return
        _held_record(ctx.qa, n)
        extra = max(extra, float(clock()) - t0 - n / float(fs))


def _lines(sent: Any) -> List[_M.Line]:
    from dac.clock.fit import NOT_SENT_ROLES
    return [ln for ln in getattr(sent, "lines", ()) or () if ln.role not in NOT_SENT_ROLES and ln.amp != 0]


def _chunks(n: float) -> int:
    return int(max(2048, -(-int(math.ceil(n)) // 2048) * 2048))


def _shift(fit: _M.ClockFit, k0: int, t0: float = 0.0, source: Optional[str] = None) -> _M.ClockFit:
    """The same clock for a record that starts at capture frame k0 of the one the fit is for, its time origin moved
    t0 seconds later."""
    s0 = k0 / float(fit.fs_capture)
    a0, a1, a2 = fit.a
    return _M.ClockFit(fit.fs_capture, fit.rate, (a0 + a1 * s0 + a2 * s0 * s0 - t0, a1 + 2.0 * a2 * s0, a2),
                       fit.sigma_s, fit.source if source is None else source)


def _again_words(e: Optional["_Again"], miss: Optional[Dict[str, Any]], number: int, title: str) -> str:
    """What a play that gave no reading is said as in the prompt that asks for it again, by what went wrong (its kind):
    one heard but not read whole said as heard, one not heard with the reader's own words (how long it listened)."""
    if e is None:
        return NOT_HEARD_AGAIN_WORDS.format(number=number, name=title, why=(miss or {}).get("why") or "it was not heard")
    reason = str(e.detail.get("reason") or e.why).rstrip(".")
    if e.kind in HEARD_AGAIN_WORDS:
        return HEARD_AGAIN_WORDS[e.kind].format(number=number, name=title, reason=reason,
                                                why=(miss or {}).get("why") or reason)
    return NOT_HEARD_AGAIN_WORDS.format(number=number, name=title, why=reason)


class _Again(Exception):
    """This play of the file gave no reading: it is played again (the person asked again, with these words). kind: what
    went wrong (MISS_WORDS), timings: when each step of the play came (_miss), detail: MISS_WORDS's own fields."""

    def __init__(self, why: str, kind: str = "header", timings: Optional[Dict[str, Any]] = None, **detail: Any):
        super().__init__(why)
        self.why, self.kind, self.timings, self.detail = why, kind, dict(timings or {}), detail


class _NotHeard(Exception):
    """No play of the part gave a reading: why (the last play's words), missed (each play's record, _miss), heard (a
    pilot was heard in one of them at least)."""

    def __init__(self, why: str, missed: List[Dict[str, Any]]):
        super().__init__(why)
        self.why, self.missed = why, missed
        self.heard = any(m.get("kind") not in ("nothing", "player") for m in missed)


def _secs(x: Optional[float]) -> Optional[float]:
    return None if x is None else round(float(x), 3)


def _miss(n: int, e: _Again, lead: Tuple[str, float] = ("", 0.0)) -> Dict[str, Any]:
    """A play that gave no reading, as the run's record keeps it: its number, the lead-in it had, what went wrong
    (kind, why: MISS_WORDS), its timings (seconds from the play's start: listenS when listening began, onsetS when the
    pilot's onset was heard, rangeS when the range was last set, recordS when the record began, playerS when the
    player started, pilotHeldS the pilot the record held; None where a step didn't come) and its words, plainly."""
    t = dict(e.timings)
    detail = dict(e.detail)
    if e.kind == "short":
        detail.setdefault("held", _X.num(float(t.get("pilotHeldS") or 0.0), "s"))
        detail.setdefault("need", _X.num(PILOT_HELD_LEAST_S, "s"))
    detail.setdefault("reason", e.why.rstrip("."))
    try:
        why = MISS_WORDS.get(e.kind, "{reason}").format(**detail)
    except (KeyError, IndexError):
        why = e.why.rstrip(".")
    said = []
    for key, what in (("listenS", "listening began"), ("onsetS", "the onset was heard"),
                      ("rangeS", "the range was set"), ("recordS", "the record began"),
                      ("playerS", "the player started")):
        if t.get(key) is not None:
            said.append(f"{what} at {_X.num(float(t[key]), 's')}")
    if t.get("range") is not None:
        said.append(f"on the {_X.num(int(t['range']), 'dBV', signed=True)} range")
    if t.get("pilotHeldS") is not None:
        said.append(f"the record held {_X.num(float(t['pilotHeldS']), 's')} of pilot")
    lead_kind = "quiet noise" if lead[0] == "noise" else "a quiet low tone"
    lead_words = f" after {_X.num(float(lead[1]), 's')} of {lead_kind}" if lead[0] else ""
    words = f"Play {n}{lead_words}: {why}" + (f" ({'; '.join(said)})" if said else "") + "."
    return {"play": n, "leadIn": lead[0] or None, "leadInS": float(lead[1]), "kind": e.kind, "why": why,
            "timings": t, "words": _X.minus(words)}


class _FileListener:
    """Takes each part of the file route: asks for the file, listens for its pilot's onset, records the header (and
    the reading after it when one range holds both) in one span, reads the header and cuts the part; a reading on a
    lower range, two ranges and overload retakes are further records of the same play, placed by estimate.

    Every record of one play is placed on the time line of its span: capture frame k counts from the span's first
    frame, each record after it is placed by when it really began on the acquisition's clock (_further), and the
    header's fit gives the file frame of any k. The
    header is the one [design 4.3] defines; listening for it, and placing the records, are the program's own method."""

    def __init__(self, ctx: Any, characterisation, mains: float, folder: Path, player: Any = None):
        self.ctx, self.qa, self.ch, self.mains, self.folder = ctx, ctx.qa, characterisation, mains, Path(folder)
        self.player = player                     # app.dacplayer's, when the program plays the files; None: the person
        self.levels: Any = None                  # the last device check's L1 and L2 (ctx.dac_levels)
        self.d: Dict[str, Any] = {}              # the dac group
        self._pilot_seen: Optional[float] = None   # the pilot's RMS volts as the last header of the run read it
        self._start_s = PLAY_START_S             # what a span allows the player to start sounding (_learn_start)
        self._lead_from = 0                      # the play of LEAD_INS a part starts with (the lead-in that worked)
        self._last_rec: Any = None               # the last span recorded, kept for a failed play's diagnostics
        self._kept = 0                           # failed plays' records kept (_keep_failed) ...
        self._kept_bytes = 0                     # ... and their samples' bytes
        self._cap_t: Dict[int, Optional[float]] = {}   # each capture's first frame on the acquisition clock
        self.first_t: Optional[float] = None     # the part's own reading's, as last taken (None: not known)
        self._span_top = False                   # the next span on the highest range (the last one overloaded)
        self.fs = int(ctx.qa.sample_rate)
        self.first = True
        self._at = 0
        self.clock: Optional[Callable[[], float]] = None   # the run's clock (file_clock), read at each part's
        self.read_at: Optional[float] = None     # last capture's end, before any closing pilot is recorded
        self.dc: Dict[str, str] = {}             # part name: its DC level in words, said when it is asked for
        self.full_scale_v: Union[None, float, Dict[str, float]] = None   # for the clock fit of a PCM part
                                                 # (fit_full_scale)
        self._fsv: Union[None, float, Dict[str, float]] = None   # what the part under way's fit is given
        self._least: Optional[int] = None        # the lowest range a play of this part is read on (an overload's
                                                 # retake that the file could not hold)
        self.settle_s = 0.0                      # the wait for the input to settle (files_settle_s) ...
        self._settle = 0.0                       # ... as the part under way takes it (0 for a DSD stream)
        self._read_lead_s = READ_LEAD_S          # the part's reading starts this long into its signal, at least
        self._changed_at: Optional[float] = None   # when this listener last changed the input range (_clock_now)
        self.check_fs: Optional[Dict[str, float]] = None   # the saved check's full-scale peak at each input
                                                 # (check_full_scale), and when the check was made
        self.check_when: Optional[str] = None
        # each input's full-scale peak as this run last showed it on that input, the part whose file showed it, and how:
        # "pilot" (its header's pilot), "pilot-clipped" (a pilot that clipped: a lower bound) or "signal" (the part's own
        # reading, after its pilot clipped)
        self._pilot_fs: Dict[str, Tuple[float, str, str]] = {}
        self.to_play: List[Tuple[Plan, Any]] = []   # every part of the run, in order, with its signal as sent
        self._learn_signal = False               # the part under way's pilot clipped: its reading gives the full scale
        self._recs: List[Any] = []               # the play's records that the run counts for a loss, and each of its
        self._rec_of: Dict[int, Any] = {}        # captures' own record (id of the capture)
        self._head: Any = None                   # the record a play's header was read in, where it may have lost frames
        self._moved: List[dict] = []             # that move the place of every further record of the play: those losses
        self._look_due: Any = None               # a record that clipped where the limit can't be seen: a look owed

    # -- the analyzer
    def _set_range(self, rng: int, seq: List[int]) -> None:
        if int(self.qa.input_range) != int(rng):
            self.qa.set_input_range(int(rng))
            self._changed_at = self._clock_now()   # a disturbance of the input: the wait to settle counts from it
        if not seq or seq[-1] != int(rng):
            seq.append(int(rng))

    def _record(self, n: int):
        """A record held to the inputs' limit (_inputs_held). One that clipped on a range that can't show the limit owes
        a look on one that can (dac.run.limit_look), while the file plays on: the play's next record is it where that is
        on such a range (taken when it would have been, with nothing before it), else the look comes first
        (_look_before); a play that ends owing one takes it then (_look_owed)."""
        self.ctx.check()
        self._look_before()
        self._look_due = None                    # (none owed, or this record, on a range that shows the limit, is it)
        rec = _inputs_held(self.qa, self.qa.record(int(n)))
        if getattr(rec, "account", None) is not None:    # (counted for a loss)
            self._recs.append(rec)
        if _RUN.clipped_blind(self.qa, rec):
            self._look_due = rec
        return rec

    def _look(self, rec: Any, back: Optional[int] = None) -> None:
        def changed() -> None:
            self._changed_at = self._clock_now()
        _RUN.limit_look(self.qa, rec, lambda got: _inputs_held(self.qa, got), changed, back)

    def _look_before(self) -> bool:
        """The look owed (_record), taken now where the range set can't show the limit, the range then put back to it
        (a change of range: the wait to settle counts from it); kept owed where it can (the next record is the look).
        Whether one was taken."""
        rec = getattr(self, "_look_due", None)
        if rec is None or _RUN.shows_limit(self.qa, int(self.qa.input_range)):
            return False
        self._look_due = None
        self._look(rec, back=int(self.qa.input_range))
        return True

    def _look_owed(self) -> None:
        """A play that ends owing a look (no record of it came after the clip): the look, now, while it plays on."""
        rec, self._look_due = getattr(self, "_look_due", None), None
        if rec is not None:
            self._look(rec, back=int(self.qa.input_range))

    @staticmethod
    def _pilot_rms(left, right, fs: int, ext: Tuple[float, float] = (0.0, 0.0)) -> Optional[float]:
        """The pilot's RMS volts when a record holds it (PILOT_SEEN_SHARE of the band's power within
        PILOT_SEEN_HALF_HZ of it), else None. Averaged over the whole record: a pilot that fills only part of a probe
        reads low there, so the level that sets the reading's range is read from the span's own pilot. `ext`: the gain
        before each input, put back on each before the larger is taken (volts at the analyzer, for a range)."""
        best = None
        for x, e in ((np.asarray(left, float), ext[0]), (np.asarray(right, float), ext[1])):
            x = (x - x.mean()) * 10 ** (float(e) / 20.0)
            if len(x) < 64:
                continue
            w = np.hanning(len(x))
            p = np.abs(np.fft.rfft(x * w)) ** 2
            f = np.fft.rfftfreq(len(x), 1.0 / fs)
            band = (f >= 20.0) & (f <= min(20000.0, 0.45 * fs))
            tot = float(p[band].sum())
            near = band & (np.abs(f - _T.PILOT_HZ) <= PILOT_SEEN_HALF_HZ)
            if tot > 0 and float(p[near].sum()) >= PILOT_SEEN_SHARE * tot:
                rms = float(np.sqrt(np.mean(x * x) * p[near].sum() / tot))
                best = rms if best is None else max(best, rms)
        return best

    @staticmethod
    def _pilot_line_rms(x, fs: int, ext_db: float = 0.0) -> Optional[float]:
        """The RMS volts of the pilot's own line in a record of one input (its frequency is known): the power within
        PILOT_SEEN_HALF_HZ of it in a Hann-windowed spectrum, the window's own power taken off; `ext_db`, the gain
        before the input, put back (volts at the analyzer). None for a record too short."""
        x = np.asarray(x, float)
        if len(x) < 64:
            return None
        x = (x - x.mean()) * 10 ** (float(ext_db) / 20.0)
        w = np.hanning(len(x))
        p = np.abs(np.fft.rfft(x * w)) ** 2
        f = np.fft.rfftfreq(len(x), 1.0 / fs)
        near = np.abs(f - _T.PILOT_HZ) <= PILOT_SEEN_HALF_HZ
        return float(math.sqrt(2.0 * float(p[near].sum()) / (len(x) * float(np.sum(w * w)))))

    def _probe(self, seq: List[int]) -> Tuple[Optional[float], float, float]:
        """One probe: (the 997 Hz RMS volts or None, the probe's peak volts, seconds it took). An overload steps to
        the highest range and probes again there."""
        top = int(_T.RANGES_DBV[-1])
        n = _chunks(LISTEN_PROBE_S * self.fs)
        took = 0.0
        while True:
            with acquiring(kept=False):
                rec = self._record(n)
            took += n / self.fs
            if rec.overloaded and int(self.qa.input_range) != top:
                self._set_range(top, seq)       # (the highest range shows the limit: the next probe is the look)
                continue
            left, right = np.asarray(rec.left, float), np.asarray(rec.right, float)
            # the peak on the analyzer's inputs (it sets a range): each input's own gain before it put back on its volts
            # at the device before the larger is taken
            g = self._ext()
            peak = max(float(np.max(np.abs(left - left.mean()))) * 10 ** (g[0] / 20.0),
                       float(np.max(np.abs(right - right.mean()))) * 10 ** (g[1] / 20.0))
            return self._pilot_rms(left, right, self.fs), peak, took

    def older_played(self, plan: Plan, part: Any, old: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """(0.52.0) Whether the play just taken was of the old set's file of this part (OLDER_TOL_DB's header comment):
        {name, part, number, said, found ("other", "asked" or "cannot tell"), words, why (the cause, where it cannot
        tell), seenDb {c: the part's level against its pilot less the setting's, dB}}; None where the old file holds
        another signal (Three-tone's other set of tones is its own procedure's to find)."""
        from dac import pathcheck as _PC
        try:
            was = _M.SignalSpec.from_json(old["spec"])
        except (KeyError, TypeError, ValueError):
            return None
        said, level = older_said(plan.spec, was)
        if not said:
            return None
        pw = part_words(plan.name)
        out: Dict[str, Any] = {"name": plan.name, "part": pw, "number": int(old["number"]), "said": _X.minus(said)}
        if plan.spec.fmt == "dsd":
            found, why = "cannot tell", "a DSD file's level is not compared with its pilot tone"
        elif not level:
            found, why = "cannot tell", f"the two sets differ only in {said}, which a capture does not show"
        else:
            g = self._ext()
            gap = float(was.level) - float(plan.spec.level)
            seen: Dict[str, Tuple[Optional[float], Optional[float], str]] = {}
            for c in ("L", "R"):
                pf = self._pilot_fs.get(c)
                if not pf or pf[1] != plan.name:
                    continue
                try:
                    v = _PC.full_scale_v(part, c)
                    ln = _PC._main_line(part, c)
                except (ValueError, ArithmeticError, AttributeError, TypeError):
                    v, ln = None, None
                x = None
                if v and v > 0 and pf[2] == "pilot":
                    peak = float(v) * math.sqrt(2.0) * 10 ** (g[0 if c == "L" else 1] / 20.0)
                    x = 20.0 * math.log10(peak / float(pf[0]))
                seen[c] = (x, float(ln.freq) if ln is not None else None, str(pf[2]))
            found, why = older_found(seen, gap)
            got = {c: round(t[0], 3) for c, t in sorted(seen.items()) if t[0] is not None}
            if got:
                out["seenDb"] = got
        out["found"] = found
        if found == "other":
            out["words"] = _X.minus(OLDER_STOP_WORDS.format(part=pw[:1].lower() + pw[1:] if pw[:2] != pw[:2].upper() else pw,
                                                            said=said))
        elif found == "cannot tell":
            out["why"] = _X.minus(why)
            out["words"] = _X.minus(OLDER_CANNOT_WORDS.format(part=pw[:1].lower() + pw[1:] if pw[:2] != pw[:2].upper() else pw,
                                                              cause=why))
        else:
            out["words"] = ""
        return out

    def _ext(self) -> Tuple[float, float]:
        """The gain before IN L, IN R (Signal path), which the recordings were divided by: volts at the device."""
        e = getattr(self.qa, "ext_db", None) or (0.0, 0.0)
        return float(e[0] or 0.0), float(e[1] or 0.0)

    def _before(self, seq: List[int], sent: Any = None) -> Optional[float]:
        """What plays before the person is asked (the file before may play on): its 997 Hz level, or None. The file is
        listened for on the range the pilot's known level asks for (_pilot_peak_known), so no change of range need
        come between its onset and the span; with none known, the first file of a run on the highest range
        [design 12.3]."""
        known = self._pilot_peak_known(sent) if sent is not None else None
        if known is not None:
            self._set_range(self._lift(self._range_for(known, sent)), seq)
        elif self.first:
            self._set_range(int(_T.RANGES_DBV[-1]), seq)
        return self._probe(seq)[0]

    def _lift(self, r: int) -> int:
        # no lower than an earlier play's overload left room for (part)
        return int(r) if self._least is None else max(int(r), int(self._least))

    def _pilot_peak_known(self, sent: Any) -> Optional[float]:
        """The pilot's peak volts at the analyzer before it plays: as the run's last header read it, else from the
        last device check's L1 and L2 (the DAC's full scale; the pilot at PILOT_DBFS [design 4.3]), else None (the
        span then on the highest range). A DSD pilot's level is not PCM's full scale's: only one read in the run."""
        if self._span_top:
            return None
        if self._pilot_seen is not None:
            return float(self._pilot_seen) * math.sqrt(2.0)        # (read at the analyzer: _span_pilot_rms)
        if isinstance(sent, _M.DsdStream):
            return None
        levels = self.levels if isinstance(self.levels, dict) else None
        v, how = full_scale_volts(self.d or {}, levels)
        if v is None or how != "levels":
            return None
        # the DAC's full scale is at the device, each channel's own (L2 by channel, raised by L1): on the analyzer's inputs
        # each with its own gain before it, the larger taken. A check that kept no L2 by channel gives its one L2 (as
        # every earlier version took it), behind the input with the most gain
        by = fit_full_scale(self.d or {}, levels)
        g = self._ext()
        if isinstance(by, dict) and by:
            top = max(float(v) * 10 ** (g[0 if c == "L" else 1] / 20.0) for c, v in by.items() if c in ("L", "R"))
        else:
            top = float(v) * 10 ** (max(g) / 20.0)
        return top * 10.0 ** (_T.PILOT_DBFS / 20.0) * math.sqrt(2.0)

    def _change_keeps_pilot(self, rng: int) -> bool:
        """Whether a change of range to rng between the onset's probe and the span leaves the span the pilot the
        header reader needs: the probe and the lead-ins and tails of two records, the analyzer's wait for its relays
        (settle_s; via6_s more into 0 dBV) and ROUND_TRIP_S, against the pilot less STEADY_BEFORE_S's first figure
        and PILOT_SPARE_S."""
        from dac.files import header as _H
        from qa403 import signals as _QS
        if int(self.qa.input_range) == int(rng):
            return True
        settle = float(getattr(self.qa, "settle_s", 0.0) or 0.0)
        if int(rng) == 0 and getattr(self.qa, "via6_s", None):
            settle += float(self.qa.via6_s)
        lead = _QS.lead_frames(self.fs) / float(self.fs)
        spent = _chunks(LISTEN_PROBE_S * self.fs) / float(self.fs) + 2.0 * lead + settle + ROUND_TRIP_S
        return spent <= _T.PILOT_S - _H.STEADY_BEFORE_S[0] - PILOT_SPARE_S

    def _pilot_held_s(self, rec, end: Optional[float] = None) -> Tuple[float, Optional[float]]:
        """(seconds of the pilot a record holds, where it begins in the record in seconds or None): the run of its
        997 Hz envelope over half the pilot's level that ends at `end` (the pilot's falling edge, frames, where the
        header read it), else the longest such run over half the envelope's largest, where that stands over the
        noise (dac.run's own test for a pilot)."""
        from dac import run as _RN
        left, right = np.asarray(rec.left, float), np.asarray(rec.right, float)
        if end is not None:
            k = int(max(0, min(len(left), float(end))))
            left, right = left[:k], right[:k]
        env, blk = _RN._pilot_envelope(left, right, self.fs, float(_T.PILOT_HZ))
        if env is None or not env.max() > 0:
            return 0.0, None
        if end is not None:
            j1 = max(1, len(env) - int(math.ceil(0.05 * self.fs / blk)))
            j0 = max(0, len(env) - int(math.ceil(0.3 * self.fs / blk)))
            level = float(np.median(env[j0:j1])) if j1 > j0 else float(env.max())
            on = env > 0.5 * level
            j = j1
            while j > 0 and on[j - 1]:
                j -= 1
            return float((len(env) - j) * blk / self.fs), float(j * blk / self.fs)
        floor = float(np.median(env)) * 10 ** (_RN.PILOT_ONSET_OVER_DB / 20.0)
        work = np.array(env, dtype=float)
        for _ in range(4):
            # the pilot is the loudest run that ends within the record (its fall, the symbols after it) and is no
            # longer than a pilot: a run longer, or one the record ends in, is a tone of the signal, and is set aside
            if not work.max() > floor:
                break
            on = work > 0.5 * work.max()
            runs, i = [], 0
            while i < len(on):
                if on[i]:
                    j = i
                    while j < len(on) and on[j]:
                        j += 1
                    runs.append((i, j))
                    i = j
                else:
                    i += 1
            fits = [(i, j) for i, j in runs if j < len(on) and (j - i) * blk / self.fs <= _T.PILOT_S + 0.1]
            if fits:
                i, j = max(fits, key=lambda r: r[1] - r[0])
                return float((j - i) * blk / self.fs), float(i * blk / self.fs)
            for i, j in runs:
                work[i:j] = 0.0
        return 0.0, None

    def _clock_now(self) -> float:
        """The acquisition's clock, seconds: on the simulated analyzer its source time (the time base the DAC plays
        on), else the computer's monotonic clock. Every record of a play is placed on it [design 4.3]."""
        fake = _fake_of(self.qa)
        return float(fake.source_time_s) if fake is not None else time.monotonic()

    def _record_timed(self, n: int, start: Optional[Callable[[], None]] = None) -> Tuple[Any, float, Optional[float],
                                                                                            Optional[float]]:
        """A record, (it, when it began on time.monotonic(), when on the player's clock, when its first kept frame
        played on the acquisition's clock (_clock_now)). `start` is called once the analyzer's samples are flowing
        (qa.on_started: after its relays have settled and the transport has begun), so what it starts plays into the
        record; it must not block. The last is None for an analyzer that can't say when its samples flow."""
        qa = self.qa
        # a look owed is taken first, where it is not this record (whose start is what is timed here)
        self._look_before()
        began: List[Tuple[float, Optional[float], float]] = []

        def flowing(frames_before: int = 0, at: Optional[float] = None) -> None:
            # at: when the real transport saw the samples flow (its monotonic clock, this listener's own there)
            if not began:
                now = float(at) if at is not None and _fake_of(qa) is None else self._clock_now()
                began.append((time.monotonic(), self.player.clock() if self.player is not None else None,
                              now - float(frames_before) / self.fs))
                if start is not None:
                    start()
        if not hasattr(qa, "on_started"):
            # an analyzer that can't say when its samples flow (a stand-in): its records are taken to follow on
            self.ctx.check()
            flowing()
            rec = self._record(n)
            return rec, began[0][0], began[0][1], None
        else:
            prev = qa.on_started
            qa.on_started = flowing
            # the frames the analyzer had captured since its last change of range as this record began (None where
            # it does not count them): the reading's age from that change on the acquisition's own count
            got = getattr(qa, "frames_since_change", None)
            self._rec_since = None if got is None else int(got)
            try:
                rec = self._record(n)
            finally:
                qa.on_started = prev
        lead = getattr(rec, "block_start", None)
        if lead is None:
            from qa403 import signals as _QS
            lead = _QS.lead_frames(self.fs)
        if not began:
            # a transport that never said when its samples flowed: its start is not known closely enough to place a
            # reading by (None); only the header's own span, which places itself, may use the record
            self._untimed = True
            return rec, time.monotonic() - (len(rec.left) + 2.0 * float(lead)) / self.fs, None, None
        mono, on_player, t_stream = began[0]
        return rec, mono, on_player, t_stream + float(lead) / self.fs

    def _slack_frames(self) -> float:
        """How far a record's timestamp may be out, capture frames: the transport tells its start when it services
        the first input chunk's completion, a chunk in, and may service it late (TIMING_SLACK_S more)."""
        from qa403 import protocol as _P
        return float(_P.CHUNK_FRAMES) + TIMING_SLACK_S * self.fs

    def _k_of(self, t: float) -> float:
        """Where a frame played at acquisition time t lies on the span's time line (capture frames from the span's
        first)."""
        return (float(t) - float(self._t_span)) * self.fs

    def _due_k(self) -> float:
        """The first capture frame a reading may start at, on the span's time line: the deadline in the file (the
        signal's start and _read_lead_s, unrounded) mapped through the header's fit; with a wait for the input to
        settle, half a pilot cycle later where the fit warns its start may be that far out. One deadline for the span's
        own reading and every further record (which add the timestamps' slack to it: _further)."""
        due = float(self._entry.signal_at) + self._read_lead_s * self._rate
        if self._settle > 0 and getattr(self._hr, "note", ""):
            due += 0.5 * self._rate / float(_T.PILOT_HZ)
        return float(self._hr.capture_frame(due))

    def _since_frames(self, rec: Any, k: int) -> Optional[int]:
        """Frames the analyzer had captured since its last change of range at frame k of the last timed record `rec`
        (its count as the record began, the record's lead-in, k), or None where the analyzer does not count them."""
        if getattr(self, "_rec_since", None) is None:
            return None
        lead = getattr(rec, "block_start", None)
        if lead is None:
            from qa403 import signals as _QS
            lead = _QS.lead_frames(self.fs)
        return int(self._rec_since) + int(lead) + int(k)

    def _last_change_at(self) -> Optional[float]:
        """When the analyzer's input range last changed, on the acquisition's clock (_clock_now), or None where nothing
        says: the later of this listener's own change (_set_range, read on that clock as it was made) and the
        analyzer's own record of its last change (qa.input_changed_at, on the analyzer's clock: brought to the
        acquisition's by its age, qa.clock() less it, taken from _clock_now() at the same moment), so a change made by
        something else (the connect, a measurement or probe before) counts too. On the analyzer both clocks are the
        computer's monotonic one, so the age carries over exactly; on the simulated analyzer the acquisition's clock is
        its source time, and its own clock is the computer's unless a caller sets it to that time base."""
        got = [float(self._changed_at)] if self._changed_at is not None else []
        qa = self.qa
        try:
            age = float(qa.clock()) - float(qa.input_changed_at)
            if math.isfinite(age) and age >= 0:
                got.append(self._clock_now() - age)
        except (AttributeError, TypeError, ValueError):
            pass
        return max(got) if got else None

    def _settle_left_s(self) -> float:
        """The most the analyzer may yet wait for its relays before its next record starts (qa403.analyzer settle_s
        from the last change of range)."""
        qa = self.qa
        try:
            return max(0.0, float(getattr(qa, "settle_s", 0.0) or 0.0) - (float(qa.clock()) - float(qa.input_changed_at)))
        except (AttributeError, TypeError, ValueError):
            return float(getattr(qa, "settle_s", 0.0) or 0.0)

    def _further(self, rng: int, seq: List[int], n_read: int) -> Optional[Tuple[Any, int, float]]:
        """A further record of the play on range rng that holds a whole reading of n_read frames inside the settled
        signal (from _read_lead_s into the signal to its proper end, _steady_frames), placed on the acquisition's
        clock through the header's fit [design 4.3]: (the record, where the reading starts in it, where that is on
        the span's time line), or None when it can't be placed so. It is recorded early enough that the settled
        signal's start (where the play is still in the header) is in it, and its place is read from when it really
        began, every gap between records counted (the analyzer's relays, its round trips, the header's reading). With
        a wait for the input to settle the reading starts at least that long after the input range last changed too
        (the record holds the wait before it: nothing is recorded twice)."""
        from qa403 import signals as _QS
        self._set_range(int(rng), seq)
        # a look owed on a range that can't show the limit is taken now, before the wait is counted (it changes the
        # range); on one that can, the record below is the look
        self._look_before()
        if getattr(self, "_untimed", False):
            return None                          # a record of this play was not timed: none is placed by estimate
        if getattr(self, "_t_span", None) is None:
            # no clock to place it by: it is taken to follow on from the record before, as near as can be known (with
            # a wait to settle, that long is recorded before the reading, as if the range had changed just now)
            k = float(self._at)
            pre = int(math.ceil(self._settle * self.fs)) if self._settle > 0 else 0
            count = getattr(self.qa, "frames_since_change", None)
            if pre and count is not None:
                pre = max(0, pre - int(count) - _QS.lead_frames(self.fs))     # (the analyzer's own count since)
            self._rec_since = None                # (no timed record here: the meta's range age from the clock)
            if self._file_frame(k + pre + n_read) > float(self._steady):
                return None
            piece = int(WAIT_PIECE_S * self.fs)
            while pre > piece:                   # the wait recorded and dropped a piece at a time (a Stop heard)
                m = _chunks(min(piece, pre - piece))
                with acquiring(kept=False):
                    got = self._record(m)
                k += len(got.left)
                pre = max(0, pre - len(got.left))
            rec = self._record(_chunks(n_read + pre) if pre else n_read)
            self._at = k + len(rec.left)
            return rec, pre, k + pre
        lead_s = _QS.lead_frames(self.fs) / float(self.fs)
        now = self._clock_now()
        slack = self._slack_frames()
        count = getattr(self.qa, "frames_since_change", None) if self._settle > 0 else None
        if self._settle > 0 and count is not None:
            # [the wait, held on the acquisition's own count]: the reading's first frame comes at least the wait's
            # frames after the analyzer's last change of range, counted in frames captured since it (no wait for the
            # relays nor gap between records counts), and no earlier than the deadline in the file (_due_k) and the
            # timestamps' slack. The wait is recorded and dropped a piece at a time (a Stop heard between them), and
            # at least one piece follows a change, so the relays' wait is over before the reading's record begins and
            # its start is where the clock says on any analyzer
            k_due = self._due_k()
            need = int(math.ceil(self._settle * self.fs))
            lead_f = _QS.lead_frames(self.fs)
            piece = int(WAIT_PIECE_S * self.fs)
            for _ in range(100000):
                self._look_before()              # (a piece that clipped: its look, the wait counted from it)
                now = self._clock_now()
                left = max(need - (int(self.qa.frames_since_change) + lead_f),
                           k_due + slack - self._k_of(now + lead_s))
                if left <= piece and self._settle_left_s() <= 0:
                    break
                with acquiring(kept=False):
                    self._record(_chunks(max(2048, min(piece, left - piece))))
            now = self._clock_now()
            k_lo = self._k_of(now + lead_s) - slack
            pre_fr = max(0, need - (int(self.qa.frames_since_change) + lead_f))
            pre = max(0, int(math.ceil(k_due - k_lo)), pre_fr)
            if self._file_frame(max(k_due + slack, self._k_of(now + lead_s) + pre_fr) + n_read + slack + ROUND_TRIP_S
                                * self.fs) > float(self._steady):
                return None
            rec, _, _, t_first = self._record_timed(_chunks(n_read + pre))
            if t_first is None:
                return None
            k = self._k_of(t_first)
            self._at = k + len(rec.left)
            since0 = self._since_frames(rec, 0)
            off = max(0, int(math.ceil(k_due + slack - k)), (need - since0) if since0 is not None else 0)
            if off + n_read > len(rec.left) or self._file_frame(k + off + n_read + slack) > float(self._steady):
                return None
            self._placed_t = float(t_first) + off / float(self.fs)
            return rec, off, k + off
        k_settled = (self._due_k() if self._settle > 0 else
                     float(self._hr.capture_frame(float(self._entry.signal_at) + self._read_lead_s * self._rate)))
        if self._settle > 0:                     # (an analyzer that does not count its frames: its clock instead)
            k_due = k_settled
            changed = self._last_change_at()
            if changed is not None:
                # the reading starts the wait after the last change of range as well as after the signal's start
                k_settled = max(k_settled, self._k_of(float(changed) + self._settle))
            # the wait spent recording and dropping pieces of at most WAIT_PIECE_S (a Stop is heard between them) until
            # what is left of it fits in front of the reading in one record; the earliest a record can begin counts the
            # analyzer's wait for its relays
            piece = WAIT_PIECE_S * self.fs
            for _ in range(100000):
                if self._look_before():          # (a piece that clipped: its look, a change of range the wait counts from)
                    changed = self._last_change_at()
                    if changed is not None:
                        k_settled = max(k_due, self._k_of(float(changed) + self._settle))
                now = self._clock_now()
                left = k_settled - (self._k_of(now + self._settle_left_s() + lead_s) - slack)
                if left <= piece:
                    break
                with acquiring(kept=False):
                    self._record(_chunks(min(piece, left - piece)))
            now = self._clock_now()
            k_lo = self._k_of(now + self._settle_left_s() + lead_s) - slack
        else:
            k_lo = self._k_of(now + lead_s) - slack                       # the earliest it can begin
        k_hi = self._k_of(now + self._settle_left_s() + lead_s + ROUND_TRIP_S) + slack   # the latest, near enough
        if self._file_frame(max(k_settled + slack, k_hi) + n_read + slack) > float(self._steady):
            return None
        pre = max(0, int(math.ceil(k_settled - k_lo)))
        rec, _, _, t_first = self._record_timed(_chunks(n_read + pre))
        if t_first is None:
            return None                          # when it began is not known: no reading is placed by it
        k = self._k_of(t_first)
        self._at = k + len(rec.left)
        # the timestamp's own uncertainty (a transfer's completion, serviced late) at both ends of the reading
        slack = self._slack_frames()
        off = max(0, int(math.ceil(k_settled + slack - k)))
        if off + n_read > len(rec.left) or self._file_frame(k + off + n_read + slack) > float(self._steady):
            return None
        self._placed_t = float(t_first) + off / float(self.fs)
        return rec, off, k + off

    def _listen(self, seq: List[int], before: Optional[float]) -> float:
        """Probe until the pilot's onset; the onset probe's peak volts. The onset is a probe holding 997 Hz after one
        that didn't, or at a level more than PILOT_ONSET_DB from the one before: a file before that plays 997 Hz on
        is not taken for the pilot. The peak, not the level, is what the onset gives: a pilot that fills part of the
        probe has its full peak there, where its level reads low; and where what played before is louder, the
        peak is too high, never too low, for the range of the span that must hold the pilot."""
        prev = before
        t0 = self._clock_now()
        waited = 0.0
        most = LISTEN_ONCE_MOST_S if getattr(self, "_once", False) else LISTEN_MOST_S
        while waited < most:
            rms, peak, took = self._probe(seq)
            # the time listened, on the acquisition's clock (the probes' round trips and the relays' waits too, not
            # their frames alone)
            waited = max(waited + took, self._clock_now() - t0)
            if rms is not None and (prev is None or abs(20.0 * math.log10(rms / prev)) > PILOT_ONSET_DB):
                return peak
            prev = rms
        if prev is not None:
            raise Refused(CODE_NOT_HEARD, SAME_TONE_WORDS.format(secs=_X.num(most, "s")))
        raise Refused(CODE_NOT_HEARD, f"no pilot in {_X.num(most, 's')} of listening.")

    def _pilot_clipped(self, rec, hr) -> bool:
        """Whether the record reached the analyzer's full scale within the header's pilot (not merely in the signal
        after it): the pilot's samples' peak against the record's own full scale (its peak over its ADC fraction)."""
        if not getattr(rec, "overloaded", False):
            return False
        frac = float(getattr(rec, "adc_peak_fraction", 0.0) or 0.0)
        if hr.pilot_end is None or frac <= 0:
            return True
        # each input's volts as on the analyzer (its gain before it put back), as the ADC fraction is
        g = self._ext()
        left = np.abs(np.asarray(rec.left, float)) * 10 ** (g[0] / 20.0)
        right = np.abs(np.asarray(rec.right, float)) * 10 ** (g[1] / 20.0)
        whole = float(max(np.max(left, initial=0.0), np.max(right, initial=0.0)))
        if whole <= 0:
            return True
        full = whole / frac
        b = int(max(0, min(len(rec.left), float(hr.pilot_end))))
        a = max(0, b - int(round(_T.PILOT_S * self.fs)))
        seg = max(float(np.max(left[a:b], initial=0.0)), float(np.max(right[a:b], initial=0.0)))
        return seg >= 0.99 * full

    def _span_pilot_rms(self, rec, hr) -> Optional[float]:
        """The pilot's RMS volts as the span holds it: the part of the record before the pilot's falling edge
        (hr.pilot_end) that lies within the pilot, wholly."""
        if hr.pilot_end is None:
            return None
        b = int(float(hr.pilot_end) - SPAN_PILOT_GUARD_S * self.fs)
        a = max(0, int(float(hr.pilot_end) - (_T.PILOT_S - SPAN_PILOT_GUARD_S) * self.fs))
        if b - a < SPAN_PILOT_LEAST_S * self.fs:
            return None
        return self._pilot_rms(np.asarray(rec.left, float)[a:b], np.asarray(rec.right, float)[a:b], self.fs, self._ext())

    def _learn_pilot(self, rec, hr, name: str, only: Sequence[str] = ("L", "R")) -> None:
        """Each input's full-scale peak, volts at the analyzer, from the pilot the span holds (as _span_pilot_rms reads
        it, each input alone): the pilot plays at PILOT_DBFS, the level of a sine with its peak [design 4.3]. `only`:
        the inputs to learn it on (those whose pilot did not clip: _clipped_bound)."""
        if hr.pilot_end is None:
            return
        b = int(float(hr.pilot_end) - SPAN_PILOT_GUARD_S * self.fs)
        a = max(0, int(float(hr.pilot_end) - (_T.PILOT_S - SPAN_PILOT_GUARD_S) * self.fs))
        if b - a < SPAN_PILOT_LEAST_S * self.fs:
            return
        g = self._ext()
        for c, x, e in (("L", rec.left, g[0]), ("R", rec.right, g[1])):
            if c not in only:
                continue
            seg = np.asarray(x, float)[a:b]
            if self._pilot_rms(seg, seg, self.fs, (e, e)) is None:  # (the one input, read as both: no pilot there)
                continue
            # the pilot's own line, not the record's broadband level: what else the DAC puts out (a DSD converter's
            # ultrasonic noise) is not the pilot's level
            rms = self._pilot_line_rms(seg, self.fs, e)
            if rms is not None and rms > 0:
                self._pilot_fs[c] = (float(rms) * math.sqrt(2.0) / 10 ** (_T.PILOT_DBFS / 20.0), name, "pilot")

    def _clipped_bound(self, rec, hr, name: str) -> None:
        """A pilot that clipped the input range, each input judged on its own. Where its pilot reached the record's full
        scale on both polarities in at least PILOT_CLIPPED_SHARE of its cycles (a pilot over the range: a transient
        clips a cycle or a few, an offset one polarity only, so neither can meet it), the full scale is at least that
        full scale's volts over the pilot's ratio (PILOT_DBFS), a lower bound kept as this run's figure on that input
        until a record that did not clip shows it (_learn_from_signal). Where its pilot did not reach the full scale at
        all, its own figure (_learn_pilot). Otherwise nothing is learnt on that input: the run goes on as on main, the
        part's own reading giving the figure."""
        frac = float(getattr(rec, "adc_peak_fraction", 0.0) or 0.0)
        g = self._ext()
        left = np.asarray(rec.left, float) * 10 ** (g[0] / 20.0)
        right = np.asarray(rec.right, float) * 10 ** (g[1] / 20.0)
        whole = float(max(np.max(np.abs(left), initial=0.0), np.max(np.abs(right), initial=0.0)))
        # the record's own full scale in volts at the input (its peak over its ADC fraction), else the range's clip
        full = whole / frac if whole > 0 and frac > 0 else _RUN.range_clip_v(self.qa, int(rec.input_range))
        b = int(max(0, min(len(rec.left), float(hr.pilot_end)))) if hr.pilot_end is not None else len(rec.left)
        a = max(0, b - int(round(_T.PILOT_S * self.fs)))
        per = max(1, int(round(self.fs / float(_T.PILOT_HZ))))       # one of the pilot's cycles, frames
        top = 0.99 * full
        clean = []
        for c, x in (("L", left), ("R", right)):
            seg = x[a:b]
            if not float(np.max(np.abs(seg), initial=0.0)) >= top:
                clean.append(c)
                continue
            n = len(seg) // per
            if n <= 0:
                continue
            cyc = seg[:n * per].reshape(n, per)
            both = (cyc.max(axis=1) >= top) & (cyc.min(axis=1) <= -top)
            if float(np.mean(both)) >= PILOT_CLIPPED_SHARE:
                self._pilot_fs[c] = (full / 10 ** (_T.PILOT_DBFS / 20.0), name, "pilot-clipped")
        if clean:
            self._learn_pilot(rec, hr, name, only=clean)

    def _learn_from_signal(self, part: Any, name: str) -> None:
        """The part's own reading, after its pilot clipped: the DAC's full scale it shows on each input
        (dac.pathcheck.full_scale_per_channel, the gain before each input put on), kept for the files after it where it is
        no lower than the bound the clipped pilot gave."""
        from dac import pathcheck as _PC
        try:
            by = _PC.full_scale_per_channel(part)
        except (ValueError, ArithmeticError, AttributeError, TypeError):
            return
        g = self._ext()
        # a DSD part shows the volts of a sine at full modulation; a DSD part's peak is charged in dB SA-CD, whose 0 dB
        # is a sine of half that peak (dac.levels.SACD_REF_AMP), as on the audio-device route
        ref = _LV.SACD_REF_AMP if str(getattr(getattr(part, "spec", None), "fmt", "pcm")) == "dsd" else 1.0
        for c, v in (by or {}).items():
            if c not in ("L", "R") or not (isinstance(v, (int, float)) and math.isfinite(v) and v > 0):
                continue
            peak = float(v) * ref * math.sqrt(2.0) * 10 ** (g[0 if c == "L" else 1] / 20.0)
            was = self._pilot_fs.get(c)
            if was is None or was[2] != "pilot-clipped" or peak >= was[0]:
                self._pilot_fs[c] = (peak, name, "signal")

    def _seen(self, plan: Plan) -> Dict[str, Tuple[float, str]]:
        """This run's own figure on each input, with its source as the words name it for this part."""
        out = {}
        for c, (v, name, how) in self._pilot_fs.items():
            mine = name == plan.name
            out[c] = (v, {"pilot": "pilot" if mine else "earlier-pilot",
                          "pilot-clipped": "pilot-clipped" if mine else "earlier-pilot-clipped",
                          "signal": "signal"}[how])
        return out

    def _peak_check(self, plan: Plan, sent: Any, then: str, pilot: bool = False, later: bool = False) -> None:
        """Refuse the part (peak_refusal) where the peak it will put on an input is past the stop point, from the larger
        of this run's own figure on that input and the saved check's (check_fs). later: the parts still to come are
        judged by the same figures, the part named that would pass it. On refusal after the signal has started
        (PEAK_STARTED), the program's player is stopped at once, and the analyzer's latch set as a record past the
        limit sets it (latch_started)."""
        full = _merged(self._seen(plan), self.check_fs)
        todo = [(plan, sent)]
        if later:
            names = [p.name for p, _ in self.to_play]
            todo += list(self.to_play[names.index(plan.name) + 1:]) if plan.name in names else []
        worst = None
        for p, x in todo:
            got = peak_on_inputs(p, x, full, pilot=pilot)
            if got is not None and over_stop_point(got[1]) and (worst is None or got[1] > worst[1][1]):
                worst = (p, got)
        if worst is None:
            return
        if then == "computer-pilot" and self.player is not None:
            try:
                self.player.halt()
            except Exception:                  # noqa: BLE001  a player already gone: nothing plays
                pass
        r = peak_refusal(worst[0], worst[1], then, self.check_when)
        if then in PEAK_STARTED:
            latch_started(self.qa, r)
        raise r

    def _range_for(self, pilot_peak: float, sent: Any, *, with_pilot: bool = True) -> int:
        """The lowest range that holds the signal's peak [design 7.2 item 1], and the pilot's too with_pilot (the span
        that holds the header); the signal's peak scaled from the pilot's ([design 4.3]: the pilot at PILOT_DBFS, the
        level of a sine with its peak)."""
        if isinstance(sent, _M.DsdStream):
            pk_db = (sent.figures or {}).get("peakDbSacd")
            ratio = 10 ** ((float(pk_db) - _T.PILOT_DBFS) / 20.0) if pk_db is not None else 1.0
        else:
            fig = sent.figures
            ratio = max(float(fig.true_peak), float(fig.peak_formula)) / 10 ** (_T.PILOT_DBFS / 20.0)
        peak = max(pilot_peak, pilot_peak * ratio) if with_pilot else pilot_peak * ratio
        try:
            return _CP.lowest_range(_CP.peak_dbv(peak), self.ch)
        except Refused:
            return int(_T.RANGES_DBV[-1])

    # -- where a record lies in the file
    @staticmethod
    def _steady_frames(entry: Any, sent: Any) -> int:
        """How much of the file, from signalAt, is the signal proper [design 4.3]: a DSD stream's without its fade-out
        and closing silence pattern (the file's signalFrames counts its fade-in and that tail as well); a PCM file's
        signal is all signal proper, from signalAt to its end."""
        if isinstance(sent, _M.DsdStream):
            return int(sent.bits.shape[0]) - int(sent.lead) - int(sent.tail)
        n = int(entry.signal_frames) - (int(entry.signal_at) - int(entry.header_frames))
        lay = getattr(sent, "layout", None)
        if _plays_once(sent) and lay is not None:
            # (a reading of all of it that began later than this would miss the mark it starts with)
            n = min(n, lay.begin_by + int(lay.reading_s(READ_LEAD_S) * lay.rate))
        return n

    def _file_frame(self, k: float) -> float:
        """The file frame, counted from the signal's first, playing at capture frame k of the span's time line."""
        return float(self._hr.fit.dac_time(np.array([float(k)]))[0]) * self._rate - float(self._entry.signal_at)

    def _pilot_fit(self, k: int) -> _M.ClockFit:
        return _shift(self._hr.fit, k, float(self._entry.signal_at) / self._rate,
                      source=_RUN.HEADER_PILOT_ALONE_SOURCE)

    def _withhold(self, why: str) -> None:
        """No pilots' fit for any record of the play: the part's reading needs one, so the analysis has no grid and
        says why (dac.run.analyse_part, meta["pilots"]["why"])."""
        for cap, _ in self._stamped:
            cap.meta.pop("pilotFit", None)
            cap.meta["pilots"] = {"why": why.rstrip(".") + "."}

    def _closing_pilot(self) -> None:
        """[design 8.5]: the pilots either side of a part with no tone to time: the header's and the file's closing
        pilot, recorded on the span's range in one record from the play's last record on, found there by its 997 Hz
        envelope (the last run of it at least half a pilot long) and fitted clear of its edges. The ratio
        is interpolated between the two (a quadratic through the header's fit, the drift the pilots' difference),
        and every record of the play gets that fit for its own place. A file with no closing pilot, or one not
        timed, leaves the part without a pilots' fit, with words. How the closing pilot is found and fitted is the
        program's own."""
        from dac.clock import fit as _FIT
        from dac.files import header as _H
        entry, hr, rate, fs = self._entry, self._hr, self._rate, self.fs
        at = getattr(entry, "closing_pilot_at", None)
        if at is None:
            if entry.container == "wav":
                self._withhold(NO_CLOSING_PILOT_WORDS if getattr(self, "_planned_pilots", True)
                               else WEAK_TONE_NO_CLOSING_PILOT_WORDS)
            return                              # DSD: pilots around a stream are not built; the header's alone
        from dac.run import _pilot_envelope
        n_p = int(round(_T.PILOT_S * rate))
        end = hr.capture_frame(float(at + n_p)) + CLOSING_LATE_S * fs
        self._set_range(self._span_rng, [])
        from qa403 import signals as _QS
        timed = getattr(self, "_t_span", None) is not None
        if timed and self._settle > 0:
            # (a file written for the wait has room after its readings: what comes before the closing pilot's own
            # interval is recorded and dropped a piece at a time, so no record grows past one piece and the pilot's
            # interval, and a Stop is heard between them)
            piece = WAIT_PIECE_S * fs
            w0 = hr.capture_frame(float(at)) - (self._slack_frames() + CLOSING_PILOT_S * fs)
            for _ in range(100000):
                left = w0 - self._k_of(self._clock_now() + _QS.lead_frames(fs) / float(fs))
                if left <= piece:
                    break
                with acquiring(kept=False):
                    self._record(_chunks(max(2048, min(piece, left - piece))))
        k_lo = self._k_of(self._clock_now() + _QS.lead_frames(fs) / float(fs)) if timed else float(self._at)
        rec, _, _, t_first = self._record_timed(_chunks(max(end - k_lo, 2048)))
        k_rec = self._k_of(t_first) if timed and t_first is not None else k_lo   # where it really began
        self._at = k_rec + len(rec.left)
        if lossy(rec):
            self._withhold(CLOSING_PILOT_MISSED_WORDS.format(why="part of its recording may be missing"))
            return
        left_all, right_all = np.asarray(rec.left, float), np.asarray(rec.right, float)
        # [design 8.5]: the closing pilot is looked for in its own interval of the file alone, placed in this record
        # through the header's fit (as near as the record's start is known): a part's own body is often a 997 Hz tone,
        # and must never stand in for it
        tol = int(math.ceil(self._slack_frames() + CLOSING_PILOT_S * fs))
        lo = int(math.floor(hr.capture_frame(float(at)) - k_rec))
        hi = int(math.ceil(hr.capture_frame(float(at + n_p)) - k_rec))
        w0, w1 = max(0, lo - tol), min(len(left_all), hi + tol)
        runs: List[Tuple[int, int]] = []
        blk = 1
        if w1 - w0 > 0:
            env, blk = _pilot_envelope(left_all[w0:w1], right_all[w0:w1], fs, float(_T.PILOT_HZ))
            if env is not None and env.max() > 0:
                on = env > 0.5 * env.max()
                i = 0
                while i < len(on):
                    j = i
                    while j < len(on) and on[j]:
                        j += 1
                    if j - i >= 0.5 * _T.PILOT_S * fs / blk:
                        runs.append((w0 + i * blk, w0 + j * blk))
                    i = j + 1
        if not runs:
            self._withhold(CLOSING_PILOT_MISSED_WORDS.format(why="it was not heard where it plays"))
            return
        a = max(runs[-1][0], lo) + int(round(CLOSING_PILOT_S * fs))
        b = min(runs[-1][1], hi) - int(round(CLOSING_PILOT_S * fs))
        if b - a < _H.FIT_MIN_S * fs:
            self._withhold(CLOSING_PILOT_MISSED_WORDS.format(why="too little of it was recorded"))
            return
        left, right = left_all[a:b], right_all[a:b]
        lines = [_H.pilot_line(nm, 10.0 ** (_H.PILOT_DBFS / 20.0)) for nm in ("L", "R")]
        try:
            after = _FIT.fit_report(left, right, fs, rate, lines, block_s=_H.FIT_BLOCK_S, drift=False).clock
        except (Refused, ValueError) as e:
            self._withhold(CLOSING_PILOT_MISSED_WORDS.format(
                why=str(getattr(e, "words", None) or e).rstrip(".")))
            return
        r0, r1 = float(hr.fit.a[1]), float(after.a[1])
        # where each ratio was read: the middle of the header's fit span (dac.files.header), the middle of this one
        sh = (float(hr.pilot_end) - (_H.FIT_GUARD_S + _H.FIT_SPAN_S / 2.0) * fs) / fs
        st = (k_rec + 0.5 * (a + b)) / fs
        a2 = (r1 - r0) / (2.0 * (st - sh))
        th = float(hr.fit.dac_time(sh * fs))
        source = "pilots: the file's header pilot and its closing pilot (4.3, 8.5)"
        # [design 8.5; design errata E19]: the drift between the two pilots is the bound, with each pilot's own
        # scatter, as dac.clock.fit.pilots_report has it on the direct route
        bound = abs(r1 - r0) * (st - sh) * _FIT.PILOT_DRIFT_SHARE
        sigma = math.sqrt(bound * bound + (float(hr.fit.sigma_s) ** 2 + float(after.sigma_s) ** 2) / 2.0)
        both = _M.ClockFit(fs, rate, (th - r0 * sh + a2 * sh * sh, r0 - 2.0 * a2 * sh, a2), sigma, source)
        moved = (r1 - r0) * 1e6
        info = {"beforePpm": (r0 - 1.0) * 1e6, "afterPpm": (r1 - 1.0) * 1e6, "movedPpm": moved,
                "apartS": st - sh, "words": CLOSING_PILOT_WORDS.format(moved=_X.num(moved, "ppm", signed=True))}
        for cap, k in self._stamped:
            cap.meta["pilotFit"] = _shift(both, k, float(entry.signal_at) / rate, source=source)
            cap.meta["closingPilot"] = dict(info)

    def _stamp(self, cap: _M.Capture, k: int, estimated: bool, notes: Sequence[str] = ()) -> _M.Capture:
        """What every record of the play carries: the file, the header as read and who named the file
        [design 4.3], its notes, and the header pilot's fit for its own place when the part has no tone to time."""
        hr, entry = self._hr, self._entry
        cap.meta["file"] = {"number": int(entry.number), "name": entry.name, "path": entry.path}
        cap.meta["header"] = hr.to_json()
        cap.meta["namedBy"] = hr.named_by
        if hr.number is None:
            cap.meta["namedByWords"] = (f"{hr.words} The part is named from the manifest's order: file "
                                        f"{entry.number}, {entry.name}.")
        if estimated:
            cap.meta["playedFromWords"] = ESTIMATED_WORDS
        if notes:
            cap.meta["notes"] = list(notes)
        if self._needs_pilots:
            cap.meta["pilotFit"] = self._pilot_fit(k)
            self._stamped.append((cap, k))
        return cap

    # -- one part
    def part(self, plan: Plan, entry: Any, sent: Any) -> Tuple[_M.Part, Any]:
        from dac.run import analyse_part, record_frames, reading_periods
        n_read = record_frames(plan.seconds, sent, self.fs)
        periods, read_s = reading_periods(plan.seconds, sent)
        # the full scale given is PCM's: a DSD stream's fit is not given it, as on the direct route (dac.run.Runner)
        self._fsv = None if isinstance(sent, _M.DsdStream) else self.full_scale_v
        # the wait for the input to settle: the reading starts at least that long after the signal starts in the file
        # (the file holds that much more signal: dac.sink.files.play_seconds) and after the range last changed
        # (_further). A DSD stream's file is as it was, and its readings as they were; a signal played once has its
        # own idle time and silences in place of the wait, and its marks in place of the pilots
        self._settle = 0.0 if isinstance(sent, _M.DsdStream) or _plays_once(sent) else max(0.0, float(self.settle_s or 0.0))
        self._read_lead_s = max(READ_LEAD_S, self._settle)
        why = ""
        dc = self.dc.get(plan.name)
        self._once = _plays_once(sent)
        self._least = None
        self._learn_signal = False
        last_again: Optional[_Again] = None
        missed: List[Dict[str, Any]] = []
        played = self.player is not None
        for attempt in range(PLAYED_TRIES if played else FILE_TRIES):
            seq: List[int] = []
            # the program's plays start with the lead-in that worked for this DAC before (in this run, or its last
            # check), so the first play of every part isn't the one that finds out again
            used = min(self._lead_from + attempt, len(LEAD_INS) - 1)
            lead = LEAD_INS[used] if played else ("", 0.0)
            self._last_rec = None
            self._look_due = None
            self._recs, self._rec_of = [], {}           # the play's records, and each of its captures' own
            self._head, self._moved = None, []
            # before it is asked for or played, the peak it will put on the inputs, from the best figure known now
            self._peak_check(plan, sent, "computer" if played else "person", pilot=True)
            if not played:
                title = _plain_title(plan.name)
                words = PLAY_FILE_WORDS.format(number=entry.number, name=title)
                said = ""
                if why:
                    # what went wrong, in plain words, the track heard beside the one asked for
                    heard = (last_again.detail.get("heard") if last_again is not None and last_again.kind == "wrong" else None)
                    said = (WRONG_TRACK_WORDS.format(heard=heard, number=entry.number, name=title) if heard is not None else
                            _again_words(last_again, missed[-1] if missed else None, entry.number, title))
                    words = PLAY_AGAIN_WORDS.format(number=entry.number, name=title)
                # what to know first, before the play itself, as the window has it: why it is asked again, and the DC
                # level it plays [design errata]
                words = " ".join([x for x in (said + "." if said else "", dc) if x] + [words])
                before = self._before(seq, sent)
                # the window shows the track and the test, and what to know first (why it is asked again, the DC it
                # plays) above the steps; the file stays the playback's own, in the live prompt alone
                steps = (["Stop the player.", f"Play track {entry.number}, {title}, from its start."] if why
                         else [f"Play track {entry.number}, {title}, on your player."])
                self.ctx.pause(words, {"file": str(self.folder / entry.path), "number": int(entry.number),
                                       "name": plan.name, "title": title, "seconds": float(entry.file_seconds),
                                       "head": (f"play track {entry.number} again" if why
                                                else f"play track {entry.number} on your player"),
                                       "caution": [x for x in (said + "." if said else "", dc) if x],
                                       "steps": steps, "continueLabel": "Done: it is playing",
                                       "reads": f"{title}, as it plays"})
            try:
                if played:
                    # the program plays it, nobody asked: a miss is played again at once, with a longer lead-in
                    first, k_first, notes, hr = self._take_played(plan, entry, sent, seq, n_read, periods, read_s,
                                                                  lead)
                else:
                    first, k_first, notes, hr = self._take(plan, entry, sent, seq, before, n_read, periods, read_s)
                if self._least is not None:
                    notes = list(notes) + [OVERLOAD_REPLAY_WORDS.format(
                        rng=_X.num(_CP.RANGES_DBV[_CP.RANGES_DBV.index(self._least) - 1], "dBV", signed=True),
                        up=_X.num(self._least, "dBV", signed=True))]
                # [design 8.5; design errata E19]: a part with no tone strong enough to time the DAC's clock is timed
                # by the pilots either side of it, the header's and the file's closing pilot (_closing_pilot), in
                # every record of the play
                # A PCM part planned between pilots is timed by them whatever its own lines could do, as on the direct
                # route (dac.run.Runner.capture) [design errata E19]
                self._planned_pilots = bool(plan.pilots) and not isinstance(sent, _M.DsdStream)
                self._needs_pilots = not _plays_once(sent) and (self._planned_pilots
                                                                or not self._own_fit_ok(first, sent, self._rate))
                self._stamped: List[Tuple[_M.Capture, int]] = []
                self._stamp(first, k_first, "playedFromWords" in first.meta, notes)
                retakes = 0
                while first.overloaded and retakes < len(_T.RANGES_DBV):
                    up = _CP.range_up(int(first.input_range))
                    if up is None:
                        break
                    if self._settle > 0:
                        # with the wait the file holds no room for a retake ([design 4.3]: a reading is taken whole):
                        # the part is played again, read on the range up from its start, as when a retake would run
                        # past the signal's end
                        self._least = up
                        raise _Again(FILE_ENDED_WORDS.format(number=entry.number), "ended",
                                     getattr(self, "_timings", {}),
                                     reason=f"it overloaded the {_X.num(int(first.input_range), 'dBV', signed=True)} "
                                            "range: it is read on the range up from its start")
                    more = self._more(plan, sent, up, seq, n_read, periods, read_s, notes)
                    self._still_playing(entry)
                    if more is None:
                        # [design 4.3]: the reading is taken whole; the file is played again, and read on the
                        # range up from the start
                        self._least = up
                        raise _Again(FILE_ENDED_WORDS.format(number=entry.number), "ended",
                                     getattr(self, "_timings", {}),
                                     reason=f"it overloaded the {_X.num(int(first.input_range), 'dBV', signed=True)} "
                                            "range, and the part would end before its reading one range up could be "
                                            "taken whole: it is read on that range from its start")
                    first = more
                    retakes += 1
                # every record of the play is inside the retry: a player that stops during any of them has the part
                # played again, never a record of silence kept as a reading
                up_cap = again_cap = None
                if plan.ranges == "two":
                    sr = _CP.second_range(int(first.input_range), self.ch)
                    first.meta["secondRange"] = sr
                    if sr["up"] is not None:
                        up_cap = self._more(plan, sent, int(sr["up"]), [], n_read, periods, read_s, ())
                        self._still_playing(entry)
                        if up_cap is None:
                            self._no_room(entry, "the reading one range up")
                            first.meta.setdefault("notes", []).append(
                                NOT_TAKEN_WORDS.format(what="The reading one range up (7.2 item 2)"))
                        else:
                            up_cap.meta["secondRange"] = sr
                            again_cap = self._more(plan, sent, int(first.input_range), [], n_read, periods, read_s,
                                                   ())
                            self._still_playing(entry)
                            if again_cap is None:
                                self._no_room(entry, "the first range read again")
                                first.meta.setdefault("notes", []).append(
                                    NOT_TAKEN_WORDS.format(what="The first range read again (7.2 item 3)"))
                self.read_at = float(self.clock()) if self.clock is not None else None
                if self._needs_pilots or (getattr(entry, "closing_pilot_at", None) is not None and self.player is None):
                    # (a file with a closing pilot the person plays is heard to its end even when its part times itself:
                    # the next file's pilot is not then asked for over this one's; one this computer plays is stopped
                    # once its part has timed itself, the closing pilot never waited for)
                    self._closing_pilot()
                    self._still_playing(entry, closing=True)
            except _Again as e:
                self._look_owed()                # (a record of this play clipped where the limit can't be seen)
                replaced(*self._recs)            # (nothing of this play is used)
                last_again = e
                if played:
                    lead = getattr(self, "_lead_played", lead)      # the lead-in it really played
                missed.append(_miss(attempt + 1, e, lead))
                # what is kept of it: for a part the program played, the miss's own words (never "named by the
                # user": nobody was asked); the person is told the reader's
                why = missed[-1]["why"] if played else e.why
                if played:
                    self.player.stop()
                self._keep_failed(plan, entry, missed[-1])
                self._log_miss(plan, missed[-1])
                continue
            except BaseException:
                self._look_due = None            # the run ends here: no look after it
                raise
            self._look_owed()                    # (the play's last record clipped where the limit can't be seen)
            break
        else:
            raise _NotHeard(why, missed)
        used_recs = [self._rec_of.get(id(c)) for c in (first, up_cap, again_cap) if c is not None]
        if any(r is not self._head for r in used_recs):
            used_recs.append(self._head)         # (it says where the others are)
        replaced(*[r for r in self._recs if not any(r is u for u in used_recs)])
        self.first_t = self._cap_t.get(id(first))
        self._cap_t.clear()
        if played and used > self._lead_from and getattr(self, "_lead_played", ("", 0.0))[1] > 0:
            self._lead_from = used               # the lead-in that worked: the parts after this start with it
        if played:
            lead = getattr(self, "_lead_played", lead)          # the lead-in it really played
        # what the play took, for the run's record [design 4.3]: how many plays, those that missed, and this one's
        # timings and the pilot its span held
        first.meta["play"] = {"tries": len(missed) + 1, "missed": missed, "leadIn": lead[0] or None,
                              "leadInS": float(lead[1]), **getattr(self, "_timings", {})}
        if self.player is not None:
            self.player.stop()                  # the play ends with its last record
        if self._fsv is not None:
            # the full scale the fit was given, kept with the record, so the record analysed again is timed as here
            first.meta["fitFullScaleV"] = self._fsv
        part = analyse_part(plan.name, sent, first, up=up_cap, again=again_cap, characterisation=_CP.own_figures(
            self.ch, {"path": dict(zip(("extL", "extR"), self._ext()))}), full_scale_v=self._fsv)
        if self._learn_signal:
            # its pilot clipped: the first reading of it that did not clip gives the full scale for the files after it
            self._learn_signal = False
            if not first.overloaded:
                self._learn_from_signal(part, plan.name)
        return part, hr

    def _take(self, plan, entry, sent, seq, before, n_read, periods, read_s):
        """One play the person started: (the reading's capture, its first frame on the span's time line, notes, the
        header as read). The pilot's onset is heard in probes, and the span recorded on the range it was heard on,
        or on the range the onset's peak asks for where the change leaves the pilot whole (_change_keeps_pilot).
        Raises _Again when this play gave no whole reading."""
        from dac.files import header as _H
        t0 = time.monotonic()
        t: Dict[str, Any] = {"listenS": 0.0, "onsetS": None, "rangeS": None, "recordS": None, "playerS": None,
                             "pilotHeldS": None, "range": int(self.qa.input_range)}
        self._timings = t
        try:
            pilot = self._listen(seq, before)
        except Refused as e:
            nothing = str(e.words).startswith("no pilot")
            raise _Again(f"File {entry.number} was not heard: {e.words}", "nothing" if nothing else "listen", t,
                         reason=str(e.words).rstrip(".")) from None
        t["onsetS"] = _secs(time.monotonic() - t0)
        self.first = False
        heard_rng = int(self.qa.input_range)
        span_rng = self._lift(self._range_for(pilot, sent))       # holds the header's pilot and the signal
        # the reading's range ([design 7.2 item 1]: the signal alone), as the onset's peak suggests it; read again below
        # from the pilot the span holds
        read_guess = self._lift(self._range_for(pilot, sent, with_pilot=False))
        if span_rng != heard_rng and not self._change_keeps_pilot(span_rng):
            # the wait for the relays would eat the pilot: the span stays where the onset was heard, and holds the
            # header (and the reading, where that is its range too)
            planned = read_guess == heard_rng and span_rng <= heard_rng
            span_rng = heard_rng
        else:
            planned = read_guess == span_rng
        if span_rng != int(self.qa.input_range):
            t["rangeS"] = _secs(time.monotonic() - t0)
        self._set_range(span_rng, seq)
        t["range"] = span_rng
        n = _chunks((_H.header_seconds() + (self._read_lead_s if planned else READ_LEAD_S)) * self.fs
                    + (n_read if planned else 0))
        self._untimed, self._placed_t = False, None
        rec, began, _, self._t_span = self._record_timed(n)
        self._last_rec = rec
        t["recordS"] = _secs(began - t0)
        return self._after_span(plan, entry, sent, seq, n_read, periods, read_s, rec, span_rng, planned,
                                lambda: self._lift(self._range_for(pilot, sent, with_pilot=False)))

    def _take_played(self, plan, entry, sent, seq, n_read, periods, read_s, lead):
        """One play the program started (self.player): the analyzer's record is begun on the range for the pilot's
        known level (_pilot_peak_known; else the highest), and the player started PLAY_AFTER_S after its samples
        begin to flow, so the record the header is read from holds the whole pilot; the range changes only after the
        header is read. `lead`: the lead-in (kind, seconds) the file is played with (LEAD_INS). The record allows the
        player self._start_s to start sounding, grown where a play started late. As _take otherwise."""
        from dac.files import header as _H
        from dac.sink.files import folder_lock
        top = int(_T.RANGES_DBV[-1])
        known = self._pilot_peak_known(sent)
        if known is None:
            span_rng, planned = self._lift(top), False
        else:
            span_rng = self._lift(self._range_for(known, sent))
            planned = self._lift(self._range_for(known, sent, with_pilot=False)) == span_rng
        # a wait longer than one span holds: the reading is a further record of the same play, the wait before it
        # spent a piece at a time (_further)
        self._wait_apart = self._settle > WAIT_IN_SPAN_MOST_S
        planned = planned and not self._wait_apart
        kind, lead_s = lead
        # the private copy it plays, taken under the folder's lock and checked against the manifest (a set written
        # again meanwhile never plays as the part), with its lead-in: made now, before the record, never as it begins
        with folder_lock(self.folder):
            src = self.player.prepare(self.folder / entry.path, lead=kind, lead_s=float(lead_s),
                                      digest=getattr(entry, "file_digest", None) or None)
        # the lead-in the copy really has (a DSD file has none): the record, the play's record and what is learnt
        # from it go by that, not by what was asked
        got = float(self.player.lead_of(src)) if hasattr(self.player, "lead_of") else float(lead_s)
        if got <= 0:
            kind, lead_s = "", 0.0
        self._lead_played = (kind, float(lead_s))
        t0 = time.monotonic()
        # (a signal played once: the most from the first play on, for its reading can't be moved later and each play
        # again costs the whole of it)
        allow = PLAY_START_MOST_S if _plays_once(sent) else float(self._start_s)
        t: Dict[str, Any] = {"listenS": 0.0, "onsetS": None, "rangeS": None, "recordS": None, "playerS": None,
                             "playerAfterS": None, "pilotHeldS": None, "pilotAtS": None, "range": span_rng,
                             "startAllowS": allow}
        self._timings = t
        if span_rng != int(self.qa.input_range):
            t["rangeS"] = 0.0
        self._set_range(span_rng, seq)
        n = _chunks((PLAY_AFTER_S + allow + float(lead_s) + _H.header_seconds()
                     + (self._read_lead_s if planned else READ_LEAD_S)) * self.fs + (n_read if planned else 0))
        if planned and self._settle > 0 and n > _RUN.MAX_FRAMES:
            # more than one record takes: the span holds the header, and the reading is a further record
            self._wait_apart, planned = True, False
            n = _chunks((PLAY_AFTER_S + allow + float(lead_s) + _H.header_seconds() + READ_LEAD_S) * self.fs)

        def start() -> None:
            self.player.play(src, lead=kind, lead_s=float(lead_s), after_s=PLAY_AFTER_S)
        self._untimed, self._placed_t = False, None
        rec, began, on_player, self._t_span = self._record_timed(n, start)
        self._last_rec = rec
        t["recordS"] = _secs(began - t0)
        st = self.player.status() or {}
        at = st.get("startedAt")
        if at is not None and on_player is not None:
            t["playerAfterS"] = _secs(float(at) - float(on_player))
            t["playerS"] = _secs(float(t["recordS"] or 0.0) + float(at) - float(on_player))
        try:
            out = self._after_span(plan, entry, sent, seq, n_read, periods, read_s, rec, span_rng, planned,
                                   lambda: self._lift(self._range_for(known, sent, with_pilot=False))
                                   if known is not None else span_rng,
                                   further=UNKNOWN_LEVEL_WORDS if known is None else None)
        except _Again as e:
            st = self.player.status() or {}
            if st.get("refusal"):                      # the device changed under the run: it stops, said
                raise Refusal(st.get("refusalCode") or CODE_PATH, str(st["refusal"])) from None
            if st.get("words") and e.kind in ("nothing", "short", "header"):
                raise _Again(f"File {entry.number} was not heard: {st['words']}", "player", t,
                             reason=st["words"]) from None
            if e.kind in ("nothing", "short", "header"):
                self._later(t, float(lead_s), str(e.detail.get("reason") or ""))
            if rec.overloaded and e.kind in ("nothing", "short", "header"):
                # the pilot itself could not be read on the range its known level asked for (the DAC's volume
                # moved?): the next span on the highest range
                self._pilot_seen, self._span_top = None, True
            raise
        # [design 4.3]: a part is taken only from a play that played: one whose player stopped with an error, or
        # before its part had played through, gave silence where the reading was
        failed = self._player_failed()
        if failed:
            raise _Again(f"File {entry.number} was not heard whole: {failed}", "player", t, reason=failed)
        self._learn_start(t, float(lead_s))
        return out

    def _keep_failed(self, plan: Plan, entry: Any, miss: Dict[str, Any]) -> None:
        """A failed play's span, kept where the run keeps its diagnostics (ctx.dac_diag_dir, inside the project:
        ctx.dac_diag_root), so that one failed record can be looked at afterwards: the two inputs as recorded (volts,
        float32), the capture rate, the range and the play's record as codes and figures (its kind, lead-in and
        timings; no words a player wrote). Each under a name of its own, made new (never over another); at most
        DIAG_MOST and DIAG_RUN_BYTES to a run, the folder held to DIAG_FOLDER_BYTES by dropping its oldest. Never
        through a link out of the project; nothing kept without a folder."""
        import json as _json
        import os as _os
        import uuid as _uuid
        folder = getattr(self.ctx, "dac_diag_dir", None)
        root = getattr(self.ctx, "dac_diag_root", None)
        rec = self._last_rec
        if folder is None or rec is None or self._kept >= DIAG_MOST:
            return
        left = np.asarray(rec.left, np.float32)
        right = np.asarray(rec.right, np.float32)
        size = int(left.nbytes + right.nbytes)
        if self._kept_bytes + size > DIAG_RUN_BYTES:
            return
        try:
            folder = Path(_os.path.abspath(folder))
            if root is not None:
                base = Path(_os.path.abspath(root))
                rel = folder.relative_to(base)          # ValueError: not inside the project
                here = base
                for part in rel.parts:                  # every folder on the way a real one, never a link
                    here = here / part
                    if here.is_symlink() or (here.exists() and not here.is_dir()):
                        return
                    here.mkdir(exist_ok=True)
                    if here.is_symlink():
                        return
            else:
                folder.mkdir(parents=True, exist_ok=True)
            # the folder held to its size: the oldest captures go first
            kept = sorted((q for q in folder.glob("*.npz") if q.is_file() and not q.is_symlink()),
                          key=lambda q: q.stat().st_mtime)
            total = sum(q.stat().st_size for q in kept)
            while kept and total + size > DIAG_FOLDER_BYTES:
                q = kept.pop(0)
                total -= q.stat().st_size
                q.unlink(missing_ok=True)
            stem = (f"{time.strftime('%Y%m%d-%H%M%S')}-{int(entry.number):04d}-play{int(miss.get('play', 0))}-"
                    f"{_uuid.uuid4().hex[:8]}")
            record = {"part": plan.name, "partWords": part_words(plan.name), "play": miss.get("play"),
                      "kind": miss.get("kind"), "leadIn": miss.get("leadIn"), "leadInS": miss.get("leadInS"),
                      "timings": miss.get("timings")}
            with open(folder / f"{stem}.npz", "xb") as fh:      # made new: never over another's
                np.savez_compressed(fh, left=left, right=right, fs=np.int64(self.fs),
                                    inputRange=np.int64(int(getattr(rec, "input_range", 0))),
                                    play=np.array(_json.dumps(record)))
            self._kept += 1
            self._kept_bytes += size
            miss["kept"] = f"{stem}.npz"
        except (OSError, ValueError, TypeError):
            pass                                  # a diagnostic that can't be written never stops the run

    def _no_room(self, entry: Any, what: str) -> None:
        """With the wait for the input to settle, a reading the file can no longer hold is never left out: the part is
        played again (as after an overload), within the same number of plays; the play that knows the DAC's level now
        lays its span out to hold every reading. Without the wait it is left out, said in the notes, as before."""
        if self._settle > 0:
            raise _Again(FILE_ENDED_WORDS.format(number=entry.number), "ended", getattr(self, "_timings", {}),
                         reason=f"{what} could not be placed whole inside the part's signal: it is played again")

    def _still_playing(self, entry: Any, closing: bool = False) -> None:
        """After a record of a play the program started: a player that has stopped with an error, or before its part
        had played through (its own end, latched when it came), makes the play a miss. After the closing pilot's
        record the file may have ended there: only an error counts."""
        if self.player is None:
            return
        st = self.player.status() or {}
        if st.get("refusal"):                          # the device changed under the run: it stops, after any reading
            raise Refusal(st.get("refusalCode") or CODE_PATH, str(st["refusal"]))
        # (a fault of the program's own player counts after the closing pilot too: only an end that came early doesn't)
        if st.get("exit") not in (None, 0) or (st.get("early") and not closing) or st.get("fault"):
            failed = str(st.get("words") or "the player stopped before its part had played")
            raise _Again(f"File {entry.number} was not heard whole: {failed}", "player",
                         getattr(self, "_timings", {}), reason=failed)

    def _log_miss(self, plan: Plan, miss: Dict[str, Any]) -> None:
        """Every miss goes to the run's log as it happens, the plays played again and heard too: their timings are
        what the bench needs."""
        log = getattr(self.ctx, "dac_log", None)
        if log is None:
            return
        try:
            log(f"{part_words(plan.name)}: {miss['words']}")
        except Exception:                        # noqa: BLE001  a log that can't be written never stops the run
            pass

    def _player_failed(self) -> str:
        """What went wrong with the program's player in this play, in words, or "": it stopped with an error, or
        before its part had played through, or (the program's own player) it ran short, overloaded or was handed
        another layout. A device that changed under the run (its rate, format, sole use, output, or gone) stops the
        run with its refusal."""
        if self.player is None:
            return ""
        st = self.player.status() or {}
        if st.get("refusal"):
            raise Refusal(st.get("refusalCode") or CODE_PATH, str(st["refusal"]))
        if st.get("exit") not in (None, 0) or st.get("early"):
            return str(st.get("words") or "the player stopped before its part had played")
        return ""

    def _later(self, t: Dict[str, Any], lead_s: float, reason: str = "") -> None:
        """A play whose pilot came late in its record, or whose header the record ended inside: the next record allows
        the player twice as long to start sounding (at most PLAY_START_MOST_S). A lead-in lengthens the file and the
        record alike, so it can't stand for this; a play with no pilot in it at all says nothing of the player's
        start (the DAC was silent), and leaves it as it is: a longer allowance would only take the signal's margin."""
        at = t.get("pilotAtS")
        cut = "ends inside the header" in reason
        late = cut or (at is not None and float(at) - lead_s - PLAY_AFTER_S > 0.5 * self._start_s)
        if late:
            self._start_s = min(PLAY_START_MOST_S, 2.0 * self._start_s)

    def _learn_start(self, t: Dict[str, Any], lead_s: float) -> None:
        """A play heard: the time its pilot took to sound after the player started, as the record shows it, sets the
        allowance for the plays after it (twice that, never under PLAY_START_S, never over PLAY_START_MOST_S)."""
        at = t.get("pilotAtS")
        if at is None:
            return
        took = float(at) - lead_s - PLAY_AFTER_S
        if took > 0.5 * self._start_s:
            self._start_s = min(PLAY_START_MOST_S, max(PLAY_START_S, 2.0 * took))

    def _after_span(self, plan, entry, sent, seq, n_read, periods, read_s, rec, span_rng, planned, read_fallback,
                    further: Optional[str] = None):
        """The span recorded (on span_rng; `planned`: it holds the reading too, where that is its range): the header
        read and checked, the reading cut from the span or taken as a further record of the same play on its own
        range, placed by estimate. read_fallback(): the reading's range when the span's pilot can't give it;
        `further`: the note for a further record on the span's own range (FURTHER_WORDS by default)."""
        from dac.files import header as _H
        t = self._timings
        rate = int(entry.rate)
        self._span_rng = span_rng
        hr = _H.read_header((np.asarray(rec.left, float), np.asarray(rec.right, float)), self.fs, rate)
        held, at = self._pilot_held_s(rec, hr.pilot_end)
        t["pilotHeldS"], t["pilotAtS"] = _secs(held), _secs(at)
        if t.get("recordS") is not None and at is not None:
            t["onsetS"] = t["onsetS"] if t.get("onsetS") is not None else _secs(float(t["recordS"]) + at)
        if hr.start is None or hr.fit is None:
            if hr.pilot_end is None:
                held, at = self._pilot_held_s(rec)
                t["pilotHeldS"], t["pilotAtS"] = _secs(held), _secs(at)
            kind = "nothing" if held <= 0 else "short" if held < PILOT_HELD_LEAST_S else "header"
            raise _Again(f"File {entry.number} was not heard: {hr.words}", kind, t,
                         reason=str(hr.words).split(": " + _H.NAMED_BY_USER)[0])
        if hr.number is None and self.player is not None:
            # [design 4.3]: a part the program played is taken from its own header alone, read whole; a pilot with no
            # number after it (symbols cut short, silent, unclear, failing the check, or a tone that wasn't a
            # header) is played again. Only the person, asked for a file, may name it by the manifest's order
            raise _Again(f"File {entry.number} was not heard: {hr.words}", "header", t,
                         reason=str(hr.words).split(": " + _H.NAMED_BY_USER)[0])
        if hr.number is not None and int(hr.number) != int(entry.number):
            raise _Again(WRONG_FILE_WORDS.format(heard=hr.number, number=entry.number, name=plan.name), "wrong", t, heard=int(hr.number),
                         reason=f"the header of another part was heard (number {hr.number}, where {entry.number} "
                                f"was due)")
        self.first = False
        level = self._span_pilot_rms(rec, hr)
        clipped = level is not None and self._pilot_clipped(rec, hr)
        started = "computer-pilot" if self.player is not None else "person-pilot"
        if clipped:
            level = None                      # a clipped pilot read low: no level, for later spans or for this reading,
            # which goes on the highest range (its level isn't known). It still gives a lower bound of the full scale:
            # this part and those to come judged by it now (the signal has started), and the part's own reading, on a
            # range that holds it, gives the full scale for the files after it
            self._clipped_bound(rec, hr, plan.name)
            self._learn_signal = True
            self._peak_check(plan, sent, started, pilot=True, later=True)
        if level is not None:
            # (a record that clipped on the signal after the header still read its pilot whole: its level stands)
            self._pilot_seen, self._span_top = float(level), False
            # the DAC's full scale as this file's pilot shows it, on each input: the signal still to come judged by it.
            # The pilot is known only once the span is read, and the span runs on past the header into the signal, so
            # on refusal the program's player is stopped at once, and the person is told to stop theirs
            self._learn_pilot(rec, hr, plan.name)
            self._peak_check(plan, sent, started)
        read_rng = self._lift(self._range_for(level * math.sqrt(2.0), sent, with_pilot=False) if level is not None
                              else int(_T.RANGES_DBV[-1]) if clipped else read_fallback())
        whole = planned and read_rng == span_rng
        self._hr, self._entry, self._rate, self._at = hr, entry, rate, len(rec.left)
        self._steady = self._steady_frames(entry, sent)
        self._needs_pilots = False
        if lossy(rec):
            # a further record is placed from the header by the clock: frames lost in or before the header move it; with no
            # clock it follows on from this record, and any frames lost here do
            timed = getattr(self, "_t_span", None) is not None and not getattr(self, "_untimed", False)
            end = int(math.ceil(hr.capture_frame(float(entry.signal_at)))) if timed else len(rec.left)
            head = rec.part(0, max(1, min(end, len(rec.left))))
            # (at the start of the reading that they move, there and in the run's count)
            self._moved = head.losses = [dict(e, frame=0) for e in head.losses]
            recount(head)
            self._head = rec if self._moved else None
        if self._settle > 0:
            # the wait held to the sample: the deadline (_due_k, the same for every further record) rounded up once,
            # and the wait's frames since the analyzer's last change of range (by construction: the change came before
            # this record, and the deadline lies the wait into the signal)
            k0 = max(0, int(math.ceil(self._due_k())))
            since0 = self._since_frames(rec, 0)
            if since0 is not None:
                k0 = max(k0, int(math.ceil(self._settle * self.fs)) - since0)
        else:
            lead = int(round(self._read_lead_s * rate))
            # the first sample at or after the settled signal's start, never one before it
            k0 = max(0, int(math.ceil(hr.capture_frame(float(entry.signal_at + lead)) - 1e-9)))
        if whole and k0 + n_read <= len(rec.left) and self._file_frame(k0 + n_read) <= float(self._steady):
            cap = self._capture(plan, sent, rec, k0, k0 + n_read, seq, periods, read_s, self._file_frame(k0),
                                since=max(0, int(hr.capture_frame(0.0))))
            t_span = getattr(self, "_t_span", None)
            self._cap_t[id(cap)] = (None if t_span is None or getattr(self, "_untimed", False)
                                    else t_span + k0 / self.fs)
            self._settle_meta(cap, self._cap_t[id(cap)], rec, k0)
            return cap, k0, [], hr
        # [design 4.3]: a reading is never cut short, as the runner never cuts one on the direct route. It is taken
        # whole as a further record: on a lower range than the pilot's [design 7.2 item 1], or after a header heard
        # later in the span than its pilot's onset
        if read_rng != span_rng:
            notes = [LOWER_RANGE_WORDS.format(rng=_X.num(read_rng, "dBV", signed=True),
                                              span=_X.num(span_rng, "dBV", signed=True))]
        elif getattr(self, "_wait_apart", False) and not planned and further is None:
            notes = []                           # (the wait put the reading after the span: ESTIMATED_WORDS says how)
        else:
            notes = [LATE_HEADER_WORDS if planned else (further or FURTHER_WORDS)]
        got = self._further(read_rng, seq, n_read)
        if got is None:
            raise _Again(FILE_ENDED_WORDS.format(number=entry.number), "ended", t,
                         reason="the reading could not be placed whole inside the settled signal")
        rec2, off, k = got
        cap = self._capture(plan, sent, rec2, off, off + n_read, seq, periods, read_s, self._file_frame(k),
                            moved=self._moved)
        cap.meta["playedFromWords"] = ESTIMATED_WORDS
        self._cap_t[id(cap)] = getattr(self, "_placed_t", None)
        self._settle_meta(cap, self._cap_t[id(cap)], rec2, off)
        return cap, int(round(k)), notes, hr

    def _settle_meta(self, cap: _M.Capture, t_read: Optional[float], rec: Any = None, k: int = 0) -> None:
        """What the wait for the input to settle came to for this reading, in its meta (only with a wait: a run
        without one stores what it stored before): settle = {limitS (the setting), leadS (the signal the file holds
        before its first reading, at least), signalS (from the signal's start in the file to the reading's first frame,
        on the DAC's clock), rangeS (from the analyzer's last change of range to it, in frames it captured since the
        change, as the wait is held; on the acquisition's clock where the analyzer does not count them; None where
        neither is known), sinceS (from the later of the two)}."""
        if self._settle <= 0:
            return
        signal_s = float(cap.meta.get("playedFrom") or 0.0) / float(self._rate)
        range_s = None
        since = self._since_frames(rec, k) if rec is not None else None
        changed = self._last_change_at()
        if since is not None:
            range_s = since / float(self.fs)
        elif (t_read is not None and changed is not None and getattr(self, "_t_span", None) is not None
                and not getattr(self, "_untimed", False)):
            range_s = float(t_read) - float(changed)
        since = signal_s if range_s is None else min(signal_s, range_s)
        cap.meta["settle"] = {"limitS": float(self._settle), "leadS": float(self._read_lead_s), "signalS": signal_s,
                              "rangeS": range_s, "sinceS": since}

    def _own_fit_ok(self, cap: _M.Capture, sent: Any, rate: int) -> bool:
        from dac.clock.fit import fit as _fit
        lines = _lines(sent)
        if not lines:
            return False
        try:
            _fit(np.asarray(cap.left, float), np.asarray(cap.right, float), int(cap.fs), rate, lines,
                 full_scale_v=self._fsv)
        except (Refused, ValueError):
            return False
        return True

    def _capture(self, plan, sent, rec, k0, k1, seq, periods, read_s, played_from, since=0,
                 moved=()) -> _M.Capture:
        """The capture that is frames k0 to k1 of a play's record. `since`: the frame of the record that its place in the
        file was counted from (its first, where the clock placed it; the file's start as the header was found in it).
        `moved`: what the header's own record lost that moves that place, told at the capture's start."""
        lost = _RUN.lost_of(rec.part(k0, k1 - k0, since=since)) if lossy(rec) else {}
        if moved:
            lost = {"losses": [dict(e) for e in moved] + lost.get("losses", [])}
        left = np.asarray(rec.left, float)[k0:k1]
        right = np.asarray(rec.right, float)[k0:k1]
        since = getattr(rec, "since_change_s", None)
        pj = plan.to_json()
        pj["periods"], pj["readingS"] = periods, read_s
        meta = {"plan": pj, "ranges": list(seq), "sinceChangeS": None if since is None else since + k0 / self.fs,
                "overload": bool(rec.overloaded), "adcPeakFraction": float(getattr(rec, "adc_peak_fraction", 0.0)),
                "steady": None, "steadyWords": PLAYED_ONCE_WORDS.format(lead=_X.num(self._read_lead_s, "s")),
                "probes": 0, "waitedS": 0.0, "toneSeen": None, "leadS": 0.0, "status": {},
                "fsCapture": self.fs, "playedFrom": played_from, "mainsHz": self.mains,
                **lost}
        if rec.overloaded:
            meta["overloadWords"] = ("The record reached the analyzer's full scale on the "
                                     f"{_X.num(int(rec.input_range), 'dBV', signed=True)} range.")
        cap = _M.Capture(fs=self.fs, left=left, right=right, input_range=int(rec.input_range),
                         overloaded=bool(rec.overloaded), spec=plan.spec, digest=sent.digest, meta=meta)
        self._rec_of[id(cap)] = rec
        return cap

    def _more(self, plan, sent, rng, seq, n_read, periods, read_s, notes):
        """A further record of the same play on range rng ([design 7.2 items 2, 3]: the second range and the first
        again, or a retake one range up), placed by estimate (ESTIMATED_WORDS) and carrying the play's file, header and
        pilots; None, with nothing recorded, when it would end past the file's signal proper ([design 4.3]: a reading
        is taken whole)."""
        notes = list(notes)
        got = self._further(int(rng), seq, n_read)
        if got is None:
            return None
        rec, off, k = got
        cap = self._capture(plan, sent, rec, off, off + n_read, seq if seq else [int(rng)], periods, read_s,
                            self._file_frame(k), moved=self._moved)
        self._cap_t[id(cap)] = getattr(self, "_placed_t", None)
        self._settle_meta(cap, self._cap_t[id(cap)], rec, off)
        return self._stamp(cap, int(round(k)), True, notes)
