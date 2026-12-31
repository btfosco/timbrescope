"""A DAC measurement's generic result as a person reads it: the readings table, the headline sentence, the graphs, the
report's sections and the CSV's data [design 11.1 to 11.3, 12.4, 12.7; design 0, rules 2 and 3]. How the result is
laid out on the page, in the report and in the CSV is the program's own.

Every function takes the generic result app.dacanalyse.analyse() returns:

    {"generic": "dac", "summary", "checks", "channels", "graph": {"views": {view: {"title", "x", "y", "series"}}},
     "dac": {"route", "device", "format", "results": [Result json], "paths": [PathCheck json], "record": {...},
             "clock": {...}, "sentence", "headline": [reading keys], "l1Dbfs", "l2V"}}

and reads it as data: a key that is missing is shown as a dash with its reason, never guessed.

The rules every cell keeps:
- a reading is a number with its unit, a "<" or ">" bound, or a dash with its reason [design 0, rule 2; design T19],
  written through dac.text (three significant figures, never finer than the unit's step [design errata E20], no
  exponent notation, the minus sign U+2212);
- beside a figure, its standing in words [design 11.2; AES17 5.2.11]: "verified", the interval the truth lies in, "a
  bound", "limited by the analyzer", "limited by the test signal" or "not judged";
- a level in dBFS or dB SA-CD carries its volts beside it wherever the result knows the output that level makes
  (L2 at L1 for dBFS; the output at 0 dB SA-CD for DSD) [design 12.7];
- a label carries "AES17" only as the reading's `named` says [design 0, rule 3; design 11.3], worded by
  dac.meas.aes17.labelled for every view alike: a plain "(AES17 <clause>)" only when it was met as written, "by the
  method of AES17 <clause>" when it departed, "a reading of AES17 <clause>" for a reading beside a clause, and nothing
  for readings shown beside the standard's. Each departure follows its reading as a row of its own;
- a figure the standard reports as a word prints the word ([AES17 6.2.8]'s polarity: "non-inverting" or
  "inverting" [design errata E7]);
- what every AES17 result states once (its record's aes17Notes: full scale against 2^(n-1), the dither generator) is
  printed once, in the record's notes and the CSV, never as a departure [design errata, "Full scale"];
- nothing says "passed": path checks end in one of the four words of [design 6; design 0, rule 2].

The record of [design 11.1] is read from res["dac"]["record"] by the keys app.dacanalyse writes (each optional; a
missing one is a dash with its reason): "route", "device", "format", "rate", "bits", "dsdRate", "transport", "pathBits";
"dither" and "seed" as {"setting", "byPart"}; "signals" (each part's description, digest against "digestAsMade", level
figures, notes); "dsd" (each part's profile, dither, seed, stream figures); "testLevels"; "analysis" (band, weighting,
detector, notch, guard, dB references); "capture" {"nominalHz", "confirmed": {"offsetPpm", ...}, "label"}; "ranges";
"points"; "twoRanges"; "answers"; "playback"; "dacSettings"; "power"; "clock"; "departures" by clause; "sentence";
"found"; "notes"; "l1Dbfs", "l2V", "l2VByChannel"; "inputBits" and "bitsInUse" (the DAC's input word length as stated
[AES17 3.7], and as the toggle of [AES17 6.7.3 b] found it), "emphasis", "temperatureC", "warmUp" (as stated, not
timed); "gainDbVfs" and "gainDbVfsByChannel" (full scale in volts comes from the gain where the run has it, else from L2
raised by L1, and the rows say which); each part's points with the remainder's "overlapPct" and "effectiveAverages".
Older shapes are read as fallbacks: "parts" (and the procedures' own records), "captureRate", plain "dither" and "seed".
Every other entry, plain or nested, is shown flattened under its own name with the unit its key names ("warmupMin": "5
min"), so nothing the analysis adds is lost. DSD levels take their volts from "sacdV" or "dsdOffsetDb" when given, else
from the DoP check's measured offset (its figures' "channels"[ch]["offsetDb"] against "fullScaleV").

matplotlib is imported only inside draw(), so importing this module stays cheap."""
from __future__ import annotations

import contextvars
import math
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from dac import standing as S
from dac import text as T

from . import dsdfiles as DF
from . import figs as FG
from . import terms as TM
from . import words as W

# Standings (dac.model.STANDINGS) as the cell prints them beside the figure [design 11.2, 12.7]. An interval is printed
# as its two ends, since the truth near the analyzer's own is not symmetric about the reading (2.5 dB high, 3.5 dB
# low, at the three-times margin of [AES17 5.2.11]).
STANDING_WORDS = S.STANDING_WORDS
# Which standing says most about a figure's limits: the headline sentence gives the most limited channel's sentence.
STANDING_RANK = {"verified": 0, "interval": 1, "limited by the analyzer": 2, "bound": 3,
                 "limited by the test signal": 4, "not judged": 5}
LEVEL_UNITS = ("dBFS", "dB SA-CD")          # [design 12.7]: levels that carry their volts beside them
SERIES_MARKERS = ("s", "^", "D", "v", "x")    # the second and later series of one channel and role, in turn
MARKS_PER_SERIES = 12                       # about this many markers along such a series
FEW_POINTS = 60                             # a line of no more points than this has each point marked
NO_REASON = "the reading came without its reason"      # [design 0, rule 2]: a dash is never printed bare
NOT_RECORDED = "not in this result's record"
NOT_MEASURED = "not measured in this run"    # dac.model.NOT_MEASURED: a part the run did not play
# A procedure whose every reading is a dash "not measured in this run" (its parts not asked for, as an out-of-band run's
# default plays only its noise) is listed once with the others under these words, not as a dash per reading
NOT_ASKED_TITLE = "Not measured in this run"
NOT_ASKED_LABEL = "Procedures whose parts this run did not play"
NOT_ASKED_NOTE = ("Each is a dash in the CSV, reading by reading, with the reason \"not measured in this run\"; the "
                  "measurement's settings choose what it plays.")
DEPARTURE_LABEL = "  departs from"           # a departure's row, indented under its reading as readings.py indents
# The checks that name a part's low-pass block among their own (dac.meas.checks._note_lowpass_block): that block is said
# once, as the points' "lowpassBlock" [design F4/F5 5]
LOWPASS_BLOCK_PROCEDURES = ("checks.k1_analyzer", "checks.k5_chain")
# The AES17 procedures by their titles in the report, each with the clause it follows [AES17 6.2 to 6.8]; any other
# is named from its function.
PROCEDURE_TITLES = {
    "aes17.max_levels": "Maximum levels, gain and compression (clauses 6.2.1, 6.2.6)",
    "aes17.response": "Frequency response (clause 6.2.3)",
    "aes17.gain_matching": "Gain matching (clause 6.2.4)",
    "aes17.phase_between": "Interchannel phase (clause 6.2.7)",
    "aes17.polarity": "Polarity (clause 6.2.8)",
    "aes17.thdn": "THD+N (clause 6.3.1)",
    "aes17.thdn_vs_freq": "THD+N vs frequency (clause 6.3.2)",
    "aes17.thdn_vs_level": "THD+N vs input level (clauses 6.3.3, 6.3.4)",
    "aes17.dynamic_range": "Dynamic range (clause 6.4.1)",
    "aes17.idle_noise": "Idle channel noise (clause 6.4.2)",
    "aes17.crosstalk": "Crosstalk (clause 6.5.2)",
    "aes17more.diff_freq": "Difference-frequency distortion (clause 6.3.5)",
    "aes17more.mod_dist": "Modulation distortion (clause 6.3.6)",
    "aes17more.gain_nonlinearity": "Gain non-linearity (clause 6.3.7)",
    "aes17more.signal_mod_noise": "Signal modulation noise (clause 6.4.4)",
    "aes17more.noise_mod_low": "Low-level noise modulation (clause 6.4.5)",
    "aes17more.power_line": "Power-line products (clause 6.5.1)",
    "aes17more.gain_stability": "Gain stability (clause 6.2.5)",
    "aes17more.phase_delay": "Phase linearity and group delay (clauses 6.8.3, 6.8.4)",
    "aes17more.oob_noise": "Out-of-band noise (clause 6.4.3)",
    "aes17more.images": "Images (clause 6.6.7)",
    "aes17more.overload": "Overload (clause 6.6.8)",
}
# The titles name the clause a procedure follows without the standard's name: [design 0, rule 3] lets only a reading
# that met every clause carry "AES17", and each reading's own label says whether it did (label()).
_CHANNEL_WORDS = {"L": "left", "R": "right"}


# ---------------------------------------------------------------------------------------------------------------------
# Reading the generic result
# ---------------------------------------------------------------------------------------------------------------------

def _json(x: Any) -> Any:
    """A model object (Result, Reading, PathCheck, Series) as its JSON; a dict as it is."""
    return x.to_json() if hasattr(x, "to_json") else x


def _dac(res: Optional[dict]) -> dict:
    return dict((res or {}).get("dac") or {})


def _record(res: Optional[dict]) -> dict:
    return dict(_dac(res).get("record") or {})


def _results(res: Optional[dict]) -> List[dict]:
    return [_json(r) for r in (_dac(res).get("results") or []) if r is not None]


def _readings(result: dict) -> List[dict]:
    return [_json(r) for r in (result.get("readings") or []) if r is not None]


def _finite(v: Any) -> Optional[float]:
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _is_dash(r: dict) -> bool:
    return _finite(r.get("value")) is None


def _series_label(s: dict) -> str:
    """A series' label as a graph names it now: a label a run kept from before 0.24.0 says "against" where a graph's
    name says "vs", a name the list has retired first put as the list names it (app.terms.shown_label); nothing stored is
    rewritten."""
    return TM.shown_label(str(s.get("label") or s.get("key") or "")).replace(" against ", " vs ")


def _words(text: Any) -> str:
    """Words for a person: the minus sign before a figure, never a hyphen (dac.text.minus)."""
    return T.minus(str(text)).strip()


def _first(*vals: Any) -> Any:
    for v in vals:
        if v is not None and v != "":
            return v
    return None


# ---------------------------------------------------------------------------------------------------------------------
# Volts beside a level [design 12.7]
# ---------------------------------------------------------------------------------------------------------------------

FULL_SCALE_FROM_GAIN = "from the gain the device check measured (9.1)"
FULL_SCALE_FROM_L2 = "from L2 raised by L1: no gain measured, so a DAC that compresses at L1 reads low here"


def _gains(res: Optional[dict]) -> Dict[str, float]:
    """The gain in dB(V/FS) by channel the device check measured [design 9.1; Dunn AN-5 pp. 84-85]: the record's
    (app.dacanalyse writes it after aes17.max_levels, or carries it from the last check), else the gain readings
    themselves, else the headline numbers by channel. Empty when no gain was measured."""
    rec, d = _record(res), _dac(res)
    by = rec.get("gainDbVfsByChannel")
    out = {str(c): _finite(v) for c, v in dict(by).items()} if isinstance(by, dict) else {}
    out = {c: v for c, v in out.items() if v is not None}
    if not out:
        for r in _results(res):
            for x in _readings(r):
                if x.get("key") == "gainDbVfs" and not _is_dash(x) and x.get("channel"):
                    out.setdefault(str(x["channel"]), float(x["value"]))
    if not out:
        for c in _CHANNEL_KEYS:
            v = _finite((((res or {}).get("channels") or {}).get(c) or {}).get("gainDbVfs"))
            if v is not None:
                out[c] = v
    if not out:
        g = _finite(_first(rec.get("gainDbVfs"), d.get("gainDbVfs")))
        if g is not None:
            out[""] = g
    return out


_GAIN_READ_AT = re.compile(r"the output for the tone at ([−-]?\d+(?:\.\d+)?) dBFS")      # aes17.max_levels' note on it


def _gain_level(res: Optional[dict]) -> Optional[float]:
    """The level (dBFS) the gain was read at: the −20 dBFS tone, or the ladder's lowest step where that tone was not
    read. From the record ("gainSource", {"part", "levelDbfs"}), else the gain reading's own note; None where neither
    says."""
    src = _record(res).get("gainSource")
    v = _finite(src.get("levelDbfs")) if isinstance(src, dict) else None
    if v is not None:
        return v
    for r in _results(res):
        for x in _readings(r):
            if x.get("key") == "gainDbVfs":
                for n in x.get("notes") or ():
                    m = _GAIN_READ_AT.search(str(n))
                    if m:
                        return float(m.group(1).replace("−", "-"))
    return None


class _Levels:
    """What the result knows of the volts a digital level makes: full scale from the gain the device check measured
    (else L2 raised by L1, per channel where known) for dBFS, the output at 0 dB SA-CD for DSD."""

    def __init__(self, res: Optional[dict]):
        d, rec = _dac(res), _record(res)
        self.l1 = _finite(_first(d.get("l1Dbfs"), rec.get("l1Dbfs")))
        self.l2 = _finite(_first(d.get("l2V"), rec.get("l2V")))
        by = rec.get("l2VByChannel") or {}
        if not by:
            for r in _results(res):
                by = (r.get("record") or {}).get("l2VByChannel") or {}
                if by:
                    break
        self.l2_by = {c: _finite(v) for c, v in dict(by).items() if _finite(v) is not None and _finite(v) > 0}
        self.gain_by = _gains(res)
        self.gain_level = _gain_level(res)
        sacd = _finite(_first(d.get("sacdV"), rec.get("sacdV")))
        offset = _finite(_first(d.get("dsdOffsetDb"), rec.get("dsdOffsetDb")))
        fs = self.full_scale_v("")
        if sacd is None and offset is not None and fs is not None:
            # [design 9.2]: the DSD-to-PCM offset is the output at 0 dB SA-CD against the output at PCM full scale
            sacd = fs * 10.0 ** (offset / 20.0)
        self.sacd = sacd if sacd is not None and sacd > 0 else None
        # each channel's own output at 0 dB SA-CD as the run read it (sacdVByChannel) comes first. Else the DoP check
        # (dac.pathcheck._dop), which measures each channel's offset against the full-scale output it was given, that
        # channel's own (the check's one figure in a run saved before each channel kept its own): the output at
        # 0 dB SA-CD is that full scale moved by the offset [design 9.2]
        self.sacd_by: Dict[str, float] = {}
        by = rec.get("sacdVByChannel")
        for ch, v in (by.items() if isinstance(by, dict) else ()):
            if _finite(v) is not None and float(v) > 0:
                self.sacd_by[str(ch)] = float(v)
        for c in _checks_named(res, "dop"):
            figs = c.get("figures") or {}
            fs_dop = _finite(figs.get("fullScaleV"))
            for ch, info in dict(figs.get("channels") or {}).items():
                off = _finite((info or {}).get("offsetDb"))
                own = _finite((info or {}).get("fullScaleV")) if "fullScaleV" in (info or {}) else fs_dop
                base = own if own is not None and own > 0 else self.full_scale_v(str(ch))
                if off is not None and base is not None:
                    self.sacd_by.setdefault(str(ch), base * 10.0 ** (off / 20.0))
        if self.sacd is None and self.sacd_by:
            self.sacd = min(self.sacd_by.values())     # a reading of both channels: the lower, as L2's is
        # (0.50.0) Three-tone's tones are in dBFS against the full scale the run fitted (spectra.three_tone's
        # record.three.fullScaleV): their volts are against that one, so as measured, never against the gain
        self.three_fs: Dict[str, float] = {}
        for r in _results(res):
            if r.get("procedure") == "spectra.three_tone":
                t = (r.get("record") or {}).get("three") or {}
                self.three_fs = {str(c): float(v) for c, v in dict(t.get("fullScaleV") or {}).items()
                                 if _finite(v) is not None and float(v) > 0}

    def gain_at(self) -> str:
        """" at −20 dBFS": the level the gain was read at (the record's gainSource, else what the gain's own reading says of
        it), or "" where the run does not hold it."""
        return "" if self.gain_level is None else f" at {T.db(self.gain_level, 'dBFS')}"

    def gain_from(self) -> str:
        """What the gain was read from, in words."""
        if self.gain_level is None:
            return "a tone at a low level, scaled up to full scale"
        return f"the tone{self.gain_at()}, scaled up {T.db(-self.gain_level)}"

    def full_scale_from(self, channel: str = "") -> Optional[str]:
        """Where full_scale_v takes its figure: FULL_SCALE_FROM_GAIN, FULL_SCALE_FROM_L2, or None when neither."""
        if self._gain(channel) is not None:
            return FULL_SCALE_FROM_GAIN
        return FULL_SCALE_FROM_L2 if self._from_l2(channel) is not None else None

    def _gain(self, channel: str) -> Optional[float]:
        # the channel's own; a channel with none beside the other's is not given that one. No channel named, or one
        # figure for both: the left, else the right, else that figure
        if channel in self.gain_by:
            return self.gain_by[channel]
        if channel and ("L" in self.gain_by or "R" in self.gain_by):
            return None
        return next((self.gain_by[c] for c in ("L", "R", "") if c in self.gain_by), None)

    def full_scale_v(self, channel: str) -> Optional[float]:
        """Volts RMS of a full-scale sine [AES17 3.12.1; design 9.1]: from the gain the device check measured, dB(V/FS),
        the tone at -20 dBFS scaled up, so it holds whatever the DAC does at L1; only without a gain, L2 raised by L1's
        distance under 0 dBFS (L2 is the output at L1), which reads low on a DAC that compresses at an L1 under full
        scale. None while neither is known (L1 None: only a bound, so L2 sits at no known level)."""
        g = self._gain(channel)
        if g is not None:
            return 10.0 ** (g / 20.0)
        return self._from_l2(channel)

    def _from_l2(self, channel: str) -> Optional[float]:
        l2 = self.l2_by.get(channel) if channel and self.l2_by else self.l2
        if l2 is None and self.l2_by and not channel:
            l2 = min(self.l2_by.values())              # the lower channel, as aes17.max_levels' own L2 is
        if l2 is None or not l2 > 0 or self.l1 is None:
            return None
        return l2 * 10.0 ** (-self.l1 / 20.0)

    def volts(self, value: float, unit: str, channel: str, toward: Optional[str] = None, key: str = "") -> Optional[str]:
        """The volts a level makes; toward (dac.text.UP, DOWN): rounded outward, beside a bound [design 11.2]. key: the
        reading's, so a Three-tone tone's (THREE_TONES) is put into volts by the full scale it was read against."""
        if unit == "dBFS" and key in THREE_TONES:
            ref = self.three_fs.get(channel)
        elif unit == "dBFS":
            ref = self.full_scale_v(channel)
        else:
            # a channel with no figure of its own beside another's is not given that one
            ref = (None if unit != "dB SA-CD" else self.sacd_by.get(channel) if channel and self.sacd_by else self.sacd)
        if ref is None:
            return None
        v = ref * 10.0 ** (value / 20.0)
        return W.volts(v if toward is None else T.round_sig(v, 3, toward))


def _checks_named(res: Optional[dict], name: str) -> List[dict]:
    """The path checks of that name: the result's own list, then each procedure's."""
    out = [_json(p) for p in (_dac(res).get("paths") or []) if p is not None]
    for r in _results(res):
        out += [_json(c) for c in (r.get("checks") or []) if c is not None]
    return [c for c in out if isinstance(c, dict) and c.get("name") == name]


# ---------------------------------------------------------------------------------------------------------------------
# One reading in words
# ---------------------------------------------------------------------------------------------------------------------

def _standing_words(r: dict) -> Optional[str]:
    """A reading's standing in words beside its figure (dac.standing.standing_words: the one formatter the record,
    the report, the page and the checks' evidence print a standing with)."""
    return S.standing_words(r)


def cell(r: Any, levels: Optional[_Levels] = None) -> str:
    """A reading's cell: "−104 dB (verified)", "< −120 dBc (a bound)", "−20 dBFS (200 mV; not judged)" or
    "— (reason)"."""
    from dac.meas import aes17 as A17
    r = _json(r)
    if _is_dash(r):
        return T.dash(r.get("reason") or NO_REASON)
    v, unit = float(r["value"]), str(r.get("unit") or "")
    lo = three_open_range(r)
    if lo is not None:
        # (0.50.0) a Three-tone total whose range has no upper end: at least its lower end, the most it could be not
        # known, so a rule's maximum does not judge it (app.limits reads a ">" bound only on its passing side)
        return f"{T.bound('>', lo, unit)} ({THREE_OPEN_WORDS})"
    b = r.get("bound")
    word = A17.reading_word(r)
    if word is not None:
        fig = word
    elif unit == "ns":
        # a time in the unit that reads best (0.0214 ns as 21.4 ps); the CSV keeps the value in ns
        fig = (f"{b} " if b in ("<", ">") else "") + _time_words(v, T.TOWARD.get(b))
    else:
        zeros = T.full(r.get("key"))
        fig = (T.at_most(v, unit) if T.own_limit(r.get("key"), b) else T.bound(b, v, unit, zeros=zeros) if b in ("<", ">")
               else T.num(v, unit, zeros=zeros))
    extras = []                               # (a ringing time at most this: its sign alone; the page's card says why)
    if levels is not None and word is None:
        vv = levels.volts(v, unit, str(r.get("channel") or ""), T.TOWARD.get(b), str(r.get("key") or ""))
        if vv:
            # volts beside a bound are the same bound, never a measured voltage [design 0, rule 2]
            extras.append(f"{b} {vv}" if b in ("<", ">") else vv)
    sw = _standing_words(r)
    if sw:
        extras.append(sw)
    return fig + (f" ({'; '.join(extras)})" if extras else "")


def _claim(r: dict) -> int:
    """How much a reading's name claims (dac.meas.aes17.CLAIM_RANK): 3 the full name, 2 its method, 1 a reading of a
    clause, 0 nothing."""
    from dac.meas import aes17 as A17
    return A17.CLAIM_RANK[A17.claim_form(r.get("named"))]


def label(r: Any) -> str:
    """The reading's label under [design 0, rule 3]: worded with the claim its `named` makes and no other, by the one
    function every view and the run's summary share (dac.meas.aes17.labelled): "(AES17 6.3.1)", "(by the method of AES17
    6.3.1)", "(a reading of AES17 6.8.4)" or none; a name the procedure kept that the list of names has retired, as the
    list names it now (app.terms.shown_label)."""
    from dac.meas import aes17 as A17
    return _words(TM.shown_label(A17.claimed_label(_json(r))))


# ---------------------------------------------------------------------------------------------------------------------
# Rows
# ---------------------------------------------------------------------------------------------------------------------

def _groups(readings: Sequence[dict]) -> List[Tuple[str, List[dict]]]:
    """Readings by key, in the order each key first appears; a key read per channel and also without one makes two
    groups, each where its first reading stands."""
    order: List[Tuple[str, str]] = []
    by: Dict[Tuple[str, str], List[dict]] = {}
    for r in readings:
        k = (str(r.get("key") or ""), "" if not r.get("channel") else "LR")
        if k not in by:
            order.append(k)
            by[k] = []
        by[k].append(r)
    return [(k[0], by[k]) for k in order]


# drawn for the window (app.present's record): one reading written one way on the page (a pair at one place, a
# difference with its sign, a list of readings at one place, a bound's floor as its bound). What grades, compares, the
# CSV and the report read every row as 0.18.0 wrote it.
_FOR_WINDOW: "contextvars.ContextVar" = contextvars.ContextVar("dacviews_for_window", default=False)
# (0.52.0) while graded_values reads the rows: each reading row's readings by channel, by the row itself (id)
_ROW_SOURCES: "contextvars.ContextVar" = contextvars.ContextVar("dacviews_row_sources", default=None)
_ZERO_TIME = re.compile(r"(?<![\d.])0 ([nµm]?s)\b")
_UNDER_NOISE = re.compile(r"Under the noise \(([−-]?\d+(?:\.\d+)?) (dB\w*)\)")


def _difference(r: dict) -> bool:
    """Whether a reading is a difference of two (its key "…Diff…", or its label "… less …"): written with its sign."""
    return "Diff" in str(r.get("key") or "") or " less " in str(r.get("label") or "")


def _for_window_text(text: str) -> str:
    """A record's sentence for the window: a time of nought in the unit the sentence gives its other times in ("an excess
    of 0 ns … over the 5.02 ps" reads "0 ps")."""
    units = re.findall(r"\d\s([pnµm]?s)\b", text)
    others = [u for u in units if u]
    m = _ZERO_TIME.search(text)
    if m and others:
        other = next((u for u in others if u != m.group(1)), None)
        if other:
            text = _ZERO_TIME.sub(lambda x: "0 " + other, text)
    return text


def _rows_of(readings: Sequence[dict], levels: _Levels, pair: bool = False, once: Optional[List[int]] = None) -> List[List[str]]:
    """[label, L, R] a reading a row. pair: the two channels written to one place (app.figs), for the window only:
    what grades and compares (app.readings, app.limits, app.compare), the CSV and the report read every figure as its
    own channel wrote it. once: given a list, the index of each row that is one figure with no channel of its own (the
    gain matching, the stream's clock) is put in it."""
    rows: List[List[str]] = []
    groups = _groups(readings)
    per_channel = {k for k, rs in groups if any(r.get("channel") for r in rs)}
    for key, rs in groups:
        chans = {str(r.get("channel") or ""): r for r in rs}
        shown = [r for r in rs if not _is_dash(r)] or list(rs)
        # one label for the row: the least claim among the channels that read ([design 0, rule 3] holds for the row
        # as a whole)
        lab = label(min(shown, key=_claim))
        if "" in chans and key in per_channel:
            # the same key read per channel too: this row is both channels as one figure, and says which, so it is
            # not read as a left-only figure
            said = next((str(n) for r in rs for n in (r.get("notes") or ()) if "two channels" in str(n)), "")
            lab = _words(f"{lab}, {said or 'both channels as one figure'}")
        src = _ROW_SOURCES.get()
        if "" in chans:
            if once is not None:
                once.append(len(rows))
            rows.append([lab, cell(chans[""], levels), ""])
            if src is not None:
                src[id(rows[-1])] = {"L": chans[""]}
        else:
            cs = [{"text": cell(chans[c], levels), "value": None if _is_dash(chans[c]) else _finite(chans[c].get("value"))}
                  if c in chans else {"text": T.dash("not read on this channel"), "value": None} for c in ("L", "R")]
            if pair:
                if any(_difference(r) for r in rs):
                    for x in cs:                         # (a difference with its sign, as the checks write it)
                        x["text"] = FG.signed(x["text"])
                FG.pair(cs)                              # (the two channels written to one place: app.figs)
            rows.append([lab] + [x["text"] for x in cs])
            if src is not None:
                src[id(rows[-1])] = {c: chans[c] for c in ("L", "R") if c in chans}
        deps: Dict[str, List[str]] = {}
        for r in rs:
            for d in r.get("departures") or ():
                deps.setdefault(str(d), []).append(str(r.get("channel") or ""))
        for d, chs in deps.items():
            only = sorted(set(chs) - {""})
            tail = f" ({_CHANNEL_WORDS[only[0]]} only)" if len(rs) > 1 and len(only) == 1 else ""
            rows.append([DEPARTURE_LABEL, _words(d) + tail, ""])
    return rows


def _check_rows(c: dict) -> List[List[str]]:
    """A path check or a check on the measurement: its name, what its result is and what was seen (dac.names.check_said:
    never its members listed in a sentence), then a row each for the members that fell short."""
    from dac import names as _NM
    name, said, short = _NM.check_said(c)
    return [[_words(name), _words(said), ""]] + [["    " + _words(a), _words(b), ""] for a, b in short]


def _procedure_title(name: str) -> str:
    if name in PROCEDURE_TITLES:
        return PROCEDURE_TITLES[name]
    fn = name.split(".", 1)[-1].replace("_", " ").strip()
    return (fn[:1].upper() + fn[1:]) if fn else name


def _headline_keys(res: Optional[dict]) -> List[str]:
    return [str(k) for k in (_dac(res).get("headline") or []) if k]


def _headline_readings(res: Optional[dict]) -> Tuple[List[Tuple[str, List[dict]]], set]:
    """Each headline key's readings, from the first result that has it; and the (result, reading) places taken."""
    taken: set = set()
    out: List[Tuple[str, List[dict]]] = []
    results = _results(res)
    for key in _headline_keys(res):
        for i, result in enumerate(results):
            got = [(j, r) for j, r in enumerate(_readings(result)) if r.get("key") == key]
            if got:
                out.append((key, [r for _, r in got]))
                taken.update((i, j) for j, _ in got)
                break
    return out, taken


def _parts(res: Optional[dict]) -> Dict[str, dict]:
    """Each part's entry (range, capture rate, digest, dither, seed): the record's, else the procedures' own."""
    out: Dict[str, dict] = {}

    def take(p: Any) -> None:
        if isinstance(p, dict):
            for name, e in p.items():
                if isinstance(e, dict):
                    out.setdefault(str(name), {}).update({k: v for k, v in e.items() if v is not None})
        elif isinstance(p, list):
            for e in p:
                if isinstance(e, dict) and e.get("name"):
                    out.setdefault(str(e["name"]), {}).update({k: v for k, v in e.items() if v is not None})
    for result in _results(res):
        take((result.get("record") or {}).get("parts"))
    take(_record(res).get("parts"))
    return out


# Units of record figures by their key, as app.dacanalyse writes them [design 11.1]; any other key is read by its last
# word ("warmupMin", "mainsHz", "offsetPpm"), so a figure is never printed without the unit its name gives.
_KEY_UNITS = {"gainDbVfs": "dBV", "rate": "Hz", "dsdRate": "Hz", "captureRate": "Hz", "gridFs": "Hz", "fs": "Hz", "bits": "bits",
              "pathBits": "bits", "width": "bits", "range": "dBV", "inputRange": "dBV", "gainBasisRange": "dBV", "frames": "frames", "periodFrames": "frames",
              "framesPlayed": "frames", "ppm": "ppm", "pp": "steps peak to peak", "hz": "Hz",
              "bandsDb": "dB SA-CD"}      # dac.dsd.figures: the stream's power in each band above the audio band
# entries whose unit their key does not say, by the entry they sit in: dac.dsd.figures' lines near half and a quarter
# of the DSD rate give their level ("db") and the bound when none is seen ("underDb") in dB SA-CD
_CHILD_UNITS = {k: {"db": "dB SA-CD", "underDb": "dB SA-CD"} for k in ("halfRateLine", "quarterRateLine")}
# a density (a level per hertz) names its level's unit and then Hz: "floorDbSacdHz" is dB SA-CD/Hz, not Hz
_SUFFIX_UNITS = (("DbSacdHz", "dB SA-CD/Hz"), ("DbfsHz", "dBFS/Hz"), ("DbcHz", "dBc/Hz"), ("DbvHz", "dBV/Hz"),
                 ("DbHz", "dB/Hz"), ("DbSacd", "dB SA-CD"), ("Dbfs", "dBFS"), ("Dbc", "dBc"), ("Dbv", "dBV"), ("Dbu", "dBu"),
                 ("Db", "dB"), ("Hz", "Hz"), ("Ppm", "ppm"), ("Ns", "ns"), ("Ms", "ms"), ("Min", "min"), ("V", "V"),
                 ("S", "s"))
# Names of record entries that read badly from their keys
_KEY_NAMES = {"thdn": "THD+N", "readback": "read back from the system", "status": "playback status",
              "header": "file header", "dacLevels": "levels of the last device check", "earlierL2V": "earlier L2",
              "levelsLostIn": "levels from recordings that may have missing frames",
              "earlierLevelsLost": "last DAC check: part of a recording may be missing",
              "broken": "records with the stream broken (7.3)",
              "l1Dbfs": "L1", "l2V": "L2", "l2VByChannel": "L2 by channel",
              "gainSource": "source of the output at full scale", "gainBasisRange": "input range for the output at full scale",
              # (the output at digital full scale, a run's gain from codes to volts: its figure in dBV)
              "gainDbVfs": "output at full scale", "gainDbVfsByChannel": "output at full scale by channel", "dB": "dB", "dBc": "dBc", "dBFS": "dBFS",
              "dB SA-CD": "dB SA-CD",
              # dac.dsd.figures: the same largest modulation as a share of full modulation and as a sine's peak level
              "peakModulation": "peak modulation, share of full modulation",
              "peakModulationDbSacd": "peak modulation as a sine's peak level",
              "peakModulationWhole": "peak modulation over the whole stream, share of full modulation"}
# dac.dsd.figures.DUST_DB_SACD: a power under this is the arithmetic's own residue, which the stream's figures call
# nothing; a record entry in dB SA-CD under it prints so, never as a level
DUST_DB_SACD = -250.0
DUST_WORDS = "nothing (under −250 dB SA-CD: the arithmetic's own residue)"
# a time under 1 ns reads in ps, one of 1000 ns or more in µs
PS_UNDER_NS, US_FROM_NS = 1.0, 1000.0
_CHANNEL_KEYS = ("L", "R")
# The four level figures of [design 5.1] as the record holds them (LevelFigures.db), and the DSD stream's [design 5.5]
_PCM_FIGURES = (("peakFormulaDb", "peak by formula", "dB FS peak"), ("largestSampleDb", "sample peak", "dB FS peak"),
                ("truePeakDb", "true peak", "dB FS peak"), ("rmsDbfs", "RMS", "dBFS"))
_DSD_FIGURES = (("levelDbSacd", "level", "dB SA-CD"), ("peakDbSacd", "peak", "dB SA-CD"),
                ("peakModulation", "peak modulation", ""), ("longTermDbSacd", "long-term level", "dB SA-CD"))
# Record entries the rows of [design 11.1] read by name; any other is shown flattened under its own name, so nothing is
# dropped. "paths" is the path checks' words, shown as the path check rows.
RECORD_READ = frozenset({
    "route", "format", "device", "rate", "bits", "dsdRate", "transport", "pathBits", "dither", "seed", "signals", "dsd",
    "testLevels", "analysis", "capture", "captureRate", "captureRateConfirmed", "ranges", "points", "twoRanges",
    "paths", "answers", "shownRate", "shownFormat", "volume", "fullScaleV", "shows", "playback", "soleUse",
    "dacSettings", "power", "supply", "mainsV", "computer", "clock", "departures", "sentence", "found", "notes",
    "l1Dbfs", "l2V", "l2VByChannel", "sacdV", "dsdOffsetDb", "band", "detector", "notch", "control", "guardHz",
    "parts", "inputBits", "bitsInUse", "emphasis", "temperatureC", "warmUp", "gainDbVfs", "gainDbVfsByChannel",
    "l1Why", "l2Why", "dsdRates", "dsdRateFigures"})
# The record's conditions [AES17 3.7, 4.1, 4.4, 4.5; design errata E11] as the rows word them
INPUT_BITS_STATED = "as stated"
INPUT_BITS_TOGGLE = "as the 6.7.3 toggle found it"
INPUT_BITS_UNKNOWN = "not entered, and no DAC check's 6.7.3 toggle carried into this run"
WARM_UP_WORDS = "as entered, not timed"
NOT_STATED = "not stated"
# a field of the person's left empty (0.39.0, the owner: "Not entered is actually more intuitive than not given
# (everywhere)"): one wording, plain, never a dash with a reason
NOT_ENTERED = "not entered"


def _suffix(key: str) -> Optional[Tuple[str, str]]:
    """The unit a key's last word names ("warmupMin": min), and that word."""
    for suf, unit in _SUFFIX_UNITS:
        if key.endswith(suf) and len(key) > len(suf) and (key[-len(suf) - 1].islower() or key[-len(suf) - 1].isdigit()):
            return suf, unit
    return None


def _unit_of(key: str) -> str:
    if key in _KEY_UNITS:
        return _KEY_UNITS[key]
    if key.endswith("ByChannel") and len(key) > 9:     # (each channel's in the unit of the whole: "l2VByChannel" in V)
        return _unit_of(key[:-9])
    got = _suffix(key)
    return got[1] if got else ""


_KEY_WORDS = {"db": "dB", "dbc": "dBc", "dbv": "dBV", "dbu": "dBu", "dbfs": "dBFS", "dbr": "dBr", "hz": "Hz", "khz": "kHz",
              "thd": "THD", "thdn": "THD+N", "snr": "SNR", "enob": "ENOB", "imd": "IMD", "vfs": "V at full scale", "dsd": "DSD",
              "pcm": "PCM", "dop": "DoP", "rms": "RMS", "fft": "FFT", "lsb": "LSB", "hf": "high-frequency", "ppm": "ppm"}


def _key_name(key: str, top: bool = False) -> str:
    """A record key in words, its unit's word dropped (the unit follows the figure): "warmupMin" reads "warmup",
    "framesPlayed" "frames played"; a word with capitals or figures in it (L2, DAC) is kept as it is."""
    if key in _KEY_NAMES:
        name = _KEY_NAMES[key]
    elif str(key) == "hz":                             # (a frequency kept by its unit's code alone)
        name = "frequency"
    elif str(key) == "db":                             # (a level kept by its unit's code alone)
        name = "level"
    elif re.fullmatch(r"hf(\d+)to(\d+)", str(key)):    # (a band by its ends in kHz: "hf40to100")
        a, b = re.fullmatch(r"hf(\d+)to(\d+)", str(key)).groups()
        name = f"{a} kHz to {b} kHz"
    else:
        k = str(key)
        got = _suffix(k)            # a unit's word is dropped whether the unit comes from the table or the suffix
        if got:
            k = k[:-len(got[0])]
        words = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", k).replace("_", " ").split()
        # (a unit or a reading's name among its words as it is written: dB, dBc, Hz, THD+N; never "db" or "thd")
        name = " ".join(_KEY_WORDS.get(w.lower()) or (w if (sum(c.isupper() for c in w) > 1 or any(c.isdigit() for c in w) or len(w) == 1)
                        else w.lower()) for w in words) or str(key)
    return (name[:1].upper() + name[1:]) if top else name


def _time_words(ns: float, toward: Optional[str] = None) -> str:
    """A time given in ns in the unit that reads best: ps under PS_UNDER_NS, µs from US_FROM_NS, else ns; toward as
    dac.text.num's, for a bound."""
    a = abs(float(ns))
    if a and a < PS_UNDER_NS:
        return T.num(float(ns) * 1e3, "ps", toward=toward)
    if a >= US_FROM_NS:
        return T.num(float(ns) / 1e3, "µs", toward=toward)
    return T.num(float(ns), "ns", toward=toward)


def _figure(v: float, unit: str = "") -> str:
    """A record figure: whole numbers (rates, frames, counts) in full, any other to three significant figures; a
    time in ns in the unit that reads best (_time_words); a level in dB SA-CD under DUST_DB_SACD as nothing."""
    f = float(v)
    if unit == "ns":
        return _time_words(f)
    if unit == "dB SA-CD" and f <= DUST_DB_SACD:
        return DUST_WORDS
    n = max(3, len(str(int(abs(f))))) if f == int(f) and abs(f) < 1e12 else 3
    return T.num(f, unit, n=n)


def _flat(v: Any, key: str = "", unit: str = "") -> Optional[str]:
    """A record entry in words, however deep: a figure with its unit, a word, yes or no, a dict as "name: value"
    pairs (its own "words" when it has them), a list joined. None for nothing at all."""
    unit = _unit_of(key) or unit
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, (int, float)):
        f = _finite(v)
        return _figure(f, unit) if f is not None else None
    if isinstance(v, str):
        m = re.fullmatch(r"(int|float)(\d+)", v.strip())
        if m:                                          # (a sample format's code in words: "int24" is 24-bit integer)
            return f"{m.group(2)}-bit {'integer' if m.group(1) == 'int' else 'floating point'}"
        return _words(v)
    if isinstance(v, dict):
        if isinstance(v.get("words"), str) and v["words"].strip():
            return _words(v["words"])
        bits = []
        for k, x in v.items():
            if str(k) == "key" and v.get("label"):     # (a reading's key beside its label: the label names it)
                continue
            # a channel's entry, or a band's named by its frequencies ("20-50k"), is in the unit of the whole
            inherit = str(k) in _CHANNEL_KEYS or (bool(re.match(r"\d", str(k))) and not _unit_of(str(k)))
            own = _CHILD_UNITS.get(key, {}).get(str(k))
            w = _flat(x, "", own) if own else _flat(x, str(k), unit if inherit else "")
            if w is None:
                continue
            bits.append(f"{_key_name(str(k))} ({w})" if isinstance(x, dict) and not
                        (isinstance(x.get("words"), str) and x["words"].strip()) else f"{_key_name(str(k))}: {w}")
        return "; ".join(bits) or None
    if isinstance(v, (list, tuple)):
        ws = [w for w in (_flat(x, key, unit) for x in v) if w]
        return ", ".join(ws) or None
    return _words(v)


def _typed(v: Any) -> Optional[str]:
    """A person's typed answer as typed (what the DAC shows, its volume), marked as such (app.terms.Typed): None for
    nothing."""
    t = str(v) if isinstance(v, (str, int, float)) and not isinstance(v, bool) else ""
    return TM.Typed(t) if t.strip() else None


def _said(v: Any) -> Optional[str]:
    """A row of typed words or a given name (app.present.TYPED_ROWS): a string as it was given, marked typed; anything
    else in words."""
    return _typed(v) if isinstance(v, str) else _flat(v)


def _TYPED_NAMES():
    from .present import TYPED_ROWS
    return TYPED_ROWS


def _plain_value(v: Any, unit: str = "") -> Optional[str]:
    """A plain record entry (a word, a number, yes or no) in words, or None when it is not one."""
    if isinstance(v, (dict, list, tuple)):
        return None
    return _flat(v, unit=unit)


def _dither_words(d: Any) -> Optional[str]:
    if d is None or d == "":
        return None
    return {"tpdf": "triangular (TPDF)", "triangular": "triangular (TPDF)", "off": "off"}.get(str(d).lower(), _words(d))


def _setting_by_part(entry: Any, words) -> Tuple[Optional[str], Dict[str, str]]:
    """A record entry written as {"setting", "byPart"} (dither, seed): the setting in words, and the parts whose own
    value differs from it. A plain entry is its own setting."""
    if not isinstance(entry, dict):
        return words(entry), {}
    by = {str(n): words(v) for n, v in dict(entry.get("byPart") or {}).items() if words(v) is not None}
    main = words(entry.get("setting"))
    if main is None and by and len(set(by.values())) == 1:
        main = next(iter(by.values()))
    return main, {n: w for n, w in by.items() if w != main}


def _seed_words(s: Any) -> Optional[str]:
    f = _finite(s)
    return None if f is None else str(int(f)) if f == int(f) else T.num(f)


def _averaging_words(e: dict) -> str:
    """[design F4/F5 5]: "10 blocks of 16384 points, overlap 50 %, 9.52 effective averages" from a points entry or an
    "ownBlocks" entry (remainderBlocks, remainderPoints, overlapPct, effectiveAverages)."""
    rb, rp = _finite(e.get("remainderBlocks")), _finite(e.get("remainderPoints"))
    ov, eff = _finite(e.get("overlapPct")), _finite(e.get("effectiveAverages"))
    head = ""
    if rb is not None:
        head = (f"{_figure(rb)} {'block' if rb == 1 else 'blocks'}"
                + (f" of {_figure(rp, 'points')}" if rp is not None else "") + ", ")
    n = T.num(eff)
    avg = f"{n} effective {'average' if n == '1' else 'averages'}"
    # one block overlaps nothing: its overlap setting is not a figure of this reading
    return head + (avg if rb == 1 else f"overlap {T.num(ov, '%')}, {avg}")


# the rows of the record that give the DAC's answers (the user's answers of [design 6.3]: what the DAC shows and how it
# is set, its volume, the rate and format it shows, its rated output; the filter, mode and firmware since 0.25.0), as
# _record_rows names them below
ANSWER_ROWS = ("Rate the DAC shows", "Format the DAC shows", "Volume as set", "Rated full-scale output",
               "What the DAC shows and how it is set", "DUT filter", "DUT mode", "DUT firmware", "Answers")


def answer_rows(res: Optional[dict]) -> List[List[str]]:
    """The record's rows of the DAC's answers (ANSWER_ROWS), as _record_rows makes them, a person's words marked typed:
    for a page whose record gives no section of the whole record (a converter sweep's), so that it gives the DAC's
    answers as a single-level run's does. A record that kept fewer answers (an earlier version's) gives what it kept."""
    if not _record(res):
        return []
    return [row for row in _record_rows(res, _Levels(res)) if str(row[0]).strip() in ANSWER_ROWS]


def _record_rows(res: Optional[dict], levels: _Levels) -> List[List[str]]:
    """The record of [design 11.1], in the order it gives it, read from the keys app.dacanalyse writes (the procedures'
    own records where the result's has nothing); every other entry of the record follows under its own name."""
    d, rec = _dac(res), _record(res)
    rows: List[List[str]] = []

    def row(name: str, value: Optional[str], why: str = NOT_RECORDED) -> None:
        # (a person's typed answer or a name given, marked here as typed words: never worded, formatted or split later)
        # (an empty answer as well: "— (not given)", typed words, no result)
        typed = TM.is_typed(value) or _words(name) in _TYPED_NAMES()
        empty = NOT_ENTERED if why == NOT_ENTERED else T.dash(why)
        cell = (value if isinstance(value, str) and value.strip() else empty) if typed else (_words(value) if value else empty)
        rows.append([_words(name), TM.Typed(cell) if typed else cell, ""])

    def sub(key: str) -> dict:
        v = rec.get(key)
        return v if isinstance(v, dict) else {}

    def rest(name: str, entry: dict, taken: Iterable[str]) -> None:
        # what a known entry holds beyond the fields read by name, so a field the analysis adds is not lost
        left = {k: v for k, v in entry.items() if k not in set(taken)}
        w = _flat(left)
        if w:
            row(name, w)

    # the route, format and device [design 11.1, 12.2]
    route = str(_first(d.get("route"), rec.get("route")) or "")
    row("Route", _plain_value(TM.choice_label("dac", "source", route) if route else None))      # (a stored route by its name)
    row("Format", _plain_value(_first(d.get("format"), rec.get("format"))))
    dev = _first(d.get("device"), rec.get("device"))
    dev_d = dev if isinstance(dev, dict) else {}
    devname = _first(dev_d.get("name"), dev_d.get("id")) if dev_d else dev
    # (a real device's name as it gave it; the file route's own stand-in, "Test files", by the route's name)
    row("Device", _said(TM.choice_label("dac", "source", devname) if isinstance(devname, str) and devname.lower() == route.lower() else devname))
    if dev_d.get("id") and dev_d.get("name"):
        row("The device's identifier", _said(dev_d["id"]))

    # the DAC's rate and word length, or DSD rate and transport [design 11.1]
    for key, name in (("rate", "Rate"), ("dsdRate", "DSD rate"), ("bits", "Word length"), ("transport", "Transport"),
                      ("pathBits", "Word length the system reports")):
        w = _flat(rec.get(key), key)
        if w:
            row(name, w)
    # the DAC's input word length ([AES17 3.7, 5.1.3]: the stimulus is dithered at it) and where it came from, in the
    # order dac.meas.aes17.input_word_length takes them; a record from before these were kept has no row
    if any(k in rec for k in ("inputBits", "bitsInUse", "warmUp")):
        stated, used = _finite(rec.get("inputBits")), _finite(rec.get("bitsInUse"))
        bits = []
        if stated is not None and stated > 0:
            bits.append(f"{_figure(stated, 'bits')} ({INPUT_BITS_STATED})")
        if used is not None and used > 0:
            bits.append(f"{_figure(used, 'bits')} ({INPUT_BITS_TOGGLE})" if not bits
                        else f"the 6.7.3 toggle found {_figure(used, 'bits')}")
        # (named as the list names the setting, DUT input word length, since 0.29.0: 0.24.0's decision, missed here)
        row("DUT input word length", "; ".join(bits) or None, INPUT_BITS_UNKNOWN)

    # dither and its seed [design 11.1, 5.2]: the setting, then each part whose own differs
    parts = _parts(res)
    dw, d_by = _setting_by_part(rec.get("dither"), _dither_words)
    sw, s_by = _setting_by_part(rec.get("seed"), _seed_words)
    if dw is None and parts:
        ds = {_dither_words(p.get("dither")) for p in parts.values() if p.get("dither") is not None}
        dw = ds.pop() if len(ds) == 1 else ", ".join(sorted(x for x in ds if x)) or None
    if sw is None and parts:
        ss = {_seed_words(p.get("seed")) for p in parts.values() if p.get("seed") is not None}
        sw = ss.pop() if len(ss) == 1 else None
    if isinstance(rec.get("dither"), dict) and not d_by and not dw:
        dw = _flat({k: v for k, v in rec["dither"].items() if k not in ("setting", "byPart")})
    differ = []
    for n in list(dict.fromkeys(list(d_by) + list(s_by))):
        bits = ([d_by[n]] if n in d_by else []) + ([f"seed {s_by[n]}"] if n in s_by else [])
        differ.append(f"{n}: {', '.join(bits)}")
    if dw or sw or differ:
        main = ", ".join(x for x in (dw, f"seed {sw}" if sw else None) if x)
        row("Dither and seed", "; ".join(x for x in ([main] if main else []) + differ))
    else:
        row("Dither and seed", None)

    # each signal: its description, its digest against the signal as made, its four level figures [design 5.1, 11.1]
    sigs = sub("signals")
    for n, e in sigs.items():
        e = e if isinstance(e, dict) else {}
        desc = _first(e.get("description"), e.get("kind"))
        notes = [str(x) for x in (e.get("notes") or ())]
        row(f"Signal {n}", "; ".join(x for x in (_signal_words(str(desc or ""), notes), " ".join(notes)) if x) or None)
        if e.get("digest") or e.get("digestAsMade"):
            dg, made = e.get("digest"), e.get("digestAsMade")
            if dg and made and dg != made:
                dgw = f"{dg}, not the signal as made ({made})"
            elif dg and made:
                dgw = f"{dg}, the signal as made"
            else:
                dgw = f"{dg or made}" + ("" if dg else " (as made; none for what was played)")
            row(f"Digest of {n}", dgw)
        figs = e.get("levelFigures")
        if isinstance(figs, dict) and figs:
            table = _DSD_FIGURES if any(k in figs for k, _n, _u in _DSD_FIGURES) else _PCM_FIGURES
            bits = []
            for k, name, unit in table:
                f = _finite(figs.get(k))
                bits.append(f"{name} " + (T.num(f, unit) if f is not None else
                                          T.dash("none: the signal is digital zero" if table is _PCM_FIGURES
                                                 and k != "rmsDbfs" else NOT_RECORDED)))
            extra = {k: v for k, v in figs.items() if k not in {t[0] for t in table}}
            if _flat(extra):
                bits.append(_flat(extra))
            row(f"Level figures of {n}", ", ".join(bits))
    for n, p in parts.items():
        if p.get("digest") and n not in sigs:
            row(f"Digest of {n}", str(p["digest"]))

    # DSD: the modulator's profile, its dither and seed, the stream's own figures [design 5.5, 11.1]
    for n, e in sub("dsd").items():
        e = e if isinstance(e, dict) else {}
        bits = []
        if e.get("profile"):
            bits.append(f"profile {_words(e['profile'])}")
        dith = e.get("dither") if isinstance(e.get("dither"), dict) else {}
        if dith:
            pp, sd = _finite(dith.get("pp")), _seed_words(dith.get("seed"))
            bits.append("its dither " + ", ".join(x for x in (T.num(pp, "steps peak to peak") if pp is not None
                                                                else None, f"seed {sd}" if sd else None) if x))
        elif e.get("profile"):
            bits.append("its dither " + T.dash("the profile is not known"))
        if e.get("modDither") not in (None, ""):
            bits.append(f"dither as set {_flat(e['modDither'])}")
        if _seed_words(e.get("seed")):
            bits.append(f"seed {_seed_words(e['seed'])}")
        sf = _flat(e.get("streamFigures"))
        if sf:
            bits.append(f"the stream's own figures: {sf}")
        left = _flat({k: v for k, v in e.items() if k not in ("profile", "dither", "modDither", "seed",
                                                              "streamFigures")})
        if left:
            bits.append(left)
        row(f"DSD modulator of {n}", "; ".join(bits) or None)

    # the test level and what it is relative to [design 11.1, 9.1]
    tl = []
    for n, e in sub("testLevels").items():
        e = e if isinstance(e, dict) else {}
        lv, re_, unit, ref = _finite(e.get("level")), _finite(e.get("levelRe")), str(e.get("unit") or ""), e.get(
            "reference")
        if lv is None:
            tl.append(f"{n}: " + T.dash("no test level: the signal has none"))
            continue
        fig = T.num(lv, unit)
        vv = levels.volts(lv, unit, "")
        fig += f" ({vv})" if vv else ""
        if ref and re_ is not None and abs(re_ - lv) > 1e-9:
            fig += f", {T.num(re_, 'dB', signed=True)} relative to {ref}"
        elif ref:
            fig += f" relative to {ref}"
        tl.append(f"{n}: {fig}")
    if "testLevels" in rec:
        row("Test levels", "; ".join(tl) or None, "no part with a test level")

    # band, weighting, detector, notch, guard and the reference of every dB figure
    # [design 11.1, 7.3; AES17 5.2.5, 5.2.7, 5.2.8]: the record's analysis, else the record's top, else the first
    # procedure's own (aes17 writes them in each)
    an = sub("analysis")
    own = [dict(r.get("record") or {}) for r in _results(res)]

    def first_of(key: str) -> Any:
        for src in (an, rec):
            if src.get(key) not in (None, ""):
                return src[key]
        return next((o[key] for o in own if o.get(key) not in (None, "")), None)
    band = first_of("band")
    if isinstance(band, dict) and _finite(band.get("loHz")) is not None and _finite(band.get("hiHz")) is not None:
        row("Band", f"{W.hz(_finite(band['loHz']))} to {W.hz(_finite(band['hiHz']))}")
    elif band is not None:
        row("Band", _flat(band, "band"))
    wt = first_of("weighting")
    if wt is not None:
        row("Weighting", _flat(wt))
    det = first_of("detector")
    if det is not None:
        row("Detector", _flat(det))
    notch = first_of("notch")
    if isinstance(notch, dict) and not notch.get("words") and _finite(notch.get("q")) is not None:
        notch = f"Q {T.num(_finite(notch['q']))}" + (f", {notch['shape']}" if notch.get("shape") else "")
    if notch is not None:
        row("Notch", _flat(notch))
    guard = _finite(first_of("guardHz"))
    if guard is not None:
        row("Guard round the tone", "±" + W.hz(guard))
    refs = first_of("dbReferences")
    if refs is not None:
        row("Reference of each dB figure", _flat(refs))
    rest("Analysis", an, ("band", "weighting", "detector", "notch", "guardHz", "dbReferences"))

    # L1 and L2 [AES17 6.2.1, 6.2.6; design 9.1]
    if levels.l1 is not None or levels.l2 is not None or "l1Dbfs" in rec or "l2V" in rec:
        l1 = levels.l1
        l1w = None
        if l1 is not None:
            vv = levels.volts(l1, "dBFS", "")
            l1w = T.num(l1, "dBFS") + (f" ({vv})" if vv else "")
        # a level the clock's gate showed as a dash [design 8.4] gives the gate's reason (app.dacanalyse "l1Why", "l2Why")
        row("Maximum input level (L1)", l1w, _plain_value(rec.get("l1Why")) or "only a bound, or not measured")
        l2w = W.volts(levels.l2) if levels.l2 is not None else None
        if l2w and len(levels.l2_by) > 1:
            l2w += " (" + ", ".join(f"{_CHANNEL_WORDS.get(c, c)} {W.volts(v)}" for c, v in levels.l2_by.items()) + ")"
        row("Maximum output level (L2)", l2w, _plain_value(rec.get("l2Why")) or "not measured")
    # full scale in volts [design 9.1, 12.7], the figure the volts beside every dBFS level are worked out from, and
    # where it came from
    if levels.gain_by or levels.l1 is not None or levels.l2 is not None or "l1Dbfs" in rec or "l2V" in rec:
        from .present_check import run_channels
        fsv = levels.full_scale_v("")
        fsw = None
        # each channel the run measured beside where its own figure came from: where one has none, or the two came from
        # different places, each is said on its own, as the volts beside its levels are worked out
        each = {c: (levels.full_scale_v(c), levels.full_scale_from(c)) for c in run_channels(res or {})}
        if len({src for _, src in each.values()}) > 1:
            fsw = "; ".join(f"{_CHANNEL_WORDS[c]} " + (f"{W.volts(v)}, {src}" if v is not None else "not known")
                            for c, (v, src) in each.items())
        elif fsv is not None:
            fsw = W.volts(fsv)
            per = {c: levels.full_scale_v(c) for c in ("L", "R") if c in levels.gain_by or c in levels.l2_by}
            if len(per) > 1 and len({round(v, 9) for v in per.values() if v is not None}) > 1:
                fsw += " (" + ", ".join(f"{_CHANNEL_WORDS[c]} {W.volts(v)}" for c, v in per.items()
                                        if v is not None) + ")"
            fsw += f", {levels.full_scale_from('')}"
        row("Full scale (the volts beside each dBFS level)", fsw, "not known: no gain measured, and L1 or L2 not known")

    # the capture rate as confirmed against the DAC's clock [design 7.1, 8.1]
    cap = sub("capture")
    capw = None
    conf = cap.get("confirmed") if isinstance(cap.get("confirmed"), dict) else None
    nom = _finite(_first((conf or {}).get("nominalHz"), cap.get("nominalHz")))
    if conf is not None:
        ppm = _finite(conf.get("offsetPpm"))
        # [design 8.4]: offsetPpm is the DAC's rate against the capture's (app.dacanalyse writes the fit's own ppm);
        # the capture against the DAC is its reciprocal
        if ppm is not None:
            ppm = (1.0 / (1.0 + ppm * 1e-6) - 1.0) * 1e6 if 1.0 + ppm * 1e-6 > 0 else None
        lab = _first(cap.get("label"), conf.get("label"))
        if nom is not None and ppm is not None:
            capw = (f"{T.num(nom, 'Hz', n=9)} nominal, {T.num(ppm, 'ppm', signed=True)} against the DAC's clock"
                    + (f" ({_words(lab)})" if lab else ""))
        else:
            capw = _flat(conf)
    elif nom is not None:
        capw = f"{T.num(nom, 'Hz', n=9)} (nominal; not confirmed: no clock fit in this result)"
    old = _first(rec.get("captureRate"), rec.get("captureRateConfirmed"))
    if capw is None and isinstance(old, dict):
        hz = _finite(_first(old.get("confirmedHz"), old.get("hz")))
        nom = _finite(old.get("nominalHz"))
        ppm = _finite(old.get("ppm"))
        if hz is not None:
            capw = T.num(hz, "Hz", n=9) + (f" (nominal {T.num(nom, 'Hz', n=9)})" if nom is not None else "")
        elif nom is not None:
            capw = T.num(nom, "Hz", n=9) + (f", {T.num(ppm, 'ppm', signed=True)} against the DAC's clock"
                                            if ppm is not None else "")
    elif capw is None and _finite(old) is not None:
        capw = T.num(_finite(old), "Hz", n=9)
    elif capw is None and parts:
        noms = sorted({int(p["captureRate"]) for p in parts.values() if _finite(p.get("captureRate"))})
        if noms:
            capw = ", ".join(T.num(x, "Hz", n=9) for x in noms) + " (nominal; the record holds no confirmation)"
    row("Analyzer sample rate as confirmed", capw)
    rest("Capture", cap, ("nominalHz", "confirmed", "label"))

    # the input range of each reading [design 11.1, 7.2]: the record's ranges, else the procedures' parts; a part named
    # such as "ladder:-20" is shown with the minus sign, as every figure a person reads
    rngs = []
    for n, e in sub("ranges").items():
        e = e if isinstance(e, dict) else {}
        f = _finite(e.get("range"))
        if f is None:
            continue
        w = T.num(f, "dBV", signed=True)
        seq = [_finite(x) for x in (e.get("sequence") or []) if _finite(x) is not None]
        if len(seq) > 1:
            w += " (ranges tried " + ", ".join(T.num(x, "dBV", signed=True) for x in seq) + ")"
        for which in ("up", "again"):
            if _finite(e.get(which)) is not None:
                w += f", {which} {T.num(_finite(e[which]), 'dBV', signed=True)}"
        rngs.append(f"{n}: {w}")
    rngs += [f"{n}: " + T.num(_finite(p["range"]), "dBV", signed=True) for n, p in parts.items()
             if _finite(p.get("range")) is not None and n not in sub("ranges")]
    row("Input ranges", "; ".join(rngs) if rngs else None)

    # each spectrum's points and averages [design 11.1; Heinzel 2002, sections 9, 10]
    for n, e in sub("points").items():
        e = e if isinstance(e, dict) else {}
        bits = []
        fr, cr, rs_ = _finite(e.get("frames")), _finite(e.get("captureRate")), _finite(e.get("readingS"))
        if fr is not None:
            bits.append(_figure(fr, "frames") + (f" captured at {_figure(cr, 'Hz')}" if cr is not None else "")
                        + (f" for {T.num(rs_, 's')}" if rs_ is not None else ""))
        pf, gf, av = _finite(e.get("periodFrames")), _finite(e.get("gridFs")), _finite(e.get("averages"))
        if pf is not None:
            bits.append(f"spectra of {_figure(pf, 'points')}" + (f" at {_figure(gf, 'Hz')}" if gf is not None else "")
                        + (f", {_figure(av)} {'average' if av == 1 else 'averages'}" if av is not None else ""))
        else:
            bits.append("no grid, so no spectrum of whole periods")
        if e.get("split"):
            bits.append(f"split by {_words(e['split'])}")
        # [design F4/F5 5]: the remainder's power average, its overlap in percent and the averages that count for its
        # scatter, worded as for averages each its own capture (overlap 0 %, the count as set), so the two read alike.
        # The figures are the band sums' default block's; a procedure that reads a narrow band in longer blocks (fewer
        # of them) has its own beside, by name
        ov, eff = _finite(e.get("overlapPct")), _finite(e.get("effectiveAverages"))
        if ov is not None and eff is not None:
            bits.append(f"remainder at the default block: {_averaging_words(e)}")
        elif "overlapPct" in e:
            bits.append("remainder: " + T.dash("the part was not split, so no overlap or effective averages"))
        # the block the low-pass sums from 20 Hz read a short record with [design F4/F5 5; AES17 5.2.5], said once: the
        # checks K1 and K5 name the same block among their own
        lp = e.get("lowpassBlock") if isinstance(e.get("lowpassBlock"), dict) else None
        lp_points = None
        if lp is not None and _finite(lp.get("effectiveAverages")) is not None:
            bits.append(f"remainder through the low-pass, its band from 20 Hz: {_averaging_words(lp)}")
            lp_points = _finite(lp.get("remainderPoints"))
        # (not named "own": first_of above reads the procedures' records by that name)
        for ob in e.get("ownBlocks") or []:
            if (isinstance(ob, dict) and lp_points is not None and ob.get("procedure") in LOWPASS_BLOCK_PROCEDURES
                    and _finite(ob.get("remainderPoints")) == lp_points):
                continue
            if isinstance(ob, dict) and _finite(ob.get("effectiveAverages")) is not None:
                bits.append(f"read by {_procedure_title(str(ob.get('procedure') or ''))} in longer blocks: "
                            f"{_averaging_words(ob)}")
        left = _flat({k: v for k, v in e.items() if k not in ("frames", "captureRate", "readingS", "periodFrames",
                                                              "gridFs", "averages", "periods", "split",
                                                              "remainderBlocks", "remainderPoints", "overlapPct",
                                                              "effectiveAverages", "ownBlocks", "lowpassBlock")})
        if left:
            bits.append(left)
        row(f"Points of {n}", "; ".join(bits))

    # the difference between ranges [design 7.2 items 2, 4] (the analyzer in loopback is the characterisation's
    # [design 7.6], shown with its standings)
    if "twoRanges" in rec:
        two = sub("twoRanges")
        if two:
            for n, e in two.items():
                row(f"Difference between ranges, {n}", _flat(e))
        else:
            row("Difference between ranges", None, "no part was read on two ranges in this run")

    # the user's answers of [design 6.3]
    answers = sub("answers")
    for key, name, unit in (("shownRate", "Rate the DAC shows", ""), ("shownFormat", "Format the DAC shows", ""),
                            ("volume", "Volume as set", ""), ("fullScaleV", "Rated full-scale output", "V"),
                            ("shows", "What the DAC shows and how it is set", "")):
        # (one rule for every answer, since 0.29.0: a row for an answer the run kept, "— (not given)" for one kept
        # empty, the format's "Not asked" as that; an answer the run never kept has no row)
        if key not in answers and key not in rec:
            continue
        v = _first(answers.get(key), rec.get(key))
        if key == "fullScaleV" and _finite(v) == 0:
            v = None                                   # [design 12.2]: optional, 0 means not given
        if key == "shownFormat" and v == "Not asked":
            v = None                                   # (the choice that stands for none: not entered, 0.39.0)
        # (a person's typed words, as typed: never read as a sample format or a figure)
        row(name, _typed(v) if key in ("shownRate", "volume", "shows") else _plain_value(v, unit), NOT_ENTERED)
    # (0.25.0: the filter, mode and firmware the DAC shows, in three fields; a record of an earlier version has the one above)
    for key, name in (("shownFilter", "DUT filter"), ("shownMode", "DUT mode"), ("shownFirmware", "DUT firmware")):
        if key in answers:
            row(name, _typed(answers.get(key)), NOT_ENTERED)
    rest("Answers", answers, ("shownRate", "shownFormat", "volume", "fullScaleV", "shows", "shownFilter", "shownMode", "shownFirmware"))

    # the playback chain [design 11.1]: system version, device, transport, sole use held; for files, the player
    pb = sub("playback")
    if pb.get("system"):
        row("System version", _said(pb["system"]))
    conn = _first(pb.get("transport"), dev_d.get("transport"))
    if conn:
        row("The device's connection", _said(conn))
    rb = sub("readback")
    sole = _first(rb.get("soleUse"), rec.get("soleUse"), pb.get("soleUse"))
    row("Sole use of the device", None if sole is None else ("held" if sole else "not held"),
        "not known on this route" if route.lower().startswith("test files") else NOT_RECORDED)
    if pb.get("player") or route.lower().startswith("test files"):
        row("Playback mode", _said(TM.choice_label("dac", "player", pb["player"]) if isinstance(pb.get("player"), str) else pb.get("player")), "not named")
    if pb.get("conversion"):
        row("Player conversion", _said(TM.choice_label("dac", "conversion", str(pb["conversion"]))))
    # (since 0.30.0: the device the program played the files to itself, and each read-back before they played)
    if pb.get("playedTo"):
        row("Played to", _said(pb["playedTo"]))
    if pb.get("readBack"):
        row("Read back before the files played", _plain_value(pb["readBack"]))
    rest("Playback", pb, ("system", "device", "transport", "soleUse", "player", "conversion", "playedTo", "readBack"))

    # the DAC's settings as described [design 11.1, 6.3] (what it shows and its volume are the answers above)
    ds = sub("dacSettings")
    if ds.get("output"):
        row("The DAC's output", _flat(ds["output"]))
    ctl = _first(ds.get("control"), first_of("control"))
    if ctl is not None:
        row("The DAC's volume control", _flat(ctl))
    for key, name in (("shows", "What the DAC shows and how it is set"), ("volume", "Volume as set")):
        if ds.get(key) not in (None, "") and ds.get(key) != answers.get(key):
            row(f"{name} (the DAC's settings)", _typed(ds[key]))
    rest("The DAC's settings", ds, ("output", "control", "shows", "volume"))
    # [AES17 4.4; design errata E11]: the DAC's emphasis setting as stated
    if "emphasis" in rec:
        emph = str(rec.get("emphasis") or "").strip()
        row("Emphasis", None if emph.lower() == NOT_STATED else emph or None, NOT_ENTERED)

    # the power arrangement [design 11.1; AES17 4.2]
    power = sub("power")
    supply = _first(power.get("supply"), rec.get("supply"))
    if supply is None:
        for r in _results(res):
            supply = (r.get("record") or {}).get("supply") or None
            if supply:
                break
    row("The DAC's supply", _said(supply), NOT_ENTERED)
    mv = _finite(_first(power.get("mainsV"), rec.get("mainsV")))
    row("Mains voltage", T.num(mv, "V") if mv else None, NOT_ENTERED)
    comp = _first(power.get("computer"), rec.get("computer"))
    row("The computer", None if comp == "Not stated" else _said(TM.choice_label("dac", "computer", comp) if isinstance(comp, str) else comp), NOT_ENTERED)
    mhz = _finite(power.get("mainsHz"))
    if mhz:
        row("Mains frequency", T.num(mhz, "Hz"))
    rest("Power", power, ("supply", "mainsV", "computer", "mainsHz"))
    # [AES17 4.1, 4.5]: the room temperature and the warm-up, as stated (the program does not time the warm-up)
    if "temperatureC" in rec:
        tc = _finite(rec.get("temperatureC"))
        row("Room temperature", T.num(tc, "°C") if tc is not None and tc > 0 else None, NOT_ENTERED)
    if "warmUp" in rec:
        wu = rec.get("warmUp") if isinstance(rec.get("warmUp"), dict) else {}
        mins = _finite(wu.get("statedMin"))
        timed = bool(wu.get("timed"))
        # 0 min reads as not stated, as dac.meas.aes17.condition_departures and the setting's label take it
        # [AES17 4.5]
        text = None if mins is None or mins <= 0 else \
            f"{T.num(mins, 'min')}, " + ("timed by the program" if timed else WARM_UP_WORDS)
        row("Warm-up", text, NOT_ENTERED)

    # the clock offset and drift [design 8.4, 10.2 X18] (the result's fit; the record's copy names the part it came
    # from)
    clock = dict(d.get("clock") or {})
    rclock = sub("clock")
    ppm = _finite(_first(clock.get("ppm"), rclock.get("ppm")))
    clab = _first(clock.get("label"), rclock.get("label"))
    row("Clock offset, DAC against analyzer",
        (T.num(ppm, "ppm", signed=True) + (f" ({_words(clab)})" if clab else "")) if ppm is not None else None,
        "no clock fit in this result")
    drift = _finite(_first(clock.get("driftPpmPerS"), rclock.get("driftPpmPerS")))
    row("Clock drift", T.num(drift, "ppm/s", signed=True) if drift is not None else None, "no clock fit in this result")
    sigma = _finite(_first(clock.get("sigmaNs"), rclock.get("sigmaNs")))
    row("Timing scatter (sigma)", _time_words(sigma) if sigma is not None else None,
        "fewer than two blocks, or no clock fit in this result")
    leak = _finite(_first(clock.get("leakageDbc"), rclock.get("leakageDbc")))
    if leak is not None:
        row("Leakage the scatter implies", T.num(leak, "dBc"))
    frm = _first(clock.get("fromPart"), rclock.get("fromPart"))
    if frm:
        row("Clock fitted on", _flat(frm))
    gate = clock.get("gate") or {}
    if isinstance(gate, dict) and (gate.get("note") or gate.get("reason")):
        row("Clock gate (8.4)", _words(gate.get("note") or gate.get("reason")))
    rest("Clock", rclock, ("ppm", "driftPpmPerS", "sigmaNs", "leakageDbc", "fromPart", "label", "gate"))

    # the departures from the standard, by clause [design 11.1; design 0, rule 3]: the record's, else gathered from the
    # readings themselves, so the row never says "none" while a reading departs
    if "departures" in rec:
        deps = rec.get("departures")
        if not deps:
            deps = {}
            for result in _results(res):
                for r in _readings(result):
                    for dep in r.get("departures") or ():
                        m = re.match(r"^(AES17\s+[0-9][0-9.]*[a-z]?|SB\s+[A-Z0-9.]+|[0-9]+\.[0-9.]+)\s*:", str(dep))
                        lst = deps.setdefault(m.group(1).strip() if m else "other", [])
                        if str(dep) not in lst:
                            lst.append(str(dep))
        if isinstance(deps, dict) and deps:
            for clause, texts in deps.items():
                ts = texts if isinstance(texts, (list, tuple)) else [texts]
                row(f"Departures, {clause}", "; ".join(_words(t) for t in ts if t) or None)
        elif isinstance(deps, (list, tuple)) and deps:
            row("Departures", "; ".join(_words(t) for t in deps if t))
        else:
            row("Departures from the standard", "none in this result's readings")

    # the path sentence [design 6.4]
    row("Path", _plain_value(_first(d.get("sentence"), rec.get("sentence"))))

    # what the analysis found (a mute suspected [AES17 6.4.2; design 10.1], the polarity, the volume rule
    # [design 9.3]), and its notes
    for n, e in sub("found").items():
        row(f"Found: {_key_name(str(n))}", _flat(e))
    notes = rec.get("notes")
    for nt in (notes if isinstance(notes, (list, tuple)) else [notes] if notes else []):
        w = _flat(nt)
        if w:
            row("Note", w)

    # the project's DSD runs at other rates [design 10.3 S10]: each rate by its name, its figures by theirs, a channel
    # each (the whole readings stay in the record and the CSV)
    def by_rate(v: Any) -> Optional[str]:
        from dac.meas.dsd import _rate_words
        out = []
        for rate, figs in (v.items() if isinstance(v, dict) else []):
            hz = _finite(rate)
            name = _rate_words(int(round(hz))) if hz else str(rate)      # (as the table across the DSD rates has it)
            got = []
            for k, x in (figs.items() if isinstance(figs, dict) else []):
                if k == "readings" or not isinstance(x, dict):
                    continue
                rd = [r for c in ("L", "R") for r in [(((figs.get("readings") or {}).get(k) or {}).get(c))] if isinstance(r, dict)]
                unit = next((str(r.get("unit")) for r in rd if r.get("unit")), "V" if k == "sacdV" else "")
                label = next((str(r.get("label")) for r in rd if r.get("label")), k)
                # (a bound with its sign, rounded outward, as the reading stored it)
                bound = {c: str((((figs.get("readings") or {}).get(k) or {}).get(c) or {}).get("bound") or "") for c in ("L", "R")}
                each = ", ".join((f"{bound[c]} " if bound[c] in ("<", ">") else "")
                                 + f"{T.num(_finite(x[c]), unit, toward=T.TOWARD.get(bound[c]))} ({c})"
                                 for c in ("L", "R") if _finite(x.get(c)) is not None)
                if each:
                    got.append(f"{label}: {each}")
            out.append(f"{name}, " + ("; ".join(got) if got else "no figure"))
        return "; ".join(out) or None
    if "dsdRates" in rec:
        row("Output at 0 dB SA-CD, by DSD rate", by_rate(rec["dsdRates"]))
    if "dsdRateFigures" in rec:
        row("Figures at each DSD rate", by_rate(rec["dsdRateFigures"]))

    # every other entry, flattened under its own name: nothing the analysis adds is lost; read back from the system
    # shows what is not its sole use
    for k, v in rec.items():
        if k in RECORD_READ:
            continue
        if k == "response" and isinstance(v, dict):
            rows += _sweep_rows(v)
            continue
        if k == "readback" and isinstance(v, dict):
            v = {x: y for x, y in v.items() if x != "soleUse"}
        if k == "header" and isinstance(v, dict):
            # [design 11.1]: a result saved before the analysis left it out still holds the files' folder, a path
            # that names the person: never printed
            v = {x: y for x, y in v.items() if x != "folder"}
        if k in ("broken", "glitches") and isinstance(v, list):
            # (each flag's figures, kept for a program: its words beside them say them)
            v = [{x: y for x, y in e.items() if x != "flags"} if isinstance(e, dict) else e for e in v]
        w = ((_header_words(v) if k == "header" and isinstance(v, dict) else _repeat_words(v) if k == "repeat" and isinstance(v, dict) else "")
             or _flat(v, k))
        if w:
            rows.append([_words(_key_name(k, top=True)), _words(w), ""])
    return rows


def _sweep_rows(v: dict) -> List[List[str]]:
    """Impulse & step response: the sweep, the band it covers and the DAC's clock as the marks gave it. Its figures are
    in the tables above, whole in the CSV and in the run."""
    lay, band, marks = (v.get(k) if isinstance(v.get(k), dict) else {} for k in ("layout", "bandHz", "marks"))
    out = []
    window, echo = _finite(v.get("windowMs")), _finite(v.get("secondEchoMs"))
    if window is not None:
        out.append(["Time window", f"{T.num(window / 1000.0, 's')} before and after the peak", ""])
    way = str(v.get("direction") or "Up")
    out.append(["Sweep direction", way + (f" (second harmonic's echo: {T.num(echo / 1000.0, 's')} {'after' if way == 'Down' else 'before'} "
                                          "the peak)" if echo is not None else ""), ""])
    if band_of(v):
        out.append(["Band of the response", band_of(v), ""])
    ppm, apart = _finite(marks.get("ppm")), _finite(marks.get("apartS"))
    if ppm is not None:
        out.append(["DAC clock from the marks", f"{T.num(ppm, 'ppm', signed=True)} re the analyzer"
                    + (f", over {T.num(apart, 's')}" if apart is not None else ""), ""])
    sure = [x for x in (_finite(k.get("sigmaFrames")) for k in marks.get("silences") or [] if isinstance(k, dict)) if x is not None]
    if sure:
        out.append(["Sweep timing uncertainty", f"{T.counted(max(sure), 'sample')} of the file (1 σ)", ""])
    return out


def band_of(rec: dict) -> str:
    """The band the impulse and step response covers, of its record: "26 Hz to 24 kHz, rolling off to zero at 28.8 kHz", or
    "" where the run read none."""
    band = rec.get("bandHz") if isinstance(rec.get("bandHz"), dict) else {}
    lo, full, zero = (_finite(band.get(k)) for k in ("from", "fullTo", "zeroFrom"))
    if lo is None or full is None or zero is None:
        return ""
    return f"{T.num(lo, 'Hz')} to {T.num(full / 1000.0, 'kHz')}, rolling off to zero at {T.num(zero / 1000.0, 'kHz')}"


def _repeat_words(v: dict) -> str:
    """A reading read again (an earlier record's "repeat": its label, unit and each reading by channel), as a person
    reads it: "THD+N, 4 readings: L −115.55, −115.58 dB; R −115.57, −115.58 dB". "" where it holds none."""
    rs = [r for r in v.get("readings") or [] if isinstance(r, dict)]
    if not rs:
        return ""
    unit = str(v.get("unit") or "")
    by, vals = {}, {}
    for r in rs:                                       # (every reading kept, one with no figure as "—": none left out)
        x = _finite(r.get("value"))
        by.setdefault(str(r.get("channel") or ""), []).append(T.num(float(x), "", n=5).strip() if x is not None else "—")
        vals.setdefault(str(r.get("channel") or ""), []).append(x)
    if _FOR_WINDOW.get():
        # (every reading of the list at one place, the finest any of them is written at, each from its own value:
        # "−115.50, −115.53"; a figure the place would give more than three decimals it lacks: the list as it is)
        dps = [len(x.split(".")[1]) if "." in x else 0 for xs in by.values() for x in xs if x != "—"]
        if dps and len(set(dps)) > 1 and max(dps) - min(dps) <= FG.MAX_GAIN:
            places = max(dps)
            by = {c: [FG.fixed(v, places) if v is not None else "—" for v in vals[c]] for c in by}
    each = "; ".join((f"{c} " if c else "") + ", ".join(xs) + (f" {unit}" if unit else "") for c, xs in by.items())
    return f"{v.get('label') or 'The reading'}, {len(rs)} readings: {each}"


def _header_words(v: dict) -> str:
    """The test files' headers as a person reads them: each channel's file, how it was known, whether its check held,
    its smallest margin; the reader's own internals (sample positions, its clock fit, the symbols) left to the record.
    "" where the header holds no reads (then it is printed as kept)."""
    reads = v.get("reads") if isinstance(v.get("reads"), dict) else {}
    out = []
    for side, x in reads.items():
        if not isinstance(x, dict):
            continue
        bits = [f"file {x['number']}"] if x.get("number") is not None else []
        if x.get("namedBy"):
            bits.append("known by its header" if x["namedBy"] == "header" else f"known by its {_words(str(x['namedBy']))}")
        if x.get("checkOk") is not None:
            bits.append("its header's check held" if x["checkOk"] else "its header's check failed")
        m = [_finite(a) for a in x.get("marginsDb") or []]
        if m:                                          # (every margin, the smallest first named: none left out)
            ok = [a for a in m if a is not None]
            bits.append((f"its smallest margin {T.num(min(ok), 'dB')}, " if ok else "") + "its margins "
                        + ", ".join(T.num(a, "dB") if a is not None else "—" for a in m))
        if x.get("inverted"):
            bits.append("read inverted")
        # (where the file's signal starts, as the capture frame found unrounded, and how far its pilot's edge could be
        # off: figures a program reads, kept as 0.17.0 gave them)
        if _finite(x.get("startExact")) is not None:
            bits.append(f"its signal from capture frame {T.sig(float(x['startExact']), 9)}")
        if _finite(x.get("edgeErrorS")) is not None:
            bits.append(f"its pilot's edge {_time_words(float(x['edgeErrorS']) * 1e9)} from the clock fit's phase")
        if x.get("words"):
            bits.append(str(x["words"]))
        out.append(f"{side}: " + ", ".join(bits))
    return "; ".join(out)


# a signal's parameters as its stored description names them in code ("(offset_lsb 4190000)"), said in words
_PARAM_WORDS = {"offset_lsb": lambda v: f"offset {v} LSB", "record_s": lambda v: f"record {v} s",
                "under_tone": lambda v: "under a tone" if v == "True" else "alone",
                "hi_hz": lambda v: f"up to {v} Hz", "lo_hz": lambda v: f"from {v} Hz",
                "periodic": lambda v: "periodic" if v == "True" else "not periodic",
                "offset": lambda v: "on an offset" if v == "True" else "no offset",
                "name": lambda v: __import__("app.dacsource", fromlist=["part_words"]).part_words("pair:" + v)[len("Two tones, "):]}
_SIGNAL_KINDS = {"lowbits": "low bits", "pair": "two tones", "lowtone": "low-level tone", "sublsb": "tone under one LSB",
                 "ratecheck": "rate check", "jtest": "J-test", "sigmod": "signal modulation tone", "staircase": "staircase",
                 "toggle": "toggled bits", "multitone": "multitone", "polarity": "polarity", "response": "logarithmic sweep", "three-tone": "three tones"}


def _signal_words(desc: str, notes: Sequence[str]) -> str:
    """A signal's stored description as the record prints it: its parameters in words, never their code names; and a
    signal its notes say is undithered whatever the spec asks never said to carry the spec's dither."""
    def each(kv: str) -> str:
        k, _, v = kv.strip().partition(" ")
        v = v.strip()
        if k in _PARAM_WORDS:
            return _PARAM_WORDS[k](v)
        toks = k.split("_")
        if len(toks) > 1 and toks[-1].lower() in _KEY_WORDS:   # (a unit's code at the key's end: after the figure)
            return f"{' '.join(toks[:-1])} {v} {_KEY_WORDS[toks[-1].lower()]}".strip()
        return f"{k.replace('_', ' ')} {v}".strip()

    def one(m: "re.Match") -> str:
        # (each "key value" of the bracket, several of them where the description keeps several)
        return "(" + ", ".join(each(kv) for kv in m.group(1).split(", ")) + ")"
    desc = re.sub(r"\(((?:[a-z]+(?:_[a-z]+)* [^(),]*)(?:, [a-z]+(?:_[a-z]+)* [^(),]*)*)\)",
                  lambda m: one(m) if "_" in m.group(1) or re.match(r"(?:hi_hz|lo_hz|periodic|name|offset) ", m.group(1)) else m.group(0), desc)
    if desc.startswith("response,"):                  # (its notes say the sweep, its frequencies and its times)
        desc = re.sub(r" \(f1 [^()]*\),", "", desc)
    # (a signal's kind by its name, never the generator's code: "lowbits" is low bits, "pair" two tones)
    desc = re.sub(r"^([a-z]+(?:-[a-z]+)*)(?=,)", lambda m: _SIGNAL_KINDS.get(m.group(1), m.group(1)), desc)
    if any(str(x).startswith("Undithered whatever the spec asks") for x in notes):
        desc = desc.replace(", TPDF dither,", ", undithered,")
    return desc


def _notes_of(readings: Iterable[dict]) -> List[str]:
    """Each reading's notes (band, weighting, detector, notch, guard, reference of the dB) and its standing's sentence,
    once each."""
    out: List[str] = []
    seen: Dict[str, Tuple[int, str]] = {}
    for r in readings:
        lab = label(r)
        ch = str(r.get("channel") or "")
        bits = [str(n) for n in (r.get("notes") or ())]
        st = (r.get("standing") or {}).get("text")
        if st:
            bits.append(str(st))
        if _FOR_WINDOW.get() and r.get("bound") in ("<", ">") and _finite(r.get("value")) is not None:
            # (the floor a bound stands at, as the bound's own cell writes it: "< −147 dBc", never "−148" beside it)
            v = float(r["value"])
            bits = [_UNDER_NOISE.sub(lambda m: f"Under the noise ({T.bound(r['bound'], v, m.group(2))})"
                                     if abs(float(m.group(1).replace("−", "-")) - v) <= 0.5 * 10.0 ** -len((m.group(1).split(".") + [""])[1]) + 1e-9
                                     else m.group(0), b) for b in bits]   # (only where it is that same figure, to the nearest)
        if not bits:
            continue
        line = _words(f"{lab}{(' (' + _CHANNEL_WORDS[ch] + ')') if ch else ''}: " + "; ".join(bits))
        key = line.split(": ", 1)[1] + "|" + lab
        if key in seen:
            # (the window's: a note one channel's and now said once for both says so, never the first channel's alone)
            at = seen[key]
            if _FOR_WINDOW.get() and ch and at[1] and at[1] != ch:
                out[at[0]] = _words(f"{lab} (both channels): " + out[at[0]].split(": ", 1)[1])
                seen[key] = (at[0], "")
            continue
        seen[key] = (len(out), ch)
        out.append(line)
    return out


def aes17_notes(res: Optional[dict]) -> List[str]:
    """What every AES17 result states once ([design 11.1]; each procedure's record "aes17Notes": dBFS against 2^(n-1)
    where [AES17 3.9, 3.12.1] put full scale at the highest code [design errata, "Full scale"], and the dither's
    generator), once for the whole result: printed in the record's notes and the CSV, never as a departure."""
    out: List[str] = []
    for result in _results(res):
        for n in (result.get("record") or {}).get("aes17Notes") or ():
            w = _words(n)
            if w and w not in out:
                out.append(w)
    return out


def _sections(res: Optional[dict], pair: bool = False) -> List[dict]:
    """The result as blocks {title, rows, notes, once}: the headline readings, each procedure's other readings and
    checks, the path checks, the record. pair: each row's two channels written to one place (the window's); once: the
    rows that are one figure with no channel of its own."""
    token = _FOR_WINDOW.set(bool(pair))
    try:
        return _sections_of(res, pair)
    finally:
        _FOR_WINDOW.reset(token)


def _sections_of(res: Optional[dict], pair: bool) -> List[dict]:
    levels = _Levels(res)
    blocks: List[dict] = []
    hl, taken = _headline_readings(res)
    if hl:
        rs = [r for _, group in hl for r in group]
        once: List[int] = []
        blocks.append({"title": "Headline readings", "rows": _rows_of(rs, levels, pair, once), "notes": _notes_of(rs), "once": once})
    paths = [_json(p) for p in (_dac(res).get("paths") or []) if p is not None]
    in_paths = {(str(p.get("name")), str(p.get("word")), str(p.get("detail"))) for p in paths}
    unasked: List[str] = []
    for i, result in enumerate(_results(res)):
        rs = [r for j, r in enumerate(_readings(result)) if (i, j) not in taken]
        checks = [_json(c) for c in (result.get("checks") or [])
                  if (str(_json(c).get("name")), str(_json(c).get("word")), str(_json(c).get("detail"))) not in in_paths]
        if rs and not checks and all(_is_dash(r) and str(r.get("reason") or "") == NOT_MEASURED for r in rs):
            # a procedure this run did not ask for: named once with the others, not a dash for each of its readings
            unasked.append(_procedure_title(str(result.get("procedure") or "")))
            continue
        once = []
        rows = _rows_of(rs, levels, pair, once) + [row for c in checks for row in _check_rows(c)]
        if not rows:
            continue
        notes = ([_words(TM.shown_words(result["summary"]))] if result.get("summary") else []) + _notes_of(rs)
        # (a figure a check's words or a note give stays as written there: a sentence's figure is never rewritten to a
        # cell's, which may be another quantity with the same digits, a tolerance or a threshold)
        blocks.append({"title": _procedure_title(str(result.get("procedure") or "")), "rows": rows, "notes": notes, "once": once})
    if unasked:
        blocks.append({"title": NOT_ASKED_TITLE, "rows": [[NOT_ASKED_LABEL, _words("; ".join(unasked)), ""]],
                       "notes": [NOT_ASKED_NOTE]})
    if paths:
        sentence = _dac(res).get("sentence")
        blocks.append({"title": "Path checks (section 6)", "rows": [row for p in paths for row in _check_rows(p)],
                       "notes": [_words(sentence)] if sentence else []})
    rec = _record_rows(res, levels)
    if pair:
        rec = [[_for_window_text(str(x)) if i and not TM.is_typed(x) else x for i, x in enumerate(row)] for row in rec]
    blocks.append({"title": "The record (11.1)", "rows": rec, "notes": aes17_notes(res)})
    return blocks


# ---------------------------------------------------------------------------------------------------------------------
# The public functions
# ---------------------------------------------------------------------------------------------------------------------

def readings_rows(res: dict) -> List[List[str]]:
    """[label, L, R] rows: the headline readings in res["dac"]["headline"] order, then the other readings grouped by
    procedure (each departure a row of its own under its reading, then the procedure's checks), then the path checks
    (name, word: detail), then the record of [design 11.1]. A reading without a channel fills L and leaves R empty."""
    return [list(r) for b in _sections(res) for r in b["rows"]]


# (0.50.0) Three-tone's four totals: a rule grades each by its unrounded figure, as the analogue page's readings table
# keeps them (app.readings, Three-tone): a range's upper end, the most the products can make; a bound or a figure as read
THREE_GRADED = ("threeImd", "threeD2", "threeD3", "threeBeat")
THREE_TONES = ("threeTone1", "threeTone2", "threeTone3")      # its tones' levels (_Levels.volts)
THREE_OPEN_WORDS = "its range has no upper end, so it is not judged against a maximum"


def three_open_range(r: dict) -> Optional[float]:
    """The lower end of a Three-tone total's range that has none at the top ([lo, null]: what the products under the
    noise could add not known); None for every other reading."""
    iv = r.get("interval") if r.get("key") in THREE_GRADED else None
    if not iv or len(iv) < 2 or iv[1] is not None:
        return None
    return _finite(iv[0]) if iv[0] is not None else _finite(r.get("value"))


def graded_raw(res: dict, rows: Sequence[Sequence[str]]) -> Tuple[Dict[Tuple[str, str], float], Dict[Tuple[int, str], float]]:
    """({(label, channel): value}, {(row, channel): value}) of what a rule grades for each Three-tone total in rows
    (readings_rows' rows of res), where it is not the printed figure: the upper end of a range (its interval), else the
    bound or the figure unrounded. Empty for a run without Three-tone."""
    raw: Dict[Tuple[str, str], float] = {}
    raw_rows: Dict[Tuple[int, str], float] = {}
    got = next((r for r in _results(res) if r.get("procedure") == "spectra.three_tone"), None)
    if got is None:
        return raw, raw_rows
    for key in THREE_GRADED:
        for r in _readings(got):
            if r.get("key") != key or _is_dash(r) or r.get("channel") not in ("L", "R"):
                continue
            lab = label(r)
            at = next((i for i, row in enumerate(rows) if row and row[0] == lab), None)
            iv = r.get("interval")
            # (a range with no upper end: its lower end, which its cell gives as a ">" bound: never a maximum's pass)
            lo = three_open_range(r)
            v = lo if lo is not None else _finite(iv[1]) if iv and len(iv) > 1 and iv[1] is not None else _finite(r.get("value"))
            if at is None or v is None:
                continue
            raw[(lab, r["channel"])] = v
            raw_rows[(at, r["channel"])] = v
    return raw, raw_rows


def graded_values(res: dict) -> Tuple[List[List[str]], Dict[Tuple[int, str], float], Dict[Tuple[int, str], Tuple[float, float]],
                                      Dict[Tuple[int, str], str]]:
    """(0.52.0) What a limit grades on each row of readings_rows (the same rows, made the same way): (rows, {(row,
    channel): the reading's own figure, unrounded}, {(row, channel): (low, high)} for a reading given as a range, its
    interval's two ends), {(row, channel): the reading's own unit} where its cell prints it in another (a time in ns
    printed in ps: graded in ns, the unit a limit on it is given in). A bound's figure is its own (the cell says which
    side), a Three-tone total whose range has no upper end its lower end (its cell a ">" bound). A reading given in
    words has none: it is graded as its cell prints it. For grading alone: runs side by side keep graded_raw's."""
    from dac.meas import aes17 as A17
    token = _ROW_SOURCES.set({})
    try:
        blocks = _sections(res)
        src = _ROW_SOURCES.get()
    finally:
        _ROW_SOURCES.reset(token)
    rows = [r for b in blocks for r in b["rows"]]
    vals: Dict[Tuple[int, str], float] = {}
    ranges: Dict[Tuple[int, str], Tuple[float, float]] = {}
    units: Dict[Tuple[int, str], str] = {}
    for i, row in enumerate(rows):
        for c, r in (src.get(id(row)) or {}).items():
            r = _json(r)
            if _is_dash(r) or A17.reading_word(r) is not None:
                continue
            if str(r.get("unit") or "") == "ns":
                units[(i, c)] = "ns"                     # (0.52.0, G3) graded in its own unit, never as printed in ps
            lo = three_open_range(r)
            iv = r.get("interval")
            if lo is not None:
                vals[(i, c)] = lo
            elif (iv and len(iv) > 1 and _finite(iv[0]) is not None and _finite(iv[1]) is not None
                  and r.get("bound") not in ("<", ">")):
                ranges[(i, c)] = (_finite(iv[0]), _finite(iv[1]))
                vals[(i, c)] = _finite(r.get("value"))
            else:
                vals[(i, c)] = _finite(r.get("value"))
    return [list(r) for r in rows], vals, ranges, units


def headline(res: dict) -> Optional[dict]:
    """{"text", "good"} as app.headline.headline answers: the first headline reading with its standing. "good" is
    empty: a DAC result carries no yardstick and no grade [design 11.3, 1.2]."""
    if not res:
        return None
    hl, _ = _headline_readings(res)
    levels = _Levels(res)
    text = ""
    for _key, rs in hl:
        chans = {str(r.get("channel") or ""): r for r in rs}
        shown = [r for r in rs if not _is_dash(r)] or rs
        lab = label(min(shown, key=_claim))
        if "" in chans:
            text = f"{lab}: {cell(chans[''], levels)}"
        else:
            cells = {c: cell(chans[c], levels) for c in ("L", "R") if c in chans}
            if len(cells) == 2 and cells["L"] == cells["R"]:
                text = f"{lab}: {cells['L']} on both channels"
            else:
                text = f"{lab}: " + ", ".join(f"{v} on the {_CHANNEL_WORDS[c]}" for c, v in cells.items())
        judged = [r for r in shown if (r.get("standing") or {}).get("text")]
        if judged:
            # the most limited channel's sentence; between two verified, the one with the range its own lies in
            worst = max(judged, key=lambda r: (STANDING_RANK.get((r.get("standing") or {}).get("word"), 0),
                                               bool(r.get("vectorRange"))))
            said = str(worst["standing"]["text"])
            vr = worst.get("vectorRange")
            if vr and len(vr) > 1 and _finite(vr[1]) is not None:
                # the cell prints the range's ends: the sentence keeps why, and the ends are said once
                lo = _finite(vr[0]) if vr[0] is not None else -math.inf
                said = said.replace(S.range_clause(-math.inf if lo is None else lo, _finite(vr[1])), "")
            text = text.rstrip(".") + ". " + said
        break
    if not text:
        text = str(res.get("summary") or "")
    text = _words(text)
    if text and not text.endswith((".", "?", "!")):
        text += "."
    return {"text": text, "good": ""}


FULL_XTALK_VIEW = "crosstalk-full"
_FULL_XTALK_KEY = re.compile(r"^crosstalkFull:(\d+(?:\.\d+)?)$")


def full_crosstalk_view(res: Optional[dict]) -> Optional[dict]:
    """A crosstalk sweep's readings at full level, at the tone (crosstalkFull:<Hz>), as a view of their own: a curve each
    channel that heard them, a bound ringed as every bound is (its sign in `bounds`), drawn from the readings the run
    kept (nothing stored changes); None where the run read none."""
    by: Dict[str, List[Tuple[float, dict]]] = {}
    for result in _results(res):
        for r in _readings(result):
            m = _FULL_XTALK_KEY.match(str(r.get("key") or ""))
            if m and r.get("channel") in ("L", "R"):
                by.setdefault(str(r["channel"]), []).append((float(m.group(1)), r))
    if not by:
        return None
    series = []
    for c in ("L", "R"):
        pts = sorted(by.get(c) or [], key=lambda t: t[0])
        if not pts:
            continue
        series.append({"key": f"crosstalkFull:{c}", "label": f"Crosstalk into {c}, at full level", "view": FULL_XTALK_VIEW,
                       "x": [f for f, _ in pts], "y": [_finite(r.get("value")) for _, r in pts],
                       "bounds": [r.get("bound") if r.get("bound") in ("<", ">") else None for _, r in pts],
                       "xUnit": "Hz", "yUnit": "dB", "channel": c, "kind": "line", "logX": True, "role": "measured"})
    return {"title": "Crosstalk at full level", "x": {"label": "Frequency", "unit": "Hz", "log": True},
            "y": {"label": "Level", "unit": "dB", "log": False}, "series": series}


def _view_table(res: Optional[dict], full: bool = True) -> Dict[str, dict]:
    """The views as res["graph"]["views"] has them; else built from the procedures' Series by their view; a crosstalk
    sweep's readings at full level a view of their own beside them (full_crosstalk_view)."""
    got = ((res or {}).get("graph") or {}).get("views")
    if isinstance(got, dict) and got:
        out = {str(k): dict(v or {}) for k, v in got.items()}
    else:
        out = {}
        for result in _results(res):
            for s in result.get("series") or []:
                s = _json(s)
                out.setdefault(str(s.get("view") or ""), {"series": []})["series"].append(s)
        out = {k: v for k, v in out.items() if k}
    more = full_crosstalk_view(res) if full and FULL_XTALK_VIEW not in out else None
    if more:                                           # (drawn, never written to the CSV: what the run kept is as it was)
        out[FULL_XTALK_VIEW] = more
    return out


def views(res: dict) -> List[str]:
    """The result's views, in the order the analysis gave them."""
    return list(_view_table(res))


def _axis_words(meta: Any, units: Sequence[str]) -> str:
    """An axis label: the view's own words with its unit, else the series' unit."""
    meta = meta if isinstance(meta, dict) else {}
    lab, unit = str(meta.get("label") or ""), str(meta.get("unit") or "")
    if not unit:
        us = [u for u in dict.fromkeys(units) if u]
        unit = us[0] if len(us) == 1 else ", ".join(us)
    # the unit is added unless the label already ends in it, in parentheses, or is it: a unit's letters inside a word
    # ("ns" in "against") are no unit
    if lab and unit and lab != unit and not re.search(rf"\({re.escape(unit)}\)$", lab.strip()):
        return _words(f"{lab} ({unit})")
    return _words(lab or unit)


def of_part(key: Any, part: Optional[str], parts: Iterable[str] = ()) -> bool:
    """Whether a series (by its key, "<view>:<part>:<channel>:<what>") is of part `part`: its key names that part, or
    names none of the run's parts (`parts`: a series of every part); no part asked, every series."""
    if not part:
        return True
    k = ":" + str(key or "") + ":"
    if f":{part}:" in k:
        return True
    return not any(f":{p}:" in k for p in parts)


XT_WAY = {"L": "R→L", "R": "L→R"}


def as_driven(s: dict) -> dict:
    """A DAC crosstalk series is the channel that heard it, the undriven one ("Crosstalk into L" is R driven, R→L):
    drawn, named and chosen by its direction as the crosstalk page draws it (the driven channel's colour, L→R the left's;
    `channels` "L" is L→R), its words saying which channel heard it. Any other series as it is."""
    if str(s.get("key") or "").startswith("crosstalk") and s.get("channel") in ("L", "R"):
        ch = s["channel"]
        return dict(s, channel="R" if ch == "L" else "L", label=f"{XT_WAY[ch]} (heard on {ch})")
    return s


MIRROR_CORE = 0.5       # an axis logarithmic either side of 0: its linear middle's half width, in decades (graph.js's)


def draw(ax, res: dict, view: str, theme: str = "light", part: Optional[str] = None, note: str = "",
         channels: Optional[str] = None, level: Optional[str] = None) -> str:
    """Draw every Series of the view on ax (matplotlib), styled by role: measured solid in its channel's colour, as
    sent dashed grey, the analyzer dotted, a limit in the limit colour, a reference thin and dash-dotted; a log x axis
    where the series or the view says; the axes labelled with their units. part: only that part's series (one tone of
    a spectrum, a graph per tone); note: words after the title (the tone, what the trace is); channels: L, R or LR, a
    channel's series drawn only where it is among them (a series of no one channel always). Returns the title."""
    import numpy as np
    from app import plots as P

    t = P.THEMES.get(theme, P.THEMES["light"])
    table = _view_table(res)
    if view not in table:
        raise ValueError(f"this result's views are {', '.join(table) or 'none'}, not {view!r}")
    meta = table[view]
    codes = list((((res.get("dac") or {}).get("record") or {}).get("testLevels") or {}))
    series = [as_driven(_json(s)) for s in (meta.get("series") or []) if of_part(_json(s).get("key"), part, codes)]
    series = [s for s in series if not channels or s.get("channel") not in ("L", "R") or s.get("channel") in channels]
    ways = [s for s in series if str(s.get("key") or "").startswith("crosstalk") and s.get("x")]
    from . import present_sweeps as SW
    al = SW._xtalk_view_rows(res, meta) if ways else None          # (one direction shown: on the same rows)
    if al:                                             # (a step one direction lost: a gap in its line, every array in step)
        # (the rows the table has, app.present_sweeps.xtalk_rows: each direction's own point on each, never two of one)
        xs0 = [r["f"] for r in al["rows"]]
        for s in ways:
            heard = next((c for c in "LR" if al["keys"][c] == str(s.get("key"))), None)
            if heard is None:
                continue
            at = [r[heard] for r in al["rows"]]
            n = len(s["x"])
            for k, v in list(s.items()):
                if k != "x" and isinstance(v, list) and len(v) == n:
                    s[k] = [v[i] if i is not None else None for i in at]
            s["x"] = xs0
    if level is not None:                              # a sweep's one level: the series that carry its code (none: all)
        at = [s for s in series if f":{level}:" in f":{s.get('key') or ''}:"]
        series = at or series
    P._style(ax, t)
    # (a title or label a run kept from before 0.24.0, as a graph is named now: the list's name, "vs" for "against")
    title = _words(TM.shown_label(str(meta.get("title") or (series[0].get("label") if series else "") or view)).replace(" against ", " vs ")) + (f" · {note}" if note else "")
    xmeta, ymeta = meta.get("x") or {}, meta.get("y") or {}
    # an axis logarithmic either side of 0 (the window's mirrorAxis): signed values, none left out for its sign
    mirror = _finite(xmeta.get("mirror")) if isinstance(xmeta, dict) else None
    log_x = not mirror and bool((isinstance(xmeta, dict) and xmeta.get("log")) or any(s.get("logX") for s in series))
    pts = []
    for s in series:
        x = np.array([np.nan if v is None else float(v) for v in (s.get("x") or [])], dtype=float)
        y = np.array([np.nan if v is None else float(v) for v in (s.get("y") or [])], dtype=float)
        n = min(len(x), len(y))
        x, y = x[:n], y[:n]
        if log_x:
            y = np.where(x > 0, y, np.nan)
            x = np.where(x > 0, x, np.nan)
        pts.append((s, x, y))
    ys = np.concatenate([y[np.isfinite(y)] for _, _, y in pts]) if pts else np.array([])
    if not ys.size:
        ax.text(0.5, 0.5, "Nothing to draw in this view for this run", transform=ax.transAxes, ha="center",
                va="center", color=t["muted"], fontsize=9)
        ax.set_title(title, color=t["text"], fontsize=10, loc="left")
        return title
    bottom = float(np.min(ys))
    span = float(np.max(ys)) - bottom
    bottom -= max(span * 0.05, 1.0)                   # stems and bands rise from just under the lowest point
    seen: Dict[Tuple[str, str], int] = {}
    for s, x, y in pts:
        ch = str(s.get("channel") or "")
        role = str(s.get("role") or "measured")
        # a second series of the same channel and role is told apart by its markers, the colour staying the channel's
        k = seen[(ch, role)] = seen.get((ch, role), -1) + 1
        colour = t.get(ch, t["L"]) if ch else t["text"]
        style: Dict[str, Any] = {"color": colour, "linestyle": "-", "linewidth": 1.2}
        if role == "as sent":
            style.update(color=t["muted"], linestyle="--", linewidth=1.0)
        elif role == "analyzer":
            style.update(linestyle=":", linewidth=1.3)
        elif role == "limit":
            style.update(color=t["limit"], linestyle=(0, (7, 2, 2, 2)), linewidth=1.2)
        elif role == "reference":
            style.update(color=t["muted"], linestyle="-.", linewidth=0.9)
        if theme == "bw" and ch == "R" and role == "measured":
            style["linestyle"] = (0, (4, 2))        # the right channel dashed: no colour needed
        name = _words(_series_label(s))
        if ch and "→" not in name:                 # (a direction names its channels already)
            name += f" ({ch})"
        if role != "measured" and role not in name.lower():
            name += f", {role}"
        kind = str(s.get("kind") or "line")
        ok = np.isfinite(x) & np.isfinite(y)
        # a point that is a bound is ringed and marked by its sign, never drawn as a figure read
        bounds = s.get("bounds") if isinstance(s.get("bounds"), list) else []
        for sign, mark in (("<", "v"), (">", "^")):
            at = np.array([i < len(bounds) and bounds[i] == sign for i in range(len(x))], dtype=bool) & ok
            if at.any():
                ax.plot(x[at], y[at], marker=mark, markersize=6, linestyle="none", markerfacecolor="none",
                        color=style["color"], label=f"{name}: {'below' if sign == '<' else 'above'} the mark (a bound)")
        if kind == "points":
            ax.plot(x[ok], y[ok], marker="o", markersize=3, linestyle="none", color=style["color"], label=name)
        elif kind == "stem":
            ax.vlines(x[ok], bottom, y[ok], colors=style["color"], linewidth=style["linewidth"],
                      linestyles="solid" if style["linestyle"] == "-" else "dashed", label=name)
            ax.plot(x[ok], y[ok], marker="o", markersize=2.5, linestyle="none", color=style["color"])
        elif kind == "band":
            ax.fill_between(x, y, bottom, where=ok, color=style["color"], alpha=0.15, linewidth=0)
            ax.plot(x, y, label=name, **style)
        else:
            n_ok = int(np.count_nonzero(ok))
            if k:
                style.update(marker=SERIES_MARKERS[(k - 1) % len(SERIES_MARKERS)], markersize=3.5,
                             markevery=max(1, n_ok // MARKS_PER_SERIES))
            elif 0 < n_ok <= FEW_POINTS:
                # a few points (a stepped sweep): each marked, so one standing between gaps is still seen
                style.update(marker="o", markersize=2.5)
            ax.plot(x, y, label=name, **style)
    if mirror:
        ax.set_xscale("symlog", linthresh=mirror, linscale=MIRROR_CORE)
        ax.set_xlim(min(float(np.nanmin(x)) for _, x, _ in pts), max(float(np.nanmax(x)) for _, x, _ in pts))
        at = [mirror * 10.0 ** k for k in range(12) if mirror * 10.0 ** k <= max(abs(v) for v in ax.get_xlim()) * 1.001]
        ax.set_xticks([-v for v in reversed(at)] + [0.0] + at)
        ax.set_xticklabels([f"−{v:g}" for v in reversed(at)] + ["0"] + [f"{v:g}" for v in at])
    for k in meta.get("marks") or []:                 # (what the run marks on the view, by name)
        if k.get("channel") and channels and k["channel"] not in channels:
            continue
        # (near an edge, its words run inward: never over the axis's figures)
        across = float(ax.transAxes.inverted().transform(ax.transData.transform((float(k["x"]), 0.0)))[0])
        ax.annotate(str(k.get("name") or ""), (float(k["x"]), float(k["y"])), textcoords="offset points", xytext=(0, 5),
                    ha="left" if across < 0.04 else "right" if across > 0.96 else "center", fontsize=7, color=t["muted"], annotation_clip=True)
    if log_x:
        ax.set_xscale("log")
        if all(str(s.get("xUnit") or "Hz") == "Hz" for s in series):
            P.declare(ax.xaxis, "logfreq")          # ticked as the window ticks a log frequency axis
    ax.set_xlabel(_axis_words(xmeta, [str(s.get("xUnit") or "") for s in series]))
    ax.set_ylabel(_axis_words(ymeta, [str(s.get("yUnit") or "") for s in series]))
    if ax.get_legend_handles_labels()[0]:
        leg = ax.legend(loc="best", fontsize=8, frameon=False)
        for txt in leg.get_texts():
            txt.set_color(t["muted"])
    ax.set_title(title, color=t["text"], fontsize=10, loc="left")
    return title


def report_section(res: dict, pair: bool = False) -> List[dict]:
    """Blocks app.report can lay out, each {"title", "rows", "notes"}: rows are readings rows ([label, L, R], as
    report._reading_rows_drawn draws them, a row with nothing under R spanning both columns), notes plain sentences
    (each reading's band, weighting, detector, notch and reference, its standing's sentence, the path sentence)."""
    out = [dict({"title": b["title"], "rows": [list(r) for r in b["rows"]], "notes": list(b["notes"])},
                **({"once": list(b.get("once") or [])} if pair else {}))
           for b in _sections(res, pair) if b["rows"]]
    return DF.said(out) if DF.played(res) else out     # (here, not in _sections: a limit finds its reading by the rows there)


def _csv_num(v: Any) -> str:
    """A number at full precision for a spreadsheet, never in exponent notation; "" for none."""
    f = _finite(v)
    if f is None:
        return ""
    import numpy as np
    return np.format_float_positional(f, trim="-")


def csv_rows(res: dict, stimulus: Optional[dict] = None, view: Optional[dict] = None) -> List[List[str]]:
    """The run's CSV after its readings table: every reading at full precision (key, channel, value, unit, bound,
    reason, standing, interval, name, departures, notes, and the range beside a verified harmonic), what every AES17
    result states once (aes17_notes), every
    check, then every point of every graph; stimulus {id, name, spectrum?}: then the graph on show at that tone, its
    spectrum's columns as drawn from the raw capture for display, or what the run kept of it, named so. view: the run's
    page (app.runpage.page): every word in its page's words (a reading's name, reason, standing, departures and notes, a
    series' label), its checks as the page lists them with their evidence; the procedure, key and channel stay the ids
    a program finds a reading by, and every number is as it was."""
    out = _csv_rows(res, stimulus, view)
    return DF.said(out) if DF.played(res) else out


def _csv_rows(res: dict, stimulus: Optional[dict] = None, view: Optional[dict] = None) -> List[List[str]]:
    from dac.meas import aes17 as A17
    from app import present as PR
    pg = (view or {}).get("page")
    shown = (lambda t: pg.w.shown(pg.rec_words(str(t)))) if pg is not None else (lambda t: str(t))
    stand = (lambda wd: PR.STANDING_SAID.get(wd, wd)) if pg is not None else (lambda wd: wd)
    from app.readings import CSV_FULL_HEAD
    rows: List[List[str]] = [["readings at full precision"], list(CSV_FULL_HEAD)]
    for result in _results(res):
        for r in _readings(result):
            st = r.get("standing") or {}
            iv = r.get("interval") or [None, None]
            # the range beside a verified harmonic (vectorRange), in columns of its own after the notes: never in the
            # interval's, which say an interval standing
            vr = r.get("vectorRange") or [None, None]
            # a figure the standard reports as a word ([AES17 6.2.8]'s polarity) is that word here too; its degrees stay
            # in the notes and the record
            word = A17.reading_word(r)
            rows.append([str(result.get("procedure") or ""), str(r.get("key") or ""), str(r.get("channel") or ""),
                         shown(label(r)), word if word is not None else _csv_num(r.get("value")),
                         "" if word is not None else str(r.get("unit") or ""), str(r.get("bound") or ""),
                         "" if not _is_dash(r) else shown(r.get("reason") or NO_REASON), stand(str(st.get("word") or "")),
                         _csv_num(iv[0]), _csv_num(iv[1]), shown(r.get("named") or "") if r.get("named") else "",
                         "; ".join(shown(d) for d in r.get("departures") or ()),
                         "; ".join(shown(n) for n in r.get("notes") or ()), _csv_num(vr[0]), _csv_num(vr[1])])
    notes = aes17_notes(res)
    if notes:
        rows += [[], ["note"]] + [[shown(n)] for n in notes]
    if pg is not None:                                 # the checks as the run's page lists them, and their evidence
        from app.readings import _csv_checks
        rows += _csv_checks(view)
        return rows + _series_rows(res, stimulus, shown)
    checks = [_json(p) for p in (_dac(res).get("paths") or [])]
    seen = {(c.get("name"), c.get("word"), c.get("detail")) for c in checks}
    for result in _results(res):
        for c in result.get("checks") or []:
            c = _json(c)
            if (c.get("name"), c.get("word"), c.get("detail")) not in seen:
                checks.append(c)
    if checks:
        rows += [[], ["check", "word", "detail"]]
        rows += [[str(c.get("name") or ""), str(c.get("word") or ""), str(c.get("detail") or "")] for c in checks]
    return rows + _series_rows(res, stimulus, shown)


def _series_rows(res: dict, stimulus: Optional[dict], shown) -> List[List[str]]:
    """Every point of every graph, a block a series (its label in the page's words), then the graph on show at one tone."""
    rows: List[List[str]] = []
    for view, meta in _view_table(res, full=False).items():
        for s in meta.get("series") or []:
            s = _json(s)
            # a point that is a bound carries its sign beside it, as its reading does; a gap (a dash) is left empty
            bounds = s.get("bounds") if isinstance(s.get("bounds"), list) else None
            rows += [[], ["series", shown(_series_label(s)), "view", view, "channel",
                          str(s.get("channel") or ""), "role", str(s.get("role") or "measured")],
                     [shown(s.get("xUnit") or "x"), shown(s.get("yUnit") or "y")] + (["bound"] if bounds else [])]
            rows += [[_csv_num(x), _csv_num(y)] + ([str((bounds[i] if i < len(bounds) else None) or "")]
                                                   if bounds else [])
                     for i, (x, y) in enumerate(zip(s.get("x") or [], s.get("y") or []))]
    if stimulus:
        rows += _tone_rows(res, stimulus, shown)
    return rows


def _tone_rows(res: dict, stimulus: dict, shown=str) -> List[List[str]]:
    """The spectrum on show at one tone: its columns (each column's centre, loudest and power-mean bin, per channel),
    drawn from the raw capture for display, never a reading; or, where the raw capture is gone, the tone's kept series,
    the remainder floor and fitted lines, said so."""
    import numpy as np
    sp = stimulus.get("spectrum")
    name = str(stimulus.get("name") or "")
    if sp and str(stimulus.get("view") or "spectrum").startswith("spectrum"):
        n = int(sp["cols"])
        lin = bool(sp.get("lin"))
        f = (sp["fmin"] + (sp["fmax"] - sp["fmin"]) * (np.arange(n) + 0.5) / n if lin
             else sp["fmin"] * (sp["fmax"] / sp["fmin"]) ** ((np.arange(n) + 0.5) / n))
        unit = str(sp.get("unit") or "dBFS")
        out = [[], ["the spectrum shown", name, "drawn from the raw capture, for display: not a reading"],
               ["Hz"] + [f"{c} {w} {unit}" for c in "LR" for w in ("loudest bin", "power mean")]]
        for i in range(n):
            out.append([_csv_num(float(f[i]))] + [_csv_num(sp[c + k][i] / 10.0) for c in "LR" for k in ("mx", "av")])
        return out
    codes = list(((_dac(res).get("record") or {}).get("testLevels") or {}))
    view = str(stimulus.get("view") or "spectrum")      # the run's own view the graph drew (spectrum-near zoomed, ...)
    out = [[], ["the spectrum shown" if view.startswith("spectrum") else f"the graph shown, {view}", name,
                ("remainder floor and fitted lines" + (", as the run saved them" if stimulus.get("kept") else
                                                       " (the raw capture was not saved)")) if view.startswith("spectrum") else "as the run saved it"]]
    for s in ((_view_table(res, full=False).get(view) or {}).get("series") or []):
        s = _json(s)
        if not of_part(s.get("key"), stimulus.get("id"), codes):
            continue
        out += [[], ["series", shown(_series_label(s)), "channel", str(s.get("channel") or "")],
                [shown(s.get("xUnit") or "x"), shown(s.get("yUnit") or "y")]]     # (an empty row before it, as every block)
        out += [[_csv_num(x), _csv_num(y)] for x, y in zip(s.get("x") or [], s.get("y") or [])]
    return out
