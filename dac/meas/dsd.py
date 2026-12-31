"""The DSD measurements of a DAC, S1 to S15 [design 10.3, 9.2, 5.4, 5.5], each figure beside the stream's own.

Every procedure is `name(inp: MeasInput) -> Result` and reads only the dsd: parts it names (the parts each
measurement plays are app.dacsource's plans) (and pcm:t0, PCM full scale played on the same DoP stream as plain PCM
words, for the DSD-to-PCM offset); a part not measured gives dashes saying so, and a part that never reached the DAC's
grid gives dashes saying why [design 0, rule 2].

Levels [design 5.4, 9.2]. DSD levels are in dB SA-CD, 0 dB SA-CD a sine of peak half full modulation [SA-CD Part 2
D.2]; the reference output is the output at 0 dB SA-CD, read on a 1 kHz tone (S1; the Scarlet Book states its
recommended output on a 1 kHz tone too [SA-CD Part 2 E.1]). A level read from a tone is its fitted line taken
through the 50 kHz low-pass of [design 9.2; SA-CD Part 2 D.1] in arithmetic (dac.dsd.figures.sb_lowpass_db: nothing at
1 kHz); band-limited figures (20 kHz and the rest) are band sums as for PCM.

The stream's own [design 5.5 "Good enough?"]. A 1-bit stream is never free of its own noise and lines, so every figure
is printed beside the same figure read from the stream as sent: its in-band spectrum after decimating (dac.dsd.figures.
in_band_spectrum, whole periods where the stream has them) for figures in the band, its spectrum to half the DSD rate
(above_band_spectrum) above it, through the same band, weighting and notch as the reading. A figure the stream is
not three times (9.5 dB) better than is "limited by the test signal" (dac.standing), as [AES17 5.2.11] has it for the
analyzer. The analyzer's own figure, where the unit is characterised (inp.analyzer), judges the reading too.

Names [design 9.2; design 0, rule 3]. AES17 defines none of this: a figure made by one of its methods is named "by the
method of AES17 <clause>, with 0 dB SA-CD as reference", never "AES17".

What the stream can't do here (said where it bites): the DSD renderer describes a signal on the grid of the PCM
family of its rate (dac.dsd.render), so a tone stops under half that family's rate (22.05 or 24 kHz): S7's response
reads the stream's tones to the band-edge, and the DSD filter beyond it is S6's, from the modulator's own shaped
noise. No DC can be added to a rendered tone, so S13 reads the two profiles, and offset parts only when a run carries
them (dsd:offset:<x>)."""
from __future__ import annotations

import dataclasses
import math
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

from dac import filters as _F
from dac import capture as _CP
from dac import model as _M
from dac import pathcheck as _PCK
from dac import spectra as _SP
from dac import standing as _S
from dac import text as _W
from dac import thresholds as _T
from dac.clock import coherent as _C
from dac.dsd import figures as _FG
from dac.dsd import profiles as _PR
from dac.meas import aes17 as _A17
from dac.meas import grid_why
from dac.model import NOT_MEASURED, MeasInput, Reading, Result, Series

# ---------------------------------------------------------------------------------------------------------------------
# Constants of this module, each with its design section and source. Thresholds shared with other modules live in
# dac.thresholds.
# ---------------------------------------------------------------------------------------------------------------------

CHANNELS = ("L", "R")
LOW_HZ = _F.LOWPASS_LO_HZ                   # [design 10.1; AES17 5.2.5]: every low-pass sum starts at 20 Hz
CHAR_BAND = (20.0, 20000.0)                 # [design 7.6]: the band the characterisation's noise figures are read in
WEIGHTING = "CCIR-RMS"                      # [AES17 5.2.7 (BS.468-4 less 5.63 dB); design Decision 13]: the weighting
                                            # of the methods of [AES17 6.4.1, 6.4.2]
SACD_REF_AMP = _T.DSD_SACD_REF_AMP          # [SA-CD Part 2 D.2]: 0 dB SA-CD is a sine of peak 0.5 of full modulation
SACD_POWER = SACD_REF_AMP ** 2 / 2.0        # ... whose power is 0.125 of full modulation squared
REF_HZ = 1000.0                             # [design 9.2, 10.3 S1; SA-CD Part 2 E.1]: the DSD reference output is read
                                            # at 1 kHz
HARMONICS_MAX = 5                           # [design 10.3 S3, S14]: harmonics 2 to this read and listed beside the
                                            # stream's own (the program's own count)
LINE_SEEN_OVER_NOISE_DB = _T.DSD_SEEN_OVER_FLOOR_DB   # [design 11.2, 5.5]: a line stands this far over the noise of
                                            # its bin,
                                            # or it is a "<" bound there (the stream's own lines are judged alike)
LINE_NOISE_SIDE_HZ = 50.0                   # [design 11.2]: the noise in a line's bin is read this far either side
PCM_OFFSETS_DB = _PCK.DSD_PCM_OFFSETS_DB    # [design 9.2]: the DSD-to-PCM offset, 0 dB by the recommendation of
                                            # [SA-CD Part 2 E.1], about -6 dB on many DACs (bound to its one home)
TOP_DB_SACD = _PR.FORMAT_HIGHEST_DB         # [design 9.2, Appendix B; SA-CD Part 2 D.3.1]: the format's highest level,
                                            # +3.10 dB SA-CD
S2_STEP_DB = 1.0                            # [design 10.3 S2]: the levels above 0 dB SA-CD go up in steps of this to
                                            # the profile's highest (an assumption: [design 9.1]'s ladder steps are 1 to
                                            # 3 dB near the top)
S14_LEVELS_DB = (-60.0, -50.0, -40.0, -30.0, -20.0)   # [design 10.3 S14]: 1 kHz from -60 to -20 dB SA-CD in steps
S3_LEVELS_DB = (0.0, -20.0, -60.0)          # [design 10.3 S3]: THD+N and harmonics at 0, -20 and -60 dB SA-CD
S3_FREQ_LEVEL_DB = -20.0                    # [design 10.3 S3, S7]: against frequency at -20 dB SA-CD (the second level
                                            # of [AES17 6.3.2], and the level of [AES17 6.2.3])
DR_DOWN_DB = _T.DR_DOWN_DB                  # [design 10.3 S4; AES17 6.4.1]: the dynamic range's tone 60 dB under the
                                            # reference
MUTE_SUSPECT_DB = _A17.MUTE_SUSPECT_DB       # [design 10.3 S4]: the silence pattern reading this much under what the
                                            # modulator fed zero leaves of the DAC's own noise is "mute suspected": the
                                            # same figure as all-zero codes' for PCM (dac.meas.aes17, under the method
                                            # of [AES17 6.4.2]), bound to it
ULTRA_BANDS = (("20to50k", 20000.0, 50000.0), ("40to100k", 40000.0, 100000.0))   # [design 10.3 S5; SA-CD Part 2 D.4]
S6_BAND_HZ = 2000.0                         # [design 10.3 S6]: the response is read in bands this wide (both spectra
                                            # summed); this and the three below are the program's own
S6_FROM_HZ = 2000.0                         # ... from here up to the capture's reach
S6_OVER_FLOOR_DB = 10.0                     # ... where the output stands this far over the floor (DAC and analyzer)
S6_CONVERTED_WORDS = ("the player converts the files, so the noise at the filter's input comes from the player's own "
                      "modulator and is not known")
S6_POINTS_HZ = (20000.0, 30000.0, 40000.0, 50000.0, 60000.0, 70000.0, 80000.0)   # S6's readings, at the bands nearest
S6_CUT_DB = -3.0                            # S6: where the DSD filter is 3 dB down
POLARITY_DOUBT_DEG = 45.0                   # [design 10.3 S9]: f and 2f's phases tell the polarity to 180 degrees; a
                                            # residual over this (a filter's own phase between f and 2f) is "cannot
                                            # tell" (assumption)
STREAM_NOTHING_DB_SACD = -200.0             # [design 10.3 S15]: a stream's band or line under this is the arithmetic's
                                            # own rounding
                                            # (a 1-bit stream's real content lies some 100 dB higher): a dash, not a figure
SILENCE_NOTHING = ("nothing in the band: the silence pattern's lines lie at an eighth and three eighths of the DSD "
                   "rate")
S13_SAME_DB = 1.0                          # [design 10.3 S13]: a line within this between two parts "stays" (an
                                            # assumption)
UNRELATED_MOST = 3                          # [design 10.3 S13, S14]: the largest lines not related to the tone, at most
                                            # this many (the program's own)
GUARD_HZ = _T.GUARD_HZ                      # [design 7.3]: the guard round the tone and its harmonics, fixed in hertz
SERIES_MOST = 1500                          # a spectrum drawn with at most this many points (bands averaged)
NOT_ON_GRID = "the capture was not brought onto the DAC's grid"
K3_DEPARTURE = ("10.4: K3 is not optional for DSD (10.3 S12), and no low-pass comparison was made in this run: the "
                "analyzer's own reaction to the stream's ultrasonic noise (its input's overload, and its own clock's "
                "jitter acting on that noise, 2.3) is not ruled out")
NO_TRANSIENT = ("no transient was captured in this run: the start of a DoP stream and PCM to DSD and back are read "
                "by X21's switching measurement, with a person starting and stopping playback (not built yet for a "
                "digital source)")
OFFSETS_NOT_RENDERED = ("no part with a DC offset was played: the DSD renderer takes no offset on a tone yet, so "
                        "only the two profiles are compared")


def _method(clause: str) -> str:
    """[design 9.2; design 0, rule 3]: how a DSD figure made by one of AES17's methods is named; never "AES17"
    alone."""
    return f"by the method of AES17 {clause}, with 0 dB SA-CD as reference"


class _Dash(Exception):
    """A reading that can't be made, with its reason [design 0, rule 2]."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


# ---------------------------------------------------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------------------------------------------------

def _db10(p: float) -> float:
    return 10.0 * math.log10(p) if p > 0 else -math.inf


def _db20(a: float) -> float:
    return 20.0 * math.log10(a) if a > 0 else -math.inf


def _fin(v: Any) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _hz(v: float) -> str:
    return _W.num(v, "Hz", n=4) if v < 999.5 else _W.num(v / 1000.0, "kHz", n=4)


def _key_num(v: float) -> str:
    """A number in a reading's key: whole without a point, else to two decimals (as dacsource names parts)."""
    v = float(v)
    if abs(v - round(v)) < 1e-6:
        return str(int(round(v)))
    return f"{v:.2f}".rstrip("0").rstrip(".")


def _rd(key: str, label: str, value: Optional[float], unit: str, channel: str = "", reason: str = "", **kw) -> Reading:
    """A reading, or a dash with its reason when the value is no finite number."""
    v = _fin(value)
    if v is None:
        return _M.dash(key, label, unit, reason or "nothing to read", channel=channel,
                       **{k: x for k, x in kw.items() if k in ("notes", "departures", "named")})
    return Reading(key=key, label=label, value=v, unit=unit, channel=channel, **kw)


def _absent(key: str, label: str, unit: str, reason: str = NOT_MEASURED, channels: Sequence[str] = CHANNELS) \
        -> List[Reading]:
    return [_M.dash(key, label, unit, reason, channel=c) for c in channels]


def _named(r: Reading, clause: Optional[str]) -> Reading:
    """Name a reading under [design 9.2] (never "AES17"), its label carrying the same words."""
    if clause is None or r.is_dash:
        return r
    m = _method(clause)
    return dataclasses.replace(r, named=m, label=f"{r.label} ({m})")


def _level(name: str) -> Optional[float]:
    """The last field of a part's name as a number ("dsd:lvl:-20" -> -20, "dsd:t60" -> -60), or None."""
    tail = name.split(":")[-1]
    if tail.startswith("t") and tail[1:].replace(".", "", 1).isdigit():
        return -float(tail[1:])
    try:
        return float(tail)
    except ValueError:
        return None


def _dsd_parts(inp: MeasInput) -> Dict[str, _M.Part]:
    return {n: p for n, p in inp.parts.items() if isinstance(p.sent, _M.DsdStream)}


def _stream(part: _M.Part) -> _M.DsdStream:
    if not isinstance(part.sent, _M.DsdStream):
        raise _Dash("the part is not a DSD stream")
    return part.sent


def _own_figs(stream: _M.DsdStream, ch: str) -> Dict[str, Any]:
    figs = stream.figures or {}
    return (figs.get("channels") or {}).get(ch) or figs


# [SA-CD Part 2 D.3.1]: how the departure for a stream over the largest DSD modulation level begins (a sentence the
# window shows: no clause number in it)
PEAK_WHAT = "the Scarlet Book's limit on peak modulation: "
# In S1's record (and the run's), by channel, only where the stream that the output at 0 dB SA-CD was read with is over
# that limit: {"signal", "peakModulation", "peakModulationWhole"}, for a later reading relative to that output
SACD_SIGNAL_RECORD = "sacdVTestSignal"


@dataclasses.dataclass(frozen=True)
class _EarlierStream:
    """The stream an output level saved by an earlier run was read with, as far as _over_peak needs it."""
    name: str
    figures: Dict[str, Any]


def _over_peak(*parts: Any) -> Optional[str]:
    """[SA-CD Part 2 D.3.1]: the departure of a reading that rests on parts whose streams pass the largest DSD modulation
    level, 20/28 over any 28 consecutive bits (limitsOk.peakModulation false, as dac.dsd.render sets it over the signal
    and over the whole stream), naming them, with the largest window found; None where every stream is within the limit
    (a part that is no DSD stream, or None, has none; an _EarlierStream has the figures saved with it). Such a stream
    is played as made, never refused: a plain 1-bit modulator's shaped noise rides on a sine's crest near the format's
    highest level (the program's own choice)."""
    over: Dict[str, float] = {}
    for p in parts:
        sent = p if isinstance(p, _EarlierStream) else getattr(p, "sent", None)
        figs = (sent.figures or {}) if isinstance(sent, (_M.DsdStream, _EarlierStream)) else {}
        if not (figs.get("limitsOk") or {}).get("peakModulation", True):
            over[p.name] = max(float(figs.get(k) or 0.0) for k in ("peakModulation", "peakModulationWhole"))
    if not over:
        return None
    # (in one order whatever order the parts came in, so that two readings of the same signals give the same entry:
    #  by name, a number in it by its value)
    names = sorted(over, key=lambda n: [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", n)])
    many = len(names) > 1

    def of(v: float, what: str = "") -> str:
        w = _FG.MOD_WINDOW
        return f"{int(round(v * w))}/{w}{what} ({_W.db(_FG.sacd_db(v), 'dB SA-CD', signed=True)})"
    said = ", ".join(names[:-1]) + " and " + names[-1] if many else names[0]
    return _W.minus(f"{PEAK_WHAT}the test signal{'s' if many else ''} {said} reach{'' if many else 'es'} up to "
                    f"{of(max(over.values()), ' of full modulation')} over {_FG.MOD_WINDOW} consecutive bits. The limit is "
                    f"{of(_T.DSD_MOD_LIMIT)}. The signal{'s were' if many else ' was'} played unchanged")


def peak_share(departure: str) -> Optional[str]:
    """The largest window that _over_peak's departure names, as it names it ("22/28"); None for any other departure."""
    m = re.match(re.escape(PEAK_WHAT) + r".*? up to (\d+/\d+) of full modulation", str(departure))
    return m.group(1) if m else None


def peak_limit() -> str:
    """The limit itself as the same share ("20/28")."""
    return f"{int(round(_T.DSD_MOD_LIMIT * _FG.MOD_WINDOW))}/{_FG.MOD_WINDOW}"


def _peak_marked(readings: List[Reading], start: int, parts: Iterable[Any], stop: Optional[int] = None) -> None:
    """_over_peak's departure for parts added in place to readings[start:stop], the readings that rest on all of them
    [SA-CD Part 2 D.3.1]. A dash rests on nothing and departs from nothing."""
    words = _over_peak(*parts)
    if words is None:
        return
    for i in range(len(readings))[start:stop]:
        r = readings[i]
        if not r.is_dash:
            readings[i] = dataclasses.replace(r, departures=tuple(r.departures) + (words,))


def _peak_saved(part: Any) -> Optional[Dict[str, Any]]:
    """What a record keeps of the stream over the peak modulation limit that its output at 0 dB SA-CD was read with, so
    that _sacd_part can give it again; None for a stream within the limit."""
    if _over_peak(part) is None:
        return None
    figs = part.figures if isinstance(part, _EarlierStream) else part.sent.figures
    name = str(figs.get("signal") or "") if isinstance(part, _EarlierStream) else part.name
    return {"signal": name, **{k: figs.get(k) for k in ("peakModulation", "peakModulationWhole")}}


def _grid_ok(part: _M.Part) -> None:
    if part.capture.overloaded:
        raise _Dash("the analyzer's input was overloaded on this capture")
    if part.split is None or part.grid is None:
        why = grid_why(part)
        raise _Dash(f"{NOT_ON_GRID}: {why}" if why else NOT_ON_GRID)


def _tones(part: _M.Part, ch: str) -> List[_M.LineFit]:
    _grid_ok(part)
    return sorted((lf for lf in part.split.lines.get(ch, []) if lf.line.role == "tone" and lf.line.amp > 0
                   and lf.line.channel == ch), key=lambda x: x.line.freq)


def _tone(part: _M.Part, ch: str) -> _M.LineFit:
    """The fitted line of the strongest tone sent on channel ch."""
    fits = _tones(part, ch)
    if not fits:
        raise _Dash(f"no tone was sent on the {ch} channel")
    lf = max(fits, key=lambda x: x.line.amp)
    if not lf.amp_v > 0:
        raise _Dash("the tone was not found in the capture")
    return lf


def _line_at(part: _M.Part, ch: str, f: float) -> Optional[_M.LineFit]:
    best = None
    for lf in part.split.lines.get(ch, []):
        if abs(lf.line.freq - f) < 1e-6 * max(1.0, f):
            best = lf
    return best


def _bsum(part: _M.Part, ch: str, lo: float, hi: float, weight: str = "none",
          notch: Optional[_F.Notch] = None, lowpass: bool = False) -> float:
    """The band sum from lo to hi; lowpass True where the band is AES17's standard low-pass from 20 Hz to the
    band-edge, flat through both ends [AES17 5.2.5] (dac.clock.coherent.band_sum's lowpass)."""
    if hi <= lo:
        return 0.0
    return float(_C.band_sum(part.split, ch, lo, hi, fs=int(part.grid.fs), weight=weight, notch=notch,
                             lowpass=lowpass))


def _gain_v(lf: _M.LineFit) -> float:
    """Volts of peak per unit of the line's own amplitude as sent (full modulation for DSD, full scale for PCM)."""
    return lf.amp_v / float(lf.line.amp)


def _lp_db(f: float) -> float:
    return float(_FG.sb_lowpass_db(np.array([float(f)]))[0])


def _white_hz(lo: float, hi: float, weight: str = "none", notch: Optional[_F.Notch] = None) -> float:
    """The width in Hz that white noise of unit density keeps in [lo, hi] through the weighting and notch."""
    if hi <= lo:
        return 0.0
    f = np.linspace(lo, hi, 4001)
    g = np.ones_like(f)
    if weight and weight != "none":
        g = g * _F.weighting(weight, f)
    if notch is not None:
        g = g * _F.notch_response(notch, f)
    return float(np.sum(0.5 * (g[1:] + g[:-1]) * np.diff(f)))


def _reach(part: _M.Part) -> float:
    """How far a reading of this capture goes: its usable top (0.45 of the rate), inside the grid when there is one."""
    top = _F.highpass_top(part.capture.fs)
    if part.grid is not None:
        top = min(top, 0.5 * float(part.grid.fs))
    return float(top)


def _edge(inp: MeasInput, part: _M.Part) -> Tuple[float, List[str]]:
    """The band-edge (dac.bandEdge, 20 kHz by default) and notes when the capture can't reach it."""
    edge = float(((inp.settings or {}).get("dac") or {}).get("bandEdge") or _T.UPPER_BAND_EDGE_HZ)
    notes = []
    if edge > _reach(part):
        notes.append(f"the capture reaches only {_hz(_reach(part))}, under the band-edge of {_hz(edge)}")
        edge = _reach(part)
    return edge, notes


def _q(inp: MeasInput) -> float:
    return float(((inp.settings or {}).get("dac") or {}).get("notchQ") or _T.AES17_NOTCH_Q)


class _Char:
    """The analyzer's own figures from the unit's characterisation (inp.analyzer), or nothing."""

    def __init__(self, inp: MeasInput):
        from dac.capture import own_figures
        self.char = own_figures(inp.analyzer, inp.settings)

    def noise_v2(self, part: _M.Part, ch: str, lo: float, hi: float, weight: str = "none",
                 notch: Optional[_F.Notch] = None) -> Optional[float]:
        """Its own noise power in V^2 in [lo, hi] through the weighting and notch, taken as white from its 20 Hz to
        20 kHz figure on this part's range and capture rate [design 7.6] (white: the program's own simplification);
        None when not characterised."""
        if self.char is None:
            return None
        try:
            n = self.char.own_noise(part.capture.input_range, part.capture.fs, ch)
        except ValueError:
            return None
        if n is None:
            return None
        return 10.0 ** (n / 10.0) * _white_hz(lo, hi, weight, notch) / (CHAR_BAND[1] - CHAR_BAND[0])

    def loopback_dbc(self, part: _M.Part, ch: str, h: int, tone_dbv: float, f0: float) -> Optional[float]:
        lb = self.loopback(part, ch, h, tone_dbv, f0)
        # one held from a quieter tone is context only, no limit on the analyzer's own [design 2.2, 11.2]
        return None if lb is None or lb.get("heldNearerTop") else float(lb["dbc"])

    def loopback(self, part: _M.Part, ch: str, h: int, tone_dbv: float, f0: float) -> Optional[Dict[str, Any]]:
        """The analyzer in loopback beside harmonic h (dac.capture.Characterisation.loopback), or None."""
        if self.char is None:
            return None
        try:
            return self.char.loopback(part.capture.input_range, float(part.capture.input_range) - tone_dbv, h, ch, f0)
        except ValueError:
            return None

    @property
    def polarity_known(self) -> bool:
        return bool(self.char is not None and getattr(self.char, "polarity_known", False))


# ---------------------------------------------------------------------------------------------------------------------
# The stream as sent [design 5.5]: its spectra, kept for the few streams a run reads again
# ---------------------------------------------------------------------------------------------------------------------

_STREAM_CACHE: "Dict[Tuple[str, int, str], _SP.Spec]" = {}
_STREAM_CACHE_MOST = 24


def _signal_bits(stream: _M.DsdStream, c: int) -> np.ndarray:
    b = np.asarray(stream.bits)
    return b[int(stream.lead):len(b) - int(stream.tail), c]


def _cached(key: Tuple[str, int, str], make) -> _SP.Spec:
    sp = _STREAM_CACHE.get(key)
    if sp is None:
        sp = make()
        if len(_STREAM_CACHE) >= _STREAM_CACHE_MOST:
            _STREAM_CACHE.pop(next(iter(_STREAM_CACHE)))
        _STREAM_CACHE[key] = sp
    return sp


def _stream_inband(stream: _M.DsdStream, ch: str, hi: float = _T.UPPER_BAND_EDGE_HZ) -> _SP.Spec:
    """The stream's spectrum to hi after decimating (fractions of full modulation squared per bin): one transform over
    whole periods where the stream holds them, else one flat-top block (dac.dsd.figures.in_band_spectrum)."""
    c = CHANNELS.index(ch)
    hi = float(hi)
    return _cached((stream.digest, c, f"in:{hi:.0f}"),
                   lambda: _FG.in_band_spectrum(_signal_bits(stream, c), int(stream.rate), period=int(stream.period),
                                                band=(LOW_HZ, hi))[0])


def _stream_split(stream: _M.DsdStream, ch: str, hi: float, f0: float):
    """(the stream's spectrum to hi after decimating, [(f0, its power)]): read windowed, the tone at f0 is fitted and
    taken off before the window and given apart, so that a notch reads only what is left; read exact, the spectrum is
    whole and nothing is apart (dac.dsd.figures.in_band_split) [design 5.5; AES17 5.2.8]."""
    c = CHANNELS.index(ch)
    hi = float(hi)
    return _cached((stream.digest, c, f"split:{hi:.0f}:{float(f0)!r}"),
                   lambda: _FG.in_band_split(_signal_bits(stream, c), int(stream.rate), period=int(stream.period),
                                             band=(LOW_HZ, hi), fit_hz=(float(f0),))[::2])


def _stream_above(stream: _M.DsdStream, ch: str) -> _SP.Spec:
    """The stream's Hann power average to half the DSD rate, without decimating (dac.dsd.figures)."""
    c = CHANNELS.index(ch)
    return _cached((stream.digest, c, "above"),
                   lambda: _FG.above_band_spectrum(_signal_bits(stream, c), int(stream.rate)))


def _sp_line(sp: _SP.Spec, f: float) -> float:
    """A line's power in a stream spectrum: its bin in an exact spectrum (no window), its lobe otherwise."""
    return float(_SP.line_power(sp, float(f)))


def _sp_lobe(sp: _SP.Spec) -> int:
    return int(_SP.LOBE_BINS.get(sp.window_name, 0))


def _sp_bin_noise(sp: _SP.Spec, f: float) -> float:
    """The noise a line at f would carry in a stream spectrum: the median bin round it, over ln 2 (a single
    spectrum's median share of its mean), over its lobe's width (the program's own estimate [design 11.2])."""
    k = int(round(f / sp.bin_hz))
    side = max(8, int(round(LINE_NOISE_SIDE_HZ / sp.bin_hz)))
    lobe = _sp_lobe(sp)
    idx = np.arange(max(1, k - side), min(len(sp.pwr), k + side + 1))
    idx = idx[np.abs(idx - k) > lobe + 1]
    if not len(idx):
        return 0.0
    return float(np.median(sp.pwr[idx]) / math.log(2.0)) * (2 * lobe + 1)


def _lowpass_power(sp: _SP.Spec, lo: float, hi: float, weight: Optional[str] = None,
                   notch: Optional[_F.Notch] = None, fits: Sequence[Tuple[float, float]] = ()) -> float:
    """A stream spectrum's power through AES17's standard low-pass from lo to the band-edge hi, flat through both ends
    [AES17 5.2.5]: a line at either end read whole, as the readings beside it read theirs
    (dac.clock.coherent.band_sum's lowpass): the sum runs half a bin past each end of an exact spectrum, the window's
    main lobe and a bin past each of a windowed one. fits, lines split off the spectrum as (f, power), are added
    through the weighting and notch at their frequency where they lie from lo to hi, as band_sum adds fitted lines."""
    lobe = _sp_lobe(sp)
    a, z = _C._lowpass_ends(lo, hi, (0.5 if lobe == 0 else lobe + 1) * sp.bin_hz, sp.bin_hz)
    p = _SP.band_power(sp, a, z, weight, notch)
    for f, pw in fits:
        if lo <= f <= hi:
            p += float(pw) * float(_C._gain(f, weight, notch)[0])
    return p


def _stream_thdn_db(stream: _M.DsdStream, ch: str, f0: float, edge: float, notch: _F.Notch) -> Optional[float]:
    """The stream's own THD+N through the same band and notch as the reading, against its own total."""
    sp, fits = _stream_split(stream, ch, edge, f0)
    tot = _lowpass_power(sp, LOW_HZ, edge, fits=fits)
    res = _lowpass_power(sp, LOW_HZ, edge, notch=notch, fits=fits)
    return _fin(_db10(res / tot)) if tot > 0 and res > 0 else None


def _stream_noise_db_sacd(stream: _M.DsdStream, ch: str, lo: float, hi: float, weight: str = "none",
                          notch: Optional[_F.Notch] = None) -> Optional[float]:
    """The stream's own power in a band of the audio band, dB SA-CD, through the weighting and notch (its in-band
    spectrum after decimating). Every caller's band is the standard low-pass from 20 Hz to the band-edge, so it is
    read as one, flat through both ends (_lowpass_power) [AES17 5.2.5]. Through a notch, the tone it takes off is
    split off the spectrum first where the stream is read windowed (_stream_split)."""
    if notch is not None:
        sp, fits = _stream_split(stream, ch, max(hi, _T.UPPER_BAND_EDGE_HZ), notch.f0)
    else:
        sp, fits = _stream_inband(stream, ch, max(hi, _T.UPPER_BAND_EDGE_HZ)), ()
    p = _lowpass_power(sp, lo, hi, weight=weight, notch=notch, fits=fits)
    return _fin(_db10(max(p, 0.0) / SACD_POWER))


def _stream_above_db_sacd(stream: _M.DsdStream, ch: str, lo: float, hi: float) -> Optional[float]:
    sp = _stream_above(stream, ch)
    return _fin(_db10(_SP.band_power(sp, lo, min(hi, 0.5 * float(stream.rate))) / SACD_POWER))


def _stream_line_dbc(stream: _M.DsdStream, ch: str, f: float, f0: float, hi: float) -> Tuple[Optional[float], bool]:
    """(the stream's own line at f in dBc against its tone at f0, whether it stands clear of its floor); the floor's
    level as a bound when it does not."""
    sp = _stream_inband(stream, ch, hi)
    t = _sp_line(sp, f0)
    p = _sp_line(sp, f)
    nz = _sp_bin_noise(sp, f)
    if not t > 0:
        return None, False
    seen = p > 0 and (nz <= 0 or _db10(p / nz) >= LINE_SEEN_OVER_NOISE_DB)
    if seen:
        return _fin(_db10(p / t)), True
    return _fin(_db10(nz * 10.0 ** (LINE_SEEN_OVER_NOISE_DB / 10.0) / t)), False


def _beside(r: Reading, value: Optional[float], unit: Optional[str] = None, why: str = "", bound: Optional[str] = None,
            extra: Sequence[str] = ()) -> Reading:
    """The stream's own figure as a reading beside r [design 5.5]: key r.key + "Sent", its label r's without the
    method."""
    base = r.label.split(" (by the method")[0]
    notes = ("the test signal's own figure, read from the stream as sent (5.5) through the same band, weighting and "
             "notch",) + tuple(extra)
    v = _fin(value)
    if v is None:
        return _M.dash(r.key + "Sent", f"{base}, the stream as sent", unit or r.unit,
                       why or "the stream as sent has nothing to read here", channel=r.channel, notes=notes)
    return Reading(key=r.key + "Sent", label=f"{base}, the stream as sent", value=v, unit=unit or r.unit,
                   channel=r.channel, bound=bound, notes=notes)


# ---------------------------------------------------------------------------------------------------------------------
# Levels: the output at 0 dB SA-CD, PCM full scale [design 9.2]
# ---------------------------------------------------------------------------------------------------------------------

# The 1 kHz tones the output at 0 dB SA-CD is read on, the first played first: dsd:t0 (the device check, thd, noise,
# oob, lowlevel) and dsd:lvl:0 (the level sweep's 0 dB SA-CD point, which S2's compression is read against).
_SACD_PARTS = ("dsd:t0", "dsd:lvl:0", "dsd:t20", "dsd:f:1000", "dsd:t60")
_SACD_AT_ZERO = ("dsd:t0", "dsd:lvl:0")


def _sacd_from_part(part: _M.Part, ch: str) -> Tuple[float, float, str]:
    """(volts RMS at 0 dB SA-CD, the tone's frequency, words) from a part's DSD tone: its fitted line over the line's
    amplitude as sent, scaled to a sine of peak 0.5 of full modulation [SA-CD Part 2 D.2], read after the 50 kHz
    low-pass of [design 9.2; SA-CD Part 2 D.1] (its loss, sb_lowpass_db, is negative: applied, it lowers the reading;
    nothing at 1 kHz)."""
    lf = _tone(part, ch)
    f0 = float(lf.line.freq)
    v = _gain_v(lf) * SACD_REF_AMP / math.sqrt(2.0) * 10.0 ** (_lp_db(f0) / 20.0)
    return v, f0, part.name


def _sacd_part(inp: MeasInput, ch: str) -> Any:
    """The part whose tone _sacd_v reads on channel ch. Where that is the record's output of an earlier run: the stream it
    was read with, if the record says that one was over the peak modulation limit (SACD_SIGNAL_RECORD), else None (an
    older record does not say)."""
    for name in _SACD_PARTS:
        if inp.has(name):
            try:
                _sacd_from_part(inp.part(name), ch)
            except _Dash:
                continue
            return inp.part(name)
    rec = inp.record or {}
    over = rec.get(SACD_SIGNAL_RECORD)
    if not isinstance(over, dict) or not over or _sacd_v(inp, ch)[0] is None:
        return None
    # (a record without this channel's own output gives the lower of the channels', so any channel's stream may be its)
    by = rec.get("sacdVByChannel")
    got = over.get(ch) if isinstance(by, dict) and _fin(by.get(ch)) is not None else next(iter(over.values()))
    if not isinstance(got, dict):
        return None
    return _EarlierStream(f"{got.get('signal') or 'at 0 dB SA-CD'} from an earlier run",
                          {**got, "limitsOk": {"peakModulation": False}})


def _sacd_names(inp: MeasInput) -> List[str]:
    """The names of this run's parts that the output at 0 dB SA-CD is read on."""
    return [p.name for p in (_sacd_part(inp, ch) for ch in CHANNELS) if isinstance(p, _M.Part)]


def _sacd_v(inp: MeasInput, ch: str) -> Tuple[Optional[float], str]:
    """The output at 0 dB SA-CD on channel ch, volts RMS, and where it came from: a 1 kHz tone of this run (dsd:t0
    first), else the record's (an earlier S1)."""
    for name in _SACD_PARTS:
        if inp.has(name):
            try:
                v, f0, _ = _sacd_from_part(inp.part(name), ch)
            except _Dash:
                continue
            return v, (f"read on {name} ({_hz(f0)})" if name in _SACD_AT_ZERO
                       else f"scaled from {name} ({_hz(f0)}) by its level as sent")
    rec = inp.record or {}
    by = rec.get("sacdVByChannel") or {}
    v = _fin(by.get(ch)) if isinstance(by, dict) else None
    if v is None:
        v = _fin(rec.get("sacdV"))
    if v is not None and v > 0:
        return v, "the output at 0 dB SA-CD from an earlier reading (the record's)"
    return None, "the output at 0 dB SA-CD is not known in this run (no 1 kHz DSD tone)"


def _pcm_fs_v(inp: MeasInput, ch: str, on: Optional[_M.Part] = None) -> Tuple[Optional[float], str, bool, str, Tuple[str, ...]]:
    """(PCM full scale's output on channel ch, volts RMS of a full-scale sine, where it came from in words, whether it was
    measured at full scale, why a level the DAC check saved could not be put on the input range of `on`, the part whose
    tone is held against it: dac.pathcheck._saved_on's code, "" where it could [design 7.2 item 7], and the names of the
    parts it was read from, a pcm:t0 that can't be read among them: dac.pathcheck._carried's for a level of the record).
    Measured: pcm:t0 of this run (its fitted line over its amplitude as sent, where it stands
    over its noise: a dead channel's fit is noise and no scale), else L2 [design 9.1] where L1 is full scale. Else an
    estimate: the device check's gain at a linear drive, which holds whatever the DAC does at L1, else L2 raised by L1.
    L2 is channel ch's own where the record has L2 by channel (none for ch: not the other channel's). Last,
    dac.fullScaleV as the person gives it, not measured."""
    from dac import pathcheck as _PC               # here, as s11_lock has it: dac.pathcheck reads this module too
    if inp.has("pcm:t0"):
        p = inp.part("pcm:t0")
        try:
            lf = _tone(p, ch)
        except _Dash as e:
            return None, f"pcm:t0 could not be read: {e.reason}", False, "", ("pcm:t0",)
        if not _PC._Rec(p, ch).seen(float(lf.line.freq)):
            return None, "pcm:t0 could not be read: its tone is not above the noise", False, "", ("pcm:t0",)
        return _gain_v(lf) / math.sqrt(2.0), "PCM full scale read on pcm:t0, played on the same stream", True, "", ("pcm:t0",)
    l2 = None
    if inp.l2_v and inp.l1_dbfs is not None:
        by = (inp.record or {}).get("l2VByChannel")
        by = _PC._per_channel(by) if isinstance(by, dict) else {}
        l2 = by.get(ch) if by else float(inp.l2_v)
        words, measured = _PC.scale_words("L2 of the DAC check", float(inp.l1_dbfs))
    v, how, why, of = (None, "", "", ()) if l2 and measured else _PC._gain_scale(inp, ch, on)
    if v:
        return v, how, False, why, of
    if l2:
        v, how, why = _PC._saved_on(inp, l2 * 10.0 ** (-float(inp.l1_dbfs) / 20.0), on, ch if by else "")
        return v, words + how, measured, why, _PC._carried(inp)
    given = _fin(((inp.settings or {}).get("dac") or {}).get("fullScaleV"))
    if given is not None and given > 0:
        return given, "PCM full scale as entered (Rated full-scale output), not measured", False, "", ()
    return None, ("PCM full scale's output is not known in this run: it is read on pcm:t0, which the DAC check of a "
                  "DSD format plays on the audio-device route"), False, "", ()


# ---------------------------------------------------------------------------------------------------------------------
# S1: the output at 0 dB SA-CD and the DSD-to-PCM offset [design 9.2]
# ---------------------------------------------------------------------------------------------------------------------

def s1_reference(inp: MeasInput) -> Result:
    """[design 10.3 S1, 9.2]: the output at 0 dB SA-CD (1 kHz, dsd:t0) in volts, and the DSD-to-PCM offset, the
    output at 0 dB SA-CD against the output at PCM full scale (_pcm_fs_v: pcm:t0, else the device check's L2 where L1 is
    full scale, else an estimate by its gain or its L2, else dac.fullScaleV as given; record "pcmFullScale", by channel
    {"v", "measured", "from"}):
    0 dB by the Scarlet Book's recommendation [SA-CD Part 2 E.1], about -6 dB on many DACs. The stream's own tone
    level as sent is printed beside. The record carries sacdV, sacdVByChannel, dsdOffsetDb and dsdOffsetDbByChannel, and
    SACD_SIGNAL_RECORD where it applies, which app.dacanalyse keeps with the run [design 11.1]."""
    res = Result(procedure="dsd.s1_reference")
    lab_v, lab_off = "Output at 0 dB SA-CD (1 kHz)", "DSD-to-PCM offset (the output at 0 dB SA-CD against PCM full scale)"
    if not any(inp.has(n) for n in _SACD_PARTS):
        res.readings = _absent("sacdV", lab_v, "V") + _absent("dsdOffsetDb", lab_off, "dB")
        res.summary = f"Output at 0 dB SA-CD: {NOT_MEASURED}."
        return res
    sacd: Dict[str, float] = {}
    offs: Dict[str, float] = {}
    for ch in CHANNELS:
        start = len(res.readings)
        v, how = _sacd_v(inp, ch)
        notes = [how, "volts RMS of a sine at 0 dB SA-CD (a peak of half full modulation, SB D.2)",
                 "read after 9.2's 50 kHz low-pass, in arithmetic"]
        read_on = _sacd_part(inp, ch)
        part = read_on if isinstance(read_on, _M.Part) else None      # (an earlier run's output: nothing of this run's tones)
        if part is not None and isinstance(part.sent, _M.DsdStream):
            own = _own_figs(part.sent, ch)
            lvl = _fin(own.get("toneDbSacd"))
            if lvl is not None:
                notes.append(_W.minus(f"the stream's own tone as sent reads {_W.db(lvl, 'dB SA-CD', signed=True)} "
                                      f"(asked {_W.db(float(part.spec.level or 0.0), 'dB SA-CD', signed=True)})"))
            notes.append(f"profile {part.sent.profile}, seed {int(part.spec.seed)}")
        if v is None:
            res.readings.append(_M.dash("sacdV", lab_v, "V", how, channel=ch))
            res.readings.append(_M.dash("dsdOffsetDb", lab_off, "dB", how, channel=ch))
            continue
        sacd[ch] = v
        res.readings.append(Reading("sacdV", lab_v, v, "V", channel=ch, notes=tuple(notes)))
        res.readings.append(Reading("sacdDbv", "Output at 0 dB SA-CD (1 kHz), in dBV", _db20(v), "dBV", channel=ch,
                                    notes=(how,)))
        # (an earlier run's stream has no capture whose input range that level could be put on: held against it as saved)
        fs_v, fs_how, fs_measured, *_ = _pcm_fs_v(inp, ch, read_on if isinstance(read_on, _M.Part) else None)
        if fs_v is None or not fs_v > 0:
            res.readings.append(_M.dash("dsdOffsetDb", lab_off, "dB", fs_how, channel=ch))
            _peak_marked(res.readings, start, [read_on])
            continue
        res.record.setdefault("pcmFullScale", {})[ch] = {"v": fs_v, "measured": fs_measured, "from": fs_how}
        off = _db20(v / fs_v)
        offs[ch] = off
        near = min(PCM_OFFSETS_DB, key=lambda o: abs(off - o))
        onotes = [fs_how, _W.minus(f"PCM full scale's output {_W.num(fs_v, 'V')}"),
                  "0 dB by the Scarlet Book's recommendation (SB E.1); about −6 dB on many DACs (9.2)",
                  _W.minus(f"nearest {_W.db(near, signed=True)} of the two usual offsets")]
        res.readings.append(Reading("dsdOffsetDb", lab_off, off, "dB", channel=ch, notes=tuple(onotes)))
        _peak_marked(res.readings, start, [read_on])
    if sacd:
        low = min(sacd, key=lambda c: sacd[c])
        res.record.update({"sacdV": sacd[low], "sacdVByChannel": dict(sacd)})
        over = {c: _peak_saved(_sacd_part(inp, c)) for c in sacd}
        if any(over.values()):
            res.record[SACD_SIGNAL_RECORD] = {c: v for c, v in over.items() if v}
        if offs:
            res.record.update({"dsdOffsetDb": offs.get(low, next(iter(offs.values()))),
                               "dsdOffsetDbByChannel": dict(offs)})
    res.record["streams"] = _streams_record(inp, list(_SACD_PARTS))
    r = res.reading("dsdOffsetDb", "L") or res.reading("dsdOffsetDb")
    v = res.reading("sacdV", "L") or res.reading("sacdV")
    res.summary = _W.minus(f"Output at 0 dB SA-CD: {v.words() if v else '—'}; DSD-to-PCM offset: "
                           f"{r.words() if r else '—'}.")
    return res


def _streams_record(inp: MeasInput, names: Iterable[str]) -> Dict[str, Any]:
    """[design 11.1]: for each DSD part read, the profile, seed, digest and the stream's own figures the reading stands
    by: peakModulation over the signal and peakModulationWhole over the whole stream, its lead and tail with it, each the
    largest window of 28 bits [SA-CD Part 2 D.3.1]."""
    out: Dict[str, Any] = {}
    for n in names:
        if not inp.has(n):
            continue
        p = inp.part(n)
        if not isinstance(p.sent, _M.DsdStream):
            continue
        f = p.sent.figures or {}
        out[n] = {"profile": p.sent.profile, "seed": int(p.spec.seed), "digest": p.sent.digest,
                  "figures": {k: f.get(k) for k in ("thdnDb", "noiseDbSacd", "toneDbSacd", "hf40to100DbSacd",
                                                     "peakModulation", "peakModulationWhole", "longTermDbSacd",
                                                     "bandsDb", "halfRateLine", "quarterRateLine", "limitsOk")}}
    return out


# ---------------------------------------------------------------------------------------------------------------------
# THD+N on one DSD tone part and channel (S2, S3, S10)
# ---------------------------------------------------------------------------------------------------------------------

def _thdn(inp: MeasInput, part: _M.Part, ch: str) -> Dict[str, Any]:
    """The arithmetic of [AES17 6.3.1] on a DSD part: the low-pass sum from 20 Hz to the band-edge [AES17 5.2.5], the
    fundamental removed by the second-order notch of Q dac.notchQ [AES17 5.2.8: Q from 1.2 to 3], the residual over
    the total through the same low-pass; the stream's own through the same band and notch [design 5.5]; the analyzer's
    own where characterised [design 7.6]."""
    lf = _tone(part, ch)
    f0 = float(lf.line.freq)
    edge, notes = _edge(inp, part)
    notch = _F.Notch(f0, _q(inp))
    total = _bsum(part, ch, LOW_HZ, edge, lowpass=True)
    if not total > 0:
        raise _Dash("nothing was read in the band")
    resid = _bsum(part, ch, LOW_HZ, edge, notch=notch, lowpass=True)
    stream = _stream(part)
    own_stream = _stream_thdn_db(stream, ch, f0, edge, notch)
    char = _Char(inp)
    tone_dbv = _db20(lf.amp_v / math.sqrt(2.0))
    n = char.noise_v2(part, ch, LOW_HZ, edge, notch=notch)
    # [AES17 5.2.11, Table 2]: the analyzer's own THD+N is its noise and its loopback harmonics in band, as powers
    # [design 7.6], every harmonic in the band counting, beyond the tenth too ([design 2.2]); with one that has no
    # loopback figure that limits it (none, or one held from a quieter tone) it is only partly known: it may show the
    # analyzer limits the reading, never verify it nor bound the DAC's (harmonics_known; the program's own rule). Only
    # the orders the characterisation defines count so; those above it are taken as negligible and said in a note
    # (aes17.own_harm_needed [design 2.2, 7.6])
    own_an = None
    own_harm = None
    known = True
    beyond: List[int] = []
    if n is not None:
        hp = 0.0
        for h in range(2, int(edge // f0) + 2):
            if h * f0 > edge:
                break
            d = char.loopback_dbc(part, ch, h, tone_dbv, f0)
            if d is None:
                if _A17.own_harm_needed(h):
                    known = False
                else:
                    beyond.append(h)
                continue
            hp += 0.5 * lf.amp_v ** 2 * 10.0 ** (d / 10.0) * float(_F.notch_response(notch, np.array([h * f0]))[0])
        own_an = _fin(_db10((n + hp) / total))
        # [design 11.2]: the analyzer's harmonics add to the DAC's as vectors and may cancel them
        own_harm = _fin(_db10(hp / total)) if hp > 0 else None
    return {"tone": lf, "f0": f0, "edge": edge, "notes": notes, "total": total, "res": resid, "notch": notch,
            "stream": own_stream, "analyzer": own_an, "analyzerHarm": own_harm, "analyzerHarmKnown": known,
            "analyzerBeyond": _A17.beyond_char_note(beyond), "toneDbv": tone_dbv}


def _thdn_reading(inp: MeasInput, part: _M.Part, ch: str, key: str, label: str) -> List[Reading]:
    try:
        t = _thdn(inp, part, ch)
    except _Dash as e:
        return [_M.dash(key, label, "dB", e.reason, channel=ch), _M.dash(key + "Sent", f"{label}, the stream as sent",
                                                                          "dB", e.reason, channel=ch)]
    lvl = part.spec.level
    notes = [f"band {_hz(LOW_HZ)} to {_hz(t['edge'])}", "unweighted", "detector RMS", t["notch"].describe(),
             "dB re the total signal read through the same low-pass",
             _W.minus(f"test level {_W.db(float(lvl or 0.0), 'dB SA-CD', signed=True)}, {_hz(t['f0'])}"),
             f"profile {part.sent.profile}"] + t["notes"] + list(t.get("analyzerBeyond") or [])
    if t["stream"] is not None:
        notes.append(_W.minus(f"the stream's own as sent: {_W.db(t['stream'])}"))
    r = _rd(key, label, _db10(t["res"] / t["total"]), "dB", ch, reason="the residual is empty", notes=tuple(notes))
    r = _S.judged(r, t["analyzer"], t["stream"], kind="noise", coherent_db=t.get("analyzerHarm"),
                  harmonics_known=t.get("analyzerHarmKnown", True))
    return [_named(r, "6.3.1"), _beside(r, t["stream"], "dB")]


def _harmonics(inp: MeasInput, part: _M.Part, ch: str, suffix: str = "") -> List[Reading]:
    """Each harmonic 2 to HARMONICS_MAX in band from its fitted line, dBc, a "<" bound where it does not stand
    LINE_SEEN_OVER_NOISE_DB over the noise of its bin [design 11.2]; beside it the stream's own line [design 5.5],
    judged as vectors (the program's own method)."""
    out: List[Reading] = []
    try:
        lf = _tone(part, ch)
    except _Dash as e:
        return [_M.dash(f"h2{suffix}", "Harmonic 2", "dBc", e.reason, channel=ch)]
    f0 = float(lf.line.freq)
    edge, _ = _edge(inp, part)
    n_grid = len(part.split.remainder[ch])
    bin_hz = part.grid.fs / float(n_grid)
    char = _Char(inp)
    stream = _stream(part)
    tone_dbv = _db20(lf.amp_v / math.sqrt(2.0))
    for h in range(2, HARMONICS_MAX + 1):
        fh = h * f0
        if fh > edge:
            break
        key, label = f"h{h}{suffix}", f"Harmonic {h}"
        own, seen_own = _stream_line_dbc(stream, ch, fh, f0, max(edge, _T.UPPER_BAND_EDGE_HZ))
        if own is None:
            own_note = "the stream's own could not be read"
        elif seen_own:
            own_note = _W.minus(f"the stream's own as sent: {_W.db(own, 'dBc')}")
        else:
            own_note = _W.minus(f"the stream's own as sent: under {_W.num(own, 'dBc', toward=_W.UP)} (not over its floor)")
        hl = _line_at(part, ch, fh)
        if hl is None:
            out.append(_M.dash(key, label, "dBc", "the harmonic was not on the split's line list", channel=ch))
            continue
        lo, hi = max(LOW_HZ, fh - LINE_NOISE_SIDE_HZ), fh + LINE_NOISE_SIDE_HZ
        _, rem = _C.band_parts(part.split, ch, lo, hi, fs=int(part.grid.fs))
        width = min(hi, 0.5 * part.grid.fs) - lo
        floor = (rem / width * bin_hz if width > 0 else 0.0) * 10.0 ** (LINE_SEEN_OVER_NOISE_DB / 10.0)
        p = 0.5 * hl.amp_v ** 2
        notes = (f"{_hz(fh)}, the fitted line in its own bin ({_W.num(bin_hz, 'Hz')} wide)", "dBc re the fundamental's "
                 "line", own_note, f"{part.name}")
        lbd = char.loopback(part, ch, h, tone_dbv, f0)
        lb = None if lbd is None or lbd.get("heldNearerTop") else float(lbd["dbc"])
        # a figure held from a quieter tone is shown, never judged against [design 2.2, 11.2]
        held = lbd if lb is None and lbd is not None and lbd.get("heldNearerTop") else None
        if held is not None:
            notes = notes + (_W.minus(f"analyzer in loopback {_W.db(float(held['dbc']), 'dBc')}: {held['words']}"),)
        if own is None:
            # [design 5.5, 11.2]: the stream's own line here is not known at all, and it adds to the DAC's as a vector
            # and may cancel it: nothing bounds or verifies the DAC's
            st = _M.Standing("not judged", None, None, "The test signal's own line here could not be read: it adds to "
                             "the DAC's as a vector and may cancel it, so this figure is not judged and no bound on "
                             "the DAC's is given (5.5, 11.2).")
            if p <= floor:
                # the "<" is on the level read, never on the DAC's own: said so, as docs/api.md does
                st = _M.Standing("not judged", None, None, "The \"<\" means that the level read is under the noise. It "
                                 "is not a bound on the DAC's own harmonic. The test signal's own line at this frequency "
                                 "could not be read, and it may cancel some or all of the DAC's harmonic. This figure is "
                                 "therefore not judged (5.5, 11.2).")
                r = Reading(key=key, label=label, value=_db20(math.sqrt(floor / (0.5 * lf.amp_v ** 2))), unit="dBc",
                            channel=ch, bound="<", standing=st, notes=notes + (
                                f"not {_W.db(LINE_SEEN_OVER_NOISE_DB)} over the noise in its bin: what was read is "
                                f"under the noise",))
            else:
                r = Reading(key=key, label=label, value=_db20(hl.amp_v / lf.amp_v), unit="dBc", channel=ch,
                            notes=notes, standing=st)
            out.append(r)
            out.append(_beside(r, own, "dBc", why="the stream's own could not be read"))
            continue
        if p <= floor:
            # [design 11.2, 5.5]: the floor, the analyzer in loopback and the stream's own line summed as amplitudes,
            # never the floor alone: the stream's line adds to the DAC's as a vector too and may cancel it; the
            # stream's own as sent stays beside it
            out.append(_A17.under_noise_bound(key, label, ch, math.sqrt(floor / (0.5 * lf.amp_v ** 2)), lb, notes,
                                              LINE_SEEN_OVER_NOISE_DB, held=held, signal_dbc=own,
                                              signal_seen=seen_own))
            out.append(_beside(out[-1], own, "dBc", bound=None if seen_own else "<"))
            continue
        r = Reading(key=key, label=label, value=_db20(hl.amp_v / lf.amp_v), unit="dBc", channel=ch, notes=notes)
        r = _S.judged(r, lb, own if seen_own else None, kind="harmonic", signal_bound_db=None if seen_own else own,
                      ranged=_CP.measured_at_level(lbd))
        r = _A17.with_held(r, held)
        out.append(r)
        out.append(_beside(r, own, "dBc", bound=None if seen_own else "<"))
    return out


# ---------------------------------------------------------------------------------------------------------------------
# S2: the highest usable level, found as L1 is [design 9.1, 9.2; AES17 6.2.1]
# ---------------------------------------------------------------------------------------------------------------------

def s2_highest(inp: MeasInput) -> Result:
    """[design 10.3 S2, 9.2]: 1 kHz raised to the profile's measured highest level (+3.10 dB SA-CD, the format's [SA-CD
    Part 2 D.3.1], only for the high-level profiles: the app plays the levels above the chosen profile's highest with
    the other), parts dsd:lvl:<db> (and dsd:t0): THD+N and compression against level, and the highest usable level found
    as L1 is ([design 9.1]; the THD+N and compression methods of [AES17 6.2.1 a, b]): where THD+N reaches -40 dB, or the
    output falls 0.3 dB short of following, else the highest level played (a bound below the format's +3.10 when no
    profile reaches it). Compression is each level's output against 0 dB SA-CD's (dsd:t0, else the sweep's own
    dsd:lvl:0, else the record's), less the level asked."""
    res = Result(procedure="dsd.s2_highest")
    label = "Highest usable level"
    pts = []
    for n, p in _dsd_parts(inp).items():
        if (n.startswith("dsd:lvl:") or n == "dsd:t0") and p.spec.kind == "sine":
            lvl = _level(n)
            if lvl is not None and lvl >= S3_FREQ_LEVEL_DB:
                pts.append((lvl, n, p))
    pts.sort()
    # [design 4.3]: a level the run left out (on the test-file route, never heard) is a gap the level is never
    # interpolated across: the sweep stops under it
    gone = sorted(lv for lv in (_level(str(x.get("name"))) for x in ((inp.record or {}).get("leftOut") or [])
                                if isinstance(x, dict) and str(x.get("name", "")).startswith("dsd:lvl:"))
                  if lv is not None and lv >= S3_FREQ_LEVEL_DB)      # the levels S2 reads, as the points above
    if not pts:
        res.readings = _absent("dsdHighest", label, "dB SA-CD")
        res.summary = f"{label}: {NOT_MEASURED}."
        return res
    for ch in CHANNELS:
        ref_v, ref_how = _sacd_v(inp, ch)
        ref_part = _sacd_part(inp, ch)          # the stream every compression is read against, None for the record's
        used: List[Any] = []                    # the parts the level is found from [SA-CD Part 2 D.3.1]
        levels, thdns, comps = [], [], []
        found: Optional[Tuple[float, str]] = None
        under = False
        prev: Optional[Tuple[float, float, float]] = None
        stopped: Optional[float] = None
        unread: Dict[float, str] = {}           # each level whose capture could not be read, with its reason: a gap too
        # (one under every level read takes nothing from the search, which starts at the first read)
        gaps = lambda: gone + [g for g in unread if levels and min(levels) < g not in levels]       # noqa: E731
        for lvl, n, p in pts:
            gap = min((g for g in gaps() if (prev is None or g > prev[0]) and g < lvl), default=None)
            if gap is not None and found is None and stopped is None:
                # the threshold is not searched for across the gap; the levels above it are read all the same
                stopped = gap
            try:
                t = _thdn(inp, p, ch)
            except _Dash as e:
                res.readings.append(_M.dash(f"thdnLevel:{_key_num(lvl)}", "THD+N against level", "dB", e.reason,
                                            channel=ch))
                unread[lvl] = e.reason
                continue
            if found is None and stopped is None:
                used.append(p)
            start = len(res.readings)
            thdn = _db10(t["res"] / t["total"])
            out_db = _db20(t["tone"].amp_v / math.sqrt(2.0))
            comp = None if ref_v is None else out_db - _db20(ref_v) - lvl
            levels.append(lvl)
            thdns.append(thdn)
            comps.append(comp)
            pword = f"played with the {p.sent.profile} profile"
            r = _rd(f"thdnLevel:{_key_num(lvl)}", "THD+N against level", thdn, "dB", ch,
                    notes=(_W.minus(f"at {_W.db(lvl, 'dB SA-CD', signed=True)}"),
                           _W.minus(f"the stream's own as sent: {_W.db(t['stream'])}") if t["stream"] is not None
                           else "the stream's own could not be read", f"band {_hz(LOW_HZ)} to {_hz(t['edge'])}",
                           t["notch"].describe(), pword) + tuple(t.get("analyzerBeyond") or ()))
            r = _S.judged(r, t["analyzer"], t["stream"], kind="noise", coherent_db=t.get("analyzerHarm"),
                  harmonics_known=t.get("analyzerHarmKnown", True))
            res.readings.append(_named(r, "6.3.3"))
            res.readings.append(_beside(r, t["stream"], "dB"))
            _peak_marked(res.readings, start, [p])
            start = len(res.readings)
            if comp is not None:
                res.readings.append(Reading(f"compression:{_key_num(lvl)}", "Compression against level", comp, "dB",
                                            channel=ch, notes=("the output against 0 dB SA-CD's, less the level "
                                                               "asked", f"0 dB SA-CD {ref_how}", pword)))
            elif ref_v is None:
                res.readings.append(_M.dash(f"compression:{_key_num(lvl)}", "Compression against level", "dB",
                                            ref_how, channel=ch))
            _peak_marked(res.readings, start, [p, ref_part])
            if stopped is not None:
                pass
            elif found is None and prev is None and (thdn >= _T.L1_THDN_DB
                                                     or (comp is not None and comp <= -_T.L1_SHORTFALL_DB)):
                # already reached at the lowest level read: where it was crossed is not known, a "<" bound at that
                # level, never a number, as L1 [design 9.1, 9.2; design 0, rule 2]
                found = (lvl, _W.minus(f"already reached at the lowest level read, "
                                       f"{_W.db(lvl, 'dB SA-CD', signed=True)}: the level lies under it, and the sweep "
                                       f"must start lower to find it"))
                under = True
            elif found is None:
                # both limits may be reached in one step: the level is the lower of the two crossings [AES17 6.2.1]
                met = []
                if thdn >= _T.L1_THDN_DB:
                    met.append((_cross(prev[0], lvl, prev[1], thdn, _T.L1_THDN_DB),
                                f"THD+N reaches {_W.db(_T.L1_THDN_DB)}"))
                if comp is not None and comp <= -_T.L1_SHORTFALL_DB:
                    met.append((_cross(prev[0], lvl, prev[2], comp, -_T.L1_SHORTFALL_DB),
                                f"the output is {_W.db(_T.L1_SHORTFALL_DB)} lower than the input level predicts"))
                found = min(met, key=lambda q: q[0], default=None)
            prev = (lvl, thdn, comp if comp is not None else math.nan)
        prof_top = max((float((p.sent.figures or {}).get("profile", {}).get("highestDbSacd") or lvl)
                        for lvl, n, p in pts), default=TOP_DB_SACD)
        notes = ["found the way the maximum input level is found: 1 kHz raised until THD+N reaches −40 dB or the output is 0.3 dB lower "
                 "than the input level predicts", _W.minus(f"levels played up to {_W.db(max(levels) if levels else 0.0, 'dB SA-CD', signed=True)}"),
                 _W.minus(f"the profiles' measured highest level {_W.db(prof_top, 'dB SA-CD', signed=True)}; the "
                          f"format's {_W.db(TOP_DB_SACD, 'dB SA-CD', signed=True)} (SB D.3.1)")]
        by_prof: Dict[str, List[float]] = {}
        for lvl, n, p in pts:
            by_prof.setdefault(str(p.sent.profile), []).append(lvl)
        if len(by_prof) > 1:
            # [design 5.5, 9.2]: a quiet profile stops short of +3.10 dB SA-CD; the levels above it are the
            # high-level one's
            notes.append(_W.minus("the profile changes with level: " + "; ".join(
                f"{name} from {_W.db(min(v), 'dB SA-CD', signed=True)} to {_W.db(max(v), 'dB SA-CD', signed=True)}"
                for name, v in sorted(by_prof.items(), key=lambda kv: min(kv[1])))))
        start = len(res.readings)
        if not levels:
            res.readings.append(_M.dash("dsdHighest", label, "dB SA-CD", "no level was read", channel=ch))
        elif found is not None:
            res.readings.append(Reading("dsdHighest", label, found[0], "dB SA-CD", channel=ch,
                                        bound="<" if under else None, notes=tuple([found[1]] + notes)))
        elif stopped is not None or any(g > max(levels) for g in gaps()):
            # a level left out of the run (not heard), or one that could not be read, stops the search: the level lies at
            # least at the last one read under it, and nothing over the gap says more
            gap = stopped if stopped is not None else min(g for g in gaps() if g > max(levels))
            under_gap = [lv for lv in levels if lv < gap]
            why = _W.minus(f"the level at {_W.db(gap, 'dB SA-CD', signed=True)} "
                           + (f"was not read ({unread[gap]})" if gap in unread else "was left out of the run (not heard)"))
            if not under_gap:
                res.readings.append(_M.dash("dsdHighest", label, "dB SA-CD", f"{why}, and no level under it was read",
                                            channel=ch))
            else:
                res.readings.append(Reading("dsdHighest", label, max(under_gap), "dB SA-CD", channel=ch, bound=">",
                                            notes=tuple([_W.minus(f"neither limit was reached up to "
                                                                  f"{_W.db(max(under_gap), 'dB SA-CD', signed=True)}. "
                                                                  f"{why[:1].upper()}{why[1:]}, so the search stopped "
                                                                  "there, and the highest level is at least this")] + notes)))
        elif max(levels) >= TOP_DB_SACD - 1e-6:
            res.readings.append(Reading("dsdHighest", label, TOP_DB_SACD, "dB SA-CD", channel=ch,
                                        notes=tuple(["neither reached by the format's highest level: it is that "
                                                     "level (as for a DAC that reaches neither by full scale)"]
                                                    + notes)))
        else:
            res.readings.append(Reading("dsdHighest", label, max(levels), "dB SA-CD", channel=ch, bound=">",
                                        notes=tuple(["neither reached by the highest level the profiles can play: "
                                                     "at least this"] + notes)))
        _peak_marked(res.readings, start, used + [ref_part])
        if levels:
            res.series.append(_A17.linked(Series(key=f"thdnLevel:{ch}", label=f"THD+N against level ({ch})",
                                                 view="thdn-level", x=[float(v) for v in levels],
                                                 y=[_fin(v) for v in thdns], x_unit="dB SA-CD", y_unit="dB",
                                                 channel=ch, kind="points"),
                                          [f"thdnLevel:{_key_num(v)}" for v in levels]))
    res.record["streams"] = _streams_record(inp, [n for _, n, _ in pts] + _sacd_names(inp))
    # [design 9.2]: the highest usable level as a figure for the record (GET /state's dac.l1DbSacd), as [design 9.1]'s
    # l1Dbfs is for PCM;
    # null where it is only a bound or a dash
    by = {}
    got = []
    for ch in ("L", "R"):
        h = res.reading("dsdHighest", ch)
        by[ch] = float(h.value) if h is not None and h.value is not None and h.bound is None else None
        if h is not None and h.value is not None:
            got.append((float(h.value), h.bound))
    res.record["l1DbSacdByChannel"] = by
    # the device's is the lower of the two channels, as L1's [design 9.1, 9.2]: a figure only where that lower one is
    # known exactly. Withheld where a channel was not read, where one is only "<" (it may lie under any exact figure),
    # or where one is only ">" under the lowest exact figure
    exact = [v for v, b in got if b is None]
    low = min(exact, default=None)
    bounded = (low is None or len(got) < len(by) or any(b == "<" for _, b in got)
               or any(b == ">" and v < low for v, b in got))
    res.record["l1DbSacd"] = None if bounded else low
    if not bounded:
        r = next(res.reading("dsdHighest", ch) for ch in ("L", "R") if by[ch] == low)
        res.summary = _W.minus(f"{label}: {r.words()}, the lower of the two channels.")
    else:
        rs = [(ch, res.reading("dsdHighest", ch)) for ch in ("L", "R")]
        res.summary = _W.minus(f"{label}: " + "; ".join(f"{ch} {r.words()}" for ch, r in rs if r is not None) + ".")
    return res


def _cross(x0: float, x1: float, v0: float, v1: float, crit: float) -> float:
    """Where a straight line through (x0, v0) and (x1, v1) reaches crit (x1 when it does not cross between): linear
    interpolation between the two levels played, the program's own way of placing [AES17 6.2.1]'s point between
    steps."""
    if not (math.isfinite(v0) and math.isfinite(v1)) or v1 == v0:
        return x1
    x = x0 + (crit - v0) * (x1 - x0) / (v1 - v0)
    return float(min(max(x, min(x0, x1)), max(x0, x1)))


# ---------------------------------------------------------------------------------------------------------------------
# S3: THD+N and harmonics [design 10.3 S3; the methods of AES17 6.3.1, 6.3.2]
# ---------------------------------------------------------------------------------------------------------------------

def s3_thdn(inp: MeasInput) -> Result:
    """[design 10.3 S3]: THD+N and harmonics at 0, -20 and -60 dB SA-CD (dsd:t0, dsd:t20, dsd:t60) and against frequency
    at -20 dB SA-CD (dsd:f:<hz>), as [design 10.1] reads them [AES17 6.3.1, 6.3.2, 6.3.3], in 20 kHz (the band-edge),
    each beside the stream's own through the same band and notch, and "limited by the test signal" where the stream is
    not 9.5 dB better [AES17 5.2.11; design 5.5]. Keys: thdn (0 dB SA-CD), thdnLevel:<db>, thdn:<hz>:-20, h<n> (at 0 dB
    SA-CD), h<n>:<db> (at -20 and -60 dB SA-CD), each with a "...Sent" reading of the stream's own."""
    res = Result(procedure="dsd.s3_thdn")
    level_parts = [(db, f"dsd:t{_key_num(-db)}") for db in S3_LEVELS_DB]
    freq_parts = sorted(((float(n.split(":")[2]), n) for n in inp.parts if n.startswith("dsd:f:")
                         and _fin(n.split(":")[2]) is not None), key=lambda x: x[0])
    if not any(inp.has(n) for _, n in level_parts) and not freq_parts:
        res.readings = _absent("thdn", "THD+N at 0 dB SA-CD", "dB")
        res.summary = f"THD+N: {NOT_MEASURED}."
        return res
    for db, n in level_parts:
        key = "thdn" if db == 0.0 else f"thdnLevel:{_key_num(db)}"
        label = ("THD+N at 0 dB SA-CD" if db == 0.0 else
                 _W.minus(f"THD+N at {_W.db(db, 'dB SA-CD', signed=True)}"))
        if not inp.has(n):
            if db == 0.0 or not freq_parts:
                res.readings.extend(_absent(key, label, "dB"))
            continue
        part = inp.part(n)
        start = len(res.readings)
        for ch in CHANNELS:
            res.readings.extend(_thdn_reading(inp, part, ch, key, label))
            # [design 10.3 S3]: harmonics at each of the three levels (h<n> at 0 dB SA-CD, h<n>:<db> below it)
            hs = _harmonics(inp, part, ch, suffix="" if db == 0.0 else f":{_key_num(db)}")
            if db != 0.0:
                lev = _W.minus(f"at {_W.db(db, 'dB SA-CD', signed=True)}")
                hs = [dataclasses.replace(r, label=f"{r.label}, {lev}") for r in hs]
            res.readings.extend(hs)
        _peak_marked(res.readings, start, [part])
    for ch in CHANNELS:
        xs, ys, own, ks = [], [], [], []
        for f, n in freq_parts:
            part = inp.part(n)
            key = f"thdn:{_key_num(f)}:{_key_num(S3_FREQ_LEVEL_DB)}"
            rs = _thdn_reading(inp, part, ch, key, _W.minus(f"THD+N against frequency at "
                                                             f"{_W.db(S3_FREQ_LEVEL_DB, 'dB SA-CD', signed=True)}"))
            edge, _ = _edge(inp, part)
            if not any(h * f <= edge for h in range(2, 11)):
                rs = [dataclasses.replace(r, notes=r.notes + ("no harmonic of this tone lies in the band: noise "
                                                              "alone",)) for r in rs]
            _peak_marked(rs, 0, [part])
            res.readings.extend(rs)
            xs.append(f)
            ys.append(None if rs[0].is_dash else float(rs[0].value))
            ks.append(key)
            own.append(None if rs[1].is_dash else float(rs[1].value))
        if xs:
            res.series.append(_A17.linked(Series(key=f"thdnFreq:{ch}", label=f"THD+N against frequency ({ch})",
                                                 view="thdn-frequency", x=xs, y=ys, x_unit="Hz", y_unit="dB",
                                                 channel=ch, kind="points", log_x=True), ks))
            res.series.append(Series(key=f"thdnFreqSent:{ch}", label=f"The stream as sent ({ch})",
                                     view="thdn-frequency", x=xs, y=own, x_unit="Hz", y_unit="dB", channel=ch,
                                     kind="points", log_x=True, role="as sent"))
    res.record["streams"] = _streams_record(inp, [n for _, n in level_parts] + [n for _, n in freq_parts])
    r = res.reading("thdn", "L") or res.reading("thdn")
    if r is not None:
        st = f", {r.standing.word}" if r.standing is not None and not r.is_dash else ""
        res.summary = _W.minus(f"THD+N at 0 dB SA-CD: {r.words()}{st}.")
    else:
        res.summary = "THD+N against frequency."
    return res


# ---------------------------------------------------------------------------------------------------------------------
# S4: dynamic range and idle noise [design 10.3 S4; the methods of AES17 6.4.1, 6.4.2]; the modulator fed zero and
# the silence pattern apart
# ---------------------------------------------------------------------------------------------------------------------

def _cap_spec(part: _M.Part, ch: str) -> _SP.Spec:
    """The capture's own power average (Hann, half overlapping blocks [Heinzel 2002, §C.4, Table 2]): for parts with
    no tone to split by."""
    x = np.asarray(part.capture.left if ch == "L" else part.capture.right, dtype=float)
    n = 1 << int(math.floor(math.log2(max(len(x) // 4, 1024))))
    n = min(n, 1 << 16)
    if len(x) < n:
        raise _Dash("the capture is too short to read")
    return _SP.power_average(x, float(part.capture.fs), n, "hann", 0.5, detrend="record")


def _idle_v2(part: _M.Part, ch: str, lo: float, hi: float, weight: str = "none") -> float:
    if part.capture.overloaded:
        raise _Dash("the analyzer's input was overloaded on this capture")
    if not hi > lo:
        # a band that starts at or above the capture's reach (a 44.1 or 48 kHz capture against 20 kHz and up): a dash
        raise _Dash(f"the band lies beyond the capture's reach, {_hz(_reach(part))}")
    try:
        return _SP.band_power(_cap_spec(part, ch), lo, hi, weight=weight)
    except ValueError as e:
        raise _Dash(f"the band could not be read: {e}") from None


def s4_dynamic_range(inp: MeasInput) -> Result:
    """[design 10.3 S4]: dynamic range by the method of [AES17 6.4.1] (dsd:t60, 1 kHz 60 dB under 0 dB SA-CD: low-pass,
    the notch, CCIR-RMS [AES17 5.2.7], RMS; the output at 0 dB SA-CD over that), and idle noise by the method of [AES17
    6.4.2] in two conditions reported apart: the modulator fed zero (dsd:zero, key idleNoise) and the silence pattern
    (dsd:silence, key idleNoiseSilence). A DAC may mute on the pattern: when the silence pattern reads more than
    MUTE_SUSPECT_DB under what the modulator fed zero leaves once the stream's own noise is taken out, the record says
    silenceMuteSuspected (the program's own test). Every figure beside the stream's own [design 5.5]."""
    res = Result(procedure="dsd.s4_dynamic_range")
    char = _Char(inp)
    unit_dr, unit_n = "dB CCIR-RMS", "dBV CCIR-RMS"
    if not any(inp.has(n) for n in ("dsd:t60", "dsd:zero", "dsd:silence")):
        res.readings = (_absent("dynamicRange", "Dynamic range", unit_dr) +
                        _absent("idleNoise", "Idle noise, the modulator fed zero", unit_n) +
                        _absent("idleNoiseSilence", "Idle noise, the silence pattern", unit_n))
        res.summary = f"Dynamic range and idle noise: {NOT_MEASURED}."
        return res
    # dynamic range
    label = "Dynamic range"
    if not inp.has("dsd:t60"):
        res.readings.extend(_absent("dynamicRange", label, unit_dr))
    else:
        part = inp.part("dsd:t60")
        for ch in CHANNELS:
            try:
                lf = _tone(part, ch)
                f0 = float(lf.line.freq)
                edge, enotes = _edge(inp, part)
                notch = _F.Notch(f0, _q(inp))
                p = _bsum(part, ch, LOW_HZ, edge, weight=WEIGHTING, notch=notch, lowpass=True)
                if not p > 0:
                    raise _Dash("nothing was read under the tone")
            except _Dash as e:
                res.readings.append(_M.dash("dynamicRange", label, unit_dr, e.reason, channel=ch))
                continue
            ref, how = _sacd_v(inp, ch)
            lvl = float(part.spec.level if part.spec.level is not None else -DR_DOWN_DB)
            if ref is None:
                ref = lf.amp_v / math.sqrt(2.0) * 10.0 ** (-lvl / 20.0)
                how = _W.minus(f"the output at 0 dB SA-CD not measured in this run: the tone's level scaled up "
                               f"{_W.db(-lvl)}")
            value = _db20(ref) - _db10(p)
            stream = _stream(part)
            own_n = _stream_noise_db_sacd(stream, ch, LOW_HZ, edge, WEIGHTING, notch)
            own_dr = None if own_n is None else -own_n
            own, own_notes = _A17.own_under_tone(_A17._Ctx(inp), part, ch, edge, ref, WEIGHTING, notch)
            notes = [f"band {_hz(LOW_HZ)} to {_hz(edge)}", "CCIR-RMS weighting (BS.468-4 less 5.629 dB)",
                     notch.describe(), "detector RMS", f"dB re the output at 0 dB SA-CD ({_W.num(ref, 'V')}): {how}",
                     _W.minus(f"tone at {_W.db(lvl, 'dB SA-CD', signed=True)}, {_hz(f0)}")] + enotes + own_notes
            if own_dr is not None:
                notes.append(_W.minus(f"the stream's own as sent: {_W.db(own_dr, unit_dr)}"))
            r = _rd("dynamicRange", label, value, unit_dr, ch, notes=tuple(notes))
            r = _S.judged(r, signal_db=own_dr, **own)
            res.readings.append(_named(r, "6.4.1"))
            res.readings.append(_beside(r, own_dr, unit_dr))
            _peak_marked(res.readings, -2, [part, _sacd_part(inp, ch)], stop=-1)      # (it is "dB re" that output)
            _peak_marked(res.readings, -1, [part])
    # idle noise, the two conditions apart
    got: Dict[Tuple[str, str], float] = {}
    for name, key, label in (("dsd:zero", "idleNoise", "Idle noise, the modulator fed zero"),
                             ("dsd:silence", "idleNoiseSilence", "Idle noise, the silence pattern")):
        if not inp.has(name):
            res.readings.extend(_absent(key, label, unit_n))
            continue
        part = inp.part(name)
        stream = part.sent if isinstance(part.sent, _M.DsdStream) else None
        for ch in CHANNELS:
            edge, enotes = _edge(inp, part)
            try:
                p = _idle_v2(part, ch, LOW_HZ, edge, WEIGHTING)
                got[(name, ch)] = _idle_v2(part, ch, LOW_HZ, edge)
            except _Dash as e:
                res.readings.append(_M.dash(key, label, unit_n, e.reason, channel=ch))
                continue
            ref, how = _sacd_v(inp, ch)
            notes = [f"band {_hz(LOW_HZ)} to {_hz(edge)}", "CCIR-RMS weighting (BS.468-4 less 5.629 dB)",
                     "detector RMS", "the capture's power average (no tone to split by)"] + enotes
            own_dbv = None
            why_own = ""
            if name == "dsd:silence":
                notes.append("the silence pattern carries nothing in the band (its lines lie at an eighth and three "
                             "eighths of the DSD rate)")
                why_own = "the silence pattern carries nothing in the band"
            elif stream is not None:
                own = _stream_noise_db_sacd(stream, ch, LOW_HZ, edge, WEIGHTING)
                if own is not None and ref is not None:
                    own_dbv = own + _db20(ref)
                    notes.append(_W.minus(f"the stream's own as sent: {_W.db(own, 'dB SA-CD')} weighted, "
                                          f"{_W.db(own_dbv, unit_n)} at this DAC's output at 0 dB SA-CD"))
                elif own is not None:
                    why_own = "the output at 0 dB SA-CD is not known, so the stream's own has no volts"
                    notes.append(_W.minus(f"the stream's own as sent: {_W.db(own, 'dB SA-CD')} weighted"))
            if ref is not None:
                notes.append(_W.minus(f"{_W.db(_db10(p) - _db20(ref), 'dB SA-CD')}, re the output at 0 dB SA-CD "
                                      f"({how})"))
            r = _rd(key, label, _db10(p), unit_n, ch, notes=tuple(notes), reason="nothing was read in the band")
            an = char.noise_v2(part, ch, LOW_HZ, edge, WEIGHTING)
            r = _S.judged(r, None if an is None else _db10(an), own_dbv, kind="noise")
            res.readings.append(_named(r, "6.4.2"))
            res.readings.append(_beside(r, own_dbv, unit_n, why=why_own))
            # (the stream's own is in that output's volts, and so is what the reading's standing holds it against)
            _peak_marked(res.readings, -2, [part, None if own_dbv is None else _sacd_part(inp, ch)])
    # [design 10.3 S4]: a DAC may mute on the silence pattern
    mute: Dict[str, Optional[bool]] = {}
    words: List[str] = []
    for ch in CHANNELS:
        z, s = got.get(("dsd:zero", ch)), got.get(("dsd:silence", ch))
        if z is None or s is None:
            continue
        zpart = inp.part("dsd:zero")
        ref, _ = _sacd_v(inp, ch)
        edge, _ = _edge(inp, zpart)
        own = (_stream_noise_db_sacd(zpart.sent, ch, LOW_HZ, edge) if isinstance(zpart.sent, _M.DsdStream) else None)
        own_v2 = (10.0 ** ((own + _db20(ref)) / 10.0)) if own is not None and ref is not None else 0.0
        expect = z - own_v2
        an = char.noise_v2(zpart, ch, LOW_HZ, edge)
        if expect <= 0 or expect < 0.5 * z or (an is not None and expect < an * 10.0 ** (MUTE_SUSPECT_DB / 10.0)):
            mute[ch] = None
            words.append(f"{ch}: cannot tell (the DAC's own noise is not clear of the stream's or the analyzer's)")
            continue
        under = _db10(expect) - _db10(s)
        mute[ch] = bool(under > MUTE_SUSPECT_DB)
        res.readings.append(Reading("silenceUnderZero", "The silence pattern under the modulator fed zero, the "
                                    "stream's own taken out", under, "dB", channel=ch,
                                    notes=(f"band {_hz(LOW_HZ)} to {_hz(edge)}, unweighted",
                                           _W.minus(f"over {_W.db(MUTE_SUSPECT_DB)}: mute suspected on the silence "
                                                    f"pattern (10.3 S4)"))))
        # (that output counts only where the stream's own was taken off by it)
        _peak_marked(res.readings, -1, [zpart, inp.part("dsd:silence"), _sacd_part(inp, ch) if own_v2 > 0 else None])
        if mute[ch]:
            words.append(_W.minus(f"{ch}: the silence pattern reads {_W.db(under)} under the DAC's own noise"))
    if mute:
        res.record["silenceMuteSuspected"] = any(bool(v) for v in mute.values())
        res.record["silenceMuteBy"] = mute
        if res.record["silenceMuteSuspected"]:
            res.record["silenceMuteWords"] = ("The DAC may mute on the DSD silence pattern (mute suspected, 10.3 S4): "
                                              + "; ".join(words) + ".")
    res.record["streams"] = _streams_record(inp, ["dsd:t60", "dsd:zero", "dsd:silence"] + _sacd_names(inp))
    bits = []
    for k, lab in (("dynamicRange", "Dynamic range"), ("idleNoise", "idle noise (modulator fed zero)"),
                   ("idleNoiseSilence", "idle noise (silence pattern)")):
        r = res.reading(k, "L") or res.reading(k)
        if r is not None:
            bits.append(f"{lab}: {r.words()}")
    res.summary = _W.minus("; ".join(bits) + ".") + (" Mute suspected on the silence pattern."
                                                      if res.record.get("silenceMuteSuspected") else "")
    return res


# ---------------------------------------------------------------------------------------------------------------------
# S5: ultrasonic noise; S6: the DSD filter; S15: what the stream carries above the band
# ---------------------------------------------------------------------------------------------------------------------

def _first_tone_part(inp: MeasInput) -> Optional[str]:
    for n in ("dsd:t0", "dsd:t20", "dsd:t60"):
        if inp.has(n):
            return n
    return None


def s5_ultrasonic(inp: MeasInput) -> Result:
    """[design 10.3 S5]: the ultrasonic noise of the modulator fed zero (dsd:zero) and with a tone (dsd:t0, else
    dsd:t20): 20 to 50 kHz, 40 to 100 kHz (a band sum: the filters and averaging of [SA-CD Part 2 D.4], which the design
    asks for, are not reproduced, said as a departure) and 20 kHz to the capture's reach, in dB SA-CD (re the output at
    0 dB SA-CD), each beside the stream's own as sent through the same band. A band reaching past the capture's reach is
    read to the reach, on both sides, and says so."""
    res = Result(procedure="dsd.s5_ultrasonic")
    unit = "dB SA-CD"
    names = [n for n in ("dsd:zero", _first_tone_part(inp)) if n is not None and inp.has(n)]
    if not names:
        for k, _, _ in ULTRA_BANDS:
            res.readings.extend(_absent(f"ultra{k}", f"Ultrasonic noise {k}", unit))
        res.summary = f"Ultrasonic noise: {NOT_MEASURED}."
        return res
    for name in names:
        part = inp.part(name)
        sfx = "" if name == "dsd:zero" else ":tone"
        what = "the modulator fed zero" if name == "dsd:zero" else f"with a tone ({name})"
        reach = _reach(part)
        bands = [(k, lo, hi) for k, lo, hi in ULTRA_BANDS] + [("Reach", _T.UPPER_BAND_EDGE_HZ, reach)]
        for ch in CHANNELS:
            ref, how = _sacd_v(inp, ch)
            for k, lo, hi in bands:
                key = f"ultra{k}{sfx}"
                top = min(hi, reach)
                label = (f"Ultrasonic noise, {_hz(lo)} to {_hz(hi)}, {what}" if k != "Reach" else
                         f"Ultrasonic noise, {_hz(lo)} to the capture's reach, {what}")
                if ref is None:
                    res.readings.append(_M.dash(key, label, unit, how, channel=ch))
                    continue
                if not top > lo:
                    # [design 0, rule 2]: a band wholly beyond the capture's reach is a dash with its reason, never a
                    # failure
                    why = f"the band lies beyond the capture's reach, {_hz(reach)}"
                    res.readings.append(_M.dash(key, label, unit, why, channel=ch))
                    res.readings.append(_M.dash(key + "Sent", f"{label}, the stream as sent", unit, why, channel=ch))
                    continue
                try:
                    p = _idle_v2(part, ch, lo, top)
                    own = _stream_above_db_sacd(part.sent, ch, lo, top)
                except _Dash as e:
                    res.readings.append(_M.dash(key, label, unit, e.reason, channel=ch))
                    continue
                except ValueError as e:
                    res.readings.append(_M.dash(key, label, unit, f"the band could not be read: {e}", channel=ch))
                    continue
                value = _db10(p) - _db20(ref)
                deps, notes = [], [f"band {_hz(lo)} to {_hz(top)}", "the capture's Hann power average",
                                   f"dB re the output at 0 dB SA-CD ({_W.num(ref, 'V')}, {how})",
                                   _W.minus(f"{_W.db(_db10(p), 'dBV')} at the output")]
                if top < hi - 1e-6:
                    notes.append(f"read to {_hz(top)}, the capture's reach; the stream's own over the same band")
                if k == "40to100k":
                    deps.append("SB D.4: read as a band sum of the power average; the Scarlet Book's D.4 filters and "
                                "averaging are not reproduced")
                    whole = _fin(_own_figs(part.sent, ch).get("hf40to100DbSacd"))
                    if whole is not None:
                        notes.append(_W.minus(f"the stream's own 40 to 100 kHz, whole: {_W.db(whole, unit)} (the "
                                              f"Scarlet Book's limit {_W.db(_T.DSD_HF_LIMIT_SACD_DB, unit)})"))
                if own is not None:
                    notes.append(_W.minus(f"the stream's own as sent: {_W.db(own, unit)}"))
                r = _rd(key, label, value, unit, ch, notes=tuple(notes), departures=tuple(deps),
                        reason="nothing was read in the band")
                r = _S.judged(r, None, own, kind="noise")
                res.readings.append(r)
                res.readings.append(_beside(r, own, unit))
                _peak_marked(res.readings, -2, [part, _sacd_part(inp, ch)], stop=-1)
                _peak_marked(res.readings, -1, [part])
            if name == "dsd:zero" and ref is not None:
                res.series.extend(_spectrum_series(part, ch, ref))
    res.record["streams"] = _streams_record(inp, names + _sacd_names(inp))
    r = res.reading("ultra40to100k", "L") or res.reading("ultra40to100k")
    res.summary = _W.minus(f"Ultrasonic noise, 40 to 100 kHz, the modulator fed zero: {r.words() if r else '—'}.")
    return res


def _bands_of(sp: _SP.Spec, edges: np.ndarray) -> np.ndarray:
    return np.array([_SP.band_power(sp, float(a), float(b)) for a, b in zip(edges[:-1], edges[1:])])


def _spectrum_series(part: _M.Part, ch: str, ref_v: float) -> List[Series]:
    """The capture's spectrum and the stream's as sent, in dB SA-CD per band of S6_BAND_HZ, to the capture's reach."""
    try:
        cap = _cap_spec(part, ch)
    except _Dash:
        return []
    reach = _reach(part)
    edges = np.arange(S6_FROM_HZ, reach + 1e-6, S6_BAND_HZ)
    if len(edges) < 2:
        return []
    mid = 0.5 * (edges[:-1] + edges[1:])
    pc = _bands_of(cap, edges)
    ps = _bands_of(_stream_above(part.sent, ch), edges)
    return [Series(key=f"ultraSpectrum:{ch}", label=f"At the output, {part.name} ({ch})", view="spectrum",
                   x=[float(v) for v in mid], y=[_fin(_db10(v) - _db20(ref_v)) for v in pc], x_unit="Hz",
                   y_unit="dB SA-CD", channel=ch),
            Series(key=f"ultraSpectrumSent:{ch}", label=f"The stream as sent, {part.name} ({ch})", view="spectrum",
                   x=[float(v) for v in mid], y=[_fin(_db10(v / SACD_POWER)) for v in ps], x_unit="Hz",
                   y_unit="dB SA-CD", channel=ch, role="as sent")]


def s6_filter(inp: MeasInput) -> Result:
    """[design 10.3 S6], the program's own method: the DAC's DSD filter from the modulator's own shaped noise
    (dsd:zero), with no test signal of its own: the output's power over the stream's as sent, band by band (S6_BAND_HZ
    wide) from S6_FROM_HZ to the capture's reach, after taking off the floor read on the silence pattern (dsd:silence:
    the DAC's own noise and the analyzer's, for the pattern, the same byte over and over [DSDIFF 1.5 §1.2], has nothing
    under an eighth of the DSD rate). The gain is put against 1 kHz's, from a tone of the run (volts per unit of full
    modulation on dsd:t0, else dsd:t20, else dsd:t60); without one the response is against its lowest band read and says
    so. Only bands where the output stands S6_OVER_FLOOR_DB over the floor are read. Readings dsdFilter:<Hz> at
    S6_POINTS_HZ and dsdFilterCut, where it is 3 dB down."""
    res = Result(procedure="dsd.s6_filter")
    if not inp.has("dsd:zero"):
        res.readings = _absent("dsdFilter", "DSD filter's response", "dB")
        res.summary = f"DSD filter: {NOT_MEASURED}."
        return res
    if _PCK.converting((inp.settings or {}).get("dac")):
        # what the filter was fed is no longer known: no response and no cutoff worked out from the stream as sent
        res.readings = [_M.dash(k, lab, unit, S6_CONVERTED_WORDS, channel=ch) for ch in CHANNELS for k, lab, unit in
                        (("dsdFilter", "DSD filter's response", "dB"), ("dsdFilterCut", "DSD filter's 3 dB point", "kHz"))]
        res.record["streams"] = _streams_record(inp, ("dsd:zero", "dsd:silence"))
        res.summary = f"DSD filter: withheld, as {S6_CONVERTED_WORDS}."
        return res
    part = inp.part("dsd:zero")
    floor_part = inp.part("dsd:silence") if inp.has("dsd:silence") else None
    tone_name = _first_tone_part(inp)
    reach = _reach(part)
    edges = np.arange(S6_FROM_HZ, reach + 1e-6, S6_BAND_HZ)
    mid = 0.5 * (edges[:-1] + edges[1:])
    for ch in CHANNELS:
        try:
            if part.capture.overloaded:
                raise _Dash("the analyzer's input was overloaded on this capture")
            pc = _bands_of(_cap_spec(part, ch), edges)
        except _Dash as e:
            res.readings.append(_M.dash("dsdFilter", "DSD filter's response", "dB", e.reason, channel=ch))
            continue
        ps = _bands_of(_stream_above(part.sent, ch), edges)
        notes = [f"bands {_W.num(S6_BAND_HZ / 1000.0, 'kHz')} wide from {_hz(S6_FROM_HZ)} to {_hz(reach)}, the "
                 f"capture's reach", "the output's power over the stream's own as sent (5.5), band by band"]
        pf, floored = np.zeros_like(pc), None                   # (the silence capture, where it was read and taken off)
        if floor_part is not None and not floor_part.capture.overloaded:
            try:
                pf, floored = _bands_of(_cap_spec(floor_part, ch), edges), floor_part
                notes.append("the floor (the DAC's own noise and the analyzer's) read on the silence pattern and "
                             "taken off")
            except _Dash:
                notes.append("no floor taken off: the silence pattern could not be read")
        else:
            notes.append("no floor taken off: the silence pattern was not played")
        start = len(res.readings)
        g2, gwords = None, ""
        if tone_name is not None:
            try:
                lf = _tone(inp.part(tone_name), ch)
                g2 = _gain_v(lf) ** 2
                gwords = f"against 1 kHz's gain, read on {tone_name}"
            except _Dash:
                g2 = None
        net = pc - pf
        ok = (net > 0) & (ps > 0) & (pc >= pf * 10.0 ** (S6_OVER_FLOOR_DB / 10.0))
        if not np.any(ok):
            res.readings.append(_M.dash("dsdFilter", "DSD filter's response", "dB",
                                        f"the stream's noise stands nowhere {_W.db(S6_OVER_FLOOR_DB)} over the floor "
                                        "at the output", channel=ch))
            continue
        resp = np.full(len(mid), np.nan)
        resp[ok] = 10.0 * np.log10(net[ok] / ps[ok])
        if g2 is None:
            first = int(np.argmax(ok))
            resp -= resp[first]
            gwords = f"against its lowest band read ({_hz(mid[first])}): no 1 kHz tone in this run"
        else:
            resp -= 10.0 * np.log10(g2)
        notes.append(gwords)
        res.series.append(Series(key=f"dsdFilter:{ch}", label=f"DSD filter's response ({ch})", view="filter",
                                 x=[float(v) for v in mid[ok]], y=[float(v) for v in resp[ok]], x_unit="Hz",
                                 y_unit="dB", channel=ch))
        for f in S6_POINTS_HZ:
            if f > reach:
                continue
            j = int(np.argmin(np.abs(mid - f)))
            key, label = f"dsdFilter:{_key_num(f)}", f"DSD filter's response at {_hz(f)}"
            if abs(mid[j] - f) > S6_BAND_HZ or not ok[j]:
                res.readings.append(_M.dash(key, label, "dB", f"the output does not stand {_W.db(S6_OVER_FLOOR_DB)} "
                                            "over the floor there", channel=ch))
                continue
            res.readings.append(Reading(key, label, float(resp[j]), "dB", channel=ch,
                                        notes=tuple([f"the band {_hz(edges[j])} to {_hz(edges[j + 1])}"] + notes)))
        cut = _cut_hz(mid[ok], resp[ok])
        lab = "DSD filter's 3 dB point"
        if cut is not None:
            res.readings.append(Reading("dsdFilterCut", lab, cut / 1000.0, "kHz", channel=ch, notes=tuple(notes)))
        else:
            top = float(mid[ok][-1])
            res.readings.append(Reading("dsdFilterCut", lab, top / 1000.0, "kHz", channel=ch, bound=">",
                                        notes=tuple(["not 3 dB down by the highest band read"] + notes)))
        _peak_marked(res.readings, start, [part, floored, None if g2 is None else inp.part(tone_name)])
    res.record["streams"] = _streams_record(inp, [n for n in ("dsd:zero", "dsd:silence", tone_name) if n])
    r = res.reading("dsdFilterCut", "L") or res.reading("dsdFilterCut")
    res.summary = _W.minus(f"DSD filter, 3 dB down at {r.words() if r else '—'}.")
    return res


def _cut_hz(f: np.ndarray, resp: np.ndarray) -> Optional[float]:
    below = np.nonzero(resp <= S6_CUT_DB)[0]
    if not len(below):
        return None
    j = int(below[0])
    if j == 0:
        return float(f[0])
    return float(np.interp(S6_CUT_DB, [resp[j], resp[j - 1]], [f[j], f[j - 1]]))


def s15_above_band(inp: MeasInput) -> Result:
    """[design 10.3 S15]: what each stream of the run carries above the band, from the stream as sent [design 5.5]: its
    power from 20 to 50 kHz, 50 to 100 kHz and 100 kHz to half the DSD rate, and its largest lines near half and a
    quarter of the rate (a "<" bound where none stands clear of the shaped floor); and its clips and overloads. They lie
    above the analyzer's reach: a DAC whose analogue stage isn't linear up there turns them into what the analyzer does
    see (the idle tone may intermodulate down into the band through any analogue part [Vanderkooy & Lipshitz I §5,
    p.5])."""
    res = Result(procedure="dsd.s15_above_band")
    unit = "dB SA-CD"
    parts = _dsd_parts(inp)
    if not parts:
        res.readings = _absent("stream20to50k", "The stream, 20 to 50 kHz", unit, channels=("",))
        res.summary = f"Above the band: {NOT_MEASURED}."
        return res
    for name, p in parts.items():
        figs = p.sent.figures or {}
        start = len(res.readings)
        for ch in CHANNELS:
            own = (figs.get("channels") or {}).get(ch)
            if own is None:
                continue
            note = f"{name}, the stream as sent (5.5), profile {p.sent.profile}"
            nothing = (SILENCE_NOTHING if p.spec.kind == "silence" else
                       "nothing in the band over the arithmetic's own rounding")
            for k, lab in (("20-50k", "20 to 50 kHz"), ("50-100k", "50 to 100 kHz"), ("100k-half", "100 kHz to half "
                                                                                                  "the rate")):
                v = _fin((own.get("bandsDb") or {}).get(k))
                if v is not None and v < STREAM_NOTHING_DB_SACD:
                    v = None
                res.readings.append(_rd(f"stream{k}:{name}", f"The stream's power, {lab}", v, unit, ch,
                                        reason=nothing, notes=(note,)))
            for k, lab in (("halfRateLine", "largest line near half the rate"),
                           ("quarterRateLine", "largest line near a quarter of the rate")):
                ln = own.get(k) or {}
                low = min((x for x in (_fin(ln.get("db")), _fin(ln.get("underDb"))) if x is not None), default=None)
                if low is not None and low < STREAM_NOTHING_DB_SACD:
                    res.readings.append(_M.dash(f"{k}:{name}", f"The stream's {lab}", unit, nothing, channel=ch,
                                                notes=(note,)))
                elif ln.get("db") is not None:
                    res.readings.append(Reading(f"{k}:{name}", f"The stream's {lab}", float(ln["db"]), unit,
                                                channel=ch, notes=(note, f"at {_hz(float(ln['hz']))}")))
                elif ln.get("underDb") is not None:
                    res.readings.append(Reading(f"{k}:{name}", f"The stream's {lab}", float(ln["underDb"]), unit,
                                                channel=ch, bound="<",
                                                notes=(note, "no line stands clear of the shaped floor there")))
                else:
                    res.readings.append(_M.dash(f"{k}:{name}", f"The stream's {lab}", unit, "not read",
                                                channel=ch))
        cnt = p.sent.counts or {}
        res.readings.append(Reading(f"streamClips:{name}", "The stream's clips (every state, both channels)",
                                    float(sum(cnt.get("clips") or [0])), "", notes=(name,)))
        res.readings.append(Reading(f"streamOverloads:{name}", "The stream's quantiser overloads",
                                    float(cnt.get("overloads") or 0), "", notes=(name,)))
        _peak_marked(res.readings, start, [p])
    res.record["streams"] = _streams_record(inp, parts.keys())
    res.summary = (f"What the stream carries above the band, for {len(parts)} stream{'s' if len(parts) != 1 else ''}: "
                   "from the stream as sent.")
    return res


# ---------------------------------------------------------------------------------------------------------------------
# S7: response; S8: tone pairs
# ---------------------------------------------------------------------------------------------------------------------

def s7_response(inp: MeasInput) -> Result:
    """[design 10.3 S7], by the method of [AES17 6.2.3] (whose reference is 997 Hz; here 1 kHz): tones at -20 dB
    SA-CD (dsd:f:<hz>), dB against 1 kHz (dsd:f:1000, else dsd:t20, else the point nearest 1 kHz): each tone's output
    over its amplitude as sent, so the response is the DAC's; the stream's own level at
    each frequency as sent is noted beside. The tones stop under the band-edge: the renderer describes a DSD signal on
    its PCM family's grid (the DSD filter beyond is S6's)."""
    res = Result(procedure="dsd.s7_response")
    pts = sorted(((float(n.split(":")[2]), n) for n in inp.parts if n.startswith("dsd:f:")
                  and _fin(n.split(":")[2]) is not None), key=lambda x: x[0])
    if not pts:
        res.readings = _absent("response", "Response against 1 kHz", "dB")
        res.summary = f"Response: {NOT_MEASURED}."
        return res
    if inp.has("dsd:f:1000"):
        ref_name = "dsd:f:1000"
    elif inp.has("dsd:t20"):
        ref_name = "dsd:t20"
    else:
        ref_name = min(pts, key=lambda x: abs(math.log(x[0] / REF_HZ)))[1]
    deps = _s7_departures(inp, [f for f, _ in pts])
    for ch in CHANNELS:
        try:
            g_ref = _gain_v(_tone(inp.part(ref_name), ch))
        except _Dash as e:
            res.readings.extend([_M.dash(f"response:{_key_num(f)}", "Response against 1 kHz", "dB",
                                         f"the reference {ref_name} could not be read: {e.reason}", channel=ch)
                                 for f, _ in pts])
            continue
        xs, ys, ks = [], [], []
        for f, n in pts:
            key = f"response:{_key_num(f)}"
            label = "Response against 1 kHz"
            part = inp.part(n)
            try:
                lf = _tone(part, ch)
            except _Dash as e:
                res.readings.append(_M.dash(key, label, "dB", e.reason, channel=ch))
                continue
            v = _db20(_gain_v(lf) / g_ref)
            notes = [f"{_hz(float(lf.line.freq))}", f"against {ref_name}", "each tone over its amplitude as sent"]
            stream = _stream(part)
            try:
                sp = _stream_inband(stream, ch, max(_T.UPPER_BAND_EDGE_HZ, float(lf.line.freq) * 1.05))
                own = _db10(_sp_line(sp, float(lf.line.freq)) / (0.5 * float(lf.line.amp) ** 2))
                notes.append(_W.minus(f"the stream's own tone as sent: {_W.db(own, signed=True)} against its "
                                      f"amplitude asked"))
            except (ValueError, _Dash):
                pass
            r = Reading(key, label, v, "dB", channel=ch, notes=tuple(notes), departures=tuple(deps))
            res.readings.append(_named(r, "6.2.3"))
            _peak_marked(res.readings, -1, [part, inp.part(ref_name)])
            xs.append(float(lf.line.freq))
            ys.append(_fin(v))
            ks.append(key)
        if xs:
            res.series.append(_A17.linked(Series(key=f"response:{ch}", label=f"Response ({ch})", view="response",
                                                 x=xs, y=ys, x_unit="Hz", y_unit="dB", channel=ch, kind="points",
                                                 log_x=True), ks))
    res.record["streams"] = _streams_record(inp, [n for _, n in pts] + [ref_name])
    # [AES17 6.2.3; design errata E5]: the sweep judged on the points that stand, each channel's
    from dac.dsd.render import family_rate
    res.record[S7_SWEEP_RECORD] = {
        "keys": {f"response:{_key_num(f)}": f for f, _ in pts},
        "edge": float(((inp.settings or {}).get("dac") or {}).get("bandEdge") or _T.UPPER_BAND_EDGE_HZ),
        "family": int(family_rate(int(inp.part(pts[0][1]).spec.rate)))}
    s7_sweep_departures(res)
    res.summary = _W.minus(f"Response against 1 kHz at {len(pts)} frequencies from {_hz(pts[0][0])} to "
                           f"{_hz(pts[-1][0])}, -20 dB SA-CD" +
                           ("; above, the DSD filter is S6's." if deps and not _PCK.converting((inp.settings or {}).get("dac")) else "."))
    return res


def _s7_departures(inp: MeasInput, freqs: Sequence[float]) -> List[str]:
    """[design 10.3 S7] asks for tones to the capture's reach; the DSD renderer describes a signal on its PCM family's
    grid, so its tones stop under half that family's rate (the band-edge, or under it). What the sweep falls short of,
    in words: the reach, and the sweep of [AES17 6.2.3] from 20 Hz to the band-edge in octave steps
    (dac.grid.aes17_sweep_shortfalls)."""
    from dac import grid as _G
    from dac.dsd.render import family_rate
    parts = [inp.part(n) for n in inp.parts if n.startswith("dsd:f:")]
    if not parts or not freqs:
        return []
    part = parts[0]
    edge = float(((inp.settings or {}).get("dac") or {}).get("bandEdge") or _T.UPPER_BAND_EDGE_HZ)
    fam = family_rate(int(part.spec.rate))
    reach = _reach(part)
    out = []
    if max(freqs) < reach * (1.0 - _G.AES17_SWEEP_SLACK):
        out.append(_W.minus(
            f"10.3 S7: the tones stop at {_hz(max(freqs))}, short of the capture's reach ({_hz(reach)}): the DSD "
            f"renderer describes a signal on its PCM family's grid ({_hz(float(fam))}), under half that rate"
            + ("" if _PCK.converting((inp.settings or {}).get("dac")) else
               "; the DSD filter above the band-edge is read by S6 from the modulator's own shaped noise")))
    return out + _s7_sweep_words(freqs, edge, fam)


_S7_SWEEP_HEAD = "by the method of AES17 6.2.3: "
S7_SWEEP_RECORD = "s7Sweep"


def _s7_sweep_words(freqs: Sequence[float], edge: float, fam: int) -> List[str]:
    """What the sweep of [AES17 6.2.3] from 20 Hz to the band-edge in octave steps falls short of, at freqs."""
    from dac import grid as _G
    # judged against the band-edge set, not the top the family's grid allows: a sweep stopped under it by the grid
    # falls short of the clause [design errata E5]. The cap here is the PCM family's rate, not the DAC's, and the words
    # say so ("of the DAC's rate" is dac.grid.aes17_sweep_shortfalls' wording for its cap)
    dac_words = "of the DAC's rate"
    fam_words = f"of the PCM family's rate the DSD renderer describes its tones on ({_hz(float(fam))})"
    return [_S7_SWEEP_HEAD + w.replace(dac_words, fam_words)
            for w in _G.aes17_sweep_shortfalls(freqs, "octave", top_hz=edge, rate=fam)]


def s7_sweep_departures(res: Result) -> Result:
    """S7's sweep judged on the points whose readings stand as figures, each channel's, not on the tones played
    [AES17 6.2.3; design errata E5; design 0, rule 3]: its words by the method of 6.2.3 put in place of those each
    reading carried. S7 calls it at its end; after the clock's gate it is to be called again [design 8.4], as
    dac.meas.aes17.sweep_coverage_departures is for the PCM sweeps."""
    g = res.record.get(S7_SWEEP_RECORD) if isinstance(res.record, dict) else None
    if not isinstance(g, dict):
        return res
    keys = g["keys"]
    for ch in CHANNELS:
        xs = [keys[r.key] for r in res.readings if r.key in keys and r.channel == ch and not r.is_dash]
        if not xs:
            continue
        words = _s7_sweep_words(xs, float(g["edge"]), int(g["family"]))
        for i, r in enumerate(res.readings):
            if r.channel != ch or r.key not in keys or r.is_dash:
                continue
            deps = tuple(dict.fromkeys([d for d in r.departures if not d.startswith(_S7_SWEEP_HEAD)] + words))
            if deps != tuple(r.departures):
                res.readings[i] = dataclasses.replace(r, departures=deps)
    return res


_PAIRS = {"hf": ("diffFreq", "Difference-frequency distortion (18 + 20 kHz)", "6.3.5"),
          "mod": ("modDist", "Modulation distortion (41 + 7993 Hz)", "6.3.6")}
DIFF_BAND_HZ = 500.0                        # [AES17 6.3.5]: bands 500 Hz wide at 2, 16 and 22 kHz
MOD_BAND_HZ = 40.0                          # [AES17 6.3.6]: bands of 40 Hz at most at f2 - f1 and f2 + f1


def _pair_bands(name: str, f1: float, f2: float) -> Tuple[List[Tuple[float, float]], float]:
    """(the products' bands, the tone they are read against) as [design 10.1] reads the pair [AES17 6.3.5, 6.3.6]."""
    if name == "hf":
        cs = (f2 - f1, 2 * f1 - f2, 2 * f2 - f1)
        return [(c - DIFF_BAND_HZ / 2, c + DIFF_BAND_HZ / 2) for c in cs], min(f1, f2)
    lo, hi = min(f1, f2), max(f1, f2)
    cs = (hi - lo, hi + lo)
    return [(c - MOD_BAND_HZ / 2, c + MOD_BAND_HZ / 2) for c in cs], hi


def s8_pairs(inp: MeasInput) -> Result:
    """[design 10.3 S8]: the 18 + 20 kHz and 41 + 7993 Hz pairs (dsd:pair:hf, dsd:pair:mod) as [design 10.1] reads
    them: the products' RMS sum in their bands against the tone ([AES17 6.3.5]: bands 500 Hz wide at 2, 16 and 22 kHz
    against 18 kHz; [AES17 6.3.6]: 40 Hz
    at 7952 and 8034 Hz against 7993 Hz), each beside the stream's own through the same bands."""
    res = Result(procedure="dsd.s8_pairs")
    char = _Char(inp)
    any_part = False
    for pname, (key, label, clause) in _PAIRS.items():
        n = f"dsd:pair:{pname}"
        if not inp.has(n):
            res.readings.extend(_absent(key, label, "dB"))
            continue
        any_part = True
        part = inp.part(n)
        for ch in CHANNELS:
            try:
                tones = _tones(part, ch)
                if len(tones) < 2:
                    raise _Dash("the pair's two tones were not found on this channel")
                f1, f2 = float(tones[0].line.freq), float(tones[-1].line.freq)
                bands, ref_f = _pair_bands(pname, f1, f2)
                ref = next(t for t in tones if abs(t.line.freq - ref_f) < 1e-6 * ref_f)
                reach = _reach(part)
                if max(b for _, b in bands) > reach:
                    raise _Dash(f"a product's band lies beyond the capture's reach, {_hz(reach)}")
                p = sum(_bsum(part, ch, a, b) for a, b in bands)
            except _Dash as e:
                res.readings.append(_M.dash(key, label, "dB", e.reason, channel=ch))
                continue
            stream = _stream(part)
            hi = max(b for _, b in bands) + 1000.0
            own = None
            try:
                sp = _stream_inband(stream, ch, max(hi, _T.UPPER_BAND_EDGE_HZ))
                ps = sum(_SP.band_power(sp, a, b) for a, b in bands)
                pt = _sp_line(sp, ref_f)
                own = _fin(_db10(ps / pt)) if pt > 0 and ps > 0 else None
            except ValueError:
                own = None
            fund = 0.5 * ref.amp_v ** 2
            an = None
            nz = [char.noise_v2(part, ch, a, b) for a, b in bands]
            if all(v is not None for v in nz):
                an = _fin(_db10(sum(nz) / fund))
            notes = ["bands " + ", ".join(f"{_hz(a)} to {_hz(b)}" for a, b in bands),
                     f"dB re the {_hz(ref_f)} tone's line", "detector RMS", f"profile {stream.profile}"]
            if own is not None:
                notes.append(_W.minus(f"the stream's own as sent: {_W.db(own)}"))
            r = _rd(key, label, _db10(p / fund), "dB", ch, notes=tuple(notes), reason="nothing in the products' bands")
            r = _S.judged(r, an, own, kind="noise")
            res.readings.append(_named(r, clause))
            res.readings.append(_beside(r, own, "dB"))
            _peak_marked(res.readings, -2, [part])
    res.record["streams"] = _streams_record(inp, [f"dsd:pair:{k}" for k in _PAIRS])
    if not any_part:
        res.summary = f"Tone pairs: {NOT_MEASURED}."
    else:
        bits = []
        for k in ("diffFreq", "modDist"):
            r = res.reading(k, "L") or res.reading(k)
            if r is not None:
                bits.append(f"{r.label.split(' (')[0]}: {r.words()}")
        res.summary = _W.minus("; ".join(bits) + ".")
    return res


# ---------------------------------------------------------------------------------------------------------------------
# S9: polarity
# ---------------------------------------------------------------------------------------------------------------------

def _wrap(x: float) -> float:
    return (x + math.pi) % (2 * math.pi) - math.pi


def s9_polarity(inp: MeasInput) -> Result:
    """[design 10.3 S9; SA-CD Part 2 E.4]: a one should give a rising voltage. On the polarity signal (dsd:pol, f and
    2f, the two-tone signal of [AES17 6.2.8 b]), each fitted line's phase against its phase as sent; any delay moves the
    2f line twice as far as the f line, so 2(f's turn) less (2f's turn) is 0 for a DAC that keeps the sign and a
    half-turn for one that inverts it, whatever its delay. The reading is 0 or 180 degrees per channel; beyond
    POLARITY_DOUBT_DEG from both, "cannot tell". This reading of the two lines' phases is the program's own ([AES17
    6.2.8 b] judges the waveform's single peak instead). The analyzer's own polarity counts with it [design 7.5]:
    unverified without a characterisation that knows it."""
    res = Result(procedure="dsd.s9_polarity")
    label = "Polarity: a one gives a rising output"
    if not inp.has("dsd:pol"):
        res.readings = _absent("dsdPolarity", label, "°")
        res.summary = f"Polarity: {NOT_MEASURED}."
        return res
    part = inp.part("dsd:pol")
    char = _Char(inp)
    words: Dict[str, str] = {}
    for ch in CHANNELS:
        try:
            tones = _tones(part, ch)
            if len(tones) < 2:
                raise _Dash("the polarity signal's two lines were not found on this channel")
            a, b = tones[0], tones[-1]
            if abs(b.line.freq - 2.0 * a.line.freq) > 1e-6 * b.line.freq:
                raise _Dash("the polarity signal's lines are not f and 2f")
            d1 = _wrap(a.phase - a.line.phase)
            d2 = _wrap(b.phase - b.line.phase)
            resid = _wrap(2.0 * d1 - d2)
        except _Dash as e:
            res.readings.append(_M.dash("dsdPolarity", label, "°", e.reason, channel=ch))
            continue
        deg = math.degrees(abs(resid))
        notes = [f"{_hz(float(a.line.freq))} and {_hz(float(b.line.freq))} against their phases as sent",
                 _W.minus(f"2 × the first line's turn less the second's: {_W.num(math.degrees(resid), '°')}")]
        if not char.polarity_known:
            notes.append("relative to the analyzer's input, whose own polarity is not verified here (7.5)")
        if deg <= POLARITY_DOUBT_DEG:
            v, words[ch] = 0.0, "a one gives a rising output (SB E.4)"
        elif deg >= 180.0 - POLARITY_DOUBT_DEG:
            v, words[ch] = 180.0, "inverted: a one gives a falling output"
        else:
            res.readings.append(_M.dash("dsdPolarity", label, "°", _W.minus(
                f"cannot tell: the lines' turns differ by {_W.num(deg, '°')}, near neither 0 nor 180"), channel=ch))
            continue
        res.readings.append(Reading("dsdPolarity", label, v, "°", channel=ch, notes=tuple(notes)))
    _peak_marked(res.readings, 0, [part])
    res.record["streams"] = _streams_record(inp, ["dsd:pol"])
    res.record["polarity"] = words
    res.record["polarityRelativeToUnverifiedInput"] = not char.polarity_known
    res.summary = ("Polarity: " + "; ".join(f"{c} {w}" for c, w in words.items()) + "." if words else
                   "Polarity: cannot tell.")
    return res


# ---------------------------------------------------------------------------------------------------------------------
# S10: across DSD rates
# ---------------------------------------------------------------------------------------------------------------------

# [design 10.3 S10]: the figures of S1, S3, S4 and S5 the table holds at each rate: (procedure, reading key, label,
# unit)
_RATE_FIGURES = (("s1_reference", "sacdV", "Output at 0 dB SA-CD", "V"),
                 ("s3_thdn", "thdn", "THD+N at 0 dB SA-CD", "dB"),
                 ("s4_dynamic_range", "dynamicRange", "Dynamic range", "dB CCIR-RMS"),
                 ("s4_dynamic_range", "idleNoise", "Idle noise, the modulator fed zero", "dBV CCIR-RMS"),
                 ("s5_ultrasonic", "ultra40to100k", "Ultrasonic noise, 40 to 100 kHz, the modulator fed zero",
                  "dB SA-CD"))


RATE_READINGS = "readings"          # beside the figures: each one's whole reading, its bound and standing kept


def rate_figures(results: Iterable[Result], rate: int) -> Dict[str, Dict[str, Any]]:
    """[design 10.3 S10]: what one run at DSD rate `rate` leaves for the table across rates, from its S1, S3, S4 and S5
    results (whichever ran): {str(rate): {figure key: {channel: value}, RATE_READINGS: {figure key: {channel: the
    reading as JSON}}}}, dashes left out. The whole reading is kept beside the number, so that a bound (an
    analyzer-limited "> 118 dB"), its standing, interval and departures read the same in a later run's table.
    app.dacanalyse keeps it in the run's record (dsdRateFigures); a later run gathers those of the project's earlier
    runs (merge_rates)."""
    want = {f"dsd.{proc}": [] for proc, *_ in _RATE_FIGURES}
    for proc, key, *_ in _RATE_FIGURES:
        want[f"dsd.{proc}"].append(key)
    row: Dict[str, Any] = {}
    for res in results:
        for key in want.get(res.procedure, ()):
            for r in res.readings:
                if r.key == key and r.channel in CHANNELS and not r.is_dash and _fin(r.value) is not None:
                    row.setdefault(key, {})[r.channel] = float(r.value)
                    row.setdefault(RATE_READINGS, {}).setdefault(key, {})[r.channel] = r.to_json()
    return {str(int(rate)): row} if row else {}


def merge_rates(earlier: Iterable[Any]) -> Dict[str, Dict[str, Any]]:
    """[design 10.3 S10]: earlier runs' rate_figures, oldest first, merged into record["dsdRates"]'s form: each figure
    at each rate from the latest run that read it (a later run at the same rate replaces only what it read), its whole
    reading with it where that run kept one (RATE_READINGS); a figure a run kept as a number alone has none."""
    out: Dict[str, Dict[str, Any]] = {}
    for figs in earlier:
        if not isinstance(figs, dict):
            continue
        for rate_s, row in figs.items():
            try:
                rate_s = str(int(rate_s))
            except (TypeError, ValueError):
                continue
            row = row if isinstance(row, dict) else {}
            whole = row.get(RATE_READINGS) if isinstance(row.get(RATE_READINGS), dict) else {}
            for key, by in row.items():
                if key == RATE_READINGS or not isinstance(by, dict):
                    continue
                for ch, v in by.items():
                    if ch in CHANNELS and _fin(v) is not None:
                        out.setdefault(rate_s, {}).setdefault(str(key), {})[ch] = float(v)
                        rd = (whole.get(key) or {}).get(ch) if isinstance(whole.get(key), dict) else None
                        kept = out[rate_s].setdefault(RATE_READINGS, {}).setdefault(str(key), {})
                        if isinstance(rd, dict):
                            kept[ch] = rd
                        else:
                            kept.pop(ch, None)
    for row in out.values():
        kept = row.get(RATE_READINGS)
        if kept is not None:
            for key in [k for k, by in kept.items() if not by]:
                del kept[key]
            if not kept:
                del row[RATE_READINGS]
    return out


NUMBER_ALONE = ("saved as a number alone by the run that read it: whether it was a bound, its standing and its "
                "departures are not known")


def _earlier_reading(row: Dict[str, Any], key: str, ch: str, rate: int, lab: str, unit: str) -> Reading:
    """One earlier rate's figure as the run that read it gave it: its whole reading where kept (bound, standing,
    interval and departures as they were), else the number with words saying what is not known."""
    rkey, rlab = f"rates:{rate}:{key}", f"{_rate_words(rate)}: {lab}"
    note = "from the project's latest run at this rate that read it"
    whole = row.get(RATE_READINGS) if isinstance(row.get(RATE_READINGS), dict) else {}
    rd = (whole.get(key) or {}).get(ch) if isinstance(whole.get(key), dict) else None
    if isinstance(rd, dict):
        try:
            r = Reading.from_json(rd)
        except (TypeError, ValueError, KeyError):
            r = None
        if r is not None and not r.is_dash:
            return dataclasses.replace(r, key=rkey, label=rlab, channel=ch, notes=tuple(r.notes) + (note,))
    v = row.get(key)
    vals = v if isinstance(v, dict) else {c: v for c in CHANNELS}
    # a channel no earlier run read was kept as nothing at all: no words about how a number was kept
    got = vals.get(ch)
    return _rd(rkey, rlab, got, unit, ch, reason="not read in the project's runs at this rate",
               notes=(note, NUMBER_ALONE) if _fin(got) is not None else (note,))


def _rate_words(rate: int) -> str:
    base = 44100 if rate % 44100 == 0 else 48000
    return f"DSD{rate // base} ({_W.num(rate / 1e6, 'MHz', n=5)})"


def s10_rates(inp: MeasInput) -> Result:
    """[design 10.3 S10]: S1, S3, S4 and S5's figures at each DSD rate, as a table: this run's parts grouped by rate
    (each rate's own parts, with pcm:t0), and the other rates from the project's earlier runs at them, given in the
    record (record["dsdRates"]: {rate: {figure key: {channel: value}}}, merge_rates of what each run left,
    rate_figures). Keys rates:<rate>:<figure>. The table in the record (dsdRatesTable) holds each figure's number and,
    under RATE_READINGS, its whole reading, so that a bound, its standing and departures read the same there as in the
    readings."""
    res = Result(procedure="dsd.s10_rates")
    by_rate: Dict[int, Dict[str, _M.Part]] = {}
    for n, p in _dsd_parts(inp).items():
        by_rate.setdefault(int(p.spec.rate), {})[n] = p
    earlier = (inp.record or {}).get("dsdRates") or {}
    if not by_rate and not earlier:
        res.readings = _absent("rates", "Across DSD rates", "", channels=("",))
        res.summary = f"Across DSD rates: {NOT_MEASURED}."
        return res
    table: Dict[str, Dict[str, Any]] = {}
    for rate, parts in sorted(by_rate.items()):
        sub_parts = dict(parts)
        if inp.has("pcm:t0"):
            sub_parts["pcm:t0"] = inp.part("pcm:t0")
        sub = MeasInput(parts=sub_parts, settings=inp.settings, analyzer=inp.analyzer, l1_dbfs=inp.l1_dbfs,
                        l2_v=inp.l2_v, record={k: v for k, v in (inp.record or {}).items()
                                               if k not in ("sacdV", "sacdVByChannel", SACD_SIGNAL_RECORD)})
        row: Dict[str, Any] = {}
        done: Dict[str, Result] = {}
        for proc, key, _, _ in _RATE_FIGURES:
            r0 = done.get(proc) or globals()[proc](sub)
            done[proc] = r0
            for ch in CHANNELS:
                r = r0.reading(key, ch)
                if r is None:
                    continue
                rr = dataclasses.replace(r, key=f"rates:{rate}:{key}", label=f"{_rate_words(rate)}: "
                                         f"{r.label.split(' (by the method')[0]}")
                res.readings.append(rr)
                row.setdefault(key, {})[ch] = None if r.is_dash else float(r.value)
                if not r.is_dash:
                    # the whole reading beside the number, so a bound reads as one in the table too
                    whole = dataclasses.replace(rr, key=key).to_json()
                    row.setdefault(RATE_READINGS, {}).setdefault(key, {})[ch] = whole
        table[str(rate)] = row
    for rate_s, row in earlier.items():
        if rate_s in table:
            continue
        try:
            rate = int(rate_s)
        except (TypeError, ValueError):
            continue
        row = row if isinstance(row, dict) else {}
        table[str(rate)] = {"earlier": True, **row}         # each figure's whole reading kept with it
        for _, key, lab, unit in _RATE_FIGURES:
            for ch in CHANNELS:
                res.readings.append(_earlier_reading(row, key, ch, rate, lab, unit))
    res.record["dsdRatesTable"] = table
    res.record["streams"] = _streams_record(inp, [n for parts in by_rate.values() for n in parts])
    n = len(table)
    res.summary = (f"Across DSD rates: {n} rate{'s' if n != 1 else ''} in the table"
                   + ("" if n > 1 else "; the other rates come from runs at those rates (dac.formats)") + ".")
    return res


# ---------------------------------------------------------------------------------------------------------------------
# S11: lock and switching; S12: K3 for DSD
# ---------------------------------------------------------------------------------------------------------------------

def s11_lock(inp: MeasInput) -> Result:
    """[design 10.3 S11]: lock and switching. Lock from the DoP path check (dac.pathcheck.dop) on the first DSD tone
    part, with each channel's PCM full scale from pcm:t0 where the run played it (so the decoded tone's level can be
    the witness [design 4.4, 6.2]; a balance moves one channel only [design 6.1, 13.1]), and the run's other DSD tone
    parts, and each part's further captures, looked at for a moment out of lock, as path.dop does
    (dac.pathcheck._lock_elsewhere); switching from PCM
    played on the same stream after DSD (pcm:t0: the DAC left DSD mode when DoP's markers stopped [DoP 1.1 §4: one
    missing marker switches back], read as its THD+N); a transient's peak where one was captured, else a dash saying
    none was [design 10.2 X21]."""
    from dac import pathcheck as _PC
    res = Result(procedure="dsd.s11_lock")
    cands = [n for n in ("dsd:t20", "dsd:t0", "dsd:t60") if inp.has(n)]
    cands += [n for n, p in _dsd_parts(inp).items() if n not in cands and any(
        ln.role == "tone" and ln.amp > 0 for ln in p.sent.lines)]
    if not cands:
        res.readings = _absent("dopLock", "DoP lock: the decoded tone's THD+N", "dB")
    else:
        part = inp.part(cands[0])
        fs_by, how_by, est, unplaced, _ = _PC._dop_scale(inp, part)
        try:
            pc = _PC._dop(part, None, fs_by, _PC.dop_silent(inp), est, unplaced)
        except ValueError as e:
            res.readings.append(_M.dash("dopLock", "DoP lock: the decoded tone's THD+N", "dB", str(e)))
        else:
            converts = _PC.converting((inp.settings or {}).get("dac"))
            pc = _PC._lock_elsewhere(pc, part, [inp.part(n) for n in cands[1:]], fs_by, converts)
            # where each channel's PCM full scale came from, and the channels whose pcm:t0 could not be read withheld
            # in path.dop's words (dac.pathcheck._proc_dop): each channel its own [design 6.1, 13.1]
            chs = list(pc.figures.get("channels") or {})
            held = [ch for ch in chs if ch not in fs_by and inp.has("pcm:t0")]
            shown = [ch for ch in chs if ch not in held and how_by.get(ch)]
            hows = {how_by[ch] for ch in shown}
            how = ("; " + (hows.pop() if len(hows) == 1 and len(shown) == len(chs)
                           else "; ".join(f"{ch}: {how_by[ch]}" for ch in shown))) if shown else ""
            tail = f" PCM full scale withheld: {'; '.join(f'{ch}, {how_by[ch]}' for ch in held)}." if held else ""
            pc = dataclasses.replace(pc, name="lock and switching", detail=f"{pc.detail} (on {part.name}{how}){tail}")
            if converts:                                                 # (as path.dop)
                pc = _PC._dop_converted(pc)
                pc = dataclasses.replace(pc, detail=pc.detail + tail)
            res.checks.append(pc)
            for ch, info in (pc.figures.get("channels") or {}).items():
                res.readings.append(_rd("dopLock", "DoP lock: the decoded tone's THD+N", info.get("thdnDb"), "dB", ch,
                                        reason="no decoded tone", notes=(f"on {part.name}",)))
                res.readings.append(Reading("dopBursts", "Moments out of lock (bursts of hiss)",
                                            float(len(info.get("bursts") or [])), "", channel=ch,
                                            notes=(f"on {part.name}",)))
            _peak_marked(res.readings, 0, [part])
            res.record["streams"] = _streams_record(inp, [part.name])
    if inp.has("pcm:t0"):
        p = inp.part("pcm:t0")
        for ch in CHANNELS:
            try:
                lf = _tone(p, ch)
                edge, _ = _edge(inp, p)
                notch = _F.Notch(float(lf.line.freq), _q(inp))
                tot = _bsum(p, ch, LOW_HZ, edge, lowpass=True)
                v = _db10(_bsum(p, ch, LOW_HZ, edge, notch=notch, lowpass=True) / tot) if tot > 0 else None
                res.readings.append(_rd("pcmAfterDsd", "PCM after DSD on the same stream: its THD+N", v, "dB", ch,
                                        reason="nothing read", notes=(
                                            "pcm:t0, PCM words without DoP's markers played after the DSD parts: a "
                                            "DAC that left DSD mode plays them as PCM",)))
            except _Dash as e:
                res.readings.append(_M.dash("pcmAfterDsd", "PCM after DSD on the same stream: its THD+N", "dB",
                                            e.reason, channel=ch))
    res.readings.append(_M.dash("switchPeak", "Transient at switching, its peak", "V", NO_TRANSIENT))
    w = res.checks[0].word if res.checks else "not measured"
    res.summary = f"Lock and switching: {w}."
    return res


def s12_lowpass(inp: MeasInput) -> Result:
    """[design 10.3 S12, 10.4 K3, 2.3]: check K3 is not optional for DSD. With a low-pass comparison described in the
    record (record["lowpass"], dac.meas.checks.k3_lowpass's input) the check is run; without one, a printed departure
    says the analyzer's own reaction to the stream's ultrasonic noise is not ruled out, beside how much of the input
    range that noise takes (its power from 20 kHz to the capture's reach at the input, dB re the range's clip point: a
    run's readings are the device's, so the gain set before the input is put back on them, dac.capture.gain_before)."""
    from dac.capture import clip_point_dbv, gain_before
    res = Result(procedure="dsd.s12_lowpass")
    if (inp.record or {}).get("lowpass"):
        from dac.meas import checks as _K
        k3 = _K.k3_lowpass(inp)
        k3.procedure = "dsd.s12_lowpass"
        return k3
    char = _Char(inp).char
    for n, p in _dsd_parts(inp).items():
        for ch in CHANNELS:
            before = gain_before(inp.settings, ch)
            try:
                if before is None:
                    raise _Dash("this run did not save whether a preamplifier or an attenuator was connected before "
                                "the analyzer's inputs, so the level at the input is not known")
                pw = _idle_v2(p, ch, _T.UPPER_BAND_EDGE_HZ, _reach(p))
            except _Dash as e:
                res.readings.append(_M.dash(f"ultraAtInput:{n}", "Ultrasonic noise at the analyzer's input, re its "
                                            "range's clip point", "dB", e.reason, channel=ch))
                continue
            clip = clip_point_dbv(int(p.capture.input_range), char)
            v = _db10(pw) + before - clip
            res.readings.append(_rd(f"ultraAtInput:{n}", "Ultrasonic noise at the analyzer's input, re its range's "
                                    "clip point", v, "dB", ch, departures=(K3_DEPARTURE,),
                                    notes=(f"{n}, {_hz(_T.UPPER_BAND_EDGE_HZ)} to {_hz(_reach(p))}, RMS",
                                           _W.minus(f"the {_W.num(int(p.capture.input_range), 'dBV', signed=True)} "
                                                    f"range, clipping at {_W.db(clip, 'dBV')}"))
                                    + (() if before == 0.0 else (_W.minus(
                                        f"at the analyzer's input, with a Probe / preamp gain of {_W.db(before, signed=True)}"),))))
            _peak_marked(res.readings, -1, [p])
    if not res.readings:
        res.readings = [_M.dash("ultraAtInput", "Ultrasonic noise at the analyzer's input", "dB",
                                f"{NOT_MEASURED}; {K3_DEPARTURE}")]
    res.record["streams"] = _streams_record(inp, _dsd_parts(inp))
    res.checks.append(_M.PathCheck("K3 for DSD", "not shown", K3_DEPARTURE[len("10.4: "):] + "."))
    res.summary = "K3 for DSD: not shown (no low-pass comparison in this run)."
    return res


# ---------------------------------------------------------------------------------------------------------------------
# S13: whose artefact; S14: low-level tones
# ---------------------------------------------------------------------------------------------------------------------

def _unrelated(part: _M.Part, ch: str, f0: float, edge: float, most: int = UNRELATED_MOST) \
        -> List[Tuple[float, float]]:
    """The largest lines in the band not related to the tone (its harmonics, mains and DC kept out), as (Hz, dB re
    the tone), each standing LINE_SEEN_OVER_NOISE_DB over the remainder's local median (the program's own search, on
    a four-term Blackman-Harris window [Heinzel 2002, §C.6])."""
    lf = _tone(part, ch)
    x = np.asarray(part.split.remainder[ch], dtype=float)
    n = len(x)
    if n < 64:
        return []
    w = _SP.window("blackmanharris", n)
    X = np.abs(np.fft.rfft((x - x.mean()) * w)) ** 2
    fs = float(part.grid.fs)
    f = np.arange(len(X)) * fs / n
    lobe = _SP.LOBE_BINS["blackmanharris"] + 1
    band = (f >= LOW_HZ) & (f <= edge)
    for h in range(1, int(edge // f0) + 2):
        band &= np.abs(f - h * f0) > max(GUARD_HZ, lobe * fs / n)
    for m in _T.MAINS_HZ:
        for k in range(1, _T.MAINS_ORDERS + 1):
            band &= np.abs(f - k * m) > lobe * fs / n
    idx = np.nonzero(band)[0]
    if not len(idx):
        return []
    med = float(np.median(X[idx]))
    tone_p = (lf.amp_v / 2.0 * float(np.sum(w))) ** 2
    out = []
    order = idx[np.argsort(X[idx])[::-1]]
    taken: List[int] = []
    for k in order:
        if len(out) >= most or X[k] < med * 10.0 ** ((LINE_SEEN_OVER_NOISE_DB + 3.0) / 10.0):
            break
        if any(abs(int(k) - t) <= 2 * lobe for t in taken):
            continue
        taken.append(int(k))
        out.append((float(f[k]), _db10(X[k] / tone_p)))
    return out


def s13_whose(inp: MeasInput) -> Result:
    """[design 10.3 S13]: whose artefact is it? The same tone from two modulator profiles (dsd:t0 and dsd:profile2:t0)
    and, when played, with small DC offsets (dsd:offset:<x>): each harmonic and unrelated line in the band read on every
    part; what changes with the profile or moves with the offset (by more than S13_SAME_DB) is the stream's or the DAC's
    handling of the stream's idle tone (an analogue stage can bring the idle tone down into the band [Vanderkooy &
    Lipshitz I §5, p.5]), what stays is the DAC's own. Each line's spread is a reading (whose:<what>), its verdict in
    the notes and in record["whose"]."""
    res = Result(procedure="dsd.s13_whose")
    names = [n for n in ["dsd:t0", "dsd:profile2:t0"] + sorted(n for n in inp.parts if n.startswith("dsd:offset:"))
             if inp.has(n)]
    if len(names) < 2:
        res.readings = _absent("whose", "Whose artefact: the same tone from two profiles", "dB",
                               f"{NOT_MEASURED}: it needs the tone from two profiles (dsd:t0 and dsd:profile2:t0)")
        res.summary = f"Whose artefact: {NOT_MEASURED}."
        return res
    verdict: Dict[str, Dict[str, str]] = {}
    for ch in CHANNELS:
        per: Dict[str, Dict[str, Optional[float]]] = {}
        own: Dict[str, Dict[str, Optional[float]]] = {}
        f0 = None
        try:
            for n in names:
                part = inp.part(n)
                lf = _tone(part, ch)
                f0 = float(lf.line.freq)
                edge, _ = _edge(inp, part)
                row: Dict[str, Optional[float]] = {}
                orow: Dict[str, Optional[float]] = {}
                for h in range(2, HARMONICS_MAX + 1):
                    if h * f0 > edge:
                        break
                    hl = _line_at(part, ch, h * f0)
                    row[f"h{h}"] = None if hl is None else _db20(hl.amp_v / lf.amp_v)
                    o, seen = _stream_line_dbc(part.sent, ch, h * f0, f0, max(edge, _T.UPPER_BAND_EDGE_HZ))
                    orow[f"h{h}"] = o if seen else None
                for fu, d in _unrelated(part, ch, f0, edge):
                    row[f"line:{_key_num(round(fu))}"] = d
                per[n], own[n] = row, orow
        except _Dash as e:
            res.readings.append(_M.dash("whose", "Whose artefact", "dB", e.reason, channel=ch))
            continue
        keys = sorted({k for row in per.values() for k in row}, key=lambda k: (not k.startswith("h"), k))
        for k in keys:
            vals = [per[n].get(k) for n in names]
            got = [v for v in vals if v is not None and math.isfinite(v)]
            label = (f"Whose artefact: harmonic {k[1:]}" if k.startswith("h") else
                     f"Whose artefact: a line at {_hz(float(k.split(':')[1]))}")
            parts_w = "; ".join(f"{n} {_W.db(v, 'dBc') if v is not None and math.isfinite(v) else '—'}"
                                for n, v in zip(names, vals))
            if len(got) < 2:
                w = "seen on one part only: it changes with the profile (the stream's or the DAC's handling of it)"
                spread = None
            else:
                spread = max(got) - min(got)
                w = ("it stays: the DAC's own" if spread <= S13_SAME_DB and len(got) == len(names) else
                     "it changes with the profile or the offset: the stream's or the DAC's handling of it")
            streams = [own[n].get(k) for n in names] if k.startswith("h") else []
            if any(v is not None for v in streams):
                w += "; the stream itself carries it"
            verdict.setdefault(ch, {})[k] = w
            notes = (_W.minus(parts_w), w)
            if spread is None:
                res.readings.append(_M.dash(f"whose:{k}", label, "dB", w, channel=ch, notes=notes))
            else:
                res.readings.append(Reading(f"whose:{k}", label, spread, "dB", channel=ch,
                                            notes=notes + ("the spread between the parts (highest less lowest)",)))
                _peak_marked(res.readings, -1, [inp.part(n) for n, v in zip(names, vals)
                                                if v is not None and math.isfinite(v)])
    res.record["whose"] = verdict
    res.record["whoseParts"] = names
    if not any(n.startswith("dsd:offset:") for n in names):
        res.readings.append(_M.dash("whoseOffsets", "Whose artefact: with small DC offsets", "dB",
                                    OFFSETS_NOT_RENDERED))
    res.record["streams"] = _streams_record(inp, names)
    res.summary = f"Whose artefact: {len(names)} parts compared ({', '.join(names)})."
    return res


def s14_low_level(inp: MeasInput) -> Result:
    """[design 10.3 S14]: low-level tones, 1 kHz from -60 to -20 dB SA-CD (dsd:lvl:<db>, and dsd:t20, dsd:t60):
    harmonics and the largest line not related to the tone against level, each beside the stream's own [design 5.5].
    In an undithered stream these don't fall with level (as the level falls, the idle tone and its harmonics do not
    [Vanderkooy & Lipshitz I p.9])."""
    res = Result(procedure="dsd.s14_low_level")
    pts: List[Tuple[float, str]] = []
    for n in inp.parts:
        if not isinstance(inp.parts[n].sent, _M.DsdStream) or inp.parts[n].spec.kind != "sine":
            continue
        if n.startswith("dsd:lvl:") or n in ("dsd:t20", "dsd:t60"):
            lvl = _level(n)
            if lvl is not None and S14_LEVELS_DB[0] - 1e-6 <= lvl <= S14_LEVELS_DB[-1] + 1e-6:
                if all(abs(lvl - x) > 1e-6 for x, _ in pts):
                    pts.append((lvl, n))
    pts.sort()
    if not pts:
        res.readings = _absent("lowLevelH2", "Low-level tones: harmonic 2", "dBc")
        res.summary = f"Low-level tones: {NOT_MEASURED}."
        return res
    for ch in CHANNELS:
        xs, h2s, h3s, unr, own_h3 = [], [], [], [], []
        for lvl, n in pts:
            part = inp.part(n)
            sfx = f":{_key_num(lvl)}"
            hs = _harmonics(inp, part, ch, suffix=sfx)
            _peak_marked(hs, 0, [part])
            res.readings.extend(hs)
            try:
                lf = _tone(part, ch)
                edge, _ = _edge(inp, part)
                lines = _unrelated(part, ch, float(lf.line.freq), edge, most=1)
            except _Dash as e:
                res.readings.append(_M.dash(f"unrelated{sfx}", "Largest line not related to the tone", "dB", e.reason,
                                            channel=ch))
                continue
            stream = _stream(part)
            sp = _stream_inband(stream, ch, max(edge, _T.UPPER_BAND_EDGE_HZ))
            own = _stream_unrelated_db(sp, float(lf.line.freq), edge)
            if lines:
                fu, d = lines[0]
                r = Reading(f"unrelated{sfx}", "Largest line not related to the tone", d, "dB", channel=ch,
                            notes=(f"at {_hz(fu)}", "dB re the tone's line", _W.minus(f"tone at {_W.db(lvl, 'dB SA-CD', signed=True)}"),
                                   _W.minus(f"the stream's own largest such line: {_W.db(own)}") if own is not None
                                   else "the stream carries none over its floor"))
                r = _S.judged(r, None, own, kind="harmonic")
            else:
                r = _M.dash(f"unrelated{sfx}", "Largest line not related to the tone", "dB",
                            f"no line stands {_W.db(LINE_SEEN_OVER_NOISE_DB + 3.0)} over the noise in the band",
                            channel=ch)
            res.readings.append(r)
            res.readings.append(_beside(r, own, "dB", why="the stream carries no such line over its floor"))
            _peak_marked(res.readings, -2, [part])
            xs.append(lvl)
            h2 = next((x for x in hs if x.key == f"h2{sfx}"), None)
            h3 = next((x for x in hs if x.key == f"h3{sfx}"), None)
            o3 = next((x for x in hs if x.key == f"h3{sfx}Sent"), None)
            h2s.append(None if h2 is None or h2.is_dash else float(h2.value))
            h3s.append(None if h3 is None or h3.is_dash else float(h3.value))
            own_h3.append(None if o3 is None or o3.is_dash else float(o3.value))
            unr.append(None if r.is_dash else float(r.value))
        for key, lab, ys, role in (("h2", "Harmonic 2", h2s, "measured"), ("h3", "Harmonic 3", h3s, "measured"),
                                   ("unrelated", "Largest unrelated line", unr, "measured"),
                                   ("h3Sent", "Harmonic 3, the stream as sent", own_h3, "as sent")):
            if xs:
                s_ = Series(key=f"lowLevel:{key}:{ch}", label=f"{lab} ({ch})", view="thdn-level", x=xs, y=ys,
                            x_unit="dB SA-CD", y_unit="dBc", channel=ch, kind="points", role=role)
                res.series.append(s_ if role != "measured" else
                                  _A17.linked(s_, [f"{key}:{_key_num(v)}" for v in xs]))
    res.record["streams"] = _streams_record(inp, [n for _, n in pts])
    res.summary = _W.minus(f"Low-level tones at {len(pts)} levels from {_W.db(pts[0][0], 'dB SA-CD', signed=True)} "
                           f"to {_W.db(pts[-1][0], 'dB SA-CD', signed=True)}.")
    return res


def _stream_unrelated_db(sp: _SP.Spec, f0: float, edge: float) -> Optional[float]:
    """The stream's own largest line in the band not related to the tone, dB re its tone, where one stands clear (the
    program's own search)."""
    f = sp.f
    lobe = _sp_lobe(sp)
    band = (f >= LOW_HZ) & (f <= edge)
    for h in range(1, int(edge // f0) + 2):
        band &= np.abs(f - h * f0) > max(GUARD_HZ, (lobe + 1) * sp.bin_hz)
    idx = np.nonzero(band)[0]
    t = _sp_line(sp, f0)
    if not len(idx) or not t > 0:
        return None
    med = float(np.median(sp.pwr[idx]))
    k = int(idx[np.argmax(sp.pwr[idx])])
    if sp.pwr[k] < med * 10.0 ** ((LINE_SEEN_OVER_NOISE_DB + 3.0) / 10.0):
        return None
    return _fin(_db10(_sp_line(sp, float(f[k])) / t))
