"""Analysis of a digital run [design 8, 11.1 to 11.3, 12.4, 6.4]: a Raw whose meta source is "dac" (as
app.dacsource writes it) into the program's common result shape, with the DAC's own block added.

The pipeline, part by part, in the order the run played them (raw.meta["parts"]):

1. the signal as sent is made again from its description (dac.signals.make, or for DSD rendered for the length its
   route rendered it: the runner's on a device, dac.sink.files.dsd_stream's for test files) and its digest compared
   with the one recorded [design 5.1, 11.1]: a mismatch is said, as a check;
2. the Capture is rebuilt from the Raw's arrays ("<part>:L", "<part>:R", and "@up", "@again" for the readings one
   range up and again [design 7.2 items 2, 3]) with the capture's meta as the runner wrote it;
3. dac.run.analyse_part brings it onto the DAC's grid [design 8.1, 8.2, 8.3; AES17 A.3.3], with the session's fit
   (the latest a part's own lines gave with no line on another clock unresolved from them [design 8.3]) as the
   fallback for a part too weak to time [design 8.5], as the runner itself did;
4. a part with a tone and a grid has its record checked block by block [design 7.3] (dac.clock.blocks.block_check:
   Part.blocks, which path.continuity reads), and so do its readings up and again. A capture whose stream broke (the
   check's "failed") does not give the clock's verdict where a whole one can, path.continuity judges it, and every
   reading that depends on it is withheld [design 7.3; the F1 ruling]: the measurements run again without it, and
   what that changes is a dash.

The expensive steps are kept in-process (an LRU of CACHE_PARTS parts and CACHE_STREAM_BYTES of their DSD streams, by the capture's hash and the spec's key):
changing an analysis setting runs analyse again on the same Raw. The cache and the session's fallback fit are the
program's own.

The clock [design 8.4; design errata E16]. The session's verdict on the clock comes from its strongest tone; every
in-band reading is gated
through dac.clock.blocks.gate with the settings dac.gateExcessNs and dac.gateMarginDb, so a clock that scatters more
than the tone predicts turns a figure it would spoil into a dash whose reason gives sigma and the leakage under the
label "clock, DAC plus analyzer". The gate is handed each figure in dB against the tone it was read with (a dynamic
range, L2 over the noise on a tone 60 dB down, is turned so first); a figure with none (levels against full scale or a
volt, crosstalk) meets only the steered clock's rule, and one derived from another (ENOB from SINAD) goes with it.
The readings about the clock (lowlevel.x14_jtest, x15_jitter, x18_clock) are never gated [design 8.4], nor the path
checks' own figures (they are read on their own terms [design 6.2]).

The procedures are named per measurement in PROCEDURES [design 12.4] and run through dac.meas.run; each procedure
cites its own sources in dac.meas. One the program does not have gives a dash saying so and the rest of the result
stands. Repeatability [design 10.2 X23, 11.2] runs last on the leading headline figure's several readings, and the
spread of each headline figure is shown beside it (res.dac.repeat). The record of [design 11.1] goes to every
procedure in MeasInput.record and comes back in the result, with what the procedures found (path words, departures by
clause [design 0, rule 3]). The summary gives [design 6.4]'s sentence and then what this run's own path checks
found.

Nothing here plays, opens a device or touches the analyzer: the Raw holds everything.
"""
from __future__ import annotations

import collections
import copy
import dataclasses
import functools
import hashlib
import json
import math
import platform
import re
import threading
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

from dac import meas as _MEAS
from dac.meas import aes17 as _A17
from dac.meas import dsd as _DSD
from dac import model as _M
from dac import text as _W
from dac import thresholds as _T
from dac.clock import blocks as _B
from dac.clock import fit as _FIT
from dac.errors import Refused
from . import dsdfiles as DF
from . import terms as TM

__all__ = ["analyse", "PROCEDURES", "HEADLINES", "NEVER_GATED", "RECORD_ITEMS", "CACHE_PARTS", "clear_cache"]

# ---------------------------------------------------------------------------------------------------------------------
# Procedures by measurement [design 12.4]. path.continuity runs with every measurement: [design 6] asks the path to be
# proved on every run, and continuity is the one check every part can feed (each part's block check [design 7.3]). The
# DSD lists name the procedures of [design 10.3], as dac.meas.dsd has them.
# ---------------------------------------------------------------------------------------------------------------------

_PATH_PCM = ["path.rate", "path.level", "path.toggle", "path.sublsb", "path.dither", "path.continuity",
             "path.channels"]

# [design 11.2]: repeatability [design 10.2 X23] is shown for headline figures; it runs last, on the readings the
# others gave.
REPEAT_PROCEDURE = "lowlevel.x23_repeat"

PROCEDURES: Dict[str, List[str]] = {
    # aes17.max_levels first [AES17 6.2.1, 6.2.6; design 9.1]: its L1 and L2 are carried into the record the path
    # checks read (path.level [design 6.2]).
    # aes17more.power_line draws the page's "spectrum" view (the mains products on digital zero), the one procedure
    # that writes a view of that name from what the device check plays (its "zero" part)
    "dac": ["aes17.max_levels"] + _PATH_PCM + ["aes17more.power_line", "lowlevel.x18_clock"],
    # [design 10.2 X13] (where harmonics fold) reads t0 and t1; [design 10.4 K4] reads the known:<deg> parts, played
    # only with dac.checks "All" (without them it is a dash, "not measured"). path.level: t0 is the reference at L1,
    # the drive of the device check's L2, so the output is held against that check's [design 6.2, 9.1]
    "thd": ["aes17.thdn", "aes17.dynamic_range", "aes17.gain_matching", "aes17.polarity", "spectra.x1_spectra",
            "spectra.x2_figures", "spectra.x3_variants", "spectra.x13_folding", "checks.k1_analyzer",
            "checks.k2_ranges", "checks.k4_known", "checks.k5_chain", "checks.k5_split", "checks.k8_averages",
            "turnback.k5_methods", "path.level", "path.continuity"],
    # K1 and K5 [design 10.4] on the idle noise of "zero" and on t60
    "noise": ["aes17.idle_noise", "aes17more.power_line", "lowlevel.x26_own_noise", "checks.k1_analyzer",
              "checks.k5_chain", "checks.k5_split", "path.continuity"],
    # K5's two two-clock methods on every point of the tone sweeps: the second runs beside the resampling one for
    # every signal with a tone [design 8.6, 10.4 K5, Decision 16]
    "tvf": ["aes17.response", "aes17.thdn_vs_freq", "aes17.phase_between", "path.deemphasis", "turnback.k5_methods",
            "path.continuity"],
    # K2 [design 10.4 K2, 7.2 items 2 to 8]: every lvl:<db> part is read on two ranges. path.level: lvl:0 is 997 Hz at
    # L1, the drive of the device check's L2, so the output is held against that check's, as thd's t0 is
    # [design 6.2, 9.1]
    "tvl": ["aes17.thdn_vs_level", "aes17more.gain_nonlinearity", "spectra.x4_parts", "spectra.x5_linearity",
            "checks.k2_ranges", "turnback.k5_methods", "path.level", "path.continuity"],
    # spectra.x3_variants reads the full-level parts (xt:<hz>:<ch>:0) for [design 10.2 X3]'s crosstalk at full level
    "xtalk": ["aes17.crosstalk", "spectra.x3_variants", "path.continuity"],
    # K5's two two-clock methods [design 10.4 K5, 8.2, 8.6] on the tone pairs; a multitone is skipped by the procedure
    # itself
    "imd": ["aes17more.diff_freq", "aes17more.mod_dist", "aes17more.phase_delay", "spectra.x16_pairs",
            "spectra.x17_multitone", "turnback.k5_methods", "path.continuity", "spectra.three_tone"],
    "trend": ["aes17more.gain_stability", "lowlevel.x18_clock", "path.continuity"],
    "nmod": ["aes17more.signal_mod_noise", "aes17more.noise_mod_low", "path.continuity"],
    "oob": ["aes17more.oob_noise", "aes17more.images", "aes17more.overload", "spectra.x9_wide", "spectra.x10_filter",
            "spectra.x11_impulse", "spectra.x12_peaks", "spectra.x13_folding", "spectra.x25_compression",
            # path.level only where the compression sweep's 997 Hz step is at L1 (_sweep_at_l1)
            "path.level", "path.continuity"],
    "lowlevel": ["lowlevel.x6_waveform", "lowlevel.x7_staircase", "lowlevel.x8_offset", "lowlevel.x8_idle_tones",
                 "lowlevel.x27_truncation", "path.continuity"],
    "jtest": ["lowlevel.x14_jtest", "lowlevel.x15_jitter", "path.continuity"],
    # one part between two marks, which time it and show a break in it: its own check of the stream stands in place of
    # path.continuity, which looks for the blocks and pilots of a repeated signal
    "impulse": ["response.impulse_step"],
    # DSD [design 10.3, 12.4], the procedures of dac.meas.dsd: S1 (the output at 0 dB SA-CD and the DSD-to-PCM offset)
    # with the device check and thd; S9 polarity with both; S10 across rates and S11 lock and switching with the device
    # check; S2 and S14 with tvl, S3 with thd and tvf, S4 to S6 with noise (S5, S6 with oob too), S7 with tvf, S8 with
    # imd, S13 and S14 with lowlevel. S12 (K3 is not optional for DSD) and S15 (what the stream carries above the band)
    # with every DSD result.
    "dac/dsd": ["path.dop", "path.continuity", "dsd.s1_reference", "dsd.s9_polarity", "dsd.s10_rates",
                "dsd.s11_lock", "dsd.s12_lowpass", "dsd.s15_above_band", "lowlevel.x18_clock"],
    "thd/dsd": ["dsd.s1_reference", "dsd.s3_thdn", "dsd.s4_dynamic_range", "dsd.s9_polarity", "dsd.s12_lowpass",
                "dsd.s15_above_band", "path.dop", "path.continuity"],
    "noise/dsd": ["dsd.s4_dynamic_range", "dsd.s5_ultrasonic", "dsd.s6_filter", "dsd.s12_lowpass",
                  "dsd.s15_above_band", "path.continuity"],
    "tvf/dsd": ["dsd.s7_response", "dsd.s3_thdn", "dsd.s12_lowpass", "dsd.s15_above_band", "path.continuity"],
    "tvl/dsd": ["dsd.s2_highest", "dsd.s14_low_level", "dsd.s12_lowpass", "dsd.s15_above_band", "path.continuity"],
    "xtalk/dsd": ["path.continuity"],
    "imd/dsd": ["dsd.s8_pairs", "dsd.s12_lowpass", "dsd.s15_above_band", "path.continuity"],
    "trend/dsd": ["lowlevel.x18_clock", "path.continuity"],
    "nmod/dsd": ["path.continuity"],
    "oob/dsd": ["dsd.s5_ultrasonic", "dsd.s6_filter", "dsd.s12_lowpass", "dsd.s15_above_band", "path.continuity"],
    "lowlevel/dsd": ["dsd.s13_whose", "dsd.s14_low_level", "dsd.s12_lowpass", "dsd.s15_above_band",
                     "path.continuity"],
    "jtest/dsd": ["path.continuity"],
}
# [design 10.2 X23] for every PCM measurement's headline, last; the DSD lists do not run it
for _k in [k for k in PROCEDURES if "/" not in k]:
    PROCEDURES[_k] = PROCEDURES[_k] + [REPEAT_PROCEDURE]
del _k

# The headline readings of each measurement, in order (res.dac.headline, the tiles). A measurement whose results hold
# none of them (or with none listed) takes its first reading that is not a dash. "enob" is [design 10.2 X2]'s
# (spectra.x2_figures), with the back-off of [design 12.4]: kept in thd's headline.
HEADLINES: Dict[str, List[str]] = {
    "dac": ["l1Dbfs", "l2V", "gainDbVfs", "compressionFs"],
    "thd": ["thdn", "dynamicRange", "enob", "gainMatching"],
    "noise": ["idleNoise", "powerLine"],
    "tvf": [],
    "tvl": ["gainNonlinearity"],
    "xtalk": ["crosstalk"],
    "imd": ["diffFreq", "modDist"],
    "trend": ["gainStability"],
    "nmod": ["sigModNoise", "noiseModLow"],
    "oob": ["oobNoise", "images", "overloadLevel"],
    "lowlevel": [],
    "jtest": [],
    "impulse": ["stepOvershootPct", "stepRiseUs", "ringKhz"],
}

# [design 8.4]: the readings about the clock, where what the fit leaves is the result: never gated.
NEVER_GATED = frozenset({"lowlevel.x14_jtest", "lowlevel.x15_jitter", "lowlevel.x18_clock",
                         # (timed by its own marks, whose check withholds it whole where they do not agree)
                         "response.impulse_step"})
# The path checks' figures are read on their own terms [design 6.2]: the gate is for the measurements' figures.
_UNGATED_FAMILIES = ("path.",)
# ... but path.level reads a full-scale level from the captures as a measurement does, so a break withholds it as it
# does a measurement's figure [design 6.2, 7.3; the F1 ruling]
_WITHHELD_PATHS = frozenset({"path.level"})
# Readings whose band lies wholly above the audio band [AES17 6.4.3, 6.6.7]: the leakage close to the tone is not in
# it.
_OUT_OF_BAND_KEYS = ("oobNoise", "oobNoiseReL2", "images", "imageNarrow")
# [design 8.4] holds the clock's leakage against "the figure being reported", in dB against the tone in use (the gate's
# own figure_db). A unit in dB counts ("dB", "dBc", "dB CCIR-RMS", "dB re the total ...", "dB: the tone over ..."),
# except the levels against something other than the tone: full scale, a volt, L1, 0 dB SA-CD.
_ABSOLUTE_UNITS = ("dBFS", "dB FS", "dBV", "dB(V", "dBu", "dB re 1 V", "dB re L1", "dB SA-CD")
# Figures in dB that are no level close to the driving tone, so its leakage is not held against them (the steered
# clock's rule still applies): crosstalk is one channel over the other; the excess noise is the floor over an ideal one.
_NOT_RE_TONE = ("crosstalk", "crosstalkBand", "excessNoise")
# Figures against L2 read on a lower tone ([AES17 6.4.1]'s dynamic range on t60, and [design 10.2 X3]'s variants):
# against the tone in use the noise is the figure less the tone's distance under L1, so it is turned so before the gate
# sees it.
_RE_L2_ON = {"dynamicRange": "t60", "dynamicRangeRemovedBins": "t60", "dynamicRangeNoNotch": "t60",
             "dynamicRangeUnweighted": "t60", "drA": "t60", "drUnweighted": "t60", "dr468Qp": "t60"}
# [design 8.4]: a figure of the signal or stream as sent is read from what was made, so no clock passes into it and it
# is never gated: a key ending so (dac.meas.dsd's "...Sent"), a label saying so, or one of these keys
_AS_SENT_KEY_END = "Sent"
_AS_SENT_WORDS = "as sent"
_AS_SENT_KEYS = ("ditherNoise",)
# ... and every figure of these procedures, read from the stream as sent alone [design 5.5, 10.3 S15], whatever their
# keys and labels say
_AS_SENT_PROCEDURES = frozenset({"dsd.s15_above_band"})
# [design 8.4]: a "<" bound stays true under the clock's leakage, which can only add to what was read, so the gate keeps
# it with these words; not L1's bound (THD+N passing its limit under the lowest step), which added leakage can bring on
_BOUND_NOT_KEPT = ("l1Dbfs",)
GATE_BOUND_NOTE = ("the clock's gate (8.4) would show a figure here as a dash ({reason}); a \"<\" bound stays true "
                   "under the leakage it adds, so the bound is kept")
# [design 8.4]: residual levels read under a tone hold the clock's leakage as the ratio beside them does, so each is
# held against the tone it was read with, not left ungated for its absolute unit: a residual in dBV by the ratio of the
# same part and channel (the THD+N over the total, its figure against the tone), and a noise in dBFS read with a tone by
# that part's level (testLevels). Digital zero carries no tone, so its noise has nothing to be held against. Each key
# (or key before a ":") here names its ratio's key in its place: the in-parts residual of [design 10.2 X4], K5's noise
# under the tone [design 10.4 K5] as well
_RESIDUAL_OF = {"thdnLevelDbv": "thdnLevel", "k1Noise": "k1Thdn", "residualDbv": "thdnInParts",
                "k5Chain:noise": "k5Chain:thdn"}
_NOISE_UNDER_TONE = ("ownNoise", "outputNoise")
# ... a residual held against the tone's own level read beside it in the same unit, same suffix and channel (the noise
# of a tone on an offset [design 10.2 X8] against that tone) ...
_RESIDUAL_BY_TONE = {"offsetNoise": "offsetTone"}
# ... and a noise in dBFS read with the tone of a part its key does not name, by that part's level (the floor under
# the -80 dBFS tone [design 10.2 X8]; the integrated noise under the truncation tone [design 10.2 X27]); a level of the
# same noise in dBV is held as its dBFS twin is (the tone's level in dBV is that twin's offset)
_NOISE_UNDER_PART = {"idleFloorDbfs": "floor", "truncNoise": "trunc"}
_SAME_FIGURE_AS = {"idleFloor": "idleFloorDbfs"}
# Figures computed from another reading of the same recording: dashed with their source when the gate dashes it
# ([design 10.2 X2]'s ENOB is SINAD with the back-off; "bits" are SNR over 6.02). A tuple names whole keys: the own
# noise with the tone against idle [design 10.2 X26] is the difference of two of them.
_DERIVED_FROM = {"enob": "sinad", "snrBits": "snr", "ownNoiseModulation": ("ownNoise:t60", "ownNoise:zero")}

# [design 9.2, 10.3]: what a DSD procedure's record adds to the run's (S1's reference output and offset, and S2's
# highest usable level, which app.dacviews and the controller read; S4's mute on the silence pattern; S10's table).
DSD_RECORD_KEYS = ("sacdV", "sacdVByChannel", "sacdVTestSignal", "dsdOffsetDb", "dsdOffsetDbByChannel",
                   "silenceMuteSuspected", "silenceMuteBy", "silenceMuteWords", "dsdRatesTable", "l1DbSacd", "l1DbSacdByChannel")

# [design 5.5, 11.1]: the record states what was played. The DSD renderer runs every profile with its own dither (the
# record's "dither", as rendered), so a setting it does not apply is recorded as not applied rather than as played.
MOD_DITHER_NOT_APPLIED = "{v} (not applied: each profile plays its own dither)"


# what the impulse and step response found, by channel, in the run's record (dac.meas.response)
RESPONSE_RECORD = "response"


def _mod_dither_words(v: Any) -> Any:
    if v in (None, "") or str(v) == "As profiled":
        return v
    return MOD_DITHER_NOT_APPLIED.format(v=v)


# [design 11.1]: what the record holds on every run, by key (the test checks each is there). "inputBits" (the DAC's
# input word length as stated [AES17 3.7]) and "bitsInUse" (the toggle's of [AES17 6.7.3 b], carried from the last
# device check) are there only when known,
# and "gainDbVfs" only where a device check measured it, so they are not among these.
RECORD_ITEMS = ("route", "device", "format", "rate", "bits", "dsdRate", "transport", "dither", "seed", "signals",
                "dsd", "testLevels", "analysis", "capture", "ranges", "points", "paths", "answers", "playback",
                "dacSettings", "power", "clock", "twoRanges", "departures", "sentence", "status", "readback",
                "l1Dbfs", "l2V", "notes", "emphasis", "temperatureC", "warmUp")
# [AES17 4.4, 4.1, 4.5; design errata E11]: the conditions as the settings state them (dac.emphasis,
# dac.temperatureC, dac.warmupMin). The program does not time the warm-up, so the record says it is as stated.
EMPHASIS_NOT_STATED = "Not stated"
# The remainder's spectrum [design 8.3, 7.3] is a power average of Hann blocks at the window's recommended overlap
# [Heinzel 2002, section 10] (dac.clock.coherent.band_parts): each part's points carry that overlap and the effective
# number of averages [design F4/F5 5].
REMAINDER_WINDOW = "hann"

CACHE_PARTS = 48          # parts kept analysed in-process: a few runs' worth (a dac run has about twenty; the
                          # program's choice)
CACHE_STREAM_BYTES = 1 << 30   # and of their DSD streams, packed, at most this much (ten stereo seconds of DSD1024 are 123 MB)
TONE_WITHIN_DB = 20.0     # [design 8.1]: the block check times the highest-frequency tone within this of the
                          # strongest (the 20 dB is the program's choice)

# (the titles a run stores, as main stored them: shown under the list's names, "vs" in a graph's name, app.terms)
VIEW_TITLES = {"thdn-frequency": "THD+N against frequency", "thdn-level": "THD+N against level",
               "response": "Response", "phase": "Phase", "crosstalk": "Crosstalk", "levels": "Levels",
               "spectrum": "Spectrum", "linearity": "Gain linearity", "sigmod": "Signal modulation noise",
               "noisemod": "Noise modulation", "stability": "Gain stability", "delay": "Group delay",
               "envelope": "Envelope", "envelopeLinear": "Envelope, linear time",
               "impulseResponse": "Impulse response", "stepResponse": "Step response",
               "images": "Images", "checks": "Path checks", "clock": "Clock: timing of each block",
               "sidebands": "Lines beside the tone", "skirt": "Skirt as jitter",
               # (a DAC check's shortfall up the ladder, a choice of its Graph setting; and Out-of-band tests' Compression
               # against frequency, under More there: its Graph setting does not list it)
               "compression": "Compression"}
# a unit whose words depend on the view: a time in the skirt is jitter, not the clock's timing against the fit
_VIEW_AXIS_WORDS = {("skirt", "ns"): "Jitter RMS, running total", ("skirt", "ns/√Hz"): "Jitter density",
                    ("envelope", "ms"): "Time from the peak", ("envelopeLinear", "ms"): "Time from the peak",
                    ("envelope", "dB"): "Level re the peak", ("envelopeLinear", "dB"): "Level re the peak",
                    ("impulseResponse", "ms"): "Time from the peak", ("stepResponse", "ms"): "Time from the peak",
                    ("impulseResponse", "%"): "Amplitude re the peak", ("stepResponse", "%"): "Amplitude re the settled level"}
# a time axis that runs either side of 0 on a logarithmic scale is linear this near to it, in its unit
_MIRROR = {"envelope": 0.1}
RESPONSE_MARKED = ("envelope", "envelopeLinear")      # the views that mark the floor and the harmonics' echoes
_ORDINALS = {2: "second", 3: "third", 4: "fourth", 5: "fifth", 6: "sixth", 7: "seventh", 8: "eighth", 9: "ninth", 10: "tenth"}
ECHO_WORDS = ("The echo of harmonic {k} falls here. One sweep cannot tell it from ringing, so a ringing time that would end here "
              "is not given. With Sweep direction {way}, the echo falls on the other side of the peak.")
ECHO_STRETCH_WORDS = "{lo} to {hi} {side} the peak"
FLOOR_MARK_WORDS = {False: "Measured in the silences. It does not include noise that appears only while the sweep plays. To include "
                           "it, use two or more sweeps. No ringing time is given for a level below the floor.",
                    True: "The higher of the noise in the silences and the noise that differs between sweeps. No ringing time is "
                          "given for a level below the floor."}


def _response_marks(rec: Dict[str, Any]) -> List[Dict[str, Any]]:
    """What the envelope's views mark by name: each harmonic's echo that reaches into the window, at its place or, where that
    lies outside, at the window's end, where it stands highest of the two channels; and the noise floor at the window's end."""
    chans = rec.get("channels") or {}
    out: List[Dict[str, Any]] = []
    top = float(rec.get("windowMs") or 0.0)
    floors = {c: x.get("floorDb") for c, x in chans.items() if x.get("floorDb") is not None}
    if floors and top > 0:
        out.append({"id": "envelopeFloor", "x": 0.55 * top, "y": max(floors.values()), "name": "Floor", "prio": 2,
                    "title": "Noise floor", "sub": "", "note": FLOOR_MARK_WORDS[int(rec.get("sweeps") or 1) > 1],
                    "rows": [{"c": c, "t": _W.num(v, "dB")} for c, v in floors.items()]})
    seen: Dict[int, Dict[str, Dict[str, Any]]] = {}
    for c, x in chans.items():
        for e in x.get("echoes") or []:
            if e.get("inWindow"):
                seen.setdefault(int(e["order"]), {})[c] = e
    for order, by in sorted(seen.items()):
        best = max(by.values(), key=lambda e: e["levelDb"])
        n = _ORDINALS.get(order, f"{order}th")
        side = str(best.get("side") or "before")
        lo, hi = min(float(e["fromMs"]) for e in by.values()), max(float(e["toMs"]) for e in by.values())
        x = min(float(best["atMs"]), top)
        out.append({"id": f"H{order}", "x": x if side == "after" else -x, "y": best["levelDb"], "name": f"H{order} echo", "prio": 1,
                    "title": f"Echo of the {n} harmonic", "sub": ECHO_STRETCH_WORDS.format(lo=_W.num(lo, "ms").replace(" ms", ""),
                                                                                           hi=_W.num(hi, "ms"), side=side),
                    "note": ECHO_WORDS.format(k=order, way="Up" if side == "after" else "Down"), "rows": [{"c": c, "t": _W.num(e["levelDb"], "dB")} for c, e in by.items()]})
    return out
_AXIS_WORDS = {"Hz": "Frequency", "s": "Time", "ns": "Timing against the fit", "µs": "Delay", "°": "Phase",
               "dB re L1": "Level re L1", "dB re the total": "Residual re the total", "dB re L2": "Output re L2", "dBFS": "Level", "dB": "Level", "dBc": "Level re the tone",
               "dBV": "Level", "V": "Output", "dB SA-CD": "Level", "ppm": "Offset", "%": "Share"}

_CACHE: "collections.OrderedDict[Tuple, Tuple[_M.Part, Any]]" = collections.OrderedDict()
# lookup with promotion, insertion with eviction, and clearing of _CACHE, each under it: two analyses at once (the
# local API serves requests in threads) must not evict a part between its lookup and its promotion (the program's own)
_CACHE_LOCK = threading.Lock()
# DSD streams as sent, by digest, as acquisition played them (keep_sent): a run analysed in the process that played it
# takes its streams from here rather than rendering each again (the digest covers the description and every bit, so
# the stream found is the one sent). As many of the latest as SENT_KEEP_BYTES of bits hold (a run has up to twenty parts), and
# always the last one. Under _CACHE_LOCK too, like the folder below: one run is played while another is analysed.
_SENT: "collections.OrderedDict[str, _M.DsdStream]" = collections.OrderedDict()
SENT_KEEP_BYTES = 256 << 20
# the folder the runs of this process keep their rendered DSD streams in (look_in; dac.dsd.render's cache_dir): a stream
# no longer in _SENT is looked for there before it is rendered again, which takes minutes for ten seconds of DSD1024
_STREAMS_IN: List[Path] = []


def clear_cache() -> None:
    """Forget the analysed parts and the DSD streams kept (tests that need a fresh analysis call it)."""
    with _CACHE_LOCK:
        _CACHE.clear()
        _SENT.clear()
        _STREAMS_IN.clear()


def _keep_part(key: Tuple, value: Tuple) -> None:
    """A part analysed, kept as the newest: of the older ones the latest CACHE_PARTS stay, and of those that hold a DSD
    stream as many of the latest as CACHE_STREAM_BYTES hold (a stream two parts share counted once)."""
    with _CACHE_LOCK:
        _CACHE[key] = value
        _CACHE.move_to_end(key)
        while len(_CACHE) > CACHE_PARTS:
            _CACHE.popitem(last=False)
        seen, held, full = set(), 0, False
        for k in reversed(list(_CACHE)):
            bits = getattr(getattr(_CACHE[k][0], "sent", None), "bits", None)
            n = int(getattr(bits, "nbytes", 0) or 0)
            if not n or id(bits) in seen:
                continue
            full = full or (held + n > CACHE_STREAM_BYTES and k != key)
            if full:
                del _CACHE[k]
            else:
                seen.add(id(bits))
                held += n


def look_in(folder: Any) -> None:
    """The folder where the runs of this process cache their DSD streams (app.dacsource gives it)."""
    with _CACHE_LOCK:
        _STREAMS_IN[:] = [Path(folder)]


def keep_sent(sent: Any) -> None:
    """Keep a DSD stream as sent (app.dacsource gives each it played), so analysing its run need not render it again."""
    from dac.run import BitsLetGo, pack_bits
    if not isinstance(sent, _M.DsdStream) or not sent.digest or isinstance(sent.bits, BitsLetGo):
        return
    packed = pack_bits(sent)
    with _CACHE_LOCK:
        _SENT[sent.digest] = packed
        _SENT.move_to_end(sent.digest)
        while len(_SENT) > 1 and sum(int(x.bits.nbytes) for x in _SENT.values()) > SENT_KEEP_BYTES:
            _SENT.popitem(last=False)


# ---------------------------------------------------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------------------------------------------------

def _plain(x: Any) -> Any:
    """JSON-able plain Python: numpy scalars as numbers, non-finite floats as None, objects through to_json."""
    if x is None or isinstance(x, (bool, str)):
        return x
    if isinstance(x, np.generic):
        x = x.item()
    if isinstance(x, bool) or isinstance(x, int):
        return x
    if isinstance(x, float):
        return x if math.isfinite(x) else None
    if isinstance(x, np.ndarray):
        return [_plain(v) for v in x.tolist()]
    if hasattr(x, "to_json"):
        return _plain(x.to_json())
    if isinstance(x, dict):
        return {str(k): _plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple, set, frozenset)):
        return [_plain(v) for v in x]
    return str(x)


def _num(v: Any) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _dac_settings(s: dict) -> Dict[str, Any]:
    """The dac group as set, over its defaults (from app.settings when its schema has the group; the analysis keys
    fall back to the thresholds' starting values [design 15.2])."""
    base: Dict[str, Any] = {}
    try:
        from app import settings as _ST          # lazy: importing this module stays cheap
        base = dict((_ST.defaults() or {}).get("dac") or {})
    except Exception:                            # a schema without the group, or settings not importable here
        base = {}
    base.setdefault("gateExcessNs", _T.GATE_EXCESS_MAX_S * 1e9)
    base.setdefault("gateMarginDb", _T.GATE_MARGIN_DB)
    base.setdefault("notchQ", _T.AES17_NOTCH_Q)
    base.setdefault("bandEdge", _T.UPPER_BAND_EDGE_HZ)
    base.setdefault("format", "PCM")
    return {**base, **dict(s.get("dac") or {})}


def _mains_hz(s: dict) -> float:
    try:
        return float(s["noise"]["mains"])
    except (KeyError, TypeError, ValueError):
        return float(_T.MAINS_HZ[0])


def _hash_arrays(*arrays: Optional[np.ndarray]) -> str:
    h = hashlib.sha256()
    for a in arrays:
        if a is None:
            h.update(b"-")
            continue
        a = np.ascontiguousarray(a)
        h.update(str(a.dtype).encode() + str(a.shape).encode())
        h.update(a.tobytes())
    return h.hexdigest()


def _json_key(x: Any) -> str:
    return json.dumps(_plain(x), sort_keys=True, default=str)


def _shift(fit: _M.ClockFit, k0: int) -> _M.ClockFit:
    """The same clock for a record that starts at capture frame k0 of the one the fit is for (as dac.run's)."""
    s0 = k0 / float(fit.fs_capture)
    a0, a1, a2 = fit.a
    return _M.ClockFit(fit.fs_capture, fit.rate, (a0 + a1 * s0 + a2 * s0 * s0, a1 + 2.0 * a2 * s0, a2),
                       fit.sigma_s, fit.source)


def _hz_words(f: float) -> str:
    return _W.num(f / 1000.0, "kHz") if f >= 1000.0 else _W.num(f, "Hz")


def _param_words(v: Any) -> str:
    if isinstance(v, bool) or v is None or isinstance(v, str):
        return str(v)
    if isinstance(v, (int, float)):
        return _W.sig(float(v))
    if isinstance(v, dict):
        return "{" + ", ".join(f"{k} {_param_words(x)}" for k, x in v.items()) + "}"
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_param_words(x) for x in v) + "]"
    return str(v)


def describe(spec: _M.SignalSpec) -> str:
    """A signal's description in words [design 11.1]: kind, frequency, level, word length, rate, dither and seed."""
    bits = [spec.kind]
    if spec.freq is not None:
        bits.append(_hz_words(float(spec.freq)))
    if spec.level is not None:
        bits.append("at " + _W.db(float(spec.level), "dB SA-CD" if spec.fmt == "dsd" else "dBFS"))
    if spec.params and spec.kind == "three-tone":
        # (0.50.0: each tone asked in hertz, whole: 10050 Hz, never rounded to 10000)
        bits.append("(" + ", ".join(f"{k} {float(v):g} Hz" for k, v in spec.params) + ")")
    elif spec.params:
        bits.append("(" + ", ".join(f"{k} {_param_words(v)}" for k, v in spec.params) + ")")
    if spec.fmt == "dsd":
        bits.append(f"DSD at {_W.num(spec.rate / 1e6, 'MHz')}, profile {spec.profile or 'chosen by level'}")
    else:
        bits.append(f"{int(spec.bits)}-bit at {_hz_words(float(spec.rate))}")
        bits.append("TPDF dither" if spec.dither == "tpdf" else "no dither")
    bits.append(f"channels {spec.channels}, seed {int(spec.seed)}")
    return _W.minus(", ".join(bits))


# ---------------------------------------------------------------------------------------------------------------------
# Rebuilding the parts
# ---------------------------------------------------------------------------------------------------------------------

def _sent(spec: _M.SignalSpec, entry: Dict[str, Any], fs: int, route: str = "") -> Any:
    """The signal as sent, made again from its description. A DSD stream's digest covers its length, so it is rendered
    as the route rendered it (the program's own bookkeeping): for the seconds the part names ("dsdSeconds") when it
    does; on the test-file route as dac.sink.files.dsd_stream renders a file (play_seconds at the longest capture, again
    longer when a whole-period reading needs it); on a device as dac.run.Runner.part does (three captures on two ranges
    plus the wait, at this capture rate). Both for the reading its record says it was made for (meta "dsdMade"), or in a
    record without that for its plan's; looked for first in the folder the runs cache their streams in (look_in)."""
    if spec.fmt == "dsd":
        from dac import run as _RUN
        from dac.dsd import render as _R
        with _CACHE_LOCK:
            kept, folders = _SENT.get(str(entry.get("digest") or "")), list(_STREAMS_IN)
        if kept is not None and kept.spec == spec:
            return kept
        cache = next((p for p in folders if p.is_dir()), None)
        secs = _num(entry.get("dsdSeconds"))
        if secs is not None:
            return _R.render(spec, seconds=secs, cache_dir=cache)
        meta = entry.get("meta") or {}
        plan = meta.get("dsdMade") or meta.get("plan") or {}
        seconds = float(plan.get("seconds") or _T.ACQUISITION_S_DEFAULT)
        ranges = str(plan.get("ranges") or "two")
        if route.strip().lower().startswith("test files"):
            from dac.sink import files as _FILES
            return _FILES.dsd_stream(spec, seconds, ranges, cache_dir=cache)
        per = _RUN.record_frames(seconds, _RUN._DsdLength(spec), int(fs)) / float(fs)
        secs = (3 if ranges == "two" else 1) * (per + _RUN.DSD_SPARE_S) + _RUN.DSD_WAIT_S
        return _R.render(spec, seconds=secs, cache_dir=cache)
    from dac import signals as _SG
    return _SG.make(spec)


def _capture(raw: Any, name: str, which: str, spec: _M.SignalSpec, digest: str, meta: Dict[str, Any],
             rng: int, overloaded: bool) -> Optional[_M.Capture]:
    key = f"{name}{which}"
    left, right = raw.arrays.get(key + ":L"), raw.arrays.get(key + ":R")
    if left is None or right is None:
        return None
    m = json.loads(json.dumps(_plain(meta or {})))     # a fresh copy: analyse_part writes its verdict into it
    m.pop("analysis", None)
    m.pop("twoRanges", None)
    fs = int(m.get("fsCapture") or raw.fs)
    return _M.Capture(fs=fs, left=np.asarray(left, dtype=float), right=np.asarray(right, dtype=float),
                      input_range=int(rng), overloaded=bool(overloaded), spec=spec, digest=digest, meta=m)


def _up_range(entry: Dict[str, Any]) -> Optional[int]:
    """The range of the reading one range up: the part's own word for it when given, else the second range the
    runner chose (meta secondRange.up), else the last range it set."""
    if entry.get("upRange") is not None:
        return int(entry["upRange"])
    um = entry.get("upMeta") or {}
    sr = um.get("secondRange") or (entry.get("meta") or {}).get("secondRange") or {}
    if isinstance(sr, dict) and sr.get("up") is not None:
        return int(sr["up"])
    seq = um.get("ranges") or []
    return int(seq[-1]) if seq else None


def _strong_tone(part: _M.Part) -> Optional[Tuple[float, str, List[float], float]]:
    """(frequency, channel, other strong lines, the tone's amplitude) of the tone to check the blocks on
    [design 7.3, 8.1]: the highest-frequency tone within TONE_WITHIN_DB of the strongest, below dac.pathcheck's
    continuity share of the rate (a tone near half the rate carries its own image beside it) and not under the audio
    band (dac.filters' LOWPASS_LO_HZ: the 1 Hz sine standing in for a moving offset does a fifth of a cycle in a block,
    and the analyzer's input coupling turns it). None for a part with no such tone."""
    from dac import filters as _FL
    from dac import pathcheck as _PC
    sent = part.sent
    rate = int(getattr(sent, "rate", part.spec.rate) or part.spec.rate)
    every = [ln for ln in (getattr(sent, "lines", ()) or ()) if ln.role == "tone" and float(ln.amp) > 0
             and float(ln.freq) > 0]
    lines = [ln for ln in every if _FL.LOWPASS_LO_HZ <= float(ln.freq) <= _PC.CONTINUITY_TOP_SHARE * rate]
    if not lines:
        return None
    top = max(float(ln.amp) for ln in lines)
    near = [ln for ln in lines if 20.0 * math.log10(float(ln.amp) / top) >= -TONE_WITHIN_DB]
    # [design 8.4]: the verdict comes from the strongest tone, so at one frequency the channel whose tone came back
    # stronger (as the split fitted it) is timed, the level sent deciding only where nothing was fitted: a channel all
    # but silent has a predicted scatter so wide that no wander can be seen over it
    split_lines = getattr(getattr(part, "split", None), "lines", None) or {}

    def came_back(ln) -> float:
        for lf in split_lines.get(ln.channel, []) or []:
            if lf.line.role == "tone" and abs(float(lf.line.freq) - float(ln.freq)) < 1e-6 * max(float(ln.freq), 1.0):
                v = _num(lf.amp_v)
                return v if v is not None else -1.0
        return -1.0
    pick = max(near, key=lambda ln: (float(ln.freq), came_back(ln), float(ln.amp)))
    # the share limits only which tone is timed; every tone the signal carries is fitted beside it, or a tone above
    # the share (20 kHz of a pair at 44.1 kHz) beats against the timed one and the gate fires on a clean DAC
    others = sorted({float(ln.freq) for ln in every if abs(float(ln.freq) - float(pick.freq)) > 1e-9})
    return float(pick.freq), pick.channel, others, float(pick.amp)


THREE_OTHER_SAID = "the test files played hold the other Three-tone frequencies, {played}"


def _three_played_other(results: Sequence[_M.Result], record: Dict[str, Any]) -> None:
    """(0.50.0) Where Three-tone's procedure found the test files played hold the other set of its tones (its record's
    playedOther), the signal's record says so in place of the setting's frequencies, and keeps no note that gives them
    as played."""
    other = next((r.record.get("playedOther") for r in results
                  if r.procedure == "spectra.three_tone" and isinstance(r.record, dict)), None)
    from . import dacsource as _DS
    sig = (record.get("signals") or {}).get(_DS.THREE_PART)
    if not other or not isinstance(sig, dict):
        return
    said = THREE_OTHER_SAID.format(played=other)
    desc = str(sig.get("description") or "")
    sig["description"] = re.sub(r"\(f1 [^()]*\)", f"({said})", desc) if "(f1 " in desc else f"{desc}, {said}"
    sig.pop("notes", None)


def _block_check(part: _M.Part, single_clock: bool) -> Tuple[Optional[Any], Optional[str]]:
    """Part.blocks from dac.clock.blocks.block_check [design 7.3], on the part's tone; (report, why not)."""
    if part.grid is None:
        why = _MEAS.grid_why(part)
        return None, "no grid" + (f": {why}" if why else "")
    tone = _strong_tone(part)
    if tone is None:
        return None, "no tone to time"
    f, ch, others, _ = tone
    x = np.asarray(part.capture.left if ch == "L" else part.capture.right, dtype=float)
    fit = part.grid.fit
    span = part.capture.meta.get("signalSpan")
    if span is not None:
        k0, k1 = int(span[0]), int(span[1])
        x = x[k0:k1]
        fit = _shift(fit, k0)
    # the signal's own lines (a square's harmonics): its blocks then start where its cycle is flattest (the program's
    # own rule, under [design 7.3])
    own = [float(ln.freq) for ln in (getattr(part.sent, "lines", ()) or ())
           if getattr(ln, "role", "") == "own" and getattr(ln, "channel", ch) == ch and float(ln.amp) > 0]
    # a fit made from the record's own lines (dac.run's own fit: ratio and drift over the same span) takes part of
    # the blocks' scatter with it; the block check is told how much of it this tone gave [design errata E16]
    from dac import run as _RUN
    analysis = part.capture.meta.get("analysis") or {}
    own_fit = analysis.get("fit") == "own"
    # the lines the fit timed by, channel by channel, when the record has them (a record made before they were kept
    # counts the lines as sent)
    share = _FIT.timing_share(_RUN._tone_lines(part.sent), f, ch, analysis.get("timedHz"),
                              timed_lines=analysis.get("timedLines")) if own_fit else 0.0
    # a DSD stream, carried over DoP, is held to one carrier frame (sixteen DSD samples a channel), the least a
    # transport can drop or repeat, as path.continuity holds it (dac.pathcheck._frame_of) [DoP 1.1 §2; design 7.3];
    # PCM to one frame of the fit's rate. Its blocks are timed on what lies in the audio band
    rate = None
    dsd = getattr(part.spec, "fmt", None) == "dsd"
    if dsd:
        from dac.files import dop as _DOP
        rate = _DOP.carrier_rate(int(part.spec.rate))
    try:
        rep = _B.block_check(x, int(part.capture.fs), f, fit, single_clock=single_clock,
                             since_change_s=_num(part.capture.meta.get("sinceChangeS")), others=others, own=own,
                             fitted=2 if own_fit else 0, fit_share=share, rate=rate, band_limited=dsd)
    except (ValueError, Refused, FloatingPointError, np.linalg.LinAlgError) as e:
        return None, getattr(e, "words", None) or str(e)
    part.blocks = dict(rep.to_json(), channel=ch)
    return rep, None


def _fit_full_scale(meta: Any) -> Any:
    """A part's meta "fitFullScaleV" (one figure, or one per channel) as dac.run.analyse_part takes it; None when the
    meta has none or it can't be read."""
    v = meta.get("fitFullScaleV") if isinstance(meta, dict) else None
    try:
        if isinstance(v, dict):
            out = {str(c): float(x) for c, x in v.items() if x is not None and float(x) > 0}
            return out or None
        if isinstance(v, (int, float)) and not isinstance(v, bool) and float(v) > 0:
            return float(v)
    except (TypeError, ValueError):
        pass
    return None


def _analysed(raw: Any, entry: Dict[str, Any], fallback: Optional[_M.ClockFit], single_clock: bool,
              char_obj: Any, char_key: str, notes: List[str], checks: List[Dict[str, str]], route: str = "",
              fallback_of: str = "") -> Optional[Tuple[_M.Part, Any]]:
    """One part of the Raw analysed (cached): (Part with blocks, its BlockReport or None). `fallback`: the session's clock
    fit, made from the part `fallback_of`; a part timed by it says so (analysis "fitFrom")."""
    from dac import run as _RUN
    name = str(entry.get("name"))
    try:
        spec = _M.SignalSpec.from_json(entry["spec"])
    except (KeyError, TypeError, ValueError) as e:
        checks.append({"level": "bad", "id": "part.unreadable", "reason": "part-unreadable", "part": name,
                       "text": f"The description of part {name}'s signal could not be read: {e}."})
        return None
    rng = int(entry.get("range") if entry.get("range") is not None else 0)
    first_key = _hash_arrays(raw.arrays.get(f"{name}:L"), raw.arrays.get(f"{name}:R"),
                             raw.arrays.get(f"{name}@up:L"), raw.arrays.get(f"{name}@up:R"),
                             raw.arrays.get(f"{name}@again:L"), raw.arrays.get(f"{name}@again:R"))
    key = (name, spec.key(), first_key, _json_key([entry.get("meta"), entry.get("upMeta"), entry.get("againMeta"),
                                                     rng, entry.get("overloaded"), entry.get("digest")]),
           bool(single_clock), char_key, _json_key(fallback.to_json() if fallback is not None else None),
           fallback_of if fallback is not None else "",
           route if spec.fmt == "dsd" else "")
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
        if hit is not None:
            _CACHE.move_to_end(key)
    if hit is not None:
        _rebuild_notes(hit[0], entry, notes, checks, hit[2])
        return hit[0], hit[1]
    try:
        sent = _RUN.pack_bits(_sent(spec, entry, int(raw.fs), route))
    except (Refused, ValueError) as e:
        checks.append({"level": "bad", "id": "part.unreadable", "reason": "part-unreadable", "part": name,
                       "text": f"The signal of part {name} could not be made again, so the part is "
                                               f"left out: {getattr(e, 'words', None) or e}"})
        return None
    digest = str(entry.get("digest") or "")
    digest_ok = bool(digest) and digest == getattr(sent, "digest", None)
    if not digest_ok and (entry.get("meta") or {}).get("dsdMade"):
        # a DSD reading stands beside its stream's own figures throughout (dac.meas.dsd, the DoP check), so nothing of the
        # part is read against another stream; a record made before this was kept is read as it was, with the check below
        checks.append({"level": "bad", "id": "part.unreadable", "reason": "digest-differs", "part": name, "text": (
            f"Part {name} is left out: its signal could not be made again exactly as it was played "
            f"({_digests(digest, sent)}).")})
        return None
    cap = _capture(raw, name, "", spec, digest or getattr(sent, "digest", ""), entry.get("meta") or {}, rng,
                   bool(entry.get("overloaded")))
    if cap is None:
        checks.append({"level": "warn", "id": "part.unreadable", "reason": "part-missing", "part": name,
                       "text": f"The capture of part {name} is not in the run's arrays, so the "
                                                f"part is left out."})
        return None
    up = again = None
    if entry.get("up"):
        ur = _up_range(entry)
        up = _capture(raw, name, "@up", spec, cap.digest, entry.get("upMeta") or {},
                      ur if ur is not None else rng, bool((entry.get("upMeta") or {}).get("overload")))
    if entry.get("again"):
        again = _capture(raw, name, "@again", spec, cap.digest, entry.get("againMeta") or {}, rng,
                         bool((entry.get("againMeta") or {}).get("overload")))
    try:
        # the full scale the run gave the part's clock fit (dac.run.Runner, meta "fitFullScaleV"), so the record is
        # timed as it was in the run [design 8.3, 8.5]; none kept: none given
        part = _RUN.analyse_part(name, sent, cap, fit=fallback, up=up, again=again, single_clock=single_clock,
                                 characterisation=char_obj, full_scale_v=_fit_full_scale(entry.get("meta")))
    except (Refused, ValueError) as e:
        checks.append({"level": "bad", "id": "part.unreadable", "reason": "part-unreadable", "part": name,
                       "text": f"The capture of part {name} could not be analysed, so the part is "
                                               f"left out: {getattr(e, 'words', None) or e}"})
        return None
    how = part.capture.meta.get("analysis") or {}
    if how.get("fit") == "session":
        how["fitFrom"] = fallback_of                        # (what is read on it rests on that part's stream)
    rep, why = _block_check(part, single_clock)
    if rep is None:
        part.capture.meta.setdefault("analysis", {})["blocksWhy"] = why
    # [design 7.3]: every record is checked block by block, the reading one range up and the one read again too
    for sub in (part.up, part.again):
        if sub is not None:
            sub_rep, sub_why = _block_check(sub, single_clock)
            if sub_rep is None:
                sub.capture.meta.setdefault("analysis", {})["blocksWhy"] = sub_why
    _keep_part(key, (part, rep, digest_ok))
    _rebuild_notes(part, entry, notes, checks, digest_ok)
    return part, rep


def _digests(recorded: Any, sent: Any) -> str:
    """The digest a part's signal had when it was played, and the one it has made again, in words."""
    return f"{f'digest {recorded}' if recorded else 'no digest'} recorded, {getattr(sent, 'digest', '')} now"


def _rebuild_notes(part: _M.Part, entry: Dict[str, Any], notes: List[str], checks: List[Dict[str, str]],
                   digest_ok: bool) -> None:
    name = part.name
    if not digest_ok:
        checks.append({"level": "bad", "id": "part.unreadable", "reason": "digest-differs", "part": name, "text": (
            f"Part {name} was compared with a signal that is not exactly the one played: it could not be made again as it "
            f"was ({_digests(entry.get('digest'), part.sent)}).")})
    m = part.capture.meta
    if m.get("pastSignalEnd"):
        notes.append(f"{name}: {m.get('pastSignalEndWords') or 'the record ran past the end of the signal.'}")
    if m.get("steady") is False:
        notes.append(f"{name}: {m.get('steadyWords') or 'the tone was never steady before the record.'}")
    if m.get("retakenWithPilots"):
        notes.append(f"{name}: {m['retakenWithPilots']}")
    info = m.get("analysis") or {}
    if info.get("fit") == "marks":            # (a signal played once: its procedure times it by the marks in it)
        return
    if part.grid is None:
        why = _MEAS.grid_why(part)
        notes.append(f"{name}: not brought onto the DAC's grid" + (f": {why}." if why else "."))
    elif info.get("fit") == "session":
        lender = "part " + info["fitFrom"] if info.get("fitFrom") else "another part"
        notes.append(f"{name}: no clock fit of its own, so it was timed with the clock fit from {lender} (8.5).")


# ---------------------------------------------------------------------------------------------------------------------
# The gate [design 8.4; design errata E16]
# ---------------------------------------------------------------------------------------------------------------------

_FAMILY_HZ = re.compile(r"^[A-Za-z0-9]+:(-?\d+(?:\.\d+)?)(?::|$)")


# The readings of the tone on an offset [design 10.2 X8] and the spreads across the offsets: the number in their keys is
# the offset in LSB, never a frequency, so the tone is their part's own (offset:<LSB>), as sent
_ON_AN_OFFSET = ("offsetTone", "offsetThd", "offsetNoise")
_ACROSS_OFFSETS = ("offsetToneSpread", "offsetNoiseSpread")
OFFSET_TONE_UNKNOWN = ("the frequency of the tone played with this offset is not known, so the effect of the clock's wander on "
                       "this figure can't be calculated")


def _offset_tones(parts: Dict[str, _M.Part]) -> Dict[str, float]:
    """The tone each part of the tone on an offset was sent, Hz, by the part's name: the highest of its tones, whatever
    share of the rate it stands at (_strong_tone leaves out one near half the rate, which the block check can't time)."""
    out = {}
    for n, p in parts.items():
        fs = [float(ln.freq) for ln in (getattr(p.sent, "lines", ()) or ()) if ln.role == "tone" and float(ln.amp) > 0
              and float(ln.freq) > 0] if n.startswith("offset:") else []
        if fs:
            out[n] = max(fs)
    return out


def _reading_hz(r: _M.Reading, default: float, tones: Optional[Dict[str, float]] = None) -> Optional[float]:
    """The tone a reading is read at: the frequency in its key's family ("thdn:20000:-1", "response:1000"), else the
    session's tone; for a tone on an offset, the part's own tone (tones: _offset_tones), the highest of them for a spread
    across the offsets, and None where it is not known."""
    root, _, rest = r.key.partition(":")
    if root in _ON_AN_OFFSET:
        return (tones or {}).get(f"offset:{rest}")
    if root in _ACROSS_OFFSETS:
        return max((tones or {}).values(), default=None)
    m = _FAMILY_HZ.match(r.key)
    if m:
        f = float(m.group(1))
        if f >= 20.0:
            return f
    return default


def _key_root(key: str) -> str:
    return key.split(":", 1)[0]


def _figure_re_tone(r: _M.Reading, levels: Optional[Dict[str, Any]] = None,
                    pairs: Optional[Dict[Tuple[str, str], _M.Reading]] = None) -> Optional[float]:
    """The figure a reading reports, in dB against the tone it was read with (negative: under the tone), or None
    when it has none (another unit, a level against full scale or a volt, a ratio between channels). levels: the
    record's testLevels, for the figures against L2 read on a lower tone and the noise read with a tone in dBFS;
    pairs: the procedure's readings by (key, channel), for a residual in dBV held by its ratio (_RESIDUAL_OF)."""
    unit = str(r.unit or "")
    root, _, rest = r.key.partition(":")
    res_k = next((k for k in _RESIDUAL_OF if r.key == k or r.key.startswith(k + ":")), None)
    if not r.is_dash and res_k is not None:
        p = (pairs or {}).get((_RESIDUAL_OF[res_k] + r.key[len(res_k):], r.channel))
        if p is not None and not p.is_dash and _num(p.value) is not None and str(p.unit or "").startswith("dB") \
                and not str(p.unit or "").startswith(_ABSOLUTE_UNITS):
            return -abs(float(p.value))
    if not r.is_dash and root in _RESIDUAL_BY_TONE:
        t = (pairs or {}).get((_RESIDUAL_BY_TONE[root] + (":" + rest if rest else ""), r.channel))
        if t is not None and not t.is_dash and _num(t.value) is not None and str(t.unit or "") == unit:
            return float(r.value) - float(t.value)
    if not r.is_dash and root in _SAME_FIGURE_AS:
        twin = (pairs or {}).get((_SAME_FIGURE_AS[root] + (":" + rest if rest else ""), r.channel))
        if twin is not None and not twin.is_dash:
            return _figure_re_tone(twin, levels, pairs)
    if not r.is_dash and unit.startswith("dBFS") and (root in _NOISE_UNDER_TONE and rest
                                                      or root in _NOISE_UNDER_PART):
        lv = (levels or {}).get(rest if root in _NOISE_UNDER_TONE else _NOISE_UNDER_PART[root]) or {}
        if lv.get("unit") == "dBFS" and _num(lv.get("level")) is not None:
            return float(r.value) - float(lv["level"])
    if r.is_dash or not unit.startswith("dB") or unit.startswith(_ABSOLUTE_UNITS):
        return None
    root = _key_root(r.key)
    if root in _NOT_RE_TONE:
        return None
    value = float(r.value)
    if root in _RE_L2_ON:
        lv = ((levels or {}).get(_RE_L2_ON[root]) or {}).get("levelRe")
        down = -float(lv) if _num(lv) is not None else _T.DR_DOWN_DB
        # L2 over the noise, the tone `down` dB under L2: the noise against the tone is down less the figure
        return down - abs(value)
    return -abs(value)


def _dof(rep: Any) -> Optional[float]:
    """The degrees of freedom the block check's fit leaves (BlockReport.dof: fewer than blocks - 1 when lines beside
    the tone were fitted with it), for the gate's seen share; None (blocks - 1) where the report has none."""
    d = _num(getattr(rep, "dof", None))
    return d if d is not None and d > 0 else None


def _kept(rep: Any) -> Optional[float]:
    """The blocks sigma squared keeps (BlockReport.kept: fewer than blocks - 1 for a fit made from the record), for
    the gate's seen share [design errata E16]; None (blocks - 1) where the report has none."""
    k = _num(getattr(rep, "kept", None))
    return k if k is not None and k >= 0 else None


def _as_sent(r: _M.Reading) -> bool:
    """A figure of the signal or stream as sent (the DSD stream's own dynamic range, the signal's own noise): read
    from what was made, not from the capture, so it passes through no clock and the gate has nothing to judge."""
    root = _key_root(r.key)
    return root.endswith(_AS_SENT_KEY_END) or _AS_SENT_WORDS in str(r.label or "").lower() or root in _AS_SENT_KEYS


def _gated(procedure: str, r: _M.Reading, rep: Any, f0: float, excess_max_s: float, margin_db: float,
           levels: Optional[Dict[str, Any]] = None,
           pairs: Optional[Dict[Tuple[str, str], _M.Reading]] = None,
           tones: Optional[Dict[str, float]] = None) -> Tuple[_M.Reading, bool]:
    """A reading through the session's gate [design 8.4]: (the reading as left, whether the gate made it a dash). A
    figure of the stream as sent is never gated (_as_sent, _AS_SENT_PROCEDURES). A "<" bound the gate would dash for the clock's leakage is
    kept with the gate's words as a note: the leakage can only add to what was read, so the bound stays true (except
    L1's, _BOUND_NOT_KEPT). A steered clock (the excess over excess_max_s) dashes a bound too."""
    if rep is None or r.is_dash or procedure in NEVER_GATED or procedure.startswith(_UNGATED_FAMILIES) \
            or procedure in _AS_SENT_PROCEDURES or _as_sent(r):
        return r, False
    fig = _figure_re_tone(r, levels, pairs)
    in_band = not any(r.key == k or r.key.startswith(k + ":") for k in _OUT_OF_BAND_KEYS)
    hz = _reading_hz(r, f0, tones)
    if hz is None:
        # never held against another tone's frequency: a lower one would let the clock's leakage through
        return dataclasses.replace(r, value=None, bound=None, interval=None, vector_range=None, standing=None,
                                   reason=OFFSET_TONE_UNKNOWN), True
    g = _B.gate(rep.sigma_s, rep.predicted_s, rep.blocks, hz, figure_db=fig, in_band=in_band,
                excess_max_s=excess_max_s, margin_db=margin_db, dof=_dof(rep), kept=_kept(rep))
    # only on the leakage branch: a steered clock smears a line out of its bin, so a bound read from the noise in the
    # bin can sit under the true line and is dashed like any figure
    steered = bool(g.seen) and math.isfinite(g.excess_s) and g.excess_s > float(excess_max_s)
    if not g.ok and not steered and r.bound == "<" and str(r.unit or "").startswith("dB") \
            and _key_root(r.key) not in _BOUND_NOT_KEPT:
        note = _W.minus(GATE_BOUND_NOTE.format(reason=g.reason))
        return dataclasses.replace(r, notes=tuple(r.notes) + (note,)), False
    out = g.apply(r)
    return out, not g.ok


_ACROSS_RATES = "dsd.s10_rates"


def _gate_result(procedure: str, readings: Sequence[_M.Reading], rep: Any, f0: float, excess_max_s: float,
                 margin_db: float, levels: Optional[Dict[str, Any]] = None,
                 rates_now: Optional[Iterable[int]] = None,
                 tones: Optional[Dict[str, float]] = None) -> Tuple[List[_M.Reading], int, Optional[str]]:
    """A procedure's readings through the gate, then each figure derived from another (_DERIVED_FROM) dashed with
    its source: (readings, how many the gate dashed, the first reason). tones: each offset part's tone (_offset_tones).

    [design 10.3 S10, 8.4]: the table across DSD rates (keys rates:<rate>:<figure>) holds this run's S1, S3, S4 and S5
    figures at its own rates (rates_now; None: every row is this run's), each gated as the figure it is, at its own
    tone, never at the DSD rate its key names; and the project's earlier runs' figures at other rates, which their own
    runs' gates decided and this run's clock does not touch."""
    out: List[_M.Reading] = []
    reasons: Dict[Tuple[str, str], str] = {}
    n, first = 0, None
    pairs = {(r.key, r.channel): r for r in readings}
    now = None if rates_now is None else {int(x) for x in rates_now}
    for r in readings:
        bits = r.key.split(":", 2) if procedure == _ACROSS_RATES else []
        if len(bits) == 3 and bits[0] == "rates" and bits[1].isdigit():
            if now is not None and int(bits[1]) not in now:
                out.append(r)
                continue
            g, dashed = _gated(procedure, dataclasses.replace(r, key=bits[2]), rep, f0, excess_max_s, margin_db,
                               levels, pairs, tones)
            g = dataclasses.replace(g, key=r.key)
        else:
            g, dashed = _gated(procedure, r, rep, f0, excess_max_s, margin_db, levels, pairs, tones)
        if dashed:
            n += 1
            first = first or g.reason
            reasons[(r.key, r.channel)] = str(g.reason)
        out.append(g)
    if reasons:
        labels = {(g.key, g.channel): g.label for g in out}
        for i, r in enumerate(out):
            root, _, rest = r.key.partition(":")
            src = _DERIVED_FROM.get(root)
            if src is None or r.is_dash:
                continue
            keys = [src + (":" + rest if rest else "")] if isinstance(src, str) else list(src)
            k = next((k for k in keys if (k, r.channel) in reasons), None)
            if k is not None:
                lab = src.upper() if isinstance(src, str) else str(labels.get((k, r.channel)) or k)
                lab = lab[:1].lower() + lab[1:] if lab.startswith("The ") else lab
                out[i] = dataclasses.replace(r, value=None, bound=None, interval=None, vector_range=None, standing=None,
                                             reason=f"taken from {lab}, which the clock's gate shows as a "
                                                    f"dash: {reasons[(k, r.channel)]}")
                n += 1
    return out, n, first


def _levels_dashed(res: _M.Result, before: Sequence[_M.Reading], cause: str) -> None:
    """[design 8.4, 7.3, 9.1; AES17 6.2.1, 6.2.6]: L1 and L2 that became dashes after the procedure gave them (the
    clock's gate, or withheld for a break in the stream) are no levels a later part or run can be set from. The device
    check's record (the one the run's record and every later run read) then holds None for each, its reason beside it
    ("l1Why", "l2Why"), no channel's L2 that was dashed, and no bound under L1 (the leakage can bring L1 on,
    _BOUND_NOT_KEPT); its summary says so in place of the figures, naming the cause."""
    rec = res.record if isinstance(res.record, dict) else None
    if rec is None:
        return
    gone: Dict[str, Dict[str, str]] = {}
    for b, a in zip(before, res.readings):
        if a.key in ("l1Dbfs", "l2V") and a.is_dash and not b.is_dash:
            gone.setdefault(a.key, {})[a.channel] = str(a.reason)
    if not gone:
        return
    if "l1Dbfs" in gone:
        rec["l1Dbfs"] = None
        rec.pop("l1UnderDbfs", None)
        rec["l1Why"] = gone["l1Dbfs"].get("") or next(iter(gone["l1Dbfs"].values()))
        # the volume rule's sentence that gives L1 [design 9.3] goes with it, from the rule and the summary
        rule = rec.get("volumeRule")
        said = rule.pop("l1Words", "") if isinstance(rule, dict) else ""
        if said:
            rule["words"] = str(rule.get("words") or "").replace(said, "")
            res.summary = str(res.summary or "").replace(said, "")
    l2 = gone.get("l2V") or {}
    if l2:
        by = {c: v for c, v in (rec.get("l2VByChannel") or {}).items() if c not in l2}
        if by:
            rec["l2VByChannel"] = by
        else:
            rec.pop("l2VByChannel", None)
        if "" in l2 or not by:
            rec["l2V"] = None
            rec["l2Why"] = l2.get("") or next(iter(l2.values()))
        # the basis of an L2 that is gone goes with it [design 7.2 item 7]
        basis = rec.get("l2BasisRange")
        if isinstance(basis, dict):
            basis = {c: v for c, v in basis.items() if c not in l2 and (c != "" or rec.get("l2V") is not None)}
            if basis and by:
                rec["l2BasisRange"] = basis
            else:
                rec.pop("l2BasisRange", None)
    named = " and ".join(n for k, n in (("l1Dbfs", "L1"), ("l2V", "L2")) if rec.get(k[:2] + "Why"))
    if named and str(res.summary or "").startswith("L1"):
        # the procedure's first sentence gives the figures that were dashed
        _, _, rest = str(res.summary).partition(". ")
        res.summary = f"{named} shown as a dash {cause}." + (f" {rest}" if rest else "")


def _dsd_levels_dashed(res: _M.Result) -> None:
    """[design 8.4, 7.3, 9.2; design 10.3 S1, S2]: the DSD levels S1 and S2 put in their record, taken again from the
    readings as they stand after the clock's gate and a break in the stream. A channel whose output at 0 dB SA-CD,
    offset or highest usable level is now a dash leaves no figure for it there; the device's figure is then the lower of
    the channels that stand (S1's rule), or none where a channel's highest usable level is not known (S2's rule)."""
    rec = res.record if isinstance(res.record, dict) else None
    if rec is None:
        return
    if res.procedure == "dsd.s1_reference":
        for key, by_key in (("sacdV", "sacdVByChannel"), ("dsdOffsetDb", "dsdOffsetDbByChannel")):
            gone = {r.channel for r in res.readings if r.key == key and r.is_dash}
            by = rec.get(by_key)
            if not gone or not isinstance(by, dict) or not gone & set(by):
                continue
            by = {c: v for c, v in by.items() if c not in gone}
            if by:
                rec[by_key] = by
            else:
                rec.pop(by_key, None)
                rec.pop(key, None)
        sacd = rec.get("sacdVByChannel") or {}
        # (what the record says of the test signal behind a channel's output goes with that output)
        over = {c: v for c, v in (rec.pop("sacdVTestSignal", None) or {}).items() if c in sacd}
        if over:
            rec["sacdVTestSignal"] = over
        if sacd:
            low = min(sacd, key=lambda c: sacd[c])
            rec["sacdV"] = sacd[low]
            # an offset is the output at 0 dB SA-CD against PCM full scale: none stands on a channel whose output does not
            offs = {c: v for c, v in (rec.get("dsdOffsetDbByChannel") or {}).items() if c in sacd}
            if offs:
                rec["dsdOffsetDbByChannel"] = offs
                rec["dsdOffsetDb"] = offs.get(low, next(iter(offs.values())))
            else:
                rec.pop("dsdOffsetDbByChannel", None)
                rec.pop("dsdOffsetDb", None)
        else:
            for k in ("sacdV", "sacdVByChannel", "dsdOffsetDb", "dsdOffsetDbByChannel"):
                rec.pop(k, None)
    elif res.procedure == "dsd.s2_highest":
        gone = {r.channel for r in res.readings if r.key == "dsdHighest" and r.is_dash}
        if gone:
            by = rec.get("l1DbSacdByChannel")
            if isinstance(by, dict):
                rec["l1DbSacdByChannel"] = {c: (None if c in gone else v) for c, v in by.items()}
            rec["l1DbSacd"] = None


def _rates_table_now(res: _M.Result) -> None:
    """[design 10.3 S10, 8.4, 9.2]: the table across DSD rates S10 put in its record (dsdRatesTable), its rows at this
    run's own rates taken again from the readings as they stand after the clock's gate and a break in the stream: a
    figure shown as a dash is None in the table, and no whole reading stands beside it; one that stands keeps its whole
    reading (a bound reads as one). The project's earlier rows are as their runs left them."""
    rec = res.record if isinstance(res.record, dict) else None
    table = rec.get("dsdRatesTable") if rec is not None else None
    if not isinstance(table, dict):
        return
    from dac.meas import dsd as _DSDM
    for r in res.readings:
        bits = r.key.split(":", 2)
        if len(bits) != 3 or bits[0] != "rates" or not r.channel:
            continue
        row = table.get(bits[1])
        if not isinstance(row, dict) or row.get("earlier"):
            continue
        key = bits[2]
        kept = row.setdefault(_DSDM.RATE_READINGS, {})
        if r.is_dash:
            row.setdefault(key, {})[r.channel] = None
            (kept.get(key) or {}).pop(r.channel, None)
        else:
            row.setdefault(key, {})[r.channel] = float(r.value)
            kept.setdefault(key, {})[r.channel] = dataclasses.replace(r, key=key).to_json()
        for k in [k for k, by in kept.items() if not by]:
            del kept[k]
        if not kept:
            del row[_DSDM.RATE_READINGS]


# ---------------------------------------------------------------------------------------------------------------------
# Breaks in the stream [design 7.3; the F1 ruling]
# ---------------------------------------------------------------------------------------------------------------------

CONVERTED_RUN_WORDS = "Measured through a converting player: the readings are of the player and the DAC together."
LEVELS_LOST_WORDS = ("The DAC's full-scale output and maximum level come from the last DAC check. Part of a recording in that "
                     "check may be missing. Run DAC: device and path again.")
_READ_WORDS = {"": "", "up": "one range up", "again": "the first range read again"}
BROKEN_CAUSE = "for a break in the stream (7.3)"


def said_of_files(v: Any) -> Any:
    """The words of a run through a converting player (strings, in lists and dicts too): a rate they call the DAC's is
    the files', the DAC's own not known there. What holds no such words comes back as it is, the same object; a person's
    own words (app.terms.Typed) are left."""
    return DF.reworded(v, lambda t: t.replace("the DAC's rate", "the file's rate"))


def _as_converted(res: _M.Result) -> _M.Result:
    """A procedure's result where the player is stated as converting the files: each reading named after a clause with
    its departure (dac.meas.aes17.converted), and every word as said_of_files has it."""
    res.readings = [dataclasses.replace(r, label=said_of_files(r.label), reason=said_of_files(r.reason),
                                        notes=said_of_files(tuple(r.notes)), departures=said_of_files(tuple(r.departures)))
                    for r in map(_A17.converted, res.readings)]
    res.checks = [dataclasses.replace(c, detail=said_of_files(c.detail), figures=said_of_files(c.figures)) for c in res.checks]
    res.record, res.summary = said_of_files(res.record), said_of_files(res.summary)
    return res


def _transport_slip(flag: Dict[str, Any]) -> bool:
    """[the F1 ruling; design 7.3]: whether a block check's flag is a slip in the transport that the tone's phase
    shows: a slip, or a gap whose timing is off the rest of the record by frames (dac.clock.blocks: a block that differs
    from its neighbours in level and timing). A glitch, and a gap whose timing holds, may be the device's (a pop moves no phase)."""
    kind = flag.get("kind")
    return kind == "slip" or (kind == "gap" and _num(flag.get("stepS")) is not None)


def _tones_of(parts: Dict[str, _M.Part]) -> Dict[Tuple[str, str], str]:
    """Where the player is stated as converting the files: (part, which) of every capture whose flags its own tones or its
    filter can explain, with why (dac.pathcheck.player_tones)."""
    from dac import pathcheck as _PC
    out = {(n, which): _PC.player_tones(p)[0] for n, which, p in _all_parts(parts)}
    return {k: v for k, v in out.items() if v}


def _broken(parts: Dict[str, _M.Part], tones: Any = ()) -> List[Tuple[str, str, str]]:
    """(part, which: "", "up" or "again", the words) for every capture that shows a slip in the transport [the F1
    ruling]: its block check [design 7.3] found one by the tone's phase (_transport_slip), on a part timed as a sine as
    path.continuity takes it (dac.pathcheck.timed_as_sine); or its pilots show one between them [design 7.3, 8.5;
    design errata E19]. tones: the captures whose flags a converting player's own tones can explain (_tones_of), which
    show no slip."""
    from dac import pathcheck as _PC
    out = []
    for n, which, p in _all_parts(parts):
        b = p.blocks
        if isinstance(b, dict) and b.get("word") == "failed" and _PC.timed_as_sine(p) \
                and (n, which) not in tones:
            slips = [fl for fl in b.get("flagged") or [] if isinstance(fl, dict) and _transport_slip(fl)]
            if slips:
                out.append((n, which, "; ".join(str(fl.get("words") or "").strip() for fl in slips)))
                continue
        pil = _PC.pilots_check(p)
        if pil is not None and pil.get("word") == "failed":
            out.append((n, which, str(pil.get("text") or "").removeprefix("Failed: ").strip()))
    return out


def _glitched(parts: Dict[str, _M.Part], tones: Any = ()) -> List[Tuple[str, str, str]]:
    """(part, which, the block check's words) for every capture whose block check [design 7.3] failed with no slip in
    the transport (a glitch, or a gap whose timing holds): [the F1 ruling] the readings that hold it are flagged and
    kept, as it may be the device's. tones: as _broken's."""
    from dac import pathcheck as _PC
    broken = {(n, w) for n, w, _ in _broken(parts, tones)}
    out = []
    for n, which, p in _all_parts(parts):
        b = p.blocks
        if (n, which) in broken or not (isinstance(b, dict) and b.get("word") == "failed" and _PC.timed_as_sine(p)):
            continue
        hard = [fl for fl in b.get("flagged") or [] if isinstance(fl, dict) and fl.get("kind") in _B.HARD_KINDS]
        if hard:
            out.append((n, which, "; ".join(str(fl.get("words") or "").strip() for fl in hard)))
    return out


def _flags_kept(parts: Dict[str, _M.Part], n: str, which: str, slips: bool) -> List[Dict[str, Any]]:
    """The block check's flags that _broken (slips) or _glitched worded for a capture, as figures for a program: each
    its kind, its block (from 1, as the words count them), its level change in dB and its time step in seconds (None
    where the check gives none). Empty where the pilots alone showed the slip."""
    p = next((q for m, w, q in _all_parts(parts) if (m, w) == (n, which)), None)
    return [{"kind": fl.get("kind"), "block": int(fl["block"]) + 1, "levelDb": _num(fl.get("levelDb")), "stepS": _num(fl.get("stepS"))}
            for fl in ((p.blocks if p is not None else None) or {}).get("flagged") or []
            if isinstance(fl, dict) and fl.get("kind") in _B.HARD_KINDS and fl.get("block") is not None and (not slips or _transport_slip(fl))]


def _first_unsound(part: _M.Part) -> bool:
    """Whether a part's own first capture slipped or holds a glitch [design 7.3]: its timing is the break's, not the
    clock's, so it gives no later part its clock fit and no clock verdict."""
    one = {part.name: dataclasses.replace(part, up=None, again=None)}
    return bool(_broken(one) or _glitched(one))


def _capture_name(n: str, which: str) -> str:
    return f"{n}, {_READ_WORDS[which]}" if which else n


def _sound(parts: Dict[str, _M.Part], broken: Sequence[Tuple[str, str, str]]) -> Dict[str, _M.Part]:
    """The parts without the broken captures: a part whose first capture broke is left out, a broken reading up or
    again is taken off its part."""
    out = dict(parts)
    for n, which, _ in broken:
        if n not in out:
            continue
        if not which:
            del out[n]
        else:
            out[n] = dataclasses.replace(out[n], **{which: None})
    return out


def _same(a: _M.Reading, b: _M.Reading) -> bool:
    return a.is_dash == b.is_dash and a.value == b.value and a.bound == b.bound and a.unit == b.unit


def _withheld(full: _M.Result, kept: Optional[_M.Result], why: str) -> Tuple[_M.Result, int]:
    """[the F1 ruling; design 7.3]: a reading is dropped where the phase test shows a slip in the transport. full: the
    procedure on every part; kept: the same on the parts without the broken captures (None when it failed there). A
    reading of full whose figure kept gives the same stands, taken whole from kept (its notes, interval and standing
    then come from whole captures too); any other is a dash with `why`. The graphs, checks and record are kept's, so
    nothing drawn or judged comes from a broken capture. (result, how many were withheld)."""
    by = {(r.key, r.channel): r for r in (kept.readings if kept is not None else [])}
    out, n = [], 0
    for r in full.readings:
        k = by.get((r.key, r.channel))
        if r.is_dash:
            out.append(r)
        elif k is not None and _same(k, r):
            out.append(k)
        else:
            out.append(dataclasses.replace(r, value=None, bound=None, interval=None, vector_range=None, standing=None,
                                           reason=why))
            n += 1
    full.readings = out
    if kept is not None:
        full.series = list(kept.series)
        full.checks = list(kept.checks)
        full.record = dict(kept.record) if isinstance(kept.record, dict) else kept.record
    else:
        full.series, full.checks = [], []
    if n:
        full.summary = (full.summary + " " if full.summary else "") + \
            f"{n} reading{'s' if n != 1 else ''} withheld {BROKEN_CAUSE}."
    return full, n


def _flagged(full: _M.Result, clean: Optional[_M.Result], note: str) -> int:
    """[the F1 ruling]: each figure of full that holds a capture whose block check flagged a glitch (one the run
    without those captures, clean, gives otherwise, or not at all) keeps its figure and carries `note`. How many."""
    by = {(r.key, r.channel): r for r in (clean.readings if clean is not None else [])}
    n = 0
    for i, r in enumerate(full.readings):
        k = by.get((r.key, r.channel))
        if r.is_dash or (k is not None and _same(k, r)):
            continue
        full.readings[i] = dataclasses.replace(r, notes=tuple(r.notes) + (note,))
        n += 1
    return n


SUMMARY_DASH_GATE = "shown as a dash by the clock's gate, 8.4"
SUMMARY_DASH_BROKEN = "withheld for a break in the stream, 7.3"


def _summary_places(summary: str, as_run: Sequence[_M.Reading]) -> Dict[Tuple[int, int], List[int]]:
    """Where each reading of as_run is printed in a procedure's summary, as _summary_dashed places them: (start, end)
    of each place -> the readings that print it there."""
    found: Dict[Tuple[int, int], List[int]] = {}
    for i, b in enumerate(as_run):
        if b.is_dash or b.value is None:
            continue
        forms = list(dict.fromkeys([b.words(), _W.num(b.value, b.unit)]))
        pats = [rf"{re.escape(f)} \({re.escape(b.channel)}\)" for f in forms] if b.channel else []
        if str(b.unit or "").strip():
            pats += [re.escape(f) for f in forms]
        spans = set()
        for pat in pats:
            # not inside a longer number before or after it; a full stop or a comma ending the sentence or the item
            # may follow
            for m in re.finditer(rf"(?<![\w.,]){pat}(?!\w|[.,]\d)", summary):
                spans.add((m.start(), m.end()))
        for sp in spans:
            found.setdefault(sp, []).append(i)
    # a place inside a longer one (the figure of "-100 dB (L)") is that longer one's
    places = {sp: ix for sp, ix in found.items()
              if not any(o != sp and o[0] <= sp[0] and sp[1] <= o[1] for o in found)}
    # readings that print the same: their places in turn
    owner: Dict[Tuple[int, int], List[int]] = {}
    shared: Dict[Tuple[int, ...], List[Tuple[int, int]]] = {}
    for sp, ix in places.items():
        shared.setdefault(tuple(sorted(set(ix))), []).append(sp)
    for ix, sps in shared.items():
        sps.sort()
        if len(ix) > 1 and len(sps) == len(ix):
            for sp, i in zip(sps, ix):
                owner[sp] = [i]
        else:
            for sp in sps:
                owner[sp] = list(ix)
    return owner


def _summary_dashed(summary: str, as_run: Sequence[_M.Reading], withheld: Sequence[_M.Reading],
                    final: Sequence[_M.Reading]) -> str:
    """[design 8.4, 7.3; design 0, rule 2]: a procedure's summary with each figure that became a dash (withheld for a
    break, or by the clock's gate) put as a dash with its cause where that reading printed it. A reading is placed in
    the summary by its own printed words (Reading.words, or the bare figure with its unit), with "(L)" or "(R)" after
    them where the summary names its channel; a figure with no unit is placed only with its channel, since a bare
    number may be anything (a setting, a count). Where several readings print the same words, the places are theirs
    in the order the procedure holds them; where their number and the places' differ, every such place is a dash if
    one of them became one (a dash claims no figure). The program's own wording."""
    if not summary or not (len(as_run) == len(withheld) == len(final)):
        return summary
    owner = _summary_places(summary, as_run)
    for sp in sorted(owner, reverse=True):
        gone = [i for i in owner[sp] if final[i].is_dash]
        if not gone:
            continue
        i = gone[0]
        dash = _W.dash(SUMMARY_DASH_BROKEN if withheld[i].is_dash else SUMMARY_DASH_GATE)
        text = summary[sp[0]:sp[1]]
        ch = as_run[i].channel
        tail = f" ({ch})" if ch and text.endswith(f" ({ch})") else ""
        summary = summary[:sp[0]] + dash + tail + summary[sp[1]:]
    return summary


SUMMARY_REST_LEFT_OUT = "The rest of its summary is left out: it may rest on the readings shown as dashes."
_HEAD_STOP = re.compile(r"[<>—]|[−+-]?\d")
_HEAD_TAIL = re.compile(r"\s+(?:at|of|re|by|from|for|with|to|and|in)$")


def _summary_head(summary: str, fallback: str, labels: Sequence[str] = ()) -> str:
    """What a procedure's summary is about, without anything it says of it: its first sentence up to a colon, else up
    to the first figure ("THD+N", "Gain matching", "Polarity"); the fallback where that leaves nothing. Without a colon,
    the words kept must be the opening words of one of its readings' labels (labels, those withdrawn first); where they
    are not, the first sentence says something of what it is about (X12's "The square wave's ringing clips (L)."), and
    the first label names it instead. The program's own rule."""
    first = re.split(r"(?<=\.)\s", str(summary or "").strip(), maxsplit=1)[0]
    if ":" in first:
        head = first.split(":", 1)[0]
    else:
        m = _HEAD_STOP.search(first)
        head = first[:m.start()] if m else first.rstrip(".")
    head = _HEAD_TAIL.sub("", head.strip(" ,;")).strip(" ,;")
    if ":" not in first and head:
        names = [str(x).split(" (")[0].strip() for x in labels if str(x or "").strip()]
        if names and not any(n.casefold().startswith(head.casefold()) for n in names):
            head = names[0]
    return head or fallback


def _summary_withdrawn(summary: str, as_run: Sequence[_M.Reading], withheld: Sequence[_M.Reading],
                       final: Sequence[_M.Reading], fallback: str) -> str:
    """[design 0, rule 2; 7.3, 8.4]: a procedure's summary rebuilt from its final readings once any figure of it was
    withheld for a break or shown as a dash by the clock's gate. A summary says more than its figures (a polarity, a
    sign of rollover, a standing, a sign the figure no longer bears), and what it says may rest on the readings now
    dashed, so only what it is about and the figures it printed are kept, each as it now stands (a dash with its
    cause), then how many were withheld or dashed and that the rest is left out. The program's own wording."""
    if not (len(as_run) == len(withheld) == len(final)):
        return _summary_dashed(summary, as_run, withheld, final)
    owner = _summary_places(summary or "", as_run)
    items = []
    for sp in sorted(owner):
        ix = owner[sp]
        gone = [i for i in ix if final[i].is_dash]
        i = gone[0] if gone else ix[0]
        w = _W.dash(SUMMARY_DASH_BROKEN if withheld[i].is_dash else SUMMARY_DASH_GATE) if gone else final[i].words()
        ch = as_run[i].channel
        items.append(f"{w} ({ch})" if ch else w)
    held = sum(1 for a, w in zip(as_run, withheld) if not a.is_dash and w.is_dash)
    dashed = sum(1 for w, f in zip(withheld, final) if not w.is_dash and f.is_dash)
    cause = SUMMARY_DASH_BROKEN if held else SUMMARY_DASH_GATE
    gone_first = sorted(range(len(as_run)), key=lambda i: not (not as_run[i].is_dash and final[i].is_dash))
    head = _summary_head(summary, fallback, [as_run[i].label for i in gone_first])
    out = f"{head}: " + (", ".join(items) if items else _W.dash(cause)) + "."
    if held:
        out += f" {held} reading{'s' if held != 1 else ''} withheld {BROKEN_CAUSE}."
    if dashed:
        out += f" {dashed} reading{'s' if dashed != 1 else ''} shown as a dash by the clock's gate (8.4)."
    return out + " " + SUMMARY_REST_LEFT_OUT


# ---------------------------------------------------------------------------------------------------------------------
# The record [design 11.1]
# ---------------------------------------------------------------------------------------------------------------------

def _system_words() -> str:
    mac = platform.mac_ver()[0]
    if mac:
        return f"macOS {mac}"
    return f"{platform.system()} {platform.release()}".strip() or "not known"


def _format_fields(raw: Any, dac: Dict[str, Any], parts: Dict[str, _M.Part]) -> Dict[str, Any]:
    specs = [p.spec for p in parts.values()]
    dsd = any(sp.fmt == "dsd" for sp in specs) or str(dac.get("format", "")).upper() == "DSD"
    route = raw.meta.get("route")
    out: Dict[str, Any] = {"format": DF.run_format(raw.meta.get("format"), route) or ("DSD" if dsd else "PCM")}
    if dsd:
        rates = sorted({int(sp.rate) for sp in specs if sp.fmt == "dsd"})
        out.update(rate=None, bits=None, dsdRate=rates[0] if len(rates) == 1 else (rates or dac.get("dsdRate")),
                   transport=DF.PLAYER_SENDS if route == DF.ROUTE else dac.get("transport") or "DoP")
    else:
        rates = sorted({int(sp.rate) for sp in specs if sp.fmt == "pcm"})
        bits = sorted({int(sp.bits) for sp in specs if sp.fmt == "pcm" and sp.kind != "lowlevel-dithered"})
        out.update(rate=rates[0] if len(rates) == 1 else (rates or dac.get("rate")),
                   bits=bits[0] if len(bits) == 1 else (bits or dac.get("bits")), dsdRate=None, transport="PCM")
    return out


def _profile_dither(name: str, rate: int) -> Optional[Dict[str, Any]]:
    """A DSD profile's own dither [design 5.5]: peak to peak in steps and its seed; None when the profile is not
    known."""
    try:
        from dac.dsd import profiles as _P
        d = _P.profile(name, rate).dither
    except (ValueError, KeyError, ImportError):
        return None
    return {"pp": float(d.pp), "seed": int(d.seed)}


def _part_level(p: _M.Part, l1: Optional[float]) -> Dict[str, Any]:
    lvl = p.spec.level
    unit = "dB SA-CD" if p.spec.fmt == "dsd" else "dBFS"
    if lvl is None:
        return {"level": None, "unit": unit, "levelRe": None, "reference": None}
    if p.spec.fmt == "dsd":
        return {"level": float(lvl), "unit": unit, "levelRe": float(lvl), "reference": "0 dB SA-CD"}
    if l1 is None:
        return {"level": float(lvl), "unit": unit, "levelRe": float(lvl), "reference": "0 dBFS (L1 not known)"}
    return {"level": float(lvl), "unit": unit, "levelRe": float(lvl) - float(l1), "reference": "L1"}


@functools.lru_cache(maxsize=None)
def _remainder_overlap(window: str) -> float:
    """The recommended overlap of the remainder's window, as dac.clock.coherent.band_parts uses it (computed once:
    the search over overlaps is not free)."""
    from dac import spectra as _S
    return float(_S.recommended_overlap(window))


@functools.lru_cache(maxsize=256)
def _remainder_averages(n_record: int, fs: int, window: str, block: Optional[int] = None
                        ) -> Tuple[int, int, float, float]:
    """(block length, blocks, overlap as a share, effective averages) of the remainder's power average over a record
    of n_record samples at fs: dac.clock.coherent's default block length unless `block` names a procedure's own (a
    narrow band read in longer blocks has fewer of them), its overlap, and dac.spectra's effective averages for that
    window, hop and count ([design F4/F5 5], in Welch's finite-count form, M / (1 + 2 sum (1 - k/M) rho_k), where
    the F4/F5 text prints n / (1 + 2 sum rho); see dac.spectra)."""
    from dac import spectra as _S
    from dac.clock import coherent as _C
    from qa403 import measure as _QM
    nb = int(_C.remainder_block(int(n_record), float(fs))) if block is None else int(block)
    if nb < 1 or nb > int(n_record):
        raise ValueError(f"a block of {nb} samples does not fit a record of {n_record}")
    ov = _remainder_overlap(window)
    hop = int(_QM.overlap_hop(nb, ov))
    blocks = 1 + (int(n_record) - nb) // hop
    eff = float(_S.effective_averages(_S.window(window, nb), hop, blocks))
    return nb, int(blocks), ov, eff


def _remainder_points(p: _M.Part) -> Dict[str, Any]:
    """The remainder spectrum's averaging for a part's points [design F4/F5 5]: its block length and count,
    the overlap in percent and the effective number of averages; None for each when the part was not split.
    "lowpassBlock": the same four for the block a low-pass band sum from 20 Hz reads it with (THD+N, dynamic range,
    idle noise) where that is not the default (a short record: dac.clock.coherent.lowpass_block), else None, so what
    is printed is what was used [design F4/F5 5; AES17 5.2.5]."""
    none = {"remainderPoints": None, "remainderBlocks": None, "overlapPct": None, "effectiveAverages": None,
            "lowpassBlock": None}
    split, grid = p.split, p.grid
    if split is None or grid is None or not split.remainder:
        return none
    n = len(np.asarray(next(iter(split.remainder.values()))))
    try:
        nb, blocks, ov, eff = _remainder_averages(int(n), int(grid.fs), REMAINDER_WINDOW)
    except ValueError:
        return none
    from dac.clock import coherent as _C
    lp = None
    lb = _C.lowpass_block(int(n), float(grid.fs), _A17.LOW_HZ, window=REMAINDER_WINDOW)
    if lb is not None:
        try:
            lnb, lblocks, lov, leff = _remainder_averages(int(n), int(grid.fs), REMAINDER_WINDOW, int(lb))
            lp = {"remainderPoints": lnb, "remainderBlocks": lblocks, "overlapPct": 100.0 * lov,
                  "effectiveAverages": leff}
        except ValueError:
            lp = None
    return {"remainderPoints": nb, "remainderBlocks": blocks, "overlapPct": 100.0 * ov, "effectiveAverages": eff,
            "lowpassBlock": lp}


def _own_blocks(results: List[_M.Result], parts: Dict[str, _M.Part], points: Dict[str, Any]) -> None:
    """[design F4/F5 5]: a procedure that reads a part's remainder in longer blocks than the default (a narrow band
    wants narrower bins: aes17more's bands of [AES17 6.3.6, 6.5.1], spectra's [design 10.2 X13, X16] products) names
    them in its record's "remainderBlocks" {part: {channel: [block, ...]}}; each such part's points then carry that
    procedure's own block lengths, blocks, overlap and effective averages under "ownBlocks", beside the default
    block's."""
    for res in results:
        got = (res.record or {}).get("remainderBlocks") if isinstance(res.record, dict) else None
        if not isinstance(got, dict):
            continue
        for name, chans in got.items():
            p, entry = parts.get(str(name)), points.get(str(name))
            if p is None or entry is None or p.split is None or p.grid is None or not isinstance(chans, dict):
                continue
            seen = {(e["procedure"], e["remainderPoints"]) for e in entry.get("ownBlocks") or []}
            for ch, given in chans.items():
                rem = p.split.remainder.get(ch) if p.split.remainder else None
                for block in (given if isinstance(given, (list, tuple)) else [given]):
                    if block is None or rem is None or (res.procedure, int(block)) in seen:
                        continue
                    try:
                        nb, blocks, ov, eff = _remainder_averages(len(np.asarray(rem)), int(p.grid.fs),
                                                                  REMAINDER_WINDOW, int(block))
                    except ValueError:
                        continue
                    seen.add((res.procedure, nb))
                    entry.setdefault("ownBlocks", []).append(
                        {"procedure": res.procedure, "remainderPoints": nb, "remainderBlocks": blocks,
                         "overlapPct": 100.0 * ov, "effectiveAverages": eff})
    for entry in points.values():
        if isinstance(entry, dict) and entry.get("ownBlocks"):
            entry["ownBlocks"].sort(key=lambda e: (e["procedure"], e["remainderPoints"]))


def _input_bits(dac: Dict[str, Any]) -> Optional[int]:
    """dac.inputBits as stated (a whole number over 0; 0 or absent: not stated)."""
    try:
        n = int(dac.get("inputBits") or 0)
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def _conditions(dac: Dict[str, Any], meta: Dict[str, Any]) -> Dict[str, Any]:
    """[design 11.1; AES17 4.1, 4.4, 4.5, 3.7; design errata E11]: the conditions and word lengths the departures read,
    as the settings and the last device check give them. inputBits and bitsInUse only when known
    (aes17.input_word_length reads them in that order); the temperature None when not stated (0); the warm-up as stated,
    the program not timing it."""
    out: Dict[str, Any] = {}
    n = _input_bits(dac)
    if n is not None:
        out["inputBits"] = n
    try:
        used = int(meta.get("bitsInUse")) if meta.get("bitsInUse") is not None else None
    except (TypeError, ValueError):
        used = None
    if used is not None and used > 0:
        out["bitsInUse"] = used
    out["emphasis"] = str(dac.get("emphasis") or "").strip() or EMPHASIS_NOT_STATED
    t = _num(dac.get("temperatureC"))
    out["temperatureC"] = t if t is not None and t > 0 else None
    out["warmUp"] = {"statedMin": _num(dac.get("warmupMin")), "timed": False}
    return out


def _all_parts(parts: Dict[str, _M.Part]):
    for n, p in parts.items():
        yield n, "", p
        if p.up is not None:
            yield n, "up", p.up
        if p.again is not None:
            yield n, "again", p.again


def _played_words(x: Dict[str, Any]) -> str:
    """One read-back of the device the files were played to, in words: "44100 Hz, 24-bit integer, sole use held,
    volume at unity"."""
    rb = x.get("readback") or {}
    bits = [f"{_W.num(float(rb['rate']), 'Hz', n=6)}" if _num(rb.get("rate")) is not None else "rate not read",
            (f"{int(rb['width'])}-bit {'integer' if rb.get('integer') else 'floating point'}"
             if rb.get("width") else "format not read"),
            "sole use held" if rb.get("soleUse") else "sole use not held"]
    vols = [v for v in (rb.get("volumeDb") or {}).values() if v is not None]
    if vols:
        bits.append("volume at unity" if all(abs(float(v)) < 1e-3 for v in vols) else "volume not at unity")
    return ", ".join(bits)


def _base_record(raw: Any, s: dict, dac: Dict[str, Any], parts: Dict[str, _M.Part], fs: int,
                 clock: Dict[str, Any], sentence: str, notes: List[str]) -> Dict[str, Any]:
    """What every result carries [design 11.1]: the route and device, the format, dither and seed, each signal's
    description, digest and level figures [design 5.1] (for DSD the stream's own [design 5.5]), the test levels
    against L1 [design 9.1], the band, weighting, detector and notch [AES17 5.2.5, 5.2.7, 5.2.8; design Decision 8],
    the guard [design 7.3], the capture rate, the ranges and points, the user's answers [design 6.3], the playback
    chain, the DAC's settings, the power arrangement [AES17 4.2], the conditions, the clock and L1 and L2."""
    meta = raw.meta
    l1, l2 = _num(meta.get("l1Dbfs")), _num(meta.get("l2V"))
    device = meta.get("device") or {}
    rb = meta.get("readback") if isinstance(meta.get("readback"), dict) else None
    rec: Dict[str, Any] = {"route": meta.get("route") or dac.get("source")}
    rec["device"] = {"id": device.get("id"), "name": device.get("name") or dac.get("device") or "not named",
                     "transport": device.get("transport")}
    rec.update(_format_fields(raw, dac, parts))
    rec["dither"] = {"setting": dac.get("dither"), "byPart": {n: p.spec.dither for n, p in parts.items()}}
    rec["seed"] = {"setting": dac.get("seed"), "byPart": {n: int(p.spec.seed) for n, p in parts.items()}}
    sig: Dict[str, Any] = {}
    dsd: Dict[str, Any] = {}
    for n, p in parts.items():
        sent = p.sent
        entry: Dict[str, Any] = {"description": describe(p.spec), "kind": p.spec.kind, "spec": p.spec.to_json(),
                                 "digest": p.capture.digest, "digestAsMade": getattr(sent, "digest", None)}
        entry["digestOk"] = bool(p.capture.digest) and p.capture.digest == entry["digestAsMade"]
        figs = getattr(sent, "figures", None)
        if isinstance(sent, _M.PcmSignal) and figs is not None:
            entry["levelFigures"] = figs.db()
        elif isinstance(sent, _M.DsdStream):
            f = sent.figures or {}
            entry["levelFigures"] = {"levelDbSacd": f.get("levelDbSacd"), "peakDbSacd": f.get("peakDbSacd"),
                                     "peakModulation": f.get("peakModulation"),
                                     "longTermDbSacd": f.get("longTermDbSacd")}
            dsd[n] = {"profile": sent.profile, "dither": _profile_dither(sent.profile, int(sent.rate)),
                      "modDither": _mod_dither_words(dac.get("modDither")), "seed": int(p.spec.seed),
                      "streamFigures": _plain(f)}
        if getattr(sent, "notes", None):
            entry["notes"] = list(sent.notes)
        sig[n] = entry
    rec["signals"] = sig
    rec["dsd"] = dsd or None
    rec["testLevels"] = {n: _part_level(p, l1) for n, p in parts.items()}
    q = float(dac.get("notchQ") or _T.AES17_NOTCH_Q)
    from dac import filters as _F
    rec["analysis"] = {"band": {"loHz": 20.0, "hiHz": float(dac.get("bandEdge") or _T.UPPER_BAND_EDGE_HZ)},
                       "weighting": {"thdn": "none", "dynamicRange": "CCIR-RMS", "idleNoise": "CCIR-RMS"},
                       "detector": "RMS", "notch": {"q": q, "shape": "second-order",
                                                    "words": _F.Notch(997.0, q).describe()},
                       "guardHz": _T.GUARD_HZ,
                       "dbReferences": {"dB": "re the total signal through the same low-pass, or as each reading "
                                              "says", "dBc": "re the fundamental's line",
                                        "dBFS": "RMS re a full-scale sine (AES17 3.12.3)",
                                        "dB SA-CD": "re a sine of half full modulation (SB D.2)"}}
    rec["capture"] = {"nominalHz": int(fs), "confirmed": clock.get("captureRate"),
                      "label": _FIT.OFFSET_LABEL}
    ranges: Dict[str, Any] = {}
    points: Dict[str, Any] = {}
    two: Dict[str, Any] = {}
    for n, which, p in _all_parts(parts):
        cm = p.capture.meta
        r = ranges.setdefault(n, {})
        r["range" if not which else which] = int(p.capture.input_range)
        if not which:
            r["sequence"] = list(cm.get("ranges") or [])
            plan = cm.get("plan") or {}
            points[n] = {"frames": int(len(p.capture.left)), "captureRate": int(p.capture.fs),
                         "readingS": plan.get("readingS", plan.get("seconds")),
                         "periods": int(p.grid.periods) if p.grid is not None else None,
                         "periodFrames": int(p.grid.period) if p.grid is not None else None,
                         "gridFs": int(p.grid.fs) if p.grid is not None else None,
                         "averages": int(p.grid.periods) if p.grid is not None and p.grid.periods else None,
                         "split": p.split.method if p.split is not None else None,
                         **_remainder_points(p)}
            if cm.get("twoRanges") is not None:
                two[n] = _plain(cm["twoRanges"])
    rec["ranges"] = ranges
    rec["points"] = points
    rec["twoRanges"] = two
    rec["paths"] = {}
    # the DAC's typed answers, each only where the run's own settings hold it: a run kept before an answer was asked,
    # analysed again, is given what it kept (0.31.0: all five were given, "Not asked" or "— (not given)" for answers it
    # never had); a run of an earlier version keeps its one field of 0.25.0's three alone
    own = s.get("dac") or {}
    answers = {"shownRate": lambda: dac.get("shownRate") or "", "shownFormat": lambda: dac.get("shownFormat") or "Not asked",
               "volume": lambda: dac.get("volume") or "", "fullScaleV": lambda: _num(dac.get("fullScaleV")) or None,
               "shows": lambda: dac.get("shows") or "",
               **{k: (lambda k=k: dac.get(k) or "") for k in ("shownFilter", "shownMode", "shownFirmware")}}
    rec["answers"] = {k: f() for k, f in answers.items() if k in own}
    route = str(rec["route"] or "")
    # [design 11.1]: the system that played, kept with the capture; a capture from before it was kept: this host's
    # (said as assumed)
    rec["playback"] = {"system": meta.get("system") or _system_words(), "device": rec["device"]["name"],
                       "transport": device.get("transport") or (rb or {}).get("transport"),
                       "soleUse": (rb or {}).get("soleUse") if rb else None,
                       "player": (dac.get("player") or "as the user names it: not named")
                       if route.lower().startswith("test files") else None}
    from dac import pathcheck as _PCK
    if _PCK.converting(dac):
        # what the person states of their player: it converts the files, so every reading is of the player and the DAC
        rec["playback"]["conversion"] = dac["conversion"]
        notes.append(CONVERTED_RUN_WORDS)
    pt = meta.get("playedTo") if isinstance(meta.get("playedTo"), dict) else None
    if pt:
        # [design 4.3, 4.2]: the files played by the program itself to a device of the computer's, with sole use: the
        # device, and each rate and format set and read back before the files at it played (a run without the key
        # was played otherwise, and its record reads as it did)
        rbs = [x for x in (pt.get("readbacks") or []) if isinstance(x, dict)]
        rec["playback"]["playedTo"] = str((pt.get("device") or {}).get("name") or "not named")
        rec["playback"]["transport"] = (pt.get("device") or {}).get("transport") or rec["playback"]["transport"]
        rec["playback"]["soleUse"] = all(bool((x.get("readback") or {}).get("soleUse")) for x in rbs) if rbs else None
        rec["playback"]["readBack"] = "; ".join(_played_words(x) for x in rbs) or None
        if pt.get("overloadsCounted") is False and rec["playback"]["readBack"]:
            rec["playback"]["readBack"] += "; overloads not counted (the system did not let the program listen)"
    rec["dacSettings"] = {"shows": dac.get("shows") or "", "output": dac.get("output"), "control": dac.get("control"),
                          "volume": dac.get("volume") or ""}
    rec["power"] = {"supply": dac.get("supply") or "", "mainsV": _num(dac.get("mainsV")) or None,
                    "computer": dac.get("computer") or "Not stated", "mainsHz": _mains_hz(s)}
    rec.update(_conditions(dac, meta))
    rec["clock"] = {k: clock.get(k) for k in ("ppm", "driftPpmPerS", "sigmaNs", "leakageDbc", "fromPart", "label")}
    rec["departures"] = {}
    rec["sentence"] = sentence
    rec["status"] = _plain(meta.get("status"))
    rec["readback"] = _plain(rb)
    if rb and rb.get("width"):
        rec["pathBits"] = int(rb["width"])
    rec["l1Dbfs"] = l1
    rec["l2V"] = l2
    if meta.get("l2VByChannel"):
        rec["l2VByChannel"] = _plain(meta["l2VByChannel"])
    if meta.get("l2BasisRange"):
        # [design 7.2 item 7]: the range whose basis the device check's L2 is on (aes17.l2_on_range reads it here)
        rec["l2BasisRange"] = _plain(meta["l2BasisRange"])
    if l2 is not None or meta.get("l2VByChannel"):
        # the last device check's levels: what path.level compares this run's full-scale output with [design 6.2], and
        # its gain at a linear drive, which shows a gain change before a limit in the path where L2 at L1 does not
        # [design 6.2, 9.1] (the record's own gainDbVfs is this run's once aes17.max_levels has run)
        rec["dacLevels"] = {"l1Dbfs": l1, "l2V": l2, "l2VByChannel": _plain(meta.get("l2VByChannel")),
                            "gainDbVfs": _num(meta.get("gainDbVfs")),
                            "gainDbVfsByChannel": _plain(meta.get("gainDbVfsByChannel")),
                            # the input ranges those levels are on, where the check saved them [design 7.2 item 7]
                            **{k: _plain(meta[k]) for k in ("l2BasisRange",) + GAIN_READ_KEYS if meta.get(k) is not None}}
        rec["earlierL2V"] = _plain(meta.get("l2VByChannel")) or l2
    # [design 9.1]: the gain the last device check measured, when the run carries it (full scale in volts for the views)
    gain = _num(meta.get("gainDbVfs"))
    if gain is not None:
        rec["gainDbVfs"] = gain
    if isinstance(meta.get("gainDbVfsByChannel"), dict):
        by = {str(c): _num(v) for c, v in meta["gainDbVfsByChannel"].items() if _num(v) is not None}
        if by:
            rec["gainDbVfsByChannel"] = by
    if gain is not None or rec.get("gainDbVfsByChannel"):
        rec.update({k: _plain(meta[k]) for k in GAIN_READ_KEYS if meta.get(k) is not None})
    if meta.get("levelsLost") and (l1 is not None or l2 is not None or gain is not None):
        rec["earlierLevelsLost"] = True
        notes.append(LEVELS_LOST_WORDS)
    if meta.get("header") is not None:
        # [design 11.1]: the files' layout, not where on this computer the folder was (a path names the person)
        hdr = _plain(meta["header"])
        rec["header"] = {k: v for k, v in hdr.items() if k != "folder"} if isinstance(hdr, dict) else hdr
    if isinstance(meta.get("plays"), dict):
        # [design 4.3]: the test-file route's plays (how many, the parts played again, those left out), and each part
        # left out with every play's timings and words
        rec["plays"] = _plain(meta["plays"])
    if meta.get("leftOut"):
        rec["leftOut"] = _plain(meta["leftOut"])
    if meta.get("notInSet"):
        # (0.50.0) the parts a set of test files written earlier did not hold, so the run played without them
        rec["notInSet"] = _plain(meta["notInSet"])
    if meta.get("olderFiles"):
        # (0.52.0) the parts a set written for the player with other settings could have been played from, and what
        # each capture showed (app.dacsource._FileListener.older_played)
        rec["olderFiles"] = _plain(meta["olderFiles"])
    if _num(meta.get("settleS")) is not None:
        # the test-file route's wait for the input to settle, where it acted: a run without it waited for nothing,
        # whatever its settings held (app.settings.not_used_by)
        rec["settleS"] = _num(meta["settleS"])
    rec["notes"] = notes
    return rec


# where the DAC check read its gain (aes17.max_levels' record): the part, its level and input range, and the range whose
# basis the gain is on; carried with it from the check's record to every later run's
GAIN_READ_KEYS = (_A17.GAIN_SOURCE_RECORD, _A17.GAIN_BASIS_RECORD)

# a departure of a reading withdrawn (aes17.withdrawn_departures), where no reading that stands departs by it
WITHDRAWN_PLAYED = "The signal played for a reading that is shown as a dash departs from AES17: {what}."

_CLAUSE = re.compile(r"^(AES17\s+[0-9][0-9.]*[a-z]?|SB\s+[A-Z0-9.]+|[0-9]+\.[0-9.]+)\s*:")


def _two_ranges_answers(record: Dict[str, Any], results: Sequence[_M.Result], parts: Dict[str, _M.Part]) -> None:
    """[design 7.2 items 2 to 4]: the run's record of the two ranges (its figures, dac.run._two_ranges) takes its
    verdicts from the two-ranges check, by part and channel: each harmonic's limitedByAnalyzer (True, False, None where
    no loopback figure applies at its level, "not judged" where the check did not judge it: not seen over its noise,
    or out of its band) and the channel's moved. One computation, the check's, with its own noise: the record can never
    say one thing beside the check saying another. Where the check did not run, the record carries no verdict."""
    from dac import names as _NM
    two = record.get("twoRanges")
    if not isinstance(two, dict) or not two:
        return
    answers: Dict[str, Dict[str, Any]] = {}
    for res in results:
        if res.procedure != "checks.k2_ranges":
            continue
        for c in res.checks:
            n = _NM.code_in(c.name, parts)
            if n is not None and isinstance(c.figures, dict):
                answers[n] = c.figures
    limited = set()
    for n, e in two.items():
        figs = answers.get(n)
        for ch, row in ((e or {}).get("channels") or {}).items():
            frow = ((figs or {}).get("channels") or {}).get(ch) if figs is not None else None
            if not isinstance(row, dict) or frow is None:
                continue
            if frow.get("moved") is not None:
                row["moved"] = _plain(frow["moved"])
            for h, hrow in (row.get("harmonics") or {}).items():
                fe = (frow.get("harmonics") or {}).get(str(h))
                hrow["limitedByAnalyzer"] = fe.get("limitedByAnalyzer", "not judged") if fe else "not judged"
                if fe and fe.get("difference") is not None:
                    hrow["difference"] = _plain(fe["difference"])     # the figure the verdict was made with
                if hrow["limitedByAnalyzer"] is True:
                    limited.add((n, ch, str(h)))
    if limited:
        _no_range_where_limited(results, parts, limited)


def _no_range_where_limited(results: Sequence[_M.Result], parts: Dict[str, _M.Part], limited: set) -> None:
    """[design 7.2 item 4, 11.2]: a harmonic the two-ranges check marks limited by the analyzer, for a part and
    channel, is given no range beside it (THD+N's harmonic, the analyzer's own check's): the analyzer's own there was
    shown to differ from the loopback figure the range would be worked from. Its sentence loses the range with it, and
    the analyzer's own check's evidence says the same; its standing word is unchanged."""
    from dac import names as _NM
    from dac import standing as _S
    for res in results:
        for i, r in enumerate(res.readings):
            if r.vector_range is None:
                continue
            code = r.key.split(":")[0]
            order = code[1:] if code.startswith("h") else code[3:] if code.startswith("k1H") else None
            part = (r.stimulus or {}).get("part") or _NM.code_in(r.key, parts)
            if order is None or (part, r.channel, order) not in limited:
                continue
            text = r.standing.text.replace(_S.range_clause(*r.vector_range), "")
            res.readings[i] = r = dataclasses.replace(r, vector_range=None,
                                                      standing=dataclasses.replace(r.standing, text=text))
            for c in res.checks:
                said = c.figures.get("standingWords") if isinstance(c.figures, dict) else None
                if isinstance(said, dict) and f"{r.key}|{r.channel}" in said:
                    said[f"{r.key}|{r.channel}"] = _S.standing_words(r.to_json())
                    if c.evidence is not None:
                        fam = c.evidence.get("family")
                        c.evidence["rows"] = _NM.rows(fam, c.figures)


def _departures(results: Sequence[_M.Result]) -> Dict[str, List[str]]:
    """The departures from the standard gathered from every reading, by clause [design 11.1; design 0, rule 3]."""
    out: Dict[str, List[str]] = {}
    for res in results:
        for r in res.readings:
            for d in r.departures:
                m = _CLAUSE.match(d)
                clause = m.group(1).strip() if m else "other"
                lst = out.setdefault(clause, [])
                if d not in lst:
                    lst.append(d)
    return out


# ---------------------------------------------------------------------------------------------------------------------
# The generic result
# ---------------------------------------------------------------------------------------------------------------------

_WORD_LEVEL = {"confirmed": "ok", "not shown": "warn", "cannot tell": "warn", "failed": "bad"}


def _headline(meas: str, results: Sequence[_M.Result]) -> List[str]:
    keys = [k for k in HEADLINES.get(meas.split("/")[0], []) if any(r.reading(k) for r in results)]
    if keys:
        return keys
    for res in results:
        if res.procedure.startswith(_UNGATED_FAMILIES) or res.procedure == REPEAT_PROCEDURE:
            continue
        for r in res.readings:
            if not r.is_dash:
                return [r.key]
    return []


def _find(results: Sequence[_M.Result], key: str, ch: str = "") -> Optional[_M.Reading]:
    for res in results:
        r = res.reading(key, ch)
        if r is not None:
            return r
    return None


_AGAIN = "Again"          # [design 7.2 item 3]: a figure read again on the first range, keyed as the figure with
                          # this added


def _repeat_readings(results: Sequence[_M.Result], key: str) -> Dict[str, List[_M.Reading]]:
    """The several readings of one figure in this run, by channel: the figure and the same read again
    [design 7.2 item 3], as numbers only (a dash or a bound is no reading of the figure's spread)."""
    by: Dict[str, List[_M.Reading]] = {}
    for res in results:
        if res.procedure == REPEAT_PROCEDURE:
            continue
        for r in res.readings:
            if r.key in (key, key + _AGAIN) and not r.is_dash and r.bound is None:
                by.setdefault(r.channel, []).append(r)
    return by


def _repeat_input(results: Sequence[_M.Result], headline: Sequence[str]) -> Optional[Dict[str, Any]]:
    """record["repeat"] for [design 10.2 X23]: the first headline figure read more than once on a channel, else None
    (X23 then reads parts rep:<n>, or says it was not measured)."""
    for k in headline:
        by = _repeat_readings(results, k)
        if any(len(v) > 1 for v in by.values()):
            first = next(r for v in by.values() for r in v)
            # the figure's name for X23's readings, which claim nothing of the standard themselves
            return {"key": k, "label": _A17.labelled(first.label, ""), "unit": first.unit,
                    "readings": [{"value": float(r.value), "channel": r.channel} for v in by.values() for r in v]}
    return None


def _time_or_words(r: _M.Reading) -> str:
    """A headline reading as the summary prints it (dac.meas.aes17.reading_words); a time in ns in the unit that reads
    best, its bound before it and rounded outward, as the report's cell prints it (app.dacviews._time_words: 0.0214 ns
    as 21.4 ps)."""
    if r.is_dash or str(r.unit or "") != "ns" or _A17.reading_word(r) is not None:
        return _A17.reading_words(r)
    from app import dacviews as _V
    b = r.bound if r.bound in ("<", ">") else None
    return (f"{b} " if b else "") + _V._time_words(float(r.value), toward=_W.TOWARD[b] if b else None)


def _repeat_beside(results: Sequence[_M.Result], headline: Sequence[str]) -> Dict[str, Dict[str, Dict[str, Any]]]:
    """[design 11.2]: the spread beside each headline figure, by channel, as X23 states it (highest less lowest) with
    how many readings it is over; a dash with its reason where the run read the figure once."""
    out: Dict[str, Dict[str, Dict[str, Any]]] = {}
    for k in headline:
        by = _repeat_readings(results, k)
        for ch, rs in by.items():
            vals = [float(r.value) for r in rs]
            unit = rs[0].unit
            if len(vals) > 1:
                spread = float(max(vals) - min(vals))
                if unit == "ns":
                    from app import dacviews as _V
                    fig = _V._time_words(spread)
                else:
                    fig = _W.num(spread, unit)
                words = _W.minus(f"{fig} between {len(vals)} readings (highest less lowest)")
            else:
                spread = None
                words = _W.dash("read once in this run: no spread to show")
            out.setdefault(k, {})[ch or "both"] = {"spread": spread, "readings": len(vals), "unit": unit,
                                                   "words": words}
    return out


def _summary(results: Sequence[_M.Result], headline: Sequence[str], sentence: str,
             repeat: Optional[Dict[str, Dict[str, Dict[str, Any]]]] = None, paths_words: str = "") -> str:
    first = None
    for k in headline:
        first = _find(results, k, "L") or _find(results, k)
        if first is not None:
            break
    bits = []
    if first is not None:
        # [design 0, rule 3]: the label worded with the reading's own claim and no other (one function for every view)
        label = _A17.claimed_label(first)
        txt = f"{label}: {_time_or_words(first)}" + (f" ({first.channel})" if first.channel else "")
        if first.standing is not None and not first.is_dash:
            # [design 11.2; design errata E20]: an interval is printed as its two ends rounded outward, as the
            # report prints it, never the bare word
            from app import dacviews as _V
            shown = (first.interval or first.vector_range) and not first.bound
            txt += f", {(_V._standing_words(first.to_json()) if shown else None) or first.standing.word}"
        bits.append(txt + ".")
        spread = ((repeat or {}).get(first.key) or {}).get(first.channel or "both") or {}
        if spread.get("spread") is not None:
            bits.append(f"Repeatability: {spread['words']}.")
    else:
        bits.append("No reading.")
    if sentence:
        bits.append(sentence)
    if paths_words:
        bits.append(paths_words)
    return _W.minus(" ".join(bits))


def _paths_words(paths: Sequence[_M.Check]) -> str:
    """What this run's own path checks found ([design 6.4]'s sentence names what can be checked; this says what
    was) in the four words of [design 6]: the confirmed ones, then the others by their word."""
    if not paths:
        return "This run checked no part of the path."
    by: "collections.OrderedDict[str, List[str]]" = collections.OrderedDict()
    found: Dict[Tuple[str, str], Optional[str]] = {}
    from dac import names as _NM0
    for c in paths:
        # the verdict word its checks table gives it (its reason's label: "not checked", "inconclusive")
        d = _NM0.describe(_NM0.family(c.name)[0], c.word, getattr(c, "reason", None))
        word = c.word if c.word in ("confirmed", "failed") else (_NM0.describe_unreasoned(c.word) if d["label"] == "unrecorded" else d)["word"]
        lst = by.setdefault(word, [])
        if c.name not in lst:
            lst.append(c.name)
        # (a check named for the fault it looks for: what it found with it, "none found" where it passed, else its
        # reason's short words; dac.names.FAULT_NAMED)
        fam = _NM0.family(c.name)[0]
        if fam in _NM0.FAULT_NAMED and c.word in ("confirmed", "failed"):
            # (by the check and its word, never its name alone: one confirmed and one failed say each their own)
            found.setdefault((c.name, word), _NM0.none_found(fam) if c.word == "confirmed" else _NM0.finding_failed(fam, d.get("cell"), word))
    from dac import names as _NM
    bits = []
    for word in ["confirmed", "failed"] + [w for w in by if w not in ("confirmed", "failed")]:
        if by.get(word):
            # each by the name the page gives it ("Stream continuity", never "continuity")
            names = [_NM.family(n)[1] + (f" ({found[(n, word)]})" if found.get((n, word)) else "") +
                     (RATE_CONFIRMED_NOTE if word == "confirmed" and n == "rate" else "") for n in by[word]]
            bits.append(f"{word}: {', '.join(names)}")
    return "In this run, " + "; ".join(bits) + "."


# [design 6.2, "Rate"]: a confirmed rate check shows where the tone's image falls, not the converter's own rate
# (samples repeated into a converter at a multiple of the rate leave the same image); the short summary says so too
RATE_CONFIRMED_WORDS = "rate (by where its image falls, which does not show the converter's own rate)"
RATE_CONFIRMED_NOTE = " (by where its image falls, which does not show the converter's own rate)"


def _channels(results: Sequence[_M.Result], headline: Sequence[str],
              bounds: Optional[Dict[str, Dict[str, str]]] = None) -> Dict[str, Dict[str, Optional[float]]]:
    """The headline figures as numbers by channel (the program's common shape [design 12.4]). A "<" or ">" bound is a
    number here, so its sign goes into `bounds` (res.dac.channelBounds); the window reads its words from
    res.dac.results."""
    out: Dict[str, Dict[str, Optional[float]]] = {"L": {}, "R": {}}
    for k in headline:
        for ch in ("L", "R"):
            r = None
            for res in results:
                r = res.reading(k, ch)
                if r is None:
                    rr = res.reading(k)
                    r = rr if rr is not None and rr.channel == "" else None
                if r is not None:
                    break
            if r is not None:
                out[ch][k] = None if r.is_dash else float(r.value)
                if bounds is not None and not r.is_dash and r.bound:
                    bounds.setdefault(ch, {})[k] = r.bound
    return out


def _axis(series: Sequence[_M.Series], which: str, view: str = "") -> Dict[str, Any]:
    unit = next((getattr(s, which + "_unit") for s in series if getattr(s, which + "_unit")), "")
    words = _VIEW_AXIS_WORDS.get((view, unit)) or _AXIS_WORDS.get(unit, unit or "")
    out = {"label": words, "unit": unit, "log": bool(which == "x" and any(s.log_x for s in series))}
    if which == "x" and out["log"] and view in _MIRROR:
        out["mirror"] = _MIRROR[view]
    return out


def _axis_phrase(a: Dict[str, Any]) -> str:
    lab, unit = str(a.get("label") or ""), str(a.get("unit") or "")
    return f"{lab} ({unit})" if lab and unit and lab != unit else lab or unit


def _views(results: Sequence[_M.Result], extra: Sequence[_M.Series],
           bounds: Optional[Dict[int, List[Optional[str]]]] = None,
           named: Optional[Dict[int, str]] = None) -> Dict[str, Any]:
    """The graph's views. One view holds one quantity against one other: series of a view whose units differ from its
    first series' (a ratio beside a level in dBV, x re L1 beside x re L2, a density beside its running total) are
    put in a view of their own, named after the view and the units, so no axis or cursor reads one series in
    another's unit or reference [AES17 6.3.4; design errata E1]. A series carries "bounds" (each point's "<", ">"
    or None) where _finish_series found a bound among its points. named: filled with the view each series lies in, by
    the series' id, for the procedures' own JSON (_result_json). The program's own layout."""
    by: "collections.OrderedDict[str, List[_M.Series]]" = collections.OrderedDict()
    base_of: Dict[str, str] = {}
    groups: Dict[str, List[Tuple[Tuple[str, str], str]]] = {}

    def put(sr: _M.Series) -> None:
        base = sr.view or "spectrum"
        units = (str(sr.x_unit or ""), str(sr.y_unit or ""))
        have = groups.setdefault(base, [])
        name = next((n for u, n in have if u == units), None)
        if name is None:
            name = base if not have else f"{base}-" + (re.sub(r"[^a-z0-9]+", "-", " ".join(units).lower())
                                                       .strip("-") or str(len(have) + 1))
            have.append((units, name))
            base_of[name] = base
        by.setdefault(name, []).append(sr)

    for res in results:
        for sr in res.series:
            put(sr)
    for sr in extra:
        put(sr)
    out: Dict[str, Any] = {}
    for v, ss in by.items():
        base = base_of[v]
        x, y = _axis(ss, "x", base), _axis(ss, "y", base)
        title = VIEW_TITLES.get(base, base.capitalize())
        if v != base:
            title = f"{title}: {_axis_phrase(y)} against {_axis_phrase(x)[:1].lower()}{_axis_phrase(x)[1:]}"
        series = []
        for sr in ss:
            d = _plain(sr.to_json())
            d["view"] = v          # a series moved to a view of its own names it
            if named is not None:
                named[id(sr)] = v
            b = (bounds or {}).get(id(sr))
            if b is not None:
                d["bounds"] = list(b)
            series.append(d)
        out[v] = {"title": title, "x": x, "y": y, "series": series}
    return out


POINT_HZ_TOL = 0.05     # a key's frequency names a point within this share of it (the tone moved by the clock and the
                        # signal library's rounding is far less) [AES17 5.1.4 allows 0.05 %]: the program's own


def _point_reading(s: _M.Series, x: Any, y: float, readings: Sequence[_M.Reading]) -> Optional[int]:
    """The index of the reading a series' point (x, y) is, or None: a reading on the series' channel and in its y unit
    with that very value, its key's frequency, where it has one and the series is against Hz, at the point's x (one
    whose key names that frequency is taken before one whose key names none). The program's own association."""
    loose = None
    for j, r in enumerate(readings):
        if r.is_dash or r.value is None or float(r.value) != y:
            continue
        if (s.channel and r.channel != s.channel) or str(r.unit or "") != str(s.y_unit or ""):
            continue
        m = _FAMILY_HZ.match(r.key)
        f = float(m.group(1)) if m else None
        if f is not None and f >= 20.0 and s.x_unit == "Hz":
            if _num(x) is not None and abs(float(x) - f) <= POINT_HZ_TOL * f:
                return j
            continue
        if loose is None:
            loose = j
    return loose


def _finish_series(res: _M.Result, before: Sequence[_M.Reading], bounds: Dict[int, List[Optional[str]]]) -> None:
    """[design 8.4; AES17 6.3.2]: each point of the result's graphs that is one of its readings is set from that reading
    as the gate left it: a dash is a gap, a bound keeps its sign (bounds, by the series' id, for _views and the
    procedure's JSON). before: the readings as the procedure gave them, one for one with res.readings. A series that
    names each point's reading where it was built (dac.meas.aes17.linked: reading_keys) is set by those keys alone;
    one that does not is matched by value (_point_reading), and only where it is a measured trace: a reference, a limit
    or what was sent is no reading. A point that is no reading is left as drawn."""
    after = res.readings
    if len(after) != len(before):
        return
    at: Dict[Tuple[str, str], int] = {}
    for j, r in enumerate(before):
        at.setdefault((r.key, r.channel), j)
    for s in res.series:
        keys = getattr(s, "reading_keys", None)
        if keys is None and str(s.role or "measured") != "measured":
            continue
        ys: List[Optional[float]] = list(s.y)
        signs: List[Optional[str]] = [None] * len(ys)
        for i, (x, y) in enumerate(zip(s.x, ys)):
            yv = _num(y)
            if yv is None or not math.isfinite(yv):
                continue
            if keys is not None:
                j = at.get((str(keys[i]), str(s.channel or ""))) if i < len(keys) and keys[i] else None
            else:
                j = _point_reading(s, x, yv, before)
            if j is None:
                continue
            a = after[j]
            if a.is_dash:
                ys[i] = None
            else:
                ys[i] = float(a.value)
                signs[i] = a.bound
        s.y = ys
        if any(signs):
            bounds[id(s)] = signs


def _result_json(res: _M.Result, bounds: Dict[int, List[Optional[str]]],
                 named: Optional[Dict[int, str]] = None) -> Dict[str, Any]:
    """A procedure's result as JSON, each series with the "bounds" _finish_series found for its points, as the views
    carry them, so what is read from the procedures (the graph's CSV without views) keeps each point's sign; and under
    the name of the view it lies in there (named, _views), so a series put in a view of its own has one name."""
    d = _plain(res.to_json())
    for sd, sr in zip(d.get("series") or [], res.series):
        b = bounds.get(id(sr))
        if b is not None:
            sd["bounds"] = list(b)
        sd["view"] = (named or {}).get(id(sr), sd.get("view"))
    return d


def _checks(results: Sequence[_M.Result], gated: Dict[str, int], gate_reason: Optional[str],
            pre: Sequence[Dict[str, str]], not_built: Sequence[str]) -> List[Dict[str, str]]:
    from dac import names as _NM
    out: List[Dict[str, str]] = list(pre)
    for res in results:
        for c in res.checks:
            name = c.name[:1].upper() + c.name[1:]
            read = _NM.ranges_outcome(c.to_json())
            if read:
                # (the two-ranges check its evidence reads as quiet, or as confirmed: never a reservation of the run's)
                out.append({"level": "ok", "outcome": read, "text": _W.minus(f"{name} {c.word}: {c.detail}"), "reason": c.reason})
                continue
            # (given and not judged, the player converting the files as stated: no reservation of the run's)
            out.append({"level": "ok" if c.reason in _NM.NOT_JUDGED else _WORD_LEVEL.get(c.word, "warn"), "text": _W.minus(f"{name} {c.word}: {c.detail}"),
                        **({"reason": c.reason} if c.reason else {})})
    for res in results:
        for r in res.readings:
            st = r.standing
            if st is not None and not r.is_dash and st.word in ("limited by the analyzer", "limited by the test signal"):
                ch = f" ({r.channel})" if r.channel else ""
                # one reading's standing, said as the run's warning: its reading and channel kept beside the words, so
                # the window lists such readings as one table rather than a row of words each
                out.append({"level": "warn", "id": "reading.limited", "reason": "analyzer-limited" if st.word == "limited by the analyzer"
                            else "signal-limited", "reading": r.key, "channel": r.channel, "procedure": res.procedure,
                            "text": _W.minus(f"{_A17.claimed_label(r)}{ch} is {st.word}: {_A17.reading_words(r)}.")})
        if res.record.get("mainsWords"):
            # (0.50.0) Three-tone: a product read alone on a mains multiple is read, counted and marked, as on an analogue
            # run, with the run's warning
            out.append({"level": "warn", "id": "three.mains", "reason": "product-on-mains", "procedure": res.procedure,
                        "affects": ["threeImd", "threeD2", "threeD3", "threeBeat"], "text": _W.minus(str(res.record["mainsWords"]))})
        if res.record.get("muteSuspected"):
            by = res.record.get("muteSuspectedBy") or {}
            chs = [k for k, v in by.items() if v] if isinstance(by, dict) else []
            # [design 10.1, the row for 6.4.2]: what all-zero codes were compared with, as each channel's own check
            # says it (the noise under the -60 dB tone less the stimulus's dither, or exactly silent)
            said = []
            for ch in chs:
                r = res.reading("zeroCodesBetter", ch)
                words = (r.reason if r.is_dash else (r.notes[0] if r.notes else "")) if r is not None else ""
                words = re.sub(r"^mute suspected:\s*", "", str(words or ""))
                if words:
                    said.append(f"{words} ({ch})")
            detail = "; ".join(said) or (
                "they read quieter than the noise under the −60 dB tone, the stimulus's own dither taken out"
                + (f" ({', '.join(chs)})" if chs else ""))
            out.append({"level": "warn", "id": "dac.mute", "reason": "mute-suspected", "text": _W.minus("The DAC may mute on all-zero codes (mute suspected, "
                                                          f"6.4.2): {detail}.")})
    if gated:
        n = sum(gated.values())
        out.append({"level": "warn", "id": "clock.gate", "reason": "gated", "text": _W.minus(f"{n} reading{'s' if n != 1 else ''} shown as a dash by the "
                                                      f"clock's gate (8.4): {gate_reason}.")})
    if not_built:
        out.append({"level": "warn", "id": "not.built", "reason": "not-built", "text": "Not built yet, shown as dashes: " + ", ".join(not_built) + "."})
    return out


def _clock_block(rep: Any, part: Optional[_M.Part], tone_hz: Optional[float], excess_max_s: float,
                 margin_db: float) -> Dict[str, Any]:
    if part is None or part.grid is None:
        return {"ppm": None, "driftPpmPerS": None, "sigmaNs": None, "leakageDbc": None, "gate": None,
                "fromPart": None, "label": _FIT.OFFSET_LABEL, "captureRate": None,
                "note": "No part carried a tone strong enough to time the DAC's clock."}
    fit = part.grid.fit
    # [design 8.4]: fit.ppm is the DAC's rate against the analyzer's (a1 is the DAC's time over the capture's), and
    # "offsetPpm" keeps that direction, as every saved record holds it; the capture against the DAC is the reciprocal
    capture_ppm = (1.0 / float(fit.a[1]) - 1.0) * 1e6
    out: Dict[str, Any] = {"ppm": float(fit.ppm), "driftPpmPerS": float(fit.drift_ppm_per_s),
                           "fitSource": fit.source, "fromPart": part.name, "toneHz": tone_hz,
                           "label": _FIT.OFFSET_LABEL,
                           "captureRate": {"nominalHz": int(fit.fs_capture), "ratioToDac": float(fit.a[1]),
                                           "offsetPpm": float(fit.ppm),
                                           "words": _W.minus(f"The capture rate against the DAC's clock: "
                                                             f"{_W.num(capture_ppm, 'ppm', n=4, signed=True)} "
                                                             f"({_FIT.OFFSET_LABEL}).")}}
    if rep is not None:
        g = _B.gate(rep.sigma_s, rep.predicted_s, rep.blocks, float(rep.freq_hz or tone_hz or _T.PILOT_HZ),
                    excess_max_s=excess_max_s, margin_db=margin_db, dof=_dof(rep), kept=_kept(rep))
        out.update(sigmaNs=_num(rep.sigma_s * 1e9) if math.isfinite(rep.sigma_s) else None,
                   leakageDbc=_num(g.leakage_dbc), gate=_plain(g.to_json()), blocksWord=rep.word)
    else:
        out.update(sigmaNs=None, leakageDbc=None, gate=None)
    return out


def _clock_series(rep: Any, part: Optional[_M.Part]) -> List[_M.Series]:
    if rep is None or part is None or not len(rep.deviations_s):
        return []
    return [_M.Series(key="clockBlocks", label=f"Each block's timing against the fit ({part.name}, "
                                               f"{_B.CLOCK_LABEL})", view="clock",
                      x=[float(v) for v in np.asarray(rep.t_s, float)],
                      y=[_num(v * 1e9) for v in np.asarray(rep.deviations_s, float)],
                      x_unit="s", y_unit="ns", kind="points")]


# [design 4.3, 6.2]: the parts each path check reads, by name, beside the selection the check itself makes
# (dac.pathcheck), so that one the run left out (never heard) is named by the check that would have read it, and its
# "confirmed" holds for the records it read alone. path.continuity reads every part, and says so itself
def _f_at(level: str):
    return lambda n, rec: n.startswith("f:") and n.split(":")[-1] == level and n.count(":") == 2


def _level_reads(n: str, rec: Dict[str, Any]) -> bool:
    # path.level: the ladder (this run's L2, _levels_now), the full-scale parts ladder:0, t0 and the level sweep's lvl:0
    # (_proc_level), and the sweep's step at L1 (_l2_at_drive)
    if n.startswith("ladder:") or n in ("t0", "lvl:0"):
        return True
    l1 = rec.get("l1Dbfs")
    if n.startswith("lvl:") and isinstance(l1, (int, float)):
        try:
            return abs(float(n.split(":")[1]) - round(float(l1))) < 1e-9
        except ValueError:
            return False
    return False


_SWEEP_PART = re.compile(r"^sweep(-?\d+(?:\.\d+)?):(\d+(?:\.\d+)?)$")


def _sweep_at_l1(parts: Dict[str, _M.Part], l1: Optional[float]) -> Optional[str]:
    """The compression sweep's step (sweep<dB down>:<Hz>, [design 10.2 X25]) that is the 997 Hz reference at the device
    check's L1, whose output is held against that check's L2 [design 6.2, 9.1]; None where the sweep has none."""
    from dac import pathcheck as _PC
    for n in parts:
        m = _SWEEP_PART.match(n)
        if m and l1 is not None and abs(-float(m.group(1)) - l1) <= _PC.LEVEL_SAME_DRIVE_DB \
                and abs(float(m.group(2)) - _A17.REF_HZ) <= 1.0:
            return n
    return None


def _sweep_level(inp: _M.MeasInput) -> _M.Result:
    """path.level on that step of the sweep, given to it as "t0", the part thd's run has the same tone in; what it
    read is then named by the step's own part."""
    from dac import names as _NM
    n = _sweep_at_l1(inp.parts, inp.l1_dbfs)
    res = _MEAS.run("path.level", dataclasses.replace(inp, parts={"t0": inp.parts[n]} if n else {}))
    if n:
        stim = _NM.stimulus(n, inp.parts[n], inp.l1_dbfs)
        for r in res.readings:
            r.stimulus = stim if r.stimulus else None
        for c in res.checks:
            if isinstance(c.evidence, dict):
                c.evidence.update(part=n, stimulus=stim)
    return res


_PATH_PARTS = {
    # the rate-check tone and the 997 Hz reference it is read against (_proc_rate, _REFERENCE_PARTS)
    "path.rate": lambda n, rec: n in ("ratecheck", "t20", "t0", "t1", "t6", "left", "right"),
    "path.level": _level_reads,
    "path.toggle": lambda n, rec: n.startswith("toggle:") or n in ("zero", "zero:codes"),
    "path.sublsb": lambda n, rec: n == "sublsb",
    "path.dither": lambda n, rec: n in ("n1", "n", "sublsb") or n.startswith("lowbits:"),
    "path.channels": lambda n, rec: n in ("left", "right", "pcm:t0"),
    # the decoded DSD tones (_proc_dop: parts whose stream carries a tone), and PCM's full scale from pcm:t0; never the
    # silence pattern or digital zero
    "path.dop": lambda n, rec: n == "pcm:t0" or (n.startswith("dsd:") and n not in ("dsd:silence", "dsd:zero")),
    # the response at -20 dB alone (_proc_deemphasis)
    "path.deemphasis": _f_at("-20"),
}


def _lossy(parts: Dict[str, _M.Part]) -> List[Tuple[str, str]]:
    """(part, which) of every capture that may have lost frames as the analyzer recorded it (dac.run.lost_of)."""
    return [(n, which) for n, which, p in _all_parts(parts) if (getattr(p.capture, "meta", None) or {}).get("losses")]


# the checks on the measurement that hold a recording's own parts against each other, block by block or two ways, by the
# codes their names begin with, and the parts of those that name none
_WHOLE_CHECKS = {"ranges": (), "methods": (), "split": (), "averages": (), "clock": (), "known": ("known",),
                 "staircase": ("staircase",)}


# parts of _PATH_PARTS a check reads only as what it is held against, or not at all: whether it did, dac.pathcheck.held_against
# says (path.level: all of its parts)
_HELD_PARTS = {"path.rate": lambda n: n != "ratecheck", "path.level": lambda n: True, "path.toggle": lambda n: n in ("zero", "zero:codes"),
               "path.channels": lambda n: n == "pcm:t0", "path.dop": lambda n: n == "pcm:t0"}


def _lossy_checks(res: Any, name: str, inp: _M.MeasInput, lossy: Sequence[Tuple[str, str]], sweep: Optional[str] = None) -> None:
    """A check made of a recording that may have lost frames is given and not judged (dac.pathcheck.lost_check): every path
    check that judges the part or takes its full scale or its reference from it (dac.pathcheck.held_against), and the
    checks on the measurement that need its recording unbroken (_WHOLE_CHECKS); so is one held against the levels of a
    last DAC check made of such a recording (record "earlierLevelsLost"). One whose signals the run did not play says
    that, as in any run. A path check reads a part's own capture, never the ones one range up and read again; the DoP
    checks read those too, and say which records they looked at (dac.pathcheck.dop_looked_at). What the summary counts is
    counted again, and a harmonic of a two-ranges check not judged keeps no verdict of its own. sweep: the step of the
    compression sweep that path.level was given as its "t0" (_sweep_level).
    path.continuity takes its records one by one, and says so itself."""
    record, parts = inp.record, inp.parts
    from_last = bool(record.get("earlierLevelsLost"))
    if not (lossy or from_last) or name == "path.continuity" or not getattr(res, "checks", None):
        return
    from dac import names as _NM
    from dac import pathcheck as _PCK
    gone = list(dict.fromkeys(n for n, _ in lossy))
    own = {n for n, which in lossy if not which}
    path = "path.dop" if name == "dsd.s11_lock" else name        # (S11's lock is the DoP check's)
    reads, held = _PATH_PARTS.get(path), _HELD_PARTS.get(path, lambda n: False)
    against = _PCK.held_against(name, dataclasses.replace(inp, parts={"t0": parts[sweep]}) if sweep else inp)
    if sweep:
        against = tuple(sweep if n == "t0" else n for n in against)
    against = {n for n in against if n in own or (from_last and n == _PCK.LAST_CHECK)}

    def judges(pc: Any, n: str) -> bool:
        """Whether path check pc judges a capture of part n that may have lost frames."""
        looked = _PCK.dop_looked_at(pc.figures or {}) if path == "path.dop" else None
        if looked is not None:
            return any(m == n and _PCK.record_label(n, which) in looked for m, which in lossy)
        return (n in own or path == "path.dop") and reads(n, record) and not held(n)
    if from_last:
        gone = gone + [_PCK.LAST_CHECK]
    was, out = list(res.checks), []
    for pc in res.checks:
        if pc.word == "not shown" and _M.NOT_MEASURED in pc.detail:
            mine = []
        elif reads is not None:
            mine = [n for n in gone if n in against or judges(pc, n)]
        else:
            fam = _NM.family(pc.name)[0]
            at = _NM.code_in(pc.name, parts)
            mine = ([] if fam not in _WHOLE_CHECKS else [n for n in gone if n == at] if at is not None else
                    [n for n in gone if n.startswith(_WHOLE_CHECKS[fam] or ("\0",))])
        out.append(_PCK.lost_check(pc, mine) if mine else pc)
    res.checks = out
    if name == "checks.k2_ranges":
        _harmonics_not_judged(res, parts)
    if isinstance(res.record, dict) and isinstance(res.record.get("path"), dict):
        for pc in res.checks:
            if pc.name in res.record["path"]:
                res.record["path"][pc.name] = pc.to_json()
    if reads is not None and any(pc.reason == _PCK.LOST for pc in out):
        res.summary = "; ".join(f"{pc.name}: {pc.word}. {pc.detail}" for pc in res.checks) or res.summary
    elif reads is None:
        from dac.meas import checks as _CHK
        res.summary = _CHK.recounted(res, was)


def _harmonics_not_judged(res: Any, parts: Dict[str, _M.Part]) -> None:
    """[design 7.2 item 4]: whether the analyzer limits a harmonic, and whether the DAC moved, is the two-ranges check's
    verdict: none is left for a part whose check is not judged. The figures stand."""
    from dac import names as _NM
    from dac import pathcheck as _PCK
    for i, pc in enumerate(res.checks):
        if pc.reason != _PCK.LOST:
            continue
        n = _NM.code_in(pc.name, parts)
        figs = dict(pc.figures)
        figs["channels"] = {ch: {k: ({h: dict(x, limitedByAnalyzer="not judged") for h, x in v.items()} if k == "harmonics" else v)
                                 for k, v in row.items() if k != "moved"} if isinstance(row, dict) else row
                            for ch, row in (figs.get("channels") or {}).items()}
        res.checks[i] = pc = dataclasses.replace(pc, figures=figs)
        if isinstance(res.record.get("twoRanges"), dict) and pc.name in res.record["twoRanges"]:
            res.record["twoRanges"][pc.name] = figs
        for j, r in enumerate(res.readings):
            if r.key.startswith("k2Harmonic:") and r.key.split(":", 2)[2] == n:
                word = r.standing.word if r.standing is not None else None
                res.readings[j] = dataclasses.replace(
                    r, standing=None if word == "limited by the analyzer" else r.standing,
                    notes=tuple(x for x in r.notes if "7.2 item 4" not in x and "limits it is not shown" not in x))


def _left_out_paths(res: Any, name: str, record: Dict[str, Any]) -> None:
    """A path check whose parts the run left out (record "leftOut") names them and holds for the records it read
    alone (dac.pathcheck.left_out_check)."""
    reads = _PATH_PARTS.get(name)
    gone = [str(x.get("name")) for x in (record.get("leftOut") or []) if isinstance(x, dict)]
    if not reads or not gone or not getattr(res, "checks", None):
        return
    mine = [g for g in gone if reads(g, record)]
    if not mine:
        return
    from dac import pathcheck as _PCK
    res.checks = [_PCK.left_out_check(pc, mine) for pc in res.checks]
    if isinstance(res.record, dict) and isinstance(res.record.get("path"), dict):
        for pc in res.checks:
            if pc.name in res.record["path"]:
                res.record["path"][pc.name] = pc.to_json()
    res.summary = "; ".join(f"{pc.name}: {pc.word}. {pc.detail}" for pc in res.checks) or res.summary


def analyse(raw: Any, s: dict) -> dict:
    """A digital run's Raw (as app.dacsource writes it) analysed into the program's common result shape with the
    DAC's block added (see the module's docstring)."""
    meta = raw.meta or {}
    meas = str(raw.meas)
    dac = _dac_settings(s)
    mains = _mains_hz(s)
    fs = int(raw.fs)
    char_json = meta.get("characterisation")
    char_obj = None
    if char_json:
        from dac.capture import Characterisation
        char_obj = char_json if isinstance(char_json, Characterisation) else Characterisation.from_json(char_json)
        char_json = char_obj.to_json()
        # the figures of its own beside each harmonic, at the device as the readings are (dac.capture.own_figures)
        char_obj = char_obj.at_device(s)
    # the gain set before each input, which the readings were divided by (Signal path): the procedures put the analyzer's
    # own figures at the device through it, and judge nothing against them where the run did not save it
    path = dict(s.get("path") or {})
    char_key = _json_key([char_json, None if char_obj is None else char_obj.before_db])
    # a DAC runs on its own clock, never the analyzer's [design 8]: nothing in a Raw says otherwise
    single_clock = False
    notes: List[str] = []
    pre_checks: List[Dict[str, str]] = []
    route = str(meta.get("route") or dac.get("source") or "")
    # [design 4.3]: a part of the test-file route never heard is left out of the run, said in one line each; the rest
    # is read
    for gone in meta.get("leftOut") or []:
        if isinstance(gone, dict) and gone.get("words"):
            pre_checks.append({"level": "warn", "id": "part.left", "reason": "left-out", "part": gone.get("name"),
                               "text": _W.minus(str(gone["words"]))})
    # (0.52.0) test files played by hand that were written with other settings: a part found played from them stopped
    # the run before anything was saved (app.dacsource.older_found), so what reaches here is a part the capture can't
    # tell, said with its cause, its readings kept
    for x in meta.get("olderFiles") or []:
        if not isinstance(x, dict) or not x.get("words") or x.get("found") != "cannot tell":
            continue
        pre_checks.append({"level": "warn", "id": "part.olderFiles", "reason": "older-files", "part": x.get("name"),
                           "text": _W.minus(str(x["words"]))})

    # steps 1 to 4: every part rebuilt, analysed and checked block by block, the session's fit carried as the runner did
    parts: Dict[str, _M.Part] = {}
    reports: Dict[str, Any] = {}
    session: Optional[_M.ClockFit] = None
    session_of = ""                                         # the part that fit was made from
    for entry in meta.get("parts") or []:
        got = _analysed(raw, entry, session, single_clock, char_obj, char_key, notes, pre_checks, route, session_of)
        if got is None:
            continue
        part, rep = got
        parts[part.name] = part
        reports[part.name] = rep
        # [design 7.3]: a record that slipped or holds a glitch is timed by the break as much as by the clock, so its
        # fit is not carried to the parts after it; nor one with a line on another clock within the record's resolution
        # of a line that timed it [design 8.3]: the line found there could be the other clock's alone (dac.run's rule)
        # (nor one that may have lost frames as it was captured: a break there is the capture's)
        how = part.capture.meta.get("analysis") or {}
        if how.get("fit") == "own" and not part.capture.meta.get("losses") and not how.get("unresolvedHz") and part.grid is not None \
                and not _first_unsound(part):
            session, session_of = part.grid.fit, part.name

    # [design 8.4]: the session's clock verdict from its strongest tone; a part that is not a sine (a square) only
    # when no sine part was checked (the program's own rule)
    from dac import pathcheck as _PC0
    # [design 7.3]: a record whose stream broke scatters by the break, not the clock: a whole one gives the verdict
    # where there is one
    converts = _PC0.converting(dac)
    tones = _tones_of(parts) if converts else {}
    # a capture that may have lost frames shows no break of the stream's, whatever its blocks say, and gives no clock
    # verdict: its readings stand, and the run says what may be missing (app.lost)
    lossy = _lossy(parts)
    for n, w in lossy:
        if not w:
            reports[n] = None
    broken = [x for x in _broken(parts, tones) if x[:2] not in lossy]
    glitched = [x for x in _glitched(parts, tones) if x[:2] not in lossy]
    broken_first = {n for n, w, _ in broken + glitched if not w}
    # (0.50.0) a part added to a measurement's set after it was first built (app.dacsource.ADDED_PARTS: Three-tone)
    # never times the run: the choice, its offset-only fallback and so the gates are as they were without it, whatever
    # it holds; its own analysis uses the clock the run has
    from . import dacsource as _DS
    timing = {n: p for n, p in parts.items() if n not in _DS.ADDED_PARTS}
    sines = {n for n, p in timing.items() if reports.get(n) is not None and _PC0.timed_as_sine(p)}
    whole = {n for n in (sines or {n for n in reports if n in timing}) if reports.get(n) is not None
             and n not in broken_first and _strong_tone(parts[n]) is not None}
    best, best_amp, best_hz = None, -1.0, None
    for n, p in timing.items():
        if reports.get(n) is None or (sines and n not in sines) or (whole and n not in whole):
            continue
        t = _strong_tone(p)
        if t is None:
            continue
        amp = t[3]
        if p.split is not None:
            fits = [lf for lf in p.split.lines.get(t[1], []) if lf.line.role == "tone"
                    and abs(float(lf.line.freq) - t[0]) < 1e-6 * max(t[0], 1.0)]
            if fits:
                amp = float(fits[0].amp_v)
        if amp > best_amp:
            best, best_amp, best_hz = n, amp, t[0]
    rep0 = reports.get(best) if best is not None else None
    if best is None:
        # no tone was checked block by block: the offset still comes from the first part timed by its own lines
        best = next((n for n, p in timing.items() if p.grid is not None
                     and (p.capture.meta.get("analysis") or {}).get("fit") in ("own", "unity", "pilots")), None)
    excess_max_s = float(dac.get("gateExcessNs") or _T.GATE_EXCESS_MAX_S * 1e9) * 1e-9
    margin_db = float(dac.get("gateMarginDb") if dac.get("gateMarginDb") is not None else _T.GATE_MARGIN_DB)
    clock = _clock_block(rep0, parts.get(best) if best else None, best_hz, excess_max_s, margin_db)

    from dac import pathcheck as _PC
    try:
        sentence = _PC.sentence(route, converts)
    except ValueError:
        sentence = ""
    record = _base_record(raw, s, dac, parts, fs, clock, sentence, notes)

    l1 = _num(meta.get("l1Dbfs"))
    l2 = _num(meta.get("l2V"))
    if isinstance(meta.get("dsdRates"), dict) and meta["dsdRates"]:
        # [design 10.3 S10]: the project's earlier DSD runs' figures at other rates (the controller gathers them,
        # merge_rates)
        record["dsdRates"] = _plain(meta["dsdRates"])
    settings = {"dac": dac, meas.split("/")[0]: dict(s.get(meas.split("/")[0]) or {}), "mainsHz": mains, "path": path}
    inp = _M.MeasInput(parts=parts, settings=settings, analyzer=char_json, l1_dbfs=l1, l2_v=l2, record=record)

    # the run decides, not the setting as it stands now: a DSD part (or the run's format words) makes it a DSD run
    dsd = (any(p.spec.fmt == "dsd" for p in parts.values())
           or str(meta.get("format") or "").strip().upper().startswith("DSD"))
    pkey = f"{meas}/dsd" if dsd and f"{meas}/dsd" in PROCEDURES else meas
    names = PROCEDURES.get(pkey)
    if names is None:
        raise ValueError(f"no procedures for the measurement {meas!r}")
    results: List[_M.Result] = []
    not_built: List[str] = []
    gated: Dict[str, int] = {}
    gate_reason: Optional[str] = None
    played_off: List[str] = []             # what was played for the readings withdrawn departed from the standard by
    series_bounds: Dict[int, List[Optional[str]]] = {}
    f0 = float(best_hz or _T.PILOT_HZ)
    offset_tones = _offset_tones(parts)
    # [design 7.3; the F1 ruling]: a capture whose block check or pilots show a slip in the transport is said, and
    # every reading that depends on it is withheld (the measurements run again without it, and what changes is a
    # dash); one whose block check flagged a glitch is said, and the readings that hold it are kept and flagged, as it
    # may be the device's. The path checks read every capture on their own terms (path.level aside, which reads a
    # level from the captures as a measurement does), continuity each reading up and again as well
    sound = _sound(parts, broken) if broken else parts
    clean = _sound(sound, glitched) if glitched else sound
    broken_words = "; ".join(_capture_name(n, w) for n, w, _ in broken)
    withheld_why = f"withheld: a slip in the stream was found in the record of {broken_words} (7.3)"
    for n, which, text in broken:
        pre_checks.append({"level": "bad", "id": "stream.slip", "outcome": "failed", "reason": "slip", "affects": ["*"], "part": n, "text": _W.minus(
            f"A slip in the stream (7.3) was found in the record of {_capture_name(n, which)}: "
            f"{text.rstrip('.')}. The readings that depend on it are withheld.")})
    if broken:
        record["broken"] = [{"part": n, "capture": which or "first", "words": text, "flags": _flags_kept(parts, n, which, True)}
                            for n, which, text in broken]
    glitch_words = "; ".join(_capture_name(n, w) for n, w, _ in glitched)
    glitch_note = (f"holds the record of {glitch_words}, where the block check flagged a glitch with no slip in the "
                   f"stream (7.3): kept, as it may be the device's")
    if any((n, w) in tones for n, w, _ in glitched):
        glitch_note = (f"holds the record of {glitch_words}, where the block check flagged either a glitch or a converting "
                       f"player's own low-level tones (7.3): kept, because the check can't tell which")
    for n, which, text in glitched:
        if (n, which) in tones:
            pre_checks.append({"level": "warn", "id": "stream.glitch", "outcome": "cannot tell", "reason": "player-tones", "affects": ["*"], "part": n, "text": _W.minus(
                f"The block check (7.3) flagged the record of {_capture_name(n, which)}: {text.rstrip('.')}. "
                f"{tones[(n, which)]} The readings that use this record are kept and flagged.")})
            continue
        pre_checks.append({"level": "warn", "id": "stream.glitch", "outcome": "cannot tell", "reason": "glitch", "affects": ["*"], "part": n, "text": _W.minus(
            f"The block check (7.3) flagged the record of {_capture_name(n, which)}: {text.rstrip('.')}. No slip in "
            f"the stream shows there and a glitch may be the device's, so the readings that hold it are kept and "
            f"flagged.")})
    if glitched:
        record["glitches"] = [{"part": n, "capture": which or "first", "words": text, "flags": _flags_kept(parts, n, which, False)}
                              for n, which, text in glitched]

    def read(name: str, ps: Dict[str, _M.Part]) -> _M.Result:
        given = inp if ps is parts else dataclasses.replace(inp, parts=ps)
        return _sweep_level(given) if name == "path.level" and meas == "oob" else _MEAS.run(name, given)

    def not_whole(res: _M.Result, name: str, ps: Dict[str, _M.Part]) -> None:
        """The checks of what read(name, ps) gave, made of a recording that may have lost frames (_lossy_checks)."""
        _lossy_checks(res, name, inp if ps is parts else dataclasses.replace(inp, parts=ps), lossy,
                      _sweep_at_l1(ps, inp.l1_dbfs) if name == "path.level" and meas == "oob" else None)

    for name in names:
        if name == "path.level" and meas == "oob" and not _sweep_at_l1(parts, l1):
            continue                  # nothing of this run was played at the reference and L1: nothing to hold
        if name == REPEAT_PROCEDURE:
            # X23 reads the leading headline figure's several readings, gathered from what ran before it
            rep_in = _repeat_input(results, _headline(meas, results))
            if rep_in is not None:
                inp.record["repeat"] = rep_in
        try:
            # path.continuity takes each part's reading up and again as records of their own (dac.pathcheck._records)
            res = read(name, parts)
        except Exception as e:     # a procedure's own fault: shown as a dash with its words, the rest stands
            res = _M.Result(procedure=name, readings=[_M.dash(name.split(".")[-1], name, "",
                                                              f"the procedure failed: {type(e).__name__}: {e}")],
                            summary=f"{name}: the procedure failed.")
            pre_checks.append({"level": "bad", "id": "procedure.failed", "outcome": "failed", "reason": "procedure-failed", "affects": [name], "procedure": name,
                               "text": f"The procedure {name} failed: {type(e).__name__}: {e}."})
        _left_out_paths(res, name, record)
        not_whole(res, name, parts)
        as_run = list(res.readings)
        summary0 = res.summary
        if (broken or glitched) and (not name.startswith(_UNGATED_FAMILIES) or name in _WITHHELD_PATHS):
            if broken:
                try:
                    kept = read(name, sound)
                    not_whole(kept, name, sound)
                except Exception:      # noqa: BLE001  without the broken captures it could not run: none stands
                    kept = None
                res, _ = _withheld(res, kept, withheld_why)
                if name == "aes17.max_levels":
                    _levels_dashed(res, as_run, BROKEN_CAUSE)
            if glitched:
                try:
                    plain = read(name, clean)
                except Exception:      # noqa: BLE001  without those captures it could not run: every figure holds one
                    plain = None
                _flagged(res, plain, glitch_note)
        withheld = list(res.readings)
        if name == "aes17.max_levels":
            # [design 6.2, 8.4, 7.3]: the levels path.level holds against the earlier check, as a break in the stream
            # left them and before the clock's gate (the path checks' figures are exempt from it; only a break
            # withholds a level, the F1 ruling)
            pre_gate = {"l2": _plain(res.record.get("l2VByChannel")), "l1": res.record.get("l1Dbfs"),
                        "gain": {r.channel: float(r.value) for r in res.readings
                                 if r.key == "gainDbVfs" and not r.is_dash and r.channel},
                        "basis": _plain(res.record.get("l2BasisRange")), "gainBasis": res.record.get("gainBasisRange"),
                        "why": res.record.get("l2Why") or next((str(r.reason) for r in res.readings
                                                                if r.key == "l2V" and r.is_dash and r.channel), None)}
        # [design 0, rule 3]: every label the result carries says its reading's own claim, worded in the one place (a
        # procedure that leaves the claim to `named` alone, as DSD's table across rates does, gets it here)
        res.readings = [r if r.label == _A17.claimed_label(r) else dataclasses.replace(r, label=_A17.claimed_label(r))
                        for r in res.readings]
        refused = res.record.get("refused") if isinstance(res.record, dict) else None
        if isinstance(refused, dict) and refused.get("code") == "not_built":
            not_built.append(name)
        # the gate, reading by reading, and what is derived from a dashed reading with it
        before = list(res.readings)
        res.readings, k_gated, why = _gate_result(name, res.readings, rep0, f0, excess_max_s, margin_db,
                                                  record.get("testLevels"),
                                                  rates_now={int(p.spec.rate) for p in parts.values()
                                                             if p.spec.fmt == "dsd"}, tones=offset_tones)
        if name == "aes17.thdn_vs_level":
            # [AES17 6.3.3, 6.3.4; design 0, rule 3]: the sweep judged again on the steps the gate left as figures
            _A17.level_sweep_departures(res)
        elif name == "aes17.thdn_vs_freq":
            # [AES17 6.3.2]: both levels' sweeps judged again on what the gate left as figures
            _A17.freq_sweep_departures(res)
        # [AES17 6.2.3, 6.2.7, 6.3.2, 6.3.7, 6.5.2, 6.6.7]: each sweep's coverage judged again on the points the gate
        # left as figures
        _A17.sweep_coverage_departures(res)
        if name == "dsd.s7_response":
            # [AES17 6.2.3; design errata E5]: S7's DSD sweep judged again on the points the gate left as figures
            _DSD.s7_sweep_departures(res)
        _finish_series(res, before, series_bounds)
        if name == "aes17.max_levels":
            _levels_dashed(res, before, "by the clock's gate (8.4)")
        elif name in ("dsd.s1_reference", "dsd.s2_highest"):
            _dsd_levels_dashed(res)
        elif name == _ACROSS_RATES:
            _rates_table_now(res)
        if len(as_run) == len(res.readings):
            # a figure withheld or shown as a dash departs from nothing: what is left of its departures is what was
            # played (aes17.withdrawn_departures), said in the run's notes
            for i, (a, r) in enumerate(zip(as_run, res.readings)):
                if r.is_dash and r.departures and not a.is_dash:
                    played_off += _A17.withdrawn_departures(r.departures)
                    res.readings[i] = dataclasses.replace(r, departures=())
        if k_gated:
            gated[name] = k_gated
            gate_reason = gate_reason or why
        if gated.get(name):
            k = gated[name]
            res.summary = (res.summary + " " if res.summary else "") + \
                f"{k} reading{'s' if k != 1 else ''} shown as a dash by the clock's gate (8.4)."
        if name != "aes17.max_levels" and len(as_run) == len(res.readings) \
                and any(not a.is_dash and f.is_dash for a, f in zip(as_run, res.readings)):
            # what the summary says beside its figures may rest on what was withdrawn: rebuilt from what stands
            # (max_levels words its own, _levels_dashed)
            res.summary = _summary_withdrawn(summary0, as_run, withheld, res.readings, name)
        else:
            res.summary = _summary_dashed(res.summary, as_run, withheld, res.readings)
        if converts:
            res = _as_converted(res)
        results.append(res)
        if name == "aes17.max_levels":
            # [design 9.1]: this run's L1 and L2 for every later procedure (path.level, dynamic range per channel); a
            # level the gate rejected or a break withheld leaves none behind, not even an earlier check's (_levels_dashed)
            for k in ("l1Dbfs", "l2V", "l2VByChannel", "l1UnderDbfs", "l1Why", "l2Why", "l2BasisRange"):
                if k in res.record:
                    record[k] = _plain(res.record[k])
            if "l2VByChannel" not in res.record:
                # no L2 by channel of its own (dashed, or a ladder that found none): none handed on from an earlier
                # check either [AES17 6.4.1; design 9.1]
                record.pop("l2VByChannel", None)
            if "l2BasisRange" not in res.record:
                # nor the basis an earlier check's L2 was on [design 7.2 item 7]
                record.pop("l2BasisRange", None)
            # this check's own, None included: an earlier check's levels never stand in for them in the procedures
            # after this one (they are named only as the earlier check's, from the record's dacLevels)
            of = sorted(n for n, which in lossy if not which and (n == "t20" or n.startswith("ladder:")))
            if of:
                record["levelsLostIn"] = of        # (a later run is told, _dac_levels)
            if "l1Dbfs" in res.record:
                v = res.record.get("l1Dbfs")
                inp.l1_dbfs = float(v) if v is not None else None
            if "l2V" in res.record:
                v = res.record.get("l2V")
                inp.l2_v = float(v) if v is not None else None
            # [design 9.1]: the gain this check measured (the t20 tone scaled up to full scale), by channel: full scale
            # in volts comes from it, not from L2 raised by L1, which a DAC compressing at L1 under full scale gets
            # wrong
            gains = {r.channel: float(r.value) for r in res.readings
                     if r.key == "gainDbVfs" and not r.is_dash and r.channel}
            if gains:
                record["gainDbVfsByChannel"] = gains
                record["gainDbVfs"] = gains.get("L", gains.get("R"))
            else:
                # the check measures afresh: an earlier check's gain carried in the meta does not stand for this one
                record.pop("gainDbVfsByChannel", None)
                record.pop("gainDbVfs", None)
            for k in GAIN_READ_KEYS:
                # where this gain was read, never an earlier check's beside it
                record.pop(k, None)
                if gains and res.record.get(k) is not None:
                    record[k] = _plain(res.record[k])
            # [design 6.2, 8.4, 7.3]: path.level holds the earlier check's L2 against this run's as a break left it,
            # before the clock's gate (pre_gate), not the procedure run again without the broken captures (held for
            # the procedures of this run only)
            from dac.pathcheck import LEVELS_NOW
            record[LEVELS_NOW] = pre_gate
    from dac.pathcheck import LEVELS_NOW
    record.pop(LEVELS_NOW, None)
    _own_blocks(results, parts, record.get("points") or {})
    _three_played_other(results, record)

    if pkey.endswith("/dsd"):
        for res in results:
            for k in DSD_RECORD_KEYS:
                if k in (res.record or {}):
                    record[k] = _plain(res.record[k])
        # [design 10.3 S10]: this run's S1, S3, S4 and S5 figures at its DSD rate, for a later run's table across rates
        rate = next((int(p.spec.rate) for p in parts.values() if p.spec.fmt == "dsd"), None)
        if rate is not None:
            from dac.meas import dsd as _DSDM
            figs = _DSDM.rate_figures(results, rate)
            if figs:
                record["dsdRateFigures"] = _plain(figs)
    for res in results:
        if res.procedure == "response.impulse_step" and RESPONSE_RECORD in (res.record or {}):
            record[RESPONSE_RECORD] = _plain(res.record[RESPONSE_RECORD])
    _two_ranges_answers(record, results, parts)
    paths = [c for res in results for c in res.checks if c.name in _M.PATH_CHECKS]
    record["paths"] = {c.name: c.word for c in paths}
    record["departures"] = _departures(results)
    if any(_A17.L2_RANGE_NOT_SAVED in t for res in results
           for t in [n for r in res.readings for n in r.notes] + [str(c.detail) for c in res.checks]):
        # [design 7.2 item 7]: a figure of this run was held against an L2 whose input range was not saved: the
        # reading's own words, once for the run
        notes.append(_A17.L2_RANGE_NOT_SAVED[:1].upper() + _A17.L2_RANGE_NOT_SAVED[1:] + ".")
    said = {d for ds in record["departures"].values() for d in ds}
    notes += [WITHDRAWN_PLAYED.format(what=d.partition(": ")[2]) for d in dict.fromkeys(played_off) if d not in said]
    for res in results:
        for k, v in (res.record or {}).items():
            if k in ("muteSuspected", "muteSuspectedBy", "muteCannotTell", "polarity", "volumeRule"):
                record.setdefault("found", {})[k] = _plain(v)
    headline = _headline(meas, results)
    repeat = _repeat_beside(results, headline)
    paths_words = _paths_words(paths)
    checks = _checks(results, gated, gate_reason, pre_checks, not_built)
    if record.get("silenceMuteSuspected"):
        # [design 10.3 S4]: a DAC may mute on the DSD silence pattern, as a PCM one may on all-zero codes
        checks.append({"level": "warn", "id": "dac.mute", "reason": "mute-suspected", "text": _W.minus(str(record.get("silenceMuteWords") or
                                                             "The DAC may mute on the DSD silence pattern."))})
    l1_out = record.get("l1Dbfs") if "l1Dbfs" in record else l1
    l2_out = record.get("l2V") if "l2V" in record else l2
    bounds: Dict[str, Dict[str, str]] = {}
    channels = _channels(results, headline, bounds)
    named: Dict[int, str] = {}
    views = _views(results, _clock_series(rep0, parts.get(best) if best else None), series_bounds, named)
    if isinstance(record.get(RESPONSE_RECORD), dict):
        for v in RESPONSE_MARKED:
            if v in views:
                views[v]["marks"] = _response_marks(record[RESPONSE_RECORD])
    return DF.today({
        "generic": "dac",
        "summary": _summary(results, headline, sentence, repeat, paths_words),
        "checks": checks,
        "channels": channels,
        "graph": {"views": views},
        "dac": {"route": route, "device": _plain(meta.get("device")), "format": record.get("format"),
                "procedures": pkey, "results": [_result_json(r, series_bounds, named) for r in results],
                "paths": [_plain(c.to_json()) for c in paths], "record": _plain(record),
                "clock": {k: _plain(clock.get(k)) for k in ("ppm", "driftPpmPerS", "sigmaNs", "leakageDbc", "gate",
                                                            "fromPart", "label")},
                "sentence": sentence, "pathsWords": paths_words, "headline": headline, "repeat": _plain(repeat),
                "channelBounds": bounds, "l1Dbfs": _num(l1_out), "l2V": _num(l2_out), "gated": gated},
    })
