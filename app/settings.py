"""Every setting the app has, in one schema: type, allowed values, default, unit, label, help topic, and what a change
does. `kind` says what happens when a setting changes after a run:

  run       the change needs a new acquisition: the run on show can't reflect it ("Next run", amber)
  analysis  the change is worked out again from the run's stored recordings at once ("Applied", blue)
  view      what is shown, not what is measured (not marked)
  label     describes the session; never marked

`relevant` says when a setting matters at all (Frequency only for a sine, Points only for a stepped response ...);
a setting that doesn't matter is never marked. The API publishes the schema (GET /api/v1/schema)."""
from __future__ import annotations

import copy
import dataclasses
import math
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from dac import thresholds as _DT        # pure (math only): the client imports this module and stays free of numpy

# 384 kHz capture (analyzer.capture384, dac.capture 384000) is offered for the analyzer connected once its own 384 kHz
# check has passed in both parts (app.check384; the owner, 15 December 2026): the controller says whether it is, and
# validate_patch is told (its capture_384), never this module on its own.
CAPTURE_384_WHY = "Not checked on this analyzer"     # the case said where no controller says another
CEILING_DBV = 0.0          # 1 V RMS at the device: the ceiling unless a project raises its own, and the most a level typed at the generator may be
PAD_MAX_DB = 60.0          # the most an attenuator after the outputs may be said to take
CEILING_MAX_DBV = 17.5     # the most a project's ceiling may be: half a dB under the analyzer's largest output (+18 dBV a leg)
RANGES = (0, 6, 12, 18, 24, 30, 36, 42)
FFT_ALL = (1024, 2048, 4096, 8192, 16384, 32768, 65536, 131072, 262144, 524288, 1048576)
FFT_STEP = (8192, 16384, 32768, 65536, 131072)
FR_LEN = (65536, 131072, 262144, 524288, 1048576)
WINDOWS = ("Rectangle", "Bartlett", "Hamming", "Hann", "Blackman-Harris", "Flat top", "Kaiser 5", "Kaiser 7", "Kaiser 14", "Equiripple")
WINDOW_KEYS = {"Rectangle": "rect", "Bartlett": "bartlett", "Hamming": "hamming", "Hann": "hann",
               "Blackman-Harris": "blackmanharris", "Flat top": "flattop", "Kaiser 5": "kaiser5", "Kaiser 7": "kaiser7",
               "Kaiser 14": "kaiser14", "Equiripple": "equiripple"}
# The four windows the selector marks "recommended", by the word [design F4/F5 3]: Hann for noise and THD+N
# [Heinzel 2002, C.4], Blackman-Harris for small lines beside a big one [Heinzel 2002, C.6], the flat top for a tone's
# level [Heinzel 2002, D], and the Equiripple (the Dolph-Chebyshev window) for flat side lobes 170 dB down at every
# length, chosen as the fourth from the windows' computed figures. The choice of four is the program's own. The one
# place the list is held: GET /schema carries it on every window field ("recommended"), and GET /windows marks each
# window by it.
WINDOWS_RECOMMENDED = ("Hann", "Blackman-Harris", "Flat top", "Equiripple")
BANDS = ("20-20k", "22-22k", "10-24k", "20-30k", "20-80k", "Custom")      # 30 and 80 kHz: the old THD+N bandwidths, at 96 and 192 kHz
NOISE_INPUTS = ("Not stated", "Shorted", "Terminated", "Generator, silent")
# CCIR-RMS last: the name [AES17 5.2.7] gives the ARM curve, the network of [BS.468-4 1, Table 1] set 0 dB at 2 kHz,
# read RMS [design Decision 13]
WEIGHTS = ("None", "A", "C", "468", "ARM", "RIAA", "RIAA inv", "User", "CCIR-RMS")
AVERAGES = (1, 2, 4, 8, 16, 32, 64, 100)
DEMO_DEVICES = ("Loopback", "Line stage", "Push-pull amp", "Single-ended amp", "Feedback loop", "Loudspeaker driver")   # qa403.dut.DEMO_DEVICES
NOISE_AVERAGES = AVERAGES + (200, 500, 1000)       # long recordings for the spectrogram (8M frames at most)
# The last five measure a DAC fed digital codes (DAC_ONLY, below; [design 12.4]): they play nothing from the analyzer
MEASUREMENTS = ("thd", "fr", "noise", "tvf", "tvl", "xtalk", "zout", "cmrr", "wave", "imd", "maxout", "trend", "pop", "gen", "imp", "wf",
                "dac", "nmod", "oob", "lowlevel", "jtest")
# What POST /sequence takes: a list of measurements run one after the other as one job. The ones that stop for the bench
# to be changed (a load swapped, an input rewired, the jig) run on their own, or as a step of a recipe. The DAC's own
# measurements change nothing on the bench between them (the same digital source, the analyzer's outputs silent).
SEQUENCED = ("thd", "fr", "noise", "tvf", "tvl", "xtalk", "wave", "imd", "maxout", "trend", "pop", "gen", "wf",
             "dac", "nmod", "oob", "lowlevel", "jtest")
WAVE_MAX = 0.05                 # a square wave's highest frequency, as a fraction of the rate (its 9th harmonic at 0.45)
DRIVES = ("Generator", "Output volts", "Output watts")
DRIVEN = ("thd", "fr", "tvf", "tvl", "xtalk", "zout", "imd")      # the measurements whose level can be set at the device's output


def label_now(group: str, key: str, settings: Optional[dict] = None) -> Tuple[str, str]:
    """(label, unit) a setting is named by as the settings stand: the noise limit is the "SNR limit", in dB, where
    Noise & hum's limit metric is the SNR (a floor: the least the SNR may be), else the schema's own."""
    f = SCHEMA[group][key]
    if (group, key) == ("limits", "noise") and ((settings or {}).get("noise") or {}).get("grade") == "S/N against the reference":
        return "SNR limit", "dB"
    return f.label, f.unit


def ceiling(s: dict) -> float:
    """The project's ceiling, dBV at the device: CEILING_DBV unless raised on its Project page (never on the jig). A level
    typed at the generator stays at or under CEILING_DBV whatever this says; only a level reached from a measured gain
    (set at the device's output, or the Maximum output search) may go above it, as far as this. The analyzer's
    characterisation, in loopback with nothing connected, plays its fixed tones on its own sheet up to the level chosen
    there (0, +10 or +16.5 dBV: Controller.CHAR_LEVELS; at most +16.5 dBV with no project open), never above an open
    project's ceiling, and never changes it."""
    ses = s.get("session") or {}
    if ses.get("dut") == "jig":
        return CEILING_DBV
    return max(CEILING_DBV, min(CEILING_MAX_DBV, float(ses.get("ceiling", CEILING_DBV) or 0.0)))
TITLES = {"thd": "Level & distortion", "fr": "Frequency response", "noise": "Noise & hum",
          "tvf": "Stepped frequency sweep", "tvl": "Stepped level sweep", "zout": "Output & input impedance",
          "wave": "Square & triangle response", "imd": "IMD", "xtalk": "Crosstalk sweep", "imp": "Impedance",
          "maxout": "Maximum output", "trend": "Data logging", "cmrr": "CMRR", "wf": "Wow & flutter", "pop": "Switching transients", "gen": "Signal generator",
          # the DAC's own measurements [design 12.4]
          "dac": "DAC: device and path", "nmod": "Noise modulation", "oob": "Out-of-band tests", "lowlevel": "Low-level signals",
          "jtest": "J-test & jitter"}


class SettingsError(ValueError):
    """A setting refused. Where it is one that doesn't fit the others (check_consistency), `ties` names every setting the rule
    looks at, (group, key), the first the one to give way first; `bound` the most the refused setting may be under the
    others, where the rule is a bound; and `room`, where it is an order (a stop above its start), {(group, key): (above,
    below)}: what each may lie strictly between with the others as they are, None for an open side (settled)."""

    def __init__(self, group: str, key: str, message: str, ties: Sequence[Tuple[str, str]] = (), bound: Optional[float] = None,
                 room: Optional[Dict[Tuple[str, str], Tuple[Optional[float], Optional[float]]]] = None):
        super().__init__(f"{group}.{key}: {message}")
        self.group, self.key, self.message = group, key, message
        self.ties, self.bound, self.room = tuple(ties), bound, dict(room or {})


class Refused384(SettingsError):
    """The 384 kHz sample rate asked for (analyzer.capture384 On, analyzer.rate or dac.capture 384000, as the values are
    taken, whatever their spelling) where the analyzer connected does not offer it: `case` the words of the case."""

    def __init__(self, group: str, key: str, message: str, case: str = ""):
        super().__init__(group, key, message)
        self.case = case


@dataclass(frozen=True)
class Field:
    kind: str
    type: str                       # enum | number | text | bool
    default: Any
    label: str
    topic: str = ""
    choices: Tuple = ()
    lo: Optional[float] = None
    hi: Optional[float] = None
    unit: str = ""
    relevant: Optional[Callable[[dict], bool]] = field(default=None, compare=False)

    def public(self) -> dict:
        d = {"kind": self.kind, "type": self.type, "default": self.default, "label": self.label, "topic": self.topic,
             "unit": self.unit}
        if self.choices:
            d["choices"] = list(self.choices)
        if self.lo is not None:
            d["min"] = self.lo
        if self.hi is not None:
            d["max"] = self.hi
        d["conditional"] = self.relevant is not None
        if self.choices and set(self.choices) == set(WINDOWS):     # a window field: the windows marked "recommended"
            d["recommended"] = [w for w in self.choices if w in WINDOWS_RECOMMENDED]
        return d


def E(kind, default, label, choices, topic="", unit="", relevant=None):
    return Field(kind, "enum", default, label, topic, tuple(choices), unit=unit, relevant=relevant)


def N(kind, default, label, lo=None, hi=None, unit="", topic="", relevant=None):
    return Field(kind, "number", default, label, topic, lo=lo, hi=hi, unit=unit, relevant=relevant)


def T(default, label, topic="", kind="label", relevant=None):
    return Field(kind, "text", default, label, topic, relevant=relevant)


MAX_LIST = 400


def parse_list(text: str, lo: Optional[float] = None, hi: Optional[float] = None, unit: str = "",
               most: int = 400) -> List[float]:
    """Numbers typed as a list: "20, 50, 100, 1k, 2.5k" (commas, semicolons or spaces between them; k for thousands,
    m for thousandths). Raises ValueError with what is wrong."""
    out = []
    for tok in re.split(r"[,;\s]+", str(text or "").strip()):
        if not tok:
            continue
        m = re.fullmatch(r"([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)([km]?)", tok.replace("−", "-"))
        if not m:
            raise ValueError(f"{tok!r} isn't a number")
        v = float(m.group(1)) * {"k": 1e3, "m": 1e-3, "": 1.0}[m.group(2)]
        if (lo is not None and v < lo) or (hi is not None and v > hi):
            raise ValueError(f"{tok} is outside {lo:g} to {hi:g}{(' ' + unit) if unit else ''}")
        out.append(v)
    if len(out) > most:
        raise ValueError(f"{len(out)} values: at most {most}")
    return out


# Text settings that hold a list of numbers: (lowest, highest, unit); checked when they are set.
NEST_MOST = 4                   # a family of sweeps: this many besides the one in the settings (four overlays)
LISTS: Dict[Tuple[str, str], tuple] = {
    ("tvf", "list"): (1.0, 96000.0, "Hz"), ("tvl", "list"): (-120.0, 1000.0, ""),
    ("tvf", "nest"): (-120.0, 1000.0, "", NEST_MOST), ("tvl", "nest"): (1.0, 96000.0, "Hz", NEST_MOST),
    ("fr", "marks"): (1.0, 96000.0, "Hz", 12)}


def B(kind, default, label, topic=""):
    return Field(kind, "bool", default, label, topic)


custom = lambda g: g["band"] == "Custom"          # noqa: E731


# A spectrogram's look, on every page that has one (view settings: no new run, no reading moves): its colour map, the
# span of levels its colours cover and where that span's top is, and which way round its axes are. The window
# (graph.js SG_COLOURS) and the report (plots.SG_COLOURS) each hold the colour stops and the span's rule once.
SG_COLOURS = ("Rainbow", "Violet to yellow")
SG_RANGES = (60, 90, 120, 150, 180, 200)
SG_CELL_MIN, SG_CELL_MAX = -200.0, 55.0        # what a spectrogram's cells can hold (engine.SPEC_OFFSET: whole dB, one byte)
SG_TOP_MIN = -180.0                            # the lowest top of scale: 20 dB of cells under it at the least
SG_MIN_BINS = 2                                # a column under this many FFT bins is not resolved (engine.BAND_MIN_BINS)


def spectrogram_fields() -> Dict[str, Field]:
    typed = cond('sgTop == "Typed"', lambda g: g.get("sgTop") == "Typed")
    return {"sgColours": E("view", "Rainbow", "Spectrogram colour map", SG_COLOURS, "sg_colours"),
            "sgRange": E("view", 150, "Spectrogram range", SG_RANGES, "sg_range", "dB"),
            "sgTop": E("view", "Peak", "Spectrogram top of scale", ("Peak", "Typed"), "sg_range"),
            "sgTopLevel": N("view", 0.0, "Spectrogram typed top of scale", SG_TOP_MIN, SG_CELL_MAX, "dBV", "sg_range", relevant=typed),
            "sgAxes": E("view", "Time across", "Spectrogram orientation", ("Time across", "Frequency across"), "sg_axes")}


def cond(text: str, fn: Callable[[dict], bool]) -> Callable[[dict], bool]:
    """A `relevant` test with its condition in words, for the API reference."""
    fn.when = text
    return fn


_outside = cond('source == "Outside source"', lambda g: g.get("source") == "Outside source")


by_gen = cond('drive == "Generator"', lambda g: g.get("drive", "Generator") == "Generator")
by_v = cond('drive == "Output volts"', lambda g: g.get("drive") == "Output volts")
by_w = cond('drive == "Output watts"', lambda g: g.get("drive") == "Output watts")
sine = cond('wave == "Sine"', lambda g: g["wave"] == "Sine")


def _stepped(by: Callable[[dict], bool]) -> Callable[[dict], bool]:
    """A level sweep's From and To: in force with the drive `by` and the even steps (Levels “Steps”), not with your own
    list of levels (“Custom”), which plays the list in their place."""
    return cond(by.when + ' and plan != "Custom"', lambda g: by(g) and g.get("plan") != "Custom")


def drive_fields(volts=1.0, watts=1.0, when=None) -> Dict[str, Field]:
    """Level control: the generator (dBV at the device's input), or a target at the device's output in volts RMS
    or watts into the load named on the Project page. A probe at a low level measures the gain first."""
    pre = (when.when + " and ") if when else ""
    ok = when or (lambda g: True)
    return {"drive": E("run", "Generator", "Level control", DRIVES, "drive", relevant=when),
            "outV": N("run", volts, "DUT output voltage (RMS)", 1e-4, 100.0, "V", "drive", relevant=cond(pre + by_v.when, lambda g: ok(g) and by_v(g))),
            "outW": N("run", watts, "DUT output power", 1e-5, 1000.0, "W", "drive", relevant=cond(pre + by_w.when, lambda g: ok(g) and by_w(g)))}


SCHEMA: Dict[str, Dict[str, Field]] = {
    "session": {
        "name": T("Bench session", "Project name", "session_name"),
        "dut": E("label", "none", "Test configuration", ("none", "device", "jig"), "session_dut"),
        # the kind of thing on the bench: it only chooses which recipe is put forward. A recipe's id (built in or the
        # user's), or empty; the controller checks it against the recipes present when it is set
        "kind": T("", "Test sequence", "session_kind"),
        "device": T("", "DUT name", "session_device"),
        "model": T("", "Model or build", "session_model"),
        "serial": T("", "Serial number", "session_serial"),
        "tubes": T("", "Valve or op-amp types", "session_tubes"),
        "load": N("label", 0.0, "Load impedance", 0.0, 1e6, "Ω", "load_ohms", relevant=lambda g: g["dut"] == "device"),
        "loadWatts": N("label", 0.0, "Load power rating", 0.0, 10000.0, "W", "load_rating", relevant=lambda g: g["dut"] == "device"),
        "loadTol": N("label", 5.0, "Load impedance tolerance", 0.0, 50.0, "%", "load_ohms", relevant=lambda g: g["dut"] == "device"),
        # the device's rated output, as its maker states it: the level results are stated against (Metzler, AMH pp.86, 98)
        "rated": N("label", 0.0, "DUT rated output", 0.0, 10000.0, "", "rated", relevant=lambda g: g["dut"] == "device"),
        # W for a power amplifier, mW for a headphone amplifier, V for a line or phono stage: it follows the kind of
        # device ("What it is") while no rating is given (see controller._unit_for_kind)
        "ratedUnit": E("label", "W", "DUT rated output unit", ("W", "V", "mW"), "rated", relevant=lambda g: g["dut"] == "device"),
        # the load a rating in watts is into: the one the Project page named, kept while a recipe's step connects
        # another and when the rating is edited then, until the person names a load (it still reads 50 W into 8 Ω, and
        # an S/N is stated against its 20 V, while a level taken from it is a power into the 4 Ω connected); 0: the
        # load named above; -1: none, the page named none when a step connected one, which never stands in for it (the
        # rating can't be worked out until a load is named above). Set by the app (controller)
        "ratedLoad": N("label", 0.0, "Rated load impedance", -1.0, 1e6, "Ω", "rated",
                       relevant=cond('dut == "device" and ratedUnit != "V"', lambda g: g["dut"] == "device" and g.get("ratedUnit", "W") != "V")),
        "ceiling": N("label", CEILING_DBV, "Generator level limit", CEILING_DBV, CEILING_MAX_DBV, "dBV", "ceiling",
                     relevant=lambda g: g["dut"] != "jig"),
        "rs": N("label", 1000.0, "Jig series resistance", 0.1, 1e7, "Ω", "imp_rs", relevant=lambda g: g["dut"] == "jig"),
        "operator": T("", "Operator", "session_operator"),
        "notes": T("", "Notes", "session_notes"),
    },
    "path": {
        "mode": E("run", "Balanced", "Signal path configuration", ("Unbalanced", "Balanced", "Mixed"), "wiring"),
        "out": E("run", "Balanced", "Generator output configuration", ("Unbalanced", "Balanced"), "wiring", relevant=lambda g: g["mode"] == "Mixed"),
        "in": E("run", "Balanced", "Analyzer input configuration", ("Unbalanced", "Balanced"), "measures", relevant=lambda g: g["mode"] == "Mixed"),
        "chan": E("run", "Both", "Generator channels", ("Left", "Right", "Both"), "channels"),
        "pad": N("run", 0.0, "External attenuation", 0.0, PAD_MAX_DB, "dB", "pad"),
        "extL": N("run", 0.0, "Probe / preamp gain (L)", -60.0, 60.0, "dB", "ext_in"),
        "extR": N("run", 0.0, "Probe / preamp gain (R)", -60.0, 60.0, "dB", "ext_in"),
        "extMaxV": N("run", 0.0, "Divider voltage rating (RMS)", 0.0, 5000.0, "V", "ext_max"),
        "genUnit": E("view", "dBV", "Generator level unit", ("dBV", "dBrG"), "gen_ref"),
        "genRef": N("view", 0.0, "dBrG reference", -120.0, CEILING_DBV, "dBV", "gen_ref"),
    },
    "analyzer": {
        "rate": E("run", 48000, "Analyzer sample rate", (48000, 96000, 192000, 384000), "rate", "Hz"),
        "capture384": E("run", "Off", "384 kHz sample rate", ("Off", "On"), "capture384"),
        "demo": E("label", False, "Demo mode", (False, True), "demo"),
        "demoDevice": E("label", "Loopback", "Demo device", DEMO_DEVICES, "demo_device"),
        "idle": E("view", "Off", "Idle output", ("Off", "Keep playing"), "idle"),
        "settle": E("run", "Measured", "Range settling time", ("Measured", 0.1, 0.3, 1.0, 2.0), "settle", "s"),
        "outRange": E("run", "Auto", "Generator output range", ("Auto", -12, -2, 8, 18), "out_range", "dBV"),
        "relock": E("run", "Measured", "Sample-rate settling time", ("Measured", 0, 20, 45, 60), "relock", "s"),
        "reconnect": E("view", "On", "Automatic reconnection", ("On", "Off"), "reconnect"),
    },
    "thd": {
        "wave": E("run", "Sine", "Generator signal", ("Sine", "Off: listen only"), "gen_signal"),
        "freq": N("run", 1000.0, "Generator frequency", 1.0, 96000.0, "Hz", "gen_freq", relevant=lambda g: g["wave"] == "Sine"),
        "round": E("run", "On", "Round to FFT bin", ("On", "Off"), "gen_round", relevant=lambda g: g["wave"] == "Sine"),
        "level": N("run", 0.0, "Generator level", -120.0, CEILING_DBV, "dBV", "gen_level", relevant=cond('wave == "Sine" and drive == "Generator"', lambda g: sine(g) and by_gen(g))),
        **drive_fields(when=sine),
        "range": E("run", 6, "Analyzer input range (dBV)", ("Auto",) + RANGES, "range", "dBV"),
        "fft": E("run", 131072, "FFT size", FFT_ALL, "fft"),
        "avg": E("run", 1, "Averages", AVERAGES, "avg"),
        "liveHop": E("view", "Faster", "FFT overlap", ("Faster", "Every block"), "live_hop"),
        "liveSettle": E("view", 0, "Continuous mode settling time", (0, 0.1, 0.25, 0.5, 1, 2, 5), "live_hop", "s"),
        "avgType": E("analysis", "Power", "Averaging type", ("Power", "Synchronous", "Exponential"), "avg", relevant=lambda g: g["avg"] > 1),
        "xtalk": E("run", "On", "Crosstalk", ("On", "Off"), "thd_xtalk"),
        "release": E("run", "Off", "Analyzer attenuator release measurement", ("Off", "Measure"), "range", relevant=lambda g: g["wave"] == "Sine"),
        "snr": E("run", "Spectrum", "SNR method", ("Spectrum", "Measured"), "snr_measured", relevant=lambda g: g["wave"] == "Sine"),
        "band": E("analysis", "20-20k", "Measurement bandwidth", BANDS, "band"),
        "lo": N("analysis", 20.0, "High-pass", 5.0, 96000.0, "Hz", "band", relevant=custom),
        "hi": N("analysis", 20000.0, "Low-pass", 10.0, 96000.0, "Hz", "band", relevant=custom),
        "weight": E("analysis", "None", "Weighting", WEIGHTS, "weight"),
        "weightUser": E("analysis", "Off", "Additional user weighting", ("Off", "On"), "weight"),
        "win": E("analysis", "Hann", "Window", WINDOWS, "win"),
        "fund": E("analysis", "Generator", "Fundamental", ("Generator", "Strongest peak", "Typed"), "fund"),
        # a tone the analyzer didn't play: resampled onto a bin and read with no window, or through the window
        "fit": E("analysis", "Resample", "Resample to FFT bin", ("Resample", "Window"), "fit_resample",
                 relevant=cond('wave == "Off: listen only"', lambda g: g.get("wave") == "Off: listen only")),
        "fundHz": N("analysis", 1000.0, "Fundamental frequency", 1.0, 96000.0, "Hz", "fund", relevant=lambda g: g["fund"] == "Typed"),
        "harm": E("analysis", "H10", "Maximum harmonic order", ("H10", "H5", "Band"), "harm"),
        "hFrom": N("analysis", 2, "Harmonic group minimum order", 2, 20, "", "harm_groups"),     # harmonics are read to H20 (engine.HARMONICS_LISTED):
        "hTo": N("analysis", 5, "Harmonic group maximum order", 2, 20, "", "harm_groups"),         # a group typed beyond that used to stop there silently
        "thdUnit": E("analysis", "dB", "Distortion unit", ("dB", "%"), "thdunit"),
        "thdRef": E("analysis", "Fundamental (IEEE)", "THD reference", ("Fundamental (IEEE)", "Whole signal (IEC, AP)"), "thdunit"),
        # [AES17 5.2.8] (Q 1.2 to 3, its shape unstated): a second-order notch of Q 3 weighting the residual's bins
        # [design Decision 8, 10.1] (engine.NOTCH_WIDTHS)
        "notch": E("analysis", "±10 Hz (QA40x)", "THD+N notch", ("±10 Hz (QA40x)", "One octave (AES17-2015)", "AES17-2020, second-order"), "thdn"),
        "thdCount": E("analysis", "Clear harmonics", "THD harmonic selection", ("Clear harmonics", "Every harmonic bin"), "thd"),
        "units": E("analysis", "dBV", "Level unit", ("dBV", "dBu", "V", "dBr", "W"), "units"),
        "dbrRef": E("analysis", "Left level", "dBr reference", ("Left level", "Typed"), "dbr", relevant=lambda g: g["units"] == "dBr"),
        "dbrVal": N("analysis", 0.0, "dBr reference level", -200.0, 60.0, "dBV", "dbr", relevant=lambda g: g["units"] == "dBr" and g["dbrRef"] == "Typed"),
        "extGain": N("analysis", 0.0, "DUT gain (input-referred)", -100.0, 100.0, "dB", "extgain"),
        "markers": E("view", "On", "Harmonic markers", ("On", "Off"), "markers"),
        "peak": E("view", "Off", "Peak hold", ("Off", "On"), "peak_hold"),
        "view": E("view", "Spectrum", "Graph", ("Spectrum", "Bands", "Waveform", "Residual", "X–Y", "Transfer", "Envelope", "Spectrogram"), "graph"),
        "sgFrame": E("analysis", 2048, "Spectrogram FFT size", (256, 512, 1024, 2048, 4096, 8192), "plot_spectrogram", "points"),
        **spectrogram_fields(),
        "fscale": E("view", "Log", "Frequency scale", ("Log", "Linear"), "fscale"),
        "rta": E("analysis", "3", "Octave resolution", ("1", "3", "6", "12"), "rta"),
        "rtaBase": E("analysis", "Base 10", "Octave base", ("Base 10", "Base 2"), "rta"),
        "scopeMs": E("analysis", "Auto", "Time span", ("Auto", 1, 2, 5, 10, 20, 50, 100, 200, 500), "scope", "ms"),
        "trig": E("analysis", "Tone", "Scope trigger", ("Tone", "Rising", "Falling", "Free"), "scope"),
        "trigV": N("analysis", 0.0, "Trigger level", -200.0, 200.0, "V", "scope", relevant=cond('trig in ("Rising", "Falling")', lambda g: g.get("trig") in ("Rising", "Falling"))),
        "trigCh": E("analysis", "L", "Trigger source", ("L", "R"), "scope", relevant=cond('trig in ("Rising", "Falling")', lambda g: g.get("trig") in ("Rising", "Falling"))),
        "panes": E("view", "None", "Second graph pane", ("None", "Spectrum", "Bands", "Waveform", "X–Y"), "panes"),
    },
    "fr": {
        "method": E("run", "Chirp", "Method", ("Chirp", "Stepped", "Noise"), "fr_method"),
        "start": N("run", 10.0, "Start frequency", 1.0, 96000.0, "Hz", "fr_range"),
        "stop": N("run", 23000.0, "Stop frequency", 10.0, 96000.0, "Hz", "fr_range"),
        "level": N("run", 0.0, "Generator level", -120.0, CEILING_DBV, "dBV", "gen_level", relevant=by_gen),
        "emph": E("run", "None", "Generator EQ", ("None", "RIAA inv"), "fr_emph", relevant=lambda g: g["method"] != "Noise"),
        "emphTop": E("run", "Unlimited", "Inverse RIAA high-frequency limit", ("Unlimited", "3.18 µs pole", "Flat above 20 kHz"), "fr_emph",
                     relevant=lambda g: g["method"] != "Noise" and g.get("emph") == "RIAA inv"),
        "target": E("analysis", "Flat", "Target curve", ("Flat", "RIAA", "RIAA + IEC 7950 µs"), "fr_target"),
        **drive_fields(),
        "range": E("run", 6, "Analyzer input range (dBV)", ("Auto",) + RANGES, "range", "dBV"),
        "len": E("run", 131072, "Sweep length", FR_LEN, "fr_len", relevant=lambda g: g["method"] == "Chirp"),
        "fade": E("run", 5, "Sweep fade", (0, 1, 5, 10), "fr_fade", "ms", relevant=lambda g: g["method"] == "Chirp"),
        "sweeps": E("run", 1, "Sweep averages", (1, 2, 4, 8, 16), "fr_sweeps", relevant=cond('method == "Chirp"', lambda g: g["method"] == "Chirp")),
        "noise": E("run", "Pink", "Noise colour", ("Pink", "White"), "fr_noise", relevant=lambda g: g["method"] == "Noise"),
        # periodic: a block-long noise played round and round and read with no window (AMH: stable readings, no leakage)
        "periodic": E("run", "Periodic", "Noise type", ("Periodic", "Random"), "fr_noise", relevant=cond('method == "Noise"', lambda g: g["method"] == "Noise")),
        "nfft": E("run", 16384, "FFT size", (4096, 8192, 16384, 32768, 65536), "fr_noise", relevant=lambda g: g["method"] == "Noise"),
        "navg": E("run", 16, "Averages", (4, 8, 16, 32, 64, 128), "fr_noise", relevant=lambda g: g["method"] == "Noise"),
        "ppo": E("run", "ISO3", "Sweep points", ("ISO3", "ISO", "1", "3", "6", "12"), "points", relevant=lambda g: g["method"] == "Stepped"),
        "dwell": E("run", 0.0, "Dwell time", (0.0, 0.1, 0.5, 1.0, 2.0), "dwell", "s", relevant=lambda g: g["method"] == "Stepped"),
        "ref": E("analysis", "Generator", "Reference signal", ("Generator", "Right input"), "fr_ref"),
        "loop": E("analysis", "Off", "Loop gain", ("Off", "On"), "fr_loop"),
        "smooth": E("analysis", "24", "Smoothing", ("None", "48", "24", "12", "6", "3"), "smooth"),
        "cal": E("analysis", "Off", "Path calibration", ("Off", "On"), "fr_cal"),
        "corr": E("analysis", "Off", "Correction curve", ("Off", "On"), "fr_curve"),
        # which input's path the curve belongs to: on both it cancels in L over R (the right input as the reference)
        "corrOn": E("analysis", "Both inputs", "Correction channels", ("Both inputs", "IN L", "IN R"), "fr_curve",
                    relevant=cond('corr == "On"', lambda g: g.get("corr") == "On")),
        "norm": E("analysis", "1 kHz", "Gain normalisation", ("1 kHz", "Absolute"), "fr_norm", relevant=lambda g: g["view"] == "Gain"),
        "normHz": N("analysis", 1000.0, "Reference frequency", 5.0, 96000.0, "Hz", "fr_norm"),
        "marks": T("20, 100, 1k, 10k, 20k", "Spot frequencies", "fr_marks", "analysis"),
        "bwRef": E("analysis", "Passband median", "Bandwidth reference", ("Passband median", "1 kHz"), "fr_corners"),
        "delay": E("analysis", "Removed", "Analyzer delay", ("Removed", "Included"), "fr_delay",
                   relevant=cond('view in ("Phase", "Group delay")', lambda g: g["view"] in ("Phase", "Group delay"))),
        "view": E("view", "Gain", "Graph", ("Gain", "Phase", "Bode", "Group delay", "Phase delay", "Impulse", "Step", "Harmonics", "Nyquist",
                                           "Nichols", "Coherence", "Spectrogram"),
                  "fr_view"),
        # a log sweep's spectrogram, worked out from its recording: the sweep a rising line, its harmonics above it
        "sgFrame": E("analysis", 2048, "Spectrogram FFT size", (256, 512, 1024, 2048, 4096, 8192), "plot_spectrogram", "points",
                     relevant=cond('method == "Chirp"', lambda g: g["method"] == "Chirp")),
        **spectrogram_fields(),
    },
    "noise": {
        "range": E("run", 0, "Analyzer input range (dBV)", ("Auto",) + RANGES, "range", "dBV"),
        "fft": E("run", 32768, "FFT size", FFT_ALL, "fft"),
        "avg": E("run", 1, "Averages", NOISE_AVERAGES, "avg"),
        "liveHop": E("view", "Faster", "FFT overlap", ("Faster", "Every block"), "live_hop"),
        # Cross-correlation: one device output split to both inputs, figures added from what the two share (app.xcorr)
        "avgType": E("analysis", "Power", "Averaging type", ("Power", "Exponential", "Cross-correlation"), "avg", relevant=lambda g: g["avg"] > 1),
        "floors": E("run", "Off", "Analyzer noise floor by range", ("On", "Off", "Every range"), "floors"),      # On: +6 and +42 dBV
        "settleTime": E("run", "Off", "Analyzer input settling measurement", ("Off", "Measure"), "floors", relevant=lambda g: g["floors"] == "Every range"),
        "outputs": E("run", "Off", "Generator noise floor", ("Off", "Every range"), "floors"),
        # what the device's input sees while its noise is read: a noise figure means little without it (Metzler, AMH pp.17, 87)
        "input": E("run", "Not stated", "Input termination", NOISE_INPUTS, "noise_input"),
        "inputOhms": N("run", 600.0, "Source impedance", 0.1, 1e7, "Ω", "noise_input", relevant=lambda g: g["input"] == "Terminated"),
        "band": E("analysis", "20-20k", "Measurement bandwidth", BANDS, "band"),
        "lo": N("analysis", 20.0, "High-pass", 5.0, 96000.0, "Hz", "band", relevant=custom),
        "hi": N("analysis", 20000.0, "Low-pass", 10.0, 96000.0, "Hz", "band", relevant=custom),
        "weight": E("analysis", "None", "Weighting", WEIGHTS, "weight"),
        "weightUser": E("analysis", "Off", "Additional user weighting", ("Off", "On"), "weight"),
        # how the noise is read: RMS, or as the standards' meters read it (468: quasi-peak; CCIR-ARM: average-responding)
        "detector": E("analysis", "RMS", "Detector", ("RMS", "Quasi-peak", "Average"), "detector"),
        "qpRead": E("analysis", "Mean", "Quasi-peak statistic", ("Mean", "Highest"), "detector",
                    relevant=cond('detector == "Quasi-peak"', lambda g: g.get("detector") == "Quasi-peak")),
        "win": E("analysis", "Hann", "Window", WINDOWS, "win"),
        "mains": E("analysis", 60, "Mains frequency", (50, 60), "mains", "Hz"),
        "snrRef": N("analysis", 0.0, "SNR reference level", -100.0, 60.0, "dBV", "snrref"),
        "grade": E("analysis", "Level", "Noise limit metric", ("Level", "S/N against the reference"), "snrref"),
        "units": E("analysis", "dBV", "Level unit", ("dBV", "dBu", "V", "W"), "units"),
        "extGain": N("analysis", 0.0, "DUT gain (input-referred)", -100.0, 100.0, "dB", "extgain"),
        "density": E("view", "Off", "Spectral density", ("Off", "On"), "noise_density"),
        "rtaBase": E("analysis", "Base 10", "Octave base", ("Base 10", "Base 2"), "rta"),
        "view": E("view", "Spectrum", "Graph", ("Spectrum", "Bands", "Waveform", "Hum", "Spectrogram", "Envelope"), "graph"),
        "fscale": E("view", "Log", "Frequency scale", ("Log", "Linear"), "fscale"),
        "rta": E("analysis", "3", "Octave resolution", ("1", "3", "6", "12"), "rta"),
        "panes": E("view", "None", "Second graph pane", ("None", "Spectrum", "Bands", "Waveform", "Hum", "Spectrogram"), "panes"),
        "peak": E("view", "Off", "Peak hold", ("Off", "On"), "peak_hold"),
        **spectrogram_fields(),
    },
    "tvf": {
        # an outside source (app/outside.py): a test record, CD, tape or DAC plays the tones and the analyzer only listens
        "source": E("run", "The analyzer", "Signal source", ("The analyzer", "Outside source"), "st_outside"),
        "steadiness": E("run", "Digital (CD, file)", "External source type", ("Digital (CD, file)", "Record", "Tape"), "st_outside",
                        relevant=cond('source == "Outside source"', lambda g: g.get("source") == "Outside source")),
        "listen": N("run", 120.0, "Acquisition timeout", 10.0, 1800.0, "s", "st_outside", relevant=_outside),
        "quiet": N("run", 5.0, "Silence timeout", 1.0, 60.0, "s", "st_outside", relevant=_outside),
        "silence": N("run", -50.0, "Silence threshold", -120.0, 40.0, "dBV", "st_outside", relevant=_outside),
        "ref": N("analysis", 1000.0, "Reference frequency", 10.0, 96000.0, "Hz", "st_outside", relevant=_outside),
        "fit": E("analysis", "Resample", "Resample to FFT bin", ("Resample", "Window"), "fit_resample", relevant=_outside),
        # the test file that plays this sweep's tones (POST /api/v1/tvf/testfile): kept with the project, never marked
        "fileRate": E("label", 44100, "Test file: sample rate", (44100, 48000, 96000, 192000), "st_testfile", "Hz"),
        "fileBits": E("label", 24, "Test file: word length", (16, 24), "st_testfile"),
        "fileTone": N("label", 3.0, "Test file: tone duration", 1.0, 60.0, "s", "st_testfile"),
        "fileGap": N("label", 0.5, "Test file: inter-tone interval", 0.0, 10.0, "s", "st_testfile"),
        "fileLevel": N("label", -6.0, "Test file: level", -60.0, 0.0, "dBFS", "st_testfile"),
        "emph": E("run", "None", "Generator EQ", ("None", "RIAA inv"), "fr_emph"),
        "emphTop": E("run", "Unlimited", "Inverse RIAA high-frequency limit", ("Unlimited", "3.18 µs pole", "Flat above 20 kHz"), "fr_emph", relevant=lambda g: g.get("emph") == "RIAA inv"),
        "start": N("run", 20.0, "Start frequency", 1.0, 96000.0, "Hz", "fr_range"),
        "stop": N("run", 20000.0, "Stop frequency", 10.0, 96000.0, "Hz", "fr_range"),
        "pts": E("run", "ISO3", "Sweep points", ("ISO3", "ISO", "1", "3", "6", "12", "10", "31", "PPO", "N", "Custom"), "points"),
        "perOct": N("run", 24.0, "Points per octave", 1.0, 96.0, "", "points", relevant=cond('pts == "PPO"', lambda g: g["pts"] == "PPO")),
        "count": N("run", 50.0, "Sweep points", 2.0, 400.0, "", "points", relevant=cond('pts == "N"', lambda g: g["pts"] == "N")),
        "list": T("20, 50, 100, 200, 500, 1k, 2k, 5k, 10k, 20k", "Frequencies", "points", "run",
                  cond('pts == "Custom"', lambda g: g["pts"] == "Custom")),
        "nest": T("", "Nested sweep levels", "st_nest", "run"),
        "spacing": E("run", "Log", "Spacing", ("Log", "Linear"), "spacing", relevant=lambda g: g["pts"] not in ("ISO", "ISO3")),
        "level": N("run", 0.0, "Generator level", -120.0, CEILING_DBV, "dBV", "gen_level", relevant=by_gen),
        **drive_fields(),
        "range": E("run", "Auto", "Analyzer input range (dBV)", ("Auto",) + RANGES, "range", "dBV"),
        "dwell": E("run", 0.0, "Dwell time", (0.0, 0.1, 0.5, 1.0, 2.0), "dwell", "s"),
        # held at the output: the generator moved at each step until the device's output is back at the target, for a
        # device whose gain changes across the band (a tone control, an equaliser, a transformer: AMH p.139)
        "regulate": E("run", "Off", "Output regulation", ("Off", "On"), "st_regulate",
                      relevant=cond('drive != "Generator" and emph != "RIAA inv"', lambda g: g.get("drive", "Generator") != "Generator" and g.get("emph") != "RIAA inv")),
        # near the load's rating (or any level limit): Careful comes up on it at most 1 dB a reading, for a device whose gain
        # changes with the level (an expander, a gate, a limiter's release), at the cost of more readings a step
        "approach": E("run", "Normal", "Generator level increments", ("Normal", "Careful"), "st_approach",
                      relevant=cond('drive != "Generator"', lambda g: g.get("drive", "Generator") != "Generator")),
        "settle": E("run", 0.05, "Settling tolerance", (None, 0.1, 0.05, 0.01), "settling", "dB"),
        "settleFloor": N("run", -100.0, "Settling tolerance floor", -200.0, 60.0, "dBV", "settling", relevant=lambda g: g.get("settle") is not None),
        "settleOn": E("run", "Keep the last", "Settling timeout action", ("Keep the last", "Keep the median try"), "settling", relevant=lambda g: g.get("settle") is not None),
        "fft": E("run", 32768, "FFT size", FFT_STEP, "fft"),
        "win": E("analysis", "Hann", "Window", WINDOWS, "win"),
        "band": E("analysis", "20-20k", "Measurement bandwidth", BANDS, "band"),
        "lo": N("analysis", 20.0, "High-pass", 5.0, 96000.0, "Hz", "band", relevant=custom),
        "hi": N("analysis", 20000.0, "Low-pass", 10.0, 96000.0, "Hz", "band", relevant=custom),
        "weight": E("analysis", "None", "Weighting", WEIGHTS, "weight"),
        "weightUser": E("analysis", "Off", "Additional user weighting", ("Off", "On"), "weight"),
        "floor": E("run", "On", "Noise-floor trace", ("On", "Off"), "sweep_floor"),
        "avg": E("run", 1, "Averages", (1, 2, 4, 8, 16), "st_avg"),
        "fftMode": E("run", "Fixed", "FFT size mode", ("Fixed", "Adaptive"), "st_adapt"),
        "dist": E("view", "dB", "Distortion unit", ("dB", "%"), "st_dist"),
        "show": E("view", "THD+N", "Graph", ("THD+N", "Level", "Gain", "Phase", "SNR", "Harmonics", "Even and odd", "THD, normalised",
                                                   "Harmonics, normalised"), "st_show"),
    },
    "tvl": {
        "freq": N("run", 1000.0, "Generator frequency", 1.0, 96000.0, "Hz", "st_freq"),
        "from": N("run", -40.0, "Start generator level", -120.0, CEILING_DBV, "dBV", "gen_level", relevant=_stepped(by_gen)),
        "to": N("run", 0.0, "Stop generator level", -120.0, CEILING_DBV, "dBV", "gen_level", relevant=_stepped(by_gen)),
        "drive": E("run", "Generator", "Level control", DRIVES, "drive"),
        "fromV": N("run", 0.01, "Start DUT output level", 1e-4, 100.0, "V", "drive", relevant=_stepped(by_v)),
        "toV": N("run", 1.0, "Stop DUT output level", 1e-4, 100.0, "V", "drive", relevant=_stepped(by_v)),
        "fromW": N("run", 0.01, "Start DUT output level", 1e-5, 1000.0, "W", "drive", relevant=_stepped(by_w)),
        "toW": N("run", 10.0, "Stop DUT output level", 1e-5, 1000.0, "W", "drive", relevant=_stepped(by_w)),
        "step": N("run", 2.0, "Step size", 0.1, 20.0, "dB", "st_step"),
        "plan": E("run", "Steps", "Sweep levels", ("Steps", "Custom"), "st_levels"),
        "list": T("-40, -30, -20, -10, -6, -3, 0", "Level list", "st_levels", "run", cond('plan == "Custom"', lambda g: g.get("plan") == "Custom")),
        "nest": T("", "Nested sweep frequencies", "st_nest", "run"),
        "stopAt": E("run", "Off", "THD+N stop threshold", ("Off", 1, 3, 10), "st_stop", "%"),
        "range": E("run", "Auto", "Analyzer input range (dBV)", ("Auto",) + RANGES, "range", "dBV"),
        "dwell": E("run", 0.0, "Dwell time", (0.0, 0.1, 0.5, 1.0, 2.0), "dwell", "s"),
        "settle": E("run", None, "Settling tolerance", (None, 0.1, 0.05, 0.01), "settling", "dB"),
        "settleFloor": N("run", -100.0, "Settling tolerance floor", -200.0, 60.0, "dBV", "settling", relevant=lambda g: g.get("settle") is not None),
        "settleOn": E("run", "Keep the last", "Settling timeout action", ("Keep the last", "Keep the median try"), "settling", relevant=lambda g: g.get("settle") is not None),
        "fft": E("run", 32768, "FFT size", FFT_STEP, "fft"),
        "win": E("analysis", "Hann", "Window", WINDOWS, "win"),
        "band": E("analysis", "20-20k", "Measurement bandwidth", BANDS, "band"),
        "lo": N("analysis", 20.0, "High-pass", 5.0, 96000.0, "Hz", "band", relevant=custom),
        "hi": N("analysis", 20000.0, "Low-pass", 10.0, 96000.0, "Hz", "band", relevant=custom),
        "weight": E("analysis", "None", "Weighting", WEIGHTS, "weight"),
        "weightUser": E("analysis", "Off", "Additional user weighting", ("Off", "On"), "weight"),
        "floor": E("run", "On", "Noise-floor trace", ("On", "Off"), "sweep_floor"),
        "avg": E("run", 1, "Averages", (1, 2, 4, 8, 16), "st_avg"),
        "show": E("view", "THD+N", "Graph", ("THD+N", "Output level", "Linearity", "Noise", "Noise modulation", "Gain", "Harmonics", "Even and odd"), "st_show"),
        "dist": E("view", "dB", "Distortion unit", ("dB", "%", "dBV"), "st_dist"),      # dBV: the residual as a level (AMH p.86)
        "xAxis": E("view", "As set", "X-axis", ("As set", "Generator level", "Output level", "Output volts", "Output watts"), "st_xaxis"),
    },
    "imp": {
        "start": N("run", 10.0, "Start frequency", 1.0, 96000.0, "Hz", "fr_range"),
        "stop": N("run", 23000.0, "Stop frequency", 10.0, 96000.0, "Hz", "fr_range"),
        "level": N("run", -6.0, "Generator level", -120.0, CEILING_DBV, "dBV", "gen_level"),
        "range": E("run", "Auto", "Analyzer input range (dBV)", ("Auto",) + RANGES, "range", "dBV"),
        "len": E("run", 131072, "Sweep length", FR_LEN, "fr_len"),
        "smooth": E("analysis", "24", "Smoothing", ("None", "48", "24", "12", "6", "3"), "smooth"),
        "rin": E("analysis", 100000, "Analyzer input impedance", (100000, 200000), "zout_rin", "Ω"),
        "cin": N("analysis", 0.0, "Shunt capacitance", 0.0, 100000.0, "pF", "zout_rin"),
        "view": E("view", "Impedance", "Graph", ("Impedance", "Phase", "R and X"), "imp_view"),
    },
    "xtalk": {
        "start": N("run", 20.0, "Start frequency", 1.0, 96000.0, "Hz", "fr_range"),
        "stop": N("run", 20000.0, "Stop frequency", 10.0, 96000.0, "Hz", "fr_range"),
        "method": E("run", "Stepped", "Method", ("Stepped", "Sweep"), "xtalk_method"),
        "pts": E("run", "ISO", "Sweep points", ("ISO3", "ISO", "1", "3", "6"), "points", relevant=cond('method == "Stepped"', lambda g: g.get("method", "Stepped") == "Stepped")),
        "level": N("run", 0.0, "Generator level", -120.0, CEILING_DBV, "dBV", "gen_level", relevant=by_gen),
        **drive_fields(),
        "range": E("run", "Auto", "Analyzer input range (dBV)", ("Auto",) + RANGES, "range", "dBV"),
        "dwell": E("run", 0.0, "Dwell time", (0.0, 0.1, 0.5, 1.0, 2.0), "dwell", "s", relevant=cond('method == "Stepped"', lambda g: g.get("method", "Stepped") == "Stepped")),
        "fft": E("run", 32768, "FFT size", FFT_STEP, "fft", relevant=cond('method == "Stepped"', lambda g: g.get("method", "Stepped") == "Stepped")),
        "len": E("run", 131072, "Sweep length", FR_LEN, "fr_len", relevant=cond('method == "Sweep"', lambda g: g.get("method") == "Sweep")),
    },
    "zout": {
        "side": E("run", "Output", "Impedance measured", ("Output", "Input"), "zin"),
        "rs": N("run", 10000.0, "Series resistance (per leg)", 1.0, 1e7, "Ω", "zin", relevant=cond('side == "Input"', lambda g: g.get("side") == "Input")),
        "load2": N("run", 4.0, "Second load", 0.0, 1e6, "Ω", "zout_loads"),
        "openOk": B("run", False, "Open-circuit measurement", "zout_open"),
        "start": N("run", 20.0, "Start frequency", 1.0, 96000.0, "Hz", "fr_range"),
        "stop": N("run", 20000.0, "Stop frequency", 10.0, 96000.0, "Hz", "fr_range"),
        "pts": E("run", "ISO", "Sweep points", ("ISO3", "ISO", "1", "3", "6"), "points"),
        "level": N("run", -20.0, "Generator level", -120.0, CEILING_DBV, "dBV", "gen_level", relevant=by_gen),
        **drive_fields(volts=1.0, watts=0.5),
        "range": E("run", "Auto", "Analyzer input range (dBV)", ("Auto",) + RANGES, "range", "dBV"),
        "dwell": E("run", 0.0, "Dwell time", (0.0, 0.1, 0.5, 1.0, 2.0), "dwell", "s"),
        "fft": E("run", 16384, "FFT size", FFT_STEP, "fft"),
        "rin": E("analysis", 100000, "Analyzer input impedance", (100000, 200000), "zout_rin", "Ω"),
        "cin": N("analysis", 0.0, "Shunt capacitance", 0.0, 100000.0, "pF", "zout_rin"),
        "nominal": N("analysis", 8.0, "Nominal load impedance", 0.1, 1e6, "Ω", "zout_df"),
        "dfForm": E("analysis", "Complex |Z|", "Damping factor method", ("Complex |Z|", "Scalar levels (AP)"), "zout_df"),
        "spk": E("analysis", "Off", "Loudspeaker load model", ("Off", "Simulated 8 Ω", "Simulated 4 Ω", "Imported"), "zout_spk"),
        "show": E("view", "Impedance", "Graph", ("Impedance", "Damping factor", "Phase", "R and X", "Into a loudspeaker"), "zout_show"),
    },
    "wave": {
        "shape": E("run", "Square", "Waveform", ("Square", "Triangle"), "wave_shape"),
        "freq": N("run", 1000.0, "Generator frequency", 1.0, 9600.0, "Hz", "wave_freq"),
        "drive": E("run", "Generator", "Level control", ("Generator", "Output volts"), "wave_drive"),
        "vpp": N("run", 1.0, "Generator level (Vpp)", 0.001, round(2 * math.sqrt(2) * 10 ** (CEILING_DBV / 20), 4), "Vpp",
                 "wave_level", relevant=by_gen),
        "outVpp": N("run", 2.0, "DUT output voltage (Vpp)", 0.001, 80.0, "Vpp", "drive", relevant=by_v),
        "range": E("run", "Auto", "Analyzer input range (dBV)", ("Auto",) + RANGES, "range", "dBV"),
        "fft": E("run", 65536, "FFT size", (16384, 32768, 65536, 131072, 262144), "fft"),
        "avg": E("run", 4, "Averages", (1, 2, 4, 8, 16), "avg"),
        "view": E("view", "One period", "Graph", ("One period", "Rising edge", "Falling edge"), "wave_view"),
    },
    "imd": {
        "std": E("run", "SMPTE", "IMD type", ("SMPTE", "DIN", "CCIF", "DIM30", "DIM100", "Custom", "Multitone", "NPR", "Three-tone"), "imd_std"),
        "f1": N("run", 60.0, "Lower tone frequency", 10.0, 96000.0, "Hz", "imd_std", relevant=cond('std == "Custom"', lambda g: g["std"] == "Custom")),
        "f2": N("run", 7000.0, "Upper tone frequency", 20.0, 96000.0, "Hz", "imd_std", relevant=cond('std == "Custom"', lambda g: g["std"] == "Custom")),
        "ratio": N("run", 4.0, "Amplitude ratio", 0.1, 20.0, ":1", "imd_std", relevant=cond('std == "Custom"', lambda g: g["std"] == "Custom")),
        "kind": E("run", "Sidebands", "IMD products", ("Sidebands", "Difference"), "imd_std", relevant=cond('std == "Custom"', lambda g: g["std"] == "Custom")),
        # (0.49.0) Three-tone: three typed tones, R. Cordell's in-band test by default; the middle and upper in dB against the lower
        "tf1": N("run", 9000.0, "Lower tone frequency", 20.0, 96000.0, "Hz", "imd_three", relevant=cond('std == "Three-tone"', lambda g: g["std"] == "Three-tone")),
        "tf2": N("run", 10050.0, "Middle tone frequency", 10.0, 96000.0, "Hz", "imd_three", relevant=cond('std == "Three-tone"', lambda g: g["std"] == "Three-tone")),
        "tf3": N("run", 20000.0, "Upper tone frequency", 10.0, 96000.0, "Hz", "imd_three", relevant=cond('std == "Three-tone"', lambda g: g["std"] == "Three-tone")),
        "tl2": N("run", 0.0, "Middle tone level", -40.0, 20.0, "dB", "imd_three", relevant=cond('std == "Three-tone"', lambda g: g["std"] == "Three-tone")),
        "tl3": N("run", 0.0, "Upper tone level", -40.0, 20.0, "dB", "imd_three", relevant=cond('std == "Three-tone"', lambda g: g["std"] == "Three-tone")),
        "lowTone": E("run", "As the standard", "SMPTE low tone", ("As the standard", "Off the mains"), "imd_std", relevant=cond('std == "SMPTE"', lambda g: g["std"] == "SMPTE")),
        "maxOrder": E("analysis", "Standard", "Maximum IMD order", ("Standard", "RP 120 (to 400 Hz)", "4 pairs (orders 2–5)", 2, 3, 5, 7, 9), "imd_orders",
                      relevant=cond('std in ("SMPTE", "DIN", "CCIF", "Custom", "Three-tone")', lambda g: g["std"] in ("SMPTE", "DIN", "CCIF", "Custom", "Three-tone"))),
        "sum": E("analysis", "Voltages", "IMD summation method", ("Voltages", "Powers", "AM only (RP120)"), "imd_sum",
                 relevant=cond('std in ("SMPTE", "DIN", "CCIF", "Custom")', lambda g: g["std"] in ("SMPTE", "DIN", "CCIF", "Custom"))),
        "ccifRef": E("analysis", "Both, RMS", "IMD reference", ("Both, RMS", "Both tones", "One tone"), "imd_ref",
                     relevant=cond('std in ("CCIF", "Three-tone") or (std == "Custom" and kind == "Difference")',
                                   lambda g: g["std"] in ("CCIF", "Three-tone") or (g["std"] == "Custom" and g.get("kind") == "Difference"))),
        "mtHum": E("analysis", "Included", "Multitone hum inclusion", ("Included", "Left out"), "imd_mthum",
                   relevant=cond('std == "Multitone"', lambda g: g["std"] == "Multitone")),
        "mtDensity": E("run", 3, "Tones per octave", (3, 6, 12), "imd_mtdensity",
                       relevant=cond('std == "Multitone" and mtSpacing != "Number of tones"',
                                     lambda g: g["std"] == "Multitone" and g.get("mtSpacing") != "Number of tones")),
        # (0.49.0) or a number of tones typed, spread on a log scale over the same band by the same rules
        "mtSpacing": E("run", "Tones per octave", "Multitone spacing", ("Tones per octave", "Number of tones"), "imd_mtdensity",
                       relevant=cond('std == "Multitone"', lambda g: g["std"] == "Multitone")),
        "mtCount": N("run", 31.0, "Number of tones", 2.0, 20000.0, "", "imd_mtdensity",
                     relevant=cond('std == "Multitone" and mtSpacing == "Number of tones"',
                                   lambda g: g["std"] == "Multitone" and g.get("mtSpacing") == "Number of tones")),
        "mtExtra": E("run", "On", "Multitone crosstalk and SNR", ("On", "Off"), "imd_multi",
                     relevant=cond('std == "Multitone" and mode == "Single"', lambda g: g["std"] == "Multitone" and g["mode"] == "Single")),
        "mode": E("run", "Single", "Measurement mode", ("Single", "Sweep", "Frequency"), "imd_mode"),
        "fStart": N("run", 1000.0, "Start frequency", 20.0, 96000.0, "Hz", "imd_mode", relevant=cond('mode == "Frequency"', lambda g: g["mode"] == "Frequency")),
        "fStop": N("run", 20000.0, "Stop frequency", 40.0, 96000.0, "Hz", "imd_mode", relevant=cond('mode == "Frequency"', lambda g: g["mode"] == "Frequency")),
        "fPts": E("run", "ISO3", "Sweep points", ("ISO3", "ISO", "1", "3", "6"), "points", relevant=cond('mode == "Frequency"', lambda g: g["mode"] == "Frequency")),
        "drive": E("run", "Generator", "Level control", DRIVES, "drive"),
        "level": N("run", -6.0, "Generator level (equivalent sine)", -120.0, CEILING_DBV, "dBV", "imd_level",
                   relevant=cond('mode != "Sweep" and drive == "Generator"', lambda g: g["mode"] != "Sweep" and by_gen(g))),
        "outV": N("run", 1.0, "DUT output voltage (equivalent sine)", 1e-4, 100.0, "V", "drive",
                  relevant=cond('mode != "Sweep" and drive == "Output volts"', lambda g: g["mode"] != "Sweep" and by_v(g))),
        "outW": N("run", 1.0, "DUT output power (equivalent sine)", 1e-5, 1000.0, "W", "drive",
                  relevant=cond('mode != "Sweep" and drive == "Output watts"', lambda g: g["mode"] != "Sweep" and by_w(g))),
        "from": N("run", -40.0, "Start generator level", -120.0, CEILING_DBV, "dBV", "imd_level",
                  relevant=cond('mode == "Sweep" and drive == "Generator"', lambda g: g["mode"] == "Sweep" and by_gen(g))),
        "to": N("run", 0.0, "Stop generator level", -120.0, CEILING_DBV, "dBV", "imd_level",
                relevant=cond('mode == "Sweep" and drive == "Generator"', lambda g: g["mode"] == "Sweep" and by_gen(g))),
        "fromV": N("run", 0.01, "Start DUT output level", 1e-4, 100.0, "V", "drive", relevant=cond('mode == "Sweep" and drive == "Output volts"', lambda g: g["mode"] == "Sweep" and by_v(g))),
        "toV": N("run", 1.0, "Stop DUT output level", 1e-4, 100.0, "V", "drive", relevant=cond('mode == "Sweep" and drive == "Output volts"', lambda g: g["mode"] == "Sweep" and by_v(g))),
        "fromW": N("run", 0.01, "Start DUT output level", 1e-5, 1000.0, "W", "drive", relevant=cond('mode == "Sweep" and drive == "Output watts"', lambda g: g["mode"] == "Sweep" and by_w(g))),
        "toW": N("run", 10.0, "Stop DUT output level", 1e-5, 1000.0, "W", "drive", relevant=cond('mode == "Sweep" and drive == "Output watts"', lambda g: g["mode"] == "Sweep" and by_w(g))),
        "step": N("run", 2.0, "Step size", 0.1, 20.0, "dB", "st_step", relevant=cond('mode == "Sweep"', lambda g: g["mode"] == "Sweep")),
        "stopAt": E("run", "Off", "IMD stop threshold", ("Off", 1, 3, 10), "st_stop", "%", relevant=cond('mode == "Sweep"', lambda g: g["mode"] == "Sweep")),
        "floor": E("run", "On", "Noise-floor trace", ("On", "Off"), "imd_mode", relevant=cond('mode == "Sweep"', lambda g: g["mode"] == "Sweep")),
        "range": E("run", "Auto", "Analyzer input range (dBV)", ("Auto",) + RANGES, "range", "dBV"),
        "fft": E("run", 65536, "FFT size", (32768, 65536, 131072, 262144), "fft"),
        "dist": E("view", "dB", "Distortion unit", ("dB", "%"), "st_dist", relevant=cond('mode != "Single"', lambda g: g["mode"] != "Single")),
        "view": E("view", "Spectrum", "Graph", ("Spectrum", "Distortion against frequency"), "plot_mtdist",
                  relevant=cond('std == "Multitone" and mode == "Single"', lambda g: g["std"] == "Multitone" and g["mode"] == "Single")),
        "mtRef": E("view", "All the tones", "Multitone TD+N reference", ("All the tones", "Each tone"), "plot_mtdist",
                   relevant=cond('std == "Multitone" and mode == "Single"', lambda g: g["std"] == "Multitone" and g["mode"] == "Single")),
    },
    "maxout": {
        "mode": E("run", "One frequency", "Measurement mode", ("One frequency", "Across frequency", "Burst"), "maxout_mode"),
        "freq": N("run", 1000.0, "Generator frequency", 10.0, 96000.0, "Hz", "st_freq", relevant=cond('mode != "Across frequency"', lambda g: g["mode"] != "Across frequency")),
        "start": N("run", 20.0, "Start frequency", 1.0, 96000.0, "Hz", "fr_range", relevant=cond('mode == "Across frequency"', lambda g: g["mode"] == "Across frequency")),
        "stop": N("run", 20000.0, "Stop frequency", 10.0, 96000.0, "Hz", "fr_range", relevant=cond('mode == "Across frequency"', lambda g: g["mode"] == "Across frequency")),
        "pts": E("run", "ISO", "Sweep points", ("ISO3", "ISO", "1", "3", "6"), "points", relevant=cond('mode == "Across frequency"', lambda g: g["mode"] == "Across frequency")),
        "metric": E("run", "THD+N", "Target metric", ("THD+N", "THD"), "maxout_target"),
        "target": E("run", 1, "Target distortion", (0.1, 0.3, 0.5, 1, 2, 3, 5, 10), "maxout_target", "%"),
        "startLevel": N("run", -30.0, "Start generator level", -80.0, CEILING_DBV, "dBV", "maxout_levels"),
        "top": N("run", CEILING_DBV, "Stop generator level", -80.0, CEILING_MAX_DBV, "dBV", "maxout_levels"),
        "range": E("run", "Auto", "Analyzer input range (dBV)", ("Auto",) + RANGES, "range", "dBV"),
        "fft": E("run", 16384, "FFT size", FFT_STEP, "fft"),
        "win": E("analysis", "Hann", "Window", WINDOWS, "win"),
        "band": E("analysis", "20-20k", "Measurement bandwidth", BANDS, "band"),
        "lo": N("analysis", 20.0, "High-pass", 5.0, 96000.0, "Hz", "band", relevant=custom),
        "hi": N("analysis", 20000.0, "Low-pass", 10.0, 96000.0, "Hz", "band", relevant=custom),
        "weight": E("analysis", "None", "Weighting", WEIGHTS, "weight"),
        "weightUser": E("analysis", "Off", "Additional user weighting", ("Off", "On"), "weight"),
        "hold": E("run", 0, "Dwell time", (0, 1, 2, 5, 10, 30, 60), "maxout", "s"),
        "confirm": E("run", "Off", "Confirmation measurement", ("Off", "On"), "maxout"),
        "view": E("view", "Search", "Graph", ("Search", "Burst waveform"), "maxout_view"),
    },
    "cmrr": {
        "start": N("run", 20.0, "Start frequency", 1.0, 96000.0, "Hz", "fr_range"),
        "stop": N("run", 20000.0, "Stop frequency", 10.0, 96000.0, "Hz", "fr_range"),
        "pts": E("run", "ISO", "Sweep points", ("ISO3", "ISO", "1", "3", "6"), "points"),
        "level": N("run", -10.0, "Generator level", -120.0, CEILING_DBV, "dBV", "gen_level"),
        "range": E("run", "Auto", "Analyzer input range (dBV)", ("Auto",) + RANGES, "range", "dBV"),
        "dwell": E("run", 0.0, "Dwell time", (0.0, 0.1, 0.5, 1.0, 2.0), "dwell", "s"),
        "fft": E("run", 32768, "FFT size", FFT_STEP, "fft"),
        "method": E("run", "Balanced source", "Method", ("Balanced source", "IEC 60268-3, 10 Ω imbalance"), "cmrr"),
    },
    # wow and flutter (app/flutter.py): a test record's or tape's steady tone, its frequency's wandering read as speed
    "wf": {
        "source": E("run", "Outside source", "Signal source", ("Outside source", "The analyzer"), "wf_source"),
        "carrier": E("run", 3150, "Carrier frequency", (3150, 3000), "wf", "Hz"),
        "duration": N("run", 30.0, "Acquisition length", 7.0, 120.0, "s", "wf"),      # AMH's 30 s run; at least 7 s, so 5 s are counted (AES6: 5 s or more)
        "level": N("run", -10.0, "Generator level", -60.0, CEILING_DBV, "dBV", "gen_level", relevant=cond('source == "The analyzer"', lambda g: g["source"] == "The analyzer")),
        "rate": E("run", 4.0, "Test flutter rate", (0.5, 1.0, 2.0, 4.0, 10.0, 20.0), "wf_source", "Hz", relevant=cond('source == "The analyzer"', lambda g: g["source"] == "The analyzer")),
        "depth": N("run", 0.0, "Test flutter depth (peak)", 0.0, 5.0, "%", "wf_source", relevant=cond('source == "The analyzer"', lambda g: g["source"] == "The analyzer")),
        "range": E("run", "Auto", "Analyzer input range (dBV)", ("Auto",) + RANGES, "range", "dBV"),
        "standard": E("analysis", "IEC/DIN", "Weighting standard", ("IEC/DIN", "NAB", "JIS", "Unweighted"), "wf_standard"),
        "peak": E("analysis", "2σ (95th percentile)", "Peak detector", ("2σ (95th percentile)", "2 × standard deviation", "Highest peak", "Quasi-peak meter (IEC 60386 Method 2)"), "wf_standard"),
        "split": E("analysis", "Flutter to 200 Hz (IEC, AMH)", "Wow and flutter split", ("Flutter to 200 Hz (IEC, AMH)", "Flutter to 100 Hz (AES6)"), "wf_standard"),
        "view": E("view", "Deviation", "Graph", ("Deviation", "Spectrum"), "wf_view"),
    },
    "pop": {
        "duration": N("run", 10.0, "Acquisition length", 2.0, 120.0, "s", "pop"),
        "range": E("run", 42, "Analyzer input range (dBV)", RANGES, "range", "dBV"),
        "view": E("view", "The pop", "Graph", ("The pop", "Whole recording"), "pop_view"),
    },
    "trend": {
        "signal": E("run", "Tone", "Generator signal", ("Tone", "Listen"), "trend"),
        "freq": N("run", 1000.0, "Generator frequency", 10.0, 96000.0, "Hz", "st_freq", relevant=cond('signal == "Tone"', lambda g: g["signal"] == "Tone")),
        "level": N("run", -10.0, "Generator level", -120.0, CEILING_DBV, "dBV", "gen_level", relevant=cond('signal == "Tone"', lambda g: g["signal"] == "Tone")),
        "by": E("run", "Time", "Trigger mode", ("Time", "By hand"), "trend_hand"),
        "what": T("", "Sweep variable", "trend_hand", "run", cond('by == "By hand"', lambda g: g["by"] == "By hand")),
        "duration": N("run", 60.0, "Measurement duration", 2.0, 86400.0, "s", "trend_time", relevant=cond('by == "Time"', lambda g: g["by"] == "Time")),
        "every": E("run", 0, "Logging interval", (0, 1, 2, 5, 10, 30, 60), "trend_time", "s", relevant=cond('by == "Time"', lambda g: g["by"] == "Time")),
        "range": E("run", "Auto", "Analyzer input range (dBV)", ("Auto",) + RANGES, "range", "dBV"),
        "fft": E("run", 32768, "FFT size", FFT_STEP, "fft"),
        "win": E("run", "Hann", "Window", WINDOWS, "win"),
        "band": E("run", "20-20k", "Measurement bandwidth", BANDS, "band"),
        "lo": N("run", 20.0, "High-pass", 5.0, 96000.0, "Hz", "band", relevant=custom),
        "hi": N("run", 20000.0, "Low-pass", 10.0, 96000.0, "Hz", "band", relevant=custom),
        "weight": E("run", "None", "Weighting", WEIGHTS, "weight"),
        "weightUser": E("run", "Off", "Additional user weighting", ("Off", "On"), "weight"),
        "show": E("view", "Level", "Graph", ("Level", "THD+N", "THD", "Frequency", "DC", "Balance"), "trend_show"),
    },
    "limits": {
        "on": B("view", False, "Limit check", "limits"),     # off until asked for: the figures below are analyzer-class, and most devices fail them
        "thd": N("view", -100.0, "THD+N limit", -200.0, 0.0, "dB", "limits"),
        "fr": N("view", 0.1, "Response tolerance (±)", 0.001, 20.0, "dB", "limits"),
        "noise": N("view", -110.0, "Noise limit", -200.0, 200.0, "dBV", "limits"),      # or, with noise.grade S/N, the S/N at least (dB)
        "tvf": N("view", -100.0, "Frequency sweep THD+N limit", -200.0, 0.0, "dB", "limits"),
        "tvl": N("view", -85.0, "Level sweep THD+N limit", -200.0, 0.0, "dB", "limits"),
        "wave": N("view", 10.0, "Overshoot limit", 0.0, 100.0, "%", "limits"),
        "imd": N("view", -50.0, "IMD limit", -200.0, 0.0, "dB", "limits"),
        "xtalk": N("view", -60.0, "Crosstalk limit", -200.0, 0.0, "dB", "limits"),
        "pop": N("view", 1.0, "Transient peak limit", 0.0001, 200.0, "V", "limits"),
        "wf": N("view", 0.1, "Wow & flutter limit", 0.0001, 10.0, "%", "limits"),
    },
}

# The signal generator page: its own signal settings, and Level & distortion's analysis and display settings under the
# same names (the analysis is that page's, listening).
_GEN_SHARED = ("range", "fft", "avg", "avgType", "band", "lo", "hi", "weight", "weightUser", "win", "fund", "fundHz", "harm", "hFrom",
               "hTo", "thdUnit", "units", "dbrRef", "dbrVal", "extGain", "markers", "peak", "view", "fscale", "rta", "rtaBase", "scopeMs", "trig", "trigV", "trigCh", "panes",
               "sgFrame", "sgColours", "sgRange", "sgTop", "sgTopLevel", "sgAxes")
GEN_SIGNALS = ("Sine", "Square", "Triangle", "Sawtooth", "Two tones", "White noise", "Pink noise", "Burst", "AM", "FM", "File")
_gs = lambda *kinds: cond("signal in " + repr(kinds), lambda g: g["signal"] in kinds)       # noqa: E731
SCHEMA["gen"] = {
    "signal": E("run", "Sine", "Waveform", GEN_SIGNALS, "sig_gen"),
    "freq": N("run", 1000.0, "Generator frequency", 1.0, 96000.0, "Hz", "sig_gen", relevant=cond('signal not in ("White noise", "Pink noise", "File")',
                                                                                         lambda g: g["signal"] not in ("White noise", "Pink noise", "File"))),
    "level": N("run", -10.0, "Generator level (equivalent sine)", -120.0, CEILING_DBV, "dBV", "sig_gen_level"),
    "f2": N("run", 7000.0, "Second tone frequency", 1.0, 96000.0, "Hz", "sig_gen", relevant=_gs("Two tones")),
    "ratio": N("run", 1.0, "Amplitude ratio", 0.01, 100.0, ":1", "sig_gen", relevant=_gs("Two tones")),
    "on": N("run", 10.0, "Burst length", 1.0, 100000.0, "", "sig_gen", relevant=_gs("Burst")),
    "period": N("run", 1000.0, "Burst period", 2.0, 1000000.0, "cycles", "sig_gen", relevant=_gs("Burst")),     # 10 in 1000 at 1 kHz: 990 ms of quiet tone, long enough for most releases (E1)
    "down": E("run", "Silent", "Interburst attenuation", ("Silent", 10, 20, 35, 40), "sig_gen", "dB", relevant=_gs("Burst")),
    # how the burst's attack and release are read (recovery.py RULES)
    "timing": E("analysis", "Within 1 dB", "Attack and release timing criterion", ("Within 1 dB", "ANSI S3.22", "Time constant"), "dynamics",
                relevant=cond('signal == "Burst" and down != "Silent"', lambda g: g["signal"] == "Burst" and g.get("down") != "Silent")),
    "modHz": N("run", 100.0, "Modulation frequency", 0.1, 20000.0, "Hz", "sig_gen", relevant=_gs("AM", "FM")),
    "depth": N("run", 50.0, "Amplitude modulation (AM) depth", 0.0, 100.0, "%", "sig_gen", relevant=_gs("AM")),
    "deviation": N("run", 100.0, "Frequency modulation (FM) deviation", 0.0, 20000.0, "Hz", "sig_gen", relevant=_gs("FM")),
    "file": T("", "File", "sig_gen", "run", _gs("File")),
    "phaseR": N("run", 0.0, "Interchannel phase", 0.0, 360.0, "°", "sig_gen_phase"),
    "polR": E("run", "Normal", "Right channel", ("Normal", "Inverted"), "sig_gen_phase"),
    "noiseTop": E("run", "20 kHz", "Generator noise bandwidth", ("20 kHz", "The band's top", "0.45 × the rate"), "sig_gen", relevant=_gs("White noise", "Pink noise")),
    "duration": N("run", 5.0, "Generator duration", 1.0, 3600.0, "s", "sig_gen_duration"),
    **{k: SCHEMA["thd"][k] for k in _GEN_SHARED},
}
SCHEMA["gen"]["fft"] = dataclasses.replace(SCHEMA["thd"]["fft"], default=131072)      # two 1000-cycle burst periods at 1 kHz, 48 kHz
SCHEMA["gen"]["range"] = dataclasses.replace(SCHEMA["thd"]["range"], default="Auto")
SCHEMA["gen"]["fund"] = dataclasses.replace(SCHEMA["thd"]["fund"], default="Strongest peak")
SCHEMA["gen"]["view"] = dataclasses.replace(SCHEMA["thd"]["view"], choices=SCHEMA["thd"]["view"].choices + ("Recovery",))   # a burst's aftermath

# With an outside source playing the tones, what sets the analyzer's own tones doesn't matter to the run.
for _k in ("emph", "level", "drive", "outV", "outW", "regulate", "approach", "dwell", "settle", "floor", "fftMode", "nest", "start", "stop", "pts",
           "perOct", "count", "list", "spacing"):
    _f = SCHEMA["tvf"][_k]
    _was = _f.relevant
    SCHEMA["tvf"][_k] = dataclasses.replace(_f, relevant=cond(
        'source == "The analyzer"' + (" and " + _was.when if _was is not None and getattr(_was, "when", "") else ""),
        (lambda g, w=_was: g.get("source", "The analyzer") != "Outside source" and (w is None or w(g)))))

# ---- DAC measurements [design 12.2] -----------------------------------------------------------------------------------
# The `dac` group: where the signal comes from, the format played, how it is made, how it is captured and read, and what
# the person says of the DAC (labels: recorded with every result). Defaults are bound to the dac package's own constants
# where it has one, never copied. The measurements that use these are registered further down (MEASUREMENTS, TITLES
# ...). The group's layout is the program's own; each field's source is beside it.
DAC_SOURCES = ("Analyzer outputs", "Audio device", "Test files")
DAC_DIGITAL = ("Audio device", "Test files")           # the sources that play digital codes to a DAC
DAC_PLAYERS = ("This computer", "I play them")         # who plays the test files (dac.player)
DAC_CONVERSIONS = ("None", "Resampled or converted")   # what the person's player does to them (dac.conversion)
# The PCM rates of [design 4.2], 44.1 kHz to 768 kHz (dac.sink.files.PCM_RATES is the same list; a test keeps them in
# step)
DAC_RATES = (44100, 48000, 88200, 96000, 176400, 192000, 352800, 384000, 705600, 768000)
DAC_BITS = (16, 24)                                    # [design 4.2]: 24 bits at most on this route (32 a departure, printed)
DAC_CAPTURE = (_DT.CAPTURE_RATE_DEFAULT, 384000)       # [design 7.1]; 384 kHz refused unless the analyzer's 384 kHz check passed
DAC_NOTCH_Q = (1.2, 1.41, _DT.AES17_NOTCH_Q)           # [AES17 5.2.8]: Q 1.2 to 3; [design Decision 8] shows Q 3 first; 1.41 as [design 10.1]
SEED_MOST = 2147483647                                 # a seed fits a signed 32-bit word
# Three starting values the dac package holds in modules that need numpy, which this module (imported by the client)
# must not load: the same values here, and tests/test_dac_settings.py fails if either side moves without the other
DAC_LEVEL_DBFS = -1.0               # [design Decision 7]: the level shown first outside the AES17 set (dac.signals.tones.DEFAULT_LEVEL_DBFS)
DAC_WARMUP_MIN = 5.0                # [AES17 4.5; design 7.4]: 5 minutes when the maker gives none (dac.capture.WARM_UP_DEFAULT_S / 60):
                                    # the standard's figure, the hint's; not the setting's default (0.39.0: 0, not entered)
DAC_SETTLE_S = 2.0                  # the least time from a disturbance of the input to a record (dac.run.SETTLE_S)
DAC_SETTLE_MOST_S = 30.0            # ... at most (dac.run.SETTLE_MOST_S); 0 switches the wait off
DAC_READ_SHARE = 0.45               # [design 2.3, 12.8]: a capture is read to 0.45 of its rate (dac.filters.CAPTURE_USABLE_SHARE),
                                    # short of the 200 kHz the high-pass of [AES17 5.2.6] runs to [design 10.1]
DAC_INPUT_BITS_LEAST = 8            # a DAC's stated input word length [AES17 3.7]; the 8 to 32 bit range is the
                                    # program's own bound (0: not stated)
DAC_INPUT_BITS_MOST = 32
# [AES17 4.4]: emphasis at the maker's recommended position (off when none is stated); other settings only as
# supplementary results, reported beside those at the recommended one
DAC_EMPHASIS = ("Not stated", "No emphasis control", "Off, as the maker recommends", "On, as the maker recommends",
                "Off (supplementary)", "On (supplementary)")
DAC_TEMPERATURE_MOST_C = 60.0       # a room's temperature as stated, 0 to 60 °C ([AES17 4.1] asks for 23 ± 5 °C)
DAC_THREE_TONES = ("9, 10.05 and 20 kHz", "8.6, 9.725 and 19.313 kHz")     # dac.signals.THREE_TONES's keys, in its order
_pcm = cond('format == "PCM"', lambda g: g.get("format", "PCM") == "PCM")
_dsd = cond('format == "DSD"', lambda g: g.get("format") == "DSD")
_digital = cond('source in ("Audio device", "Test files")', lambda g: g.get("source") in DAC_DIGITAL)
SCHEMA["dac"] = {
    "source": E("run", "Analyzer outputs", "Signal source", DAC_SOURCES, "dac_source"),
    # the device the codes are played to: on the audio-device route, and (since 0.30.0) the device this computer plays
    # test files to itself, with sole use of it
    "device": T("", "Playback device", "dac_device", "run",
                cond('source == "Audio device" or (source == "Test files" and player == "This computer")',
                     lambda g: g.get("source") == "Audio device"
                     or (g.get("source") == "Test files" and g.get("player", DAC_PLAYERS[0]) == DAC_PLAYERS[0]))),
    # [design 4.3]: who plays the test files: this computer, to its sound output, as each part comes up (nobody asked),
    # or the person, file by file when asked (a player the computer can't drive: a streamer, a disc player)
    "player": E("run", DAC_PLAYERS[0], "Playback mode", DAC_PLAYERS, "dac_player",
                relevant=cond('source == "Test files"', lambda g: g.get("source") == "Test files")),
    # whether the person's player changes the files before the DAC (oversampling, sample-rate conversion, PCM to DSD): the
    # DAC check then reports the rate and the word length and judges neither (dac_converts, dac.pathcheck.converting)
    "conversion": E("run", DAC_CONVERSIONS[0], "Player conversion", DAC_CONVERSIONS, "dac_conversion",
                    relevant=cond('source == "Test files" and player == "I play them"',
                                  lambda g: g.get("source") == "Test files" and g.get("player", DAC_PLAYERS[0]) == DAC_PLAYERS[1])),
    "format": E("run", "PCM", "Format", ("PCM", "DSD"), "dac_format", relevant=_digital),
    "rate": E("run", 48000, "PCM sample rate", DAC_RATES, "dac_rate", "Hz", relevant=_pcm),
    "bits": E("run", 24, "Word length", DAC_BITS, "dac_bits", "bits", relevant=_pcm),
    # [AES17 3.7, 5.1.3]: the stimulus is dithered at the DAC's own input word length, which may differ from the
    # stream's (a 16-bit DAC fed 24-bit words). 0: not stated (the word length the path check found stands in)
    "inputBits": N("run", 0, "DUT input word length (0: not entered)", 0, DAC_INPUT_BITS_MOST, "bits", "dac_input_bits", relevant=_pcm),
    "dsdRate": E("run", _DT.DSD_RATES[0], "DSD rate", _DT.DSD_RATES, "dac_dsd_rate", "Hz", relevant=_dsd),   # [DoP 1.1 §2; design 4.4]
    "transport": E("run", "DoP", "DSD transport", ("DoP",), "dac_transport", relevant=_dsd),   # [DoP 1.1 §2; design 4.4]
    # [design 4.3, 5.5]: DSD file format DSF [DSF 1.01] or DSDIFF [DSDIFF 1.5]
    "dsdFile": E("run", "DSF", "DSD file format", ("DSF", "DSDIFF"), "dac_dsd_file", relevant=_dsd),
    "dither": E("run", "Triangular", "Dither", ("Triangular", "Off"), "dac_dither", relevant=_pcm),   # [AES17 3.13, 5.1.3]
    "zero": E("run", "Both", "Digital zero", ("Dither alone (AES17)", "All-zero codes", "Both"), "dac_zero", relevant=_pcm),   # [AES17 3.14, 6.4.2; design Decision 17]
    "profile": E("run", "Quiet", "DSD modulator", ("Quiet", "High level"), "dac_profile", relevant=_dsd),
    "modDither": E("run", "As profiled", "Modulator dither", ("As profiled", "Off"), "dac_profile", relevant=_dsd),
    "seed": N("run", 1, "Random seed", 0, SEED_MOST, "", "dac_seed"),
    "level": N("run", DAC_LEVEL_DBFS, "Generator level", -140.0, 0.0, "dBFS", "dac_level"),   # [design Decision 7]
    # (0.50.0) the three tones the Intermodulation set's Three-tone plays (dac.signals.THREE_TONES): R. Cordell's in-band
    # test, the analogue page's tones, or a set wholly under 0.45 of 44.1 kHz with its low products clear of the mains'
    # multiples; PCM only (the DSD set has no Three-tone)
    "threeTones": E("run", DAC_THREE_TONES[0], "Three-tone frequencies", DAC_THREE_TONES, "dac_three_tones", relevant=_pcm),
    "bandEdge": N("analysis", _DT.UPPER_BAND_EDGE_HZ, "Upper band-edge frequency", 10000.0, 96000.0, "Hz", "dac_band_edge"),     # [AES17 4.3]
    "capture": E("run", _DT.CAPTURE_RATE_DEFAULT, "Analyzer sample rate", DAC_CAPTURE, "dac_capture", "Hz"),
    "acquisitionS": N("run", _DT.ACQUISITION_S_DEFAULT, "Acquisition length", 0.25, 60.0, "s", "dac_read"),
    # the least time from a signal starting or the input range changing to a reading (dac.run.Runner._reading_record
    # on the audio-device route; on the test-file route, where this computer plays PCM files, the reading placed that
    # long into its file's signal and after the last change of range, the files longer to match:
    # app.dacsource.files_settle_s); 0: no wait. Files the person plays, and DSD test files, are as they were, so the
    # setting is not offered for them. The program's own setting
    "settleS": N("run", DAC_SETTLE_S, "Settling time", 0.0, DAC_SETTLE_MOST_S, "s", "dac_settle",
                 relevant=cond('source == "Audio device" or (source == "Test files" and format == "PCM" and '
                               'player == "This computer")',
                               lambda g: g.get("source") == "Audio device"
                               or (g.get("source") == "Test files" and g.get("format", "PCM") == "PCM"
                                   and g.get("player", DAC_PLAYERS[0]) == DAC_PLAYERS[0]))),
    "checks": E("run", "All", "Signal path checks", ("All", "Rate, level and continuity"), "dac_checks"),   # [design 6]
    "fullScaleV": N("label", 0.0, "Rated full-scale output (0: not entered)", 0.0, 100.0, "V", "dac_full_scale"),   # [design 6.2]
    "output": E("label", "Unbalanced", "DUT output configuration", ("Unbalanced", "Balanced"), "dac_output"),
    "control": E("label", "No volume control", "DUT volume control", ("No volume control", "Fixed (line) mode", "At maximum"), "dac_control"),   # [AES17 6.2.1, 6.2.6; design 9.3, Decision 12]
    "emphasis": E("label", "Not stated", "DUT de-emphasis", DAC_EMPHASIS, "dac_emphasis"),          # [AES17 4.4]
    # [0.25.0]: one field for the filter, mode and firmware the DAC shows, before it became the three below; still read
    # from files and the API, and an old project's or run's text shown as it was typed (nothing stored is rewritten)
    "shows": T("", "DUT filter, mode and firmware", "dac_shows"),
    "shownFilter": T("", "DUT filter", "dac_shows"),
    "shownMode": T("", "DUT mode", "dac_shows"),
    "shownFirmware": T("", "DUT firmware", "dac_shows"),
    "shownRate": T("", "DUT sample rate", "dac_answers"),
    "shownFormat": E("label", "Not asked", "DUT audio format", ("Not asked", "PCM", "DSD"), "dac_answers"),
    "volume": T("", "DUT volume setting", "dac_answers"),
    "supply": T("", "DUT power supply", "dac_power"),   # [AES17 4.2; design 12.2, 11.1]
    "mainsV": N("label", 0.0, "Mains voltage (0: not entered)", 0.0, 300.0, "V", "dac_power"),   # [AES17 4.2; design 12.2, 11.1]
    "computer": E("label", "Not stated", "Computer earthing", ("Earthed", "Mains, no earth pin", "On battery", "Not stated"), "dac_power"),   # [AES17 4.2; design 12.2, 11.1]
    "warmupMin": N("label", 0.0, "Warm-up time (0: not entered)", 0.0, 240.0, "min", "dac_warmup"),       # [AES17 4.5; design 7.4]
    # [AES17 4.1]: the room's temperature, as stated (nothing on the bench reads it); 0: not stated
    "temperatureC": N("label", 0.0, "Room temperature (0: not entered)", 0.0, DAC_TEMPERATURE_MOST_C, "°C", "dac_temperature"),
    "notchQ": E("analysis", _DT.AES17_NOTCH_Q, "Notch Q", DAC_NOTCH_Q, "dac_notch"),
    "gateExcessNs": N("analysis", round(_DT.GATE_EXCESS_MAX_S * 1e9, 6), "Clock wander limit", 1.0, 100000.0, "ns", "dac_gate"),   # [design 8.4]
    "gateMarginDb": N("analysis", _DT.GATE_MARGIN_DB, "Clock error margin", 0.0, 40.0, "dB", "dac_gate"),                           # [design 8.4]
    "formats": T("", "Sequence formats", "dac_formats", "run"),
    "view": E("view", "Checks", "Graph", ("Checks", "Levels", "Spectrum", "Clock"), "dac_view"),
}
# The new measurements' own groups [design 12.4] (registered as measurements further down): nmod for signal
# modulation noise and low-level noise modulation [AES17 6.4.4, 6.4.5], oob for out-of-band noise and images
# [AES17 6.4.3, 6.6.7]; lowlevel and jtest further down
SCHEMA["nmod"] = {
    "what": E("run", "Both", "Test", ("Signal modulation (6.4.4)", "Low-level noise modulation (6.4.5)", "Both"), "nmod_what"),
    "view": E("view", "Signal modulation", "Graph", ("Signal modulation", "Noise modulation"), "nmod_view"),
}
SCHEMA["oob"] = {
    "what": E("run", "Out-of-band noise", "Test", ("Out-of-band noise", "Images", "Filter response", "One high tone", "Peaks and headroom",
                                                      "Impulse and step", "Compression against frequency", "All"), "oob_what"),
    "view": E("view", "Spectrum", "Graph", ("Spectrum", "Images", "Filter", "Impulse", "Peaks"), "oob_view"),
}
# The tone on an offset [design X8]: an Offset as [AP 2700 p. 106] has it, -1.0 to +1.0 of full scale, common to both
# channels, the sum of sine and offset held within full scale; the default run steps through three offsets, one offset
# is the other choice (the three are the program's own). The low-level tone [design X6]: 1 kHz by default, or a
# frequency near it clear of the mains and USB lines [design 5.1]; the run says which it played.
LOWLEVEL_OFFSET_PLANS = ("1/2, 1/4 and 1/8 of full scale", "One offset")
LOWLEVEL_TONE_AT = ("1 kHz", "Near 1 kHz, clear of mains and USB lines")
# A DC offset as a fraction of the full-scale peak code [AP 2700 p. 106], not AES17's "FS", which is an RMS level only
# [AES17 3.12.2, note 2]; dac.levels.FRACTION_OF_PEAK is the same quantity on a graph's axis
LOWLEVEL_OFFSET_UNIT = "of full scale"
_offsets = cond('what in ("Tone on an offset", "All")', lambda g: g.get("what") in ("Tone on an offset", "All"))
_one_offset = cond(_offsets.when + ' and offsetPlan == "One offset"', lambda g: _offsets(g) and g.get("offsetPlan") == "One offset")
_low_tone = cond('what in ("Low-level tone", "All")', lambda g: g.get("what") in ("Low-level tone", "All"))
# Low-level waveforms, the tone on an offset, idle tones and truncation inside the DAC [design 12.4, X6, X8, X27]
SCHEMA["lowlevel"] = {
    "what": E("run", "Low-level tone", "Test", ("Low-level tone", "Staircase", "Tone on an offset", "Idle tones", "Truncation", "All"), "lowlevel_what"),
    "offsetPlan": E("run", LOWLEVEL_OFFSET_PLANS[0], "DC offset mode", LOWLEVEL_OFFSET_PLANS, "lowlevel_offsets", relevant=_offsets),
    "offset": N("run", 0.5, "DC offset", -1.0, 1.0, LOWLEVEL_OFFSET_UNIT, "lowlevel_offsets", relevant=_one_offset),
    "toneAt": E("run", LOWLEVEL_TONE_AT[0], "Low-level tone frequency", LOWLEVEL_TONE_AT, "lowlevel_tone_at", relevant=_low_tone),
    "view": E("view", "Waveform", "Graph", ("Waveform", "Staircase", "Offsets", "Autocorrelation", "Spectrum"), "lowlevel_view"),
}
# The J-test and sidebands read as jitter [design 12.4, X14, X15]
SCHEMA["jtest"] = {
    "bits": E("run", 24, "Word length", (24, 16), "jtest_bits", "bits"),
    "view": E("view", "Spectrum", "Graph", ("Spectrum", "Sidebands", "Skirt"), "jtest_view"),
}
DAC_ONLY = ("dac", "nmod", "oob", "lowlevel", "jtest")                       # measurements only a DAC plays [design 12.4]
DAC_CAPABLE = ("thd", "noise", "tvf", "tvl", "xtalk", "imd", "trend")        # existing ones that take a digital source too [design 12.4]
SETUP_PRIVATE = (("dac", "device"),)        # belongs to this computer: kept in the project, left out of an exported setup [design 12.2]


def dac_digital(s: dict) -> bool:
    """Whether the settings `s` (all groups) play digital codes to a DAC: the dac group's source is an audio device or
    test files, not the analyzer's outputs."""
    return isinstance(s, dict) and isinstance(s.get("dac"), dict) and s["dac"].get("source") in DAC_DIGITAL


def dac_converts(s: dict) -> bool:
    """Whether the settings `s` (all groups) state that the person's own player converts the test files before the DAC
    (dac.conversion): the one rule, dac.pathcheck.converting, for the hookup, the DAC check's key and the checks."""
    from dac.pathcheck import converting              # here: it needs numpy, which the client does without
    return isinstance(s, dict) and converting(s.get("dac"))


# DSD rates by name: DSD64, 128 and 256 of the 44.1 kHz family (64 times 44.1 kHz is the 2.8224 MHz of [DoP 1.1 §2]);
# "-48k" names the 48 kHz family (3.072 MHz and up) [design 4.4]. The names are common usage, not any standard's.
_DSD_NAMES = {f"dsd{m}{fam}": r for m, base in ((64, 1), (128, 2), (256, 4))
              for fam, r in (("", 2822400 * base), ("-48k", 3072000 * base))}
_PCM_ENTRY = re.compile(r"(\d+(?:\.\d+)?)(k|khz|hz)?/(\d+)(?:-?bits?)?")


def dac_formats(text: str) -> List[dict]:
    """The formats a recipe repeats over, typed as a list (commas or semicolons between them): a rate and word length
    ("44.1k/16", "48k/24", "96000/24") or a DSD rate ("DSD64", "DSD128", "DSD256"; "DSD64-48k" for the 48 kHz family,
    or the rate itself, "DSD 3.072 MHz"). Each becomes {"fmt": "pcm", "rate", "bits"} or {"fmt": "dsd", "dsdRate"}, in
    the order typed, a repeat left out. Empty text is an empty list (the one format of the dac group). Raises ValueError
    naming the first entry that isn't one. A recipe's repeat over formats is [design 12.5]; the entry syntax is the
    program's own."""
    out: List[dict] = []
    for raw in re.split(r"[,;\n]+", str(text or "")):
        entry = raw.strip()
        if not entry:
            continue
        tok = re.sub(r"\s+", "", entry.lower()).replace("−", "-")
        got = None
        if tok.startswith("dsd"):
            rate = _DSD_NAMES.get(tok)
            m = re.fullmatch(r"dsd(\d+(?:\.\d+)?)(mhz|m)", tok)
            if rate is None and m:
                rate = int(round(float(m.group(1)) * 1e6))
            if rate not in _DT.DSD_RATES:
                raise ValueError(f"{entry!r} isn't a DSD rate: DSD64, DSD128 or DSD256 (DSD64-48k and so on for the 48 kHz family)")
            got = {"fmt": "dsd", "dsdRate": int(rate)}
        else:
            m = _PCM_ENTRY.fullmatch(tok)
            if not m:
                if re.fullmatch(r"\d+(?:\.\d+)?(k|khz|hz)?", tok):
                    raise ValueError(f"{entry!r}: give its word length too, as {entry}/24")
                raise ValueError(f"{entry!r} isn't a format: a rate and word length (48k/24) or a DSD rate (DSD64)")
            rate = int(round(float(m.group(1)) * (1000.0 if m.group(2) in ("k", "khz") else 1.0)))
            bits = int(m.group(3))
            if rate not in DAC_RATES:
                raise ValueError(f"{entry!r}: {rate} Hz isn't offered; the rates are "
                                 + ", ".join(f"{r / 1000:g}k" for r in DAC_RATES))
            if bits not in DAC_BITS:
                raise ValueError(f"{entry!r}: {bits} bits isn't offered; 16 or 24 (24 is the most this route carries)")
            got = {"fmt": "pcm", "rate": rate, "bits": bits}
        if got not in out:
            out.append(got)
    return out


# What a measurement's run depends on besides its own group.
SHARED_RUN_KEYS = {
    "thd": [("path", "mode"), ("path", "out"), ("path", "in"), ("path", "chan"), ("analyzer", "rate"), ("analyzer", "settle"), ("session", "load")],
    "fr": [("path", "mode"), ("path", "out"), ("path", "in"), ("path", "chan"), ("analyzer", "rate"), ("analyzer", "settle"), ("session", "load")],
    "tvf": [("path", "mode"), ("path", "out"), ("path", "in"), ("path", "chan"), ("analyzer", "rate"), ("analyzer", "settle"), ("session", "load")],
    "tvl": [("path", "mode"), ("path", "out"), ("path", "in"), ("path", "chan"), ("analyzer", "rate"), ("analyzer", "settle"), ("session", "load")],
    "noise": [("path", "mode"), ("path", "in"), ("analyzer", "rate"), ("analyzer", "settle")],
    "zout": [("path", "mode"), ("path", "out"), ("path", "in"), ("path", "chan"), ("analyzer", "rate"), ("analyzer", "settle"), ("session", "load")],
    "wave": [("path", "mode"), ("path", "out"), ("path", "in"), ("path", "chan"), ("analyzer", "rate"), ("analyzer", "settle")],
    "imd": [("path", "mode"), ("path", "out"), ("path", "in"), ("path", "chan"), ("analyzer", "rate"), ("analyzer", "settle"), ("session", "load")],
    "xtalk": [("path", "mode"), ("path", "out"), ("path", "in"), ("analyzer", "rate"), ("analyzer", "settle"), ("session", "load")],
    "imp": [("path", "mode"), ("path", "out"), ("path", "in"), ("analyzer", "rate"), ("analyzer", "settle"), ("session", "rs")],
    "maxout": [("path", "mode"), ("path", "out"), ("path", "in"), ("path", "chan"), ("analyzer", "rate"), ("analyzer", "settle"), ("session", "load")],
    "trend": [("path", "mode"), ("path", "out"), ("path", "in"), ("path", "chan"), ("analyzer", "rate"), ("analyzer", "settle")],
    "cmrr": [("path", "mode"), ("path", "out"), ("path", "in"), ("path", "chan"), ("analyzer", "rate"), ("analyzer", "settle")],
    "pop": [("path", "mode"), ("path", "in"), ("analyzer", "rate"), ("session", "load")],
    "wf": [("path", "mode"), ("path", "out"), ("path", "in"), ("path", "chan"), ("analyzer", "rate")],
    "gen": [("path", "mode"), ("path", "out"), ("path", "in"), ("path", "chan"), ("analyzer", "rate"), ("analyzer", "settle")],
}


def defaults() -> dict:
    return {g: {k: f.default for k, f in fields.items()} for g, fields in SCHEMA.items()}


# Keys renamed since an earlier version: {(group, old key): new key}. A file an earlier version wrote (a project, a
# preset, a recipe file, a run's record) is read in by renamed_keys, which is the one place that knows the old names;
# the API takes the old key from a script as the new one and says so in its reply's notes. Nothing stored is rewritten.
RENAMED_KEYS: Dict[Tuple[str, str], str] = {
    ("dac", "readS"): "acquisitionS",          # 0.23.0: "Each reading lasts" became "Acquisition length"
}


# Choices a setting no longer has, by the version that took them out: a project, preset or sequence kept before holds
# one, and it reads as the setting's default (a view the program no longer draws opens on the page's first). A
# program that sends one is refused as for any value not on the list (400).
RETIRED_CHOICES: Dict[Tuple[str, str], Tuple[Any, ...]] = {
    # 0.32.0: the Waterfall (CSD) view, the owner's decision of 15 December 2026, and Burst decay with it (the same picture
    # counted in cycles)
    ("fr", "view"): ("Waterfall", "Burst decay"),
}


# Settings an earlier version had and this one doesn't, by the version that took them out: kept in a project, preset,
# setup or sequence, they are not read (a sequence's step runs without them; a preset or setup lists them as not applied).
RETIRED_KEYS: Dict[Tuple[str, str], str] = {
    ("fr", "csdSpan"): "0.32.0", ("fr", "csdWin"): "0.32.0", ("fr", "csdSlices"): "0.32.0",     # the Waterfall's
    ("fr", "burstPeriods"): "0.32.0",                                                           # Burst decay's
    # 0.33.0: the Impulse gate of Frequency response, the owner's decision of 15 December 2026 (not a tool for acoustics)
    ("fr", "gate"): "0.33.0", ("fr", "gateMs"): "0.33.0",
    # 0.33.0: a loudspeaker driver's parameters (Thiele-Small) on the Impedance page, typed in these three, the same decision
    ("imp", "re"): "0.33.0", ("imp", "sd"): "0.33.0", ("imp", "mass"): "0.33.0",
}


# Readings-table rows a version took out, by measurement, with the version: a run's readings no longer have them, a rule
# kept on one finds no row, and a kept grade's rule on one is read "not read" (limits.verdict_now).
RETIRED_ROWS: Dict[str, Tuple[str, Tuple[str, ...]]] = {
    # 0.33.0: a loudspeaker driver's parameters on the Impedance page, the owner's decision of 15 December 2026
    "imp": ("0.33.0", ("Driver: Re", "Driver: fs", "Driver: Zmax", "Driver: r0", "Driver: f1", "Driver: f2", "Driver: Qms",
                       "Driver: Qes", "Driver: Qts", "Driver: Mms", "Driver: Cms", "Driver: Vas", "Driver: Mms, Cms and Vas")),
}


def retired_choice(group: str, key: str, value: Any) -> bool:
    """Whether value is a choice group.key had in an earlier version and no longer has (RETIRED_CHOICES)."""
    return value in RETIRED_CHOICES.get((group, key), ())


# Defaults that depend on other settings of the same group: {(group, key): (({key: value, ...}, default), ...)}, the first whose
# values the group has; elsewhere it is the schema's. A step of a sequence that doesn't state such a setting runs with this one
# (recipes.set_up), the sequence editor names it and Reset puts it back (GET /schema gives the table).
# - tvf.win: an outside source's tones fall between the FFT's bins, so read through the window as it is they need one whose
#   skirts fall far enough (validate_patch swaps the window by the same rule);
# - tvl.list: the levels of a list of one's own are in the unit that the level is set by. The schema's are dBV at the device;
#   at the output they are volts or watts, over the span of the even steps' defaults (tvl.fromV to toV, fromW to toW).
DEFAULT_WHEN: Dict[Tuple[str, str], Tuple[Tuple[Dict[str, Any], Any], ...]] = {
    ("tvf", "win"): (({"source": "Outside source", "fit": "Window"}, "Kaiser 14"),),
    ("tvl", "list"): (({"plan": "Custom", "drive": "Output volts"}, "0.01, 0.03, 0.1, 0.3, 1"),
                      ({"plan": "Custom", "drive": "Output watts"}, "0.01, 0.03, 0.1, 0.3, 1, 3, 10")),
}


def default_in(group: str, key: str, g: Any) -> Any:
    """The default of a setting where the rest of its group is `g` (DEFAULT_WHEN; a key that `g` leaves out is at its default)."""
    for when, value in DEFAULT_WHEN.get((group, key), ()):
        if all((g.get(k, SCHEMA[group][k].default) if isinstance(g, dict) else SCHEMA[group][k].default) == v for k, v in when.items()):
            return value
    return SCHEMA[group][key].default


def shown_only(group: str, key: str) -> bool:
    """Whether group.key changes only what is shown: a view setting that no analysis, check or verdict reads (not a
    limit, nor the frequency scale, whose spectrum columns the analysis makes). The one rule for what live mode need not
    analyse again and what an older record's analysis need not say it assumed."""
    f = (SCHEMA.get(group) or {}).get(key)
    return f is not None and f.kind == "view" and group != "limits" and key != "fscale"


def retired_words(group: str, key: str, value: Any) -> str:
    """How a choice taken out is listed where a kept preset or setup names it: not applied."""
    return f"{group}.{key}: {value!r} was taken out of the program; not applied"


def without_retired(s: Any) -> Any:
    """Settings groups as an earlier version kept them, less what this version took out: a retired key, and a key
    holding a retired choice (it then stands at its default). Anything not a dict of groups is given back as it is."""
    if not isinstance(s, dict):
        return s
    return {g: ({k: v for k, v in kv.items() if (g, k) not in RETIRED_KEYS and not retired_choice(g, k, v)} if isinstance(kv, dict) else kv)
            for g, kv in s.items()}


def older_multitone(g: Any, grp: Any) -> Any:
    """A group of settings as kept before Multitone spacing (imd.mtSpacing, 0.49.0) existed, holding a multitone (its
    type in any case, or its tones per octave) but no spacing and no number of tones: it meant Tones per octave, the only spacing there was, so it is given
    that spacing, not left to inherit a typed number of tones in force (a preset, a template, a sequence step)."""
    if (g == "imd" and isinstance(grp, dict) and "mtSpacing" not in grp and "mtCount" not in grp
            and (str(grp.get("std")).strip().lower() == "multitone" or "mtDensity" in grp)):
        return dict(grp, mtSpacing="Tones per octave")
    return grp


def renamed_keys(s: Any, notes: Optional[List[str]] = None) -> Any:
    """`s` ({group: {key: value}}) with every key renamed since an earlier version under its new name (the new key wins
    where both are given); `s` itself where it holds none. Each rename made is said in `notes` when one is given."""
    if not isinstance(s, dict):
        return s
    out = None
    for (g, old), new in RENAMED_KEYS.items():
        grp = s.get(g)
        if isinstance(grp, dict) and old in grp:
            if out is None:
                out = dict(s)
            grp = dict(grp)
            v = grp.pop(old)
            both = new in grp
            grp.setdefault(new, v)
            out[g] = grp
            if notes is not None:
                notes.append(f"{g}.{old} is the old name of {g}.{new} (since 0.23.0): " + (
                    f"both were given, so {g}.{new} was used and {g}.{old} was not." if both else f"taken as {g}.{new}."))
    return s if out is None else out


def renamed_key(group: str, key: str) -> str:
    """A key as today's schema names it: its new name where it was renamed since an earlier version."""
    return RENAMED_KEYS.get((group, key), key)


def renamed_group(group: str, kv: Any) -> Any:
    """One group's {key: value} (a preset's settings) under today's keys, as renamed_keys does for all groups."""
    return renamed_keys({group: kv}).get(group, kv) if isinstance(kv, dict) else kv


# A recipe level is the device's OUTPUT level (what comes out of it, into its load) or its INPUT level (what the generator
# plays into it): which side a step's setting is on, for the settings a recipe level can be bound to. A level bound to a
# setting of the other side is refused (recipes.check), and the creator offers Use the recipe's level only beside a
# setting of the level's side.
LEVEL_SIDE: Dict[Tuple[str, str], str] = {}
for _g in ("thd", "fr", "tvf", "xtalk", "zout", "imd", "cmrr", "wf", "trend", "gen", "imp"):
    LEVEL_SIDE[(_g, "level")] = "input"
for _g in ("thd", "fr", "tvf", "xtalk", "zout", "imd"):
    LEVEL_SIDE[(_g, "outV")] = LEVEL_SIDE[(_g, "outW")] = "output"
for _g in ("tvl", "imd"):
    LEVEL_SIDE[(_g, "from")] = LEVEL_SIDE[(_g, "to")] = "input"
    for _k in ("fromV", "toV", "fromW", "toW"):
        LEVEL_SIDE[(_g, _k)] = "output"
LEVEL_SIDE[("maxout", "startLevel")] = LEVEL_SIDE[("maxout", "top")] = "input"
LEVEL_SIDE[("wave", "vpp")] = "input"
LEVEL_SIDE[("wave", "outVpp")] = "output"
LEVEL_SIDE[("noise", "snrRef")] = "output"           # the S/N is against the device's output level


# Every setting that is a level, a power, a voltage or a gain played or reached at the device: its generator level or the
# level at its output (LEVEL_SIDE, less the S/N's reference, which plays nothing), the tones' levels against each other, a
# DAC's digital level and offset, a test file's level, the Generator level limit, the attenuation entered, which the
# generator plays that much louder for, the ratio of two tones, a burst's attenuation, a modulation's depth, and the lists
# of levels a sweep plays. One that nobody gave, and that gives way to one that was given, is never louder than it was and
# louder than its default (settled); in a new project the two are the same.
PLAYED_LEVELS = (set(LEVEL_SIDE) - {("noise", "snrRef")}) | {
    ("imd", "tl2"), ("imd", "tl3"), ("dac", "level"), ("tvf", "fileLevel"), ("session", "ceiling"), ("path", "pad"),
    ("imd", "ratio"), ("gen", "ratio"), ("gen", "down"), ("gen", "depth"), ("lowlevel", "offset"), ("tvf", "nest"), ("tvl", "list")}


def played(group: str, key: str, value: Any) -> float:
    """How loud one of PLAYED_LEVELS is at a value, in the setting's own unit, to be compared with another value of it: an offset by its
    size, a burst's attenuation the other way round, a list by its largest entry (an empty one plays nothing)."""
    if SCHEMA[group][key].type == "text":
        return max(parse_list(value, *LISTS[(group, key)]), default=-math.inf)
    if (group, key) == ("gen", "down"):
        return -math.inf if value == "Silent" else -float(value)
    return abs(value) if (group, key) == ("lowlevel", "offset") else value


def level_side(group: str, key: str) -> Optional[str]:
    """"output" or "input" for a setting a recipe level can be bound to; None for one it can't."""
    return LEVEL_SIDE.get((group, key))


def schema_public() -> dict:
    return {g: {k: f.public() for k, f in fields.items()} for g, fields in SCHEMA.items()}


WHOLE = ("hFrom", "hTo", "seed", "inputBits")         # numbers that count (a harmonic's number, a seed, bits): whole, never cut short


def _coerce(group: str, key: str, f: Field, value):
    if f.type == "text":
        if value is None:
            value = ""
        if not isinstance(value, str):
            raise SettingsError(group, key, "expected text")
        if len(value) > (4000 if (group, key) in LISTS else 500):
            raise SettingsError(group, key, "too long")
        if (group, key) in LISTS:
            try:
                parse_list(value, *LISTS[(group, key)])
            except ValueError as e:
                raise SettingsError(group, key, str(e)) from None
        if (group, key) == ("dac", "formats"):
            try:
                dac_formats(value)
            except ValueError as e:
                raise SettingsError(group, key, str(e)) from None
        return value
    if f.type == "bool":
        if isinstance(value, bool):
            return value
        if value in ("true", "on", 1, "1"):
            return True
        if value in ("false", "off", 0, "0"):
            return False
        raise SettingsError(group, key, "expected true or false")
    if f.type == "number":
        if isinstance(value, bool):                    # true and false are not numbers (bool is an int to Python)
            raise SettingsError(group, key, f"expected a number{(' in ' + f.unit) if f.unit else ''}, not {str(value).lower()}")
        try:
            v = float(str(value).replace("−", "-")) if not isinstance(value, (int, float)) else float(value)
        except (TypeError, ValueError):
            raise SettingsError(group, key, f"expected a number{(' in ' + f.unit) if f.unit else ''}") from None
        if not math.isfinite(v):
            raise SettingsError(group, key, "expected a finite number")
        if key in WHOLE and not v.is_integer():
            raise SettingsError(group, key, "expected a whole number")
        if f.lo is not None and v < f.lo:
            raise SettingsError(group, key, f"at least {f.lo:g}{(' ' + f.unit) if f.unit else ''}")
        if f.hi is not None and v > f.hi and key in WHOLE:
            raise SettingsError(group, key, f"at most {int(f.hi)} (the maximum)")     # whole numbers in full (a seed's 2147483647)
        if f.hi is not None and v > f.hi:
            what = ("the ceiling at the device" if f.unit == "dBV" and f.hi == CEILING_DBV else
                    "the most the analyzer's outputs give" if f.unit == "dBV" and f.hi == CEILING_MAX_DBV else "the maximum")
            raise SettingsError(group, key, f"at most {f.hi:g}{(' ' + f.unit) if f.unit else ''} ({what})")
        if (group, key) == ("dac", "seed"):
            return int(v)                              # a seed goes to a generator, which takes a whole number, as its default is
        if (group, key) == ("dac", "inputBits"):
            if 0 < v < DAC_INPUT_BITS_LEAST:
                raise SettingsError(group, key, f"0 (not entered) or {DAC_INPUT_BITS_LEAST} to {DAC_INPUT_BITS_MOST} bits")
            return int(v)                              # a count of bits, kept whole as its default is
        return v
    # enum: accept the value itself, or its text form ("131072" for 131072, "null" for None)
    for c in f.choices:
        if value == c and type(value) is type(c) or (c is None and value is None):
            return c
    for c in f.choices:
        if str(value).strip().lower() == str(c).lower() or (c is None and str(value).lower() in ("none", "null", "off")):
            return c
        if isinstance(c, (int, float)) and not isinstance(c, bool):
            try:
                if float(str(value)) == float(c):
                    return c
            except ValueError:
                pass
    raise SettingsError(group, key, "choose one of " + ", ".join("none" if c is None else str(c) for c in f.choices))


def check_value(group: str, key: str, value):
    """One setting's value as it would be kept (its type, bounds and choices; not the rate or the other settings), or
    SettingsError saying why it doesn't fit."""
    if group not in SCHEMA or key not in SCHEMA[group]:
        raise SettingsError(group, key, "no such setting")
    return _coerce(group, key, SCHEMA[group][key], value)


REFUSED_384_HEAD = "The 384 kHz sample rate is greyed out: "


def refused_384_rest(why: Optional[str] = None) -> str:
    """The rest of refused_384_words, after REFUSED_384_HEAD: the case and the way to make it available."""
    case = (why or CAPTURE_384_WHY).rstrip(".")
    return (f"{case[:1].lower() + case[1:]}. It is offered once this analyzer's own 384 kHz check has passed in both "
            "parts (Analyzer page, 384 kHz check). The highest rate meanwhile is 192 kHz.")


def refused_384_words(why: Optional[str] = None) -> str:
    """Why 384 kHz is refused, with the case it is in (twelve words at most, as the greyed control says it) and the
    way to make it available."""
    return REFUSED_384_HEAD + refused_384_rest(why)


def validate_patch(settings: dict, patch: dict, rate: Optional[int] = None, capture_384: Optional[bool] = None,
                   why_384: Optional[str] = None, yields: bool = False) -> dict:
    """A copy of `settings` with `patch` ({group: {key: value}}) applied, every value checked; raises SettingsError.
    `yields` (a new project, Controller.new_project): what `patch` doesn't name gives way where it doesn't fit what it
    names (settled); without it, settings that don't fit together are refused.
    `capture_384`: whether 384 kHz capture may be chosen (None: not; the controller passes whether the analyzer
    connected passed its own 384 kHz check, so one rule governs analyzer.capture384 and dac.capture alike), and
    `why_384` the case it is in when not, in a few words (CAPTURE_384_WHY unless given)."""
    if not isinstance(patch, dict):
        raise SettingsError("settings", "*", "expected {group: {key: value}}")
    patch = renamed_keys(patch)                 # a key renamed since an earlier version, taken as its new name
    out = copy.deepcopy(settings)
    for group, kv in patch.items():
        if group not in SCHEMA:
            raise SettingsError(group, "*", "no such group: " + ", ".join(SCHEMA))
        if not isinstance(kv, dict):
            raise SettingsError(group, "*", "expected {key: value}")
        for key, value in kv.items():
            if key not in SCHEMA[group]:
                raise SettingsError(group, key, "no such setting in " + group)
            out[group][key] = _coerce(group, key, SCHEMA[group][key], value)
    # [design 12.8, Decision 11]: a DAC's capture may run at 384 kHz once that rate is confirmed for the analyzer
    # connected (its maker lists 384 kHz for the inputs alone [QA403 sheet, Sample Rates]): by its own 384 kHz check
    # (app.check384); until then it is refused where it is asked for, as analyzer.capture384 is. Only a patch that
    # names it: a value already held (a project saved while it was offered) is put back to 192 kHz when it is loaded
    # (Controller._no_384), and refusing it here would refuse every later change in any group
    asked_dac = patch.get("dac") if isinstance(patch.get("dac"), dict) else {}
    asked_an = patch.get("analyzer") if isinstance(patch.get("analyzer"), dict) else {}
    allowed = bool(capture_384)
    # (0.44.0) a rate below 384 kHz named without 384 kHz capture turns it Off with it, as the rate bar's choices write
    # it (that only switches off); 384 kHz itself is asked with capture On, or refused below (check_consistency)
    if "rate" in asked_an and "capture384" not in asked_an and int(out["analyzer"].get("rate") or 0) != 384000:
        out["analyzer"]["capture384"] = "Off"
    if not allowed:
        # the values as taken (coerced: "on", 384000.0), never the text as typed: the three keys that ask for 384 kHz
        for g, k, asks in (("analyzer", "capture384", out["analyzer"].get("capture384") == "On"),
                           ("analyzer", "rate", int(out["analyzer"].get("rate") or 0) == 384000),
                           ("dac", "capture", int((out.get("dac") or {}).get("capture") or 0) == 384000)):
            if k in (asked_an if g == "analyzer" else asked_dac) and asks:
                raise Refused384(g, k, refused_384_words(why_384), why_384 or CAPTURE_384_WHY)
    turned_off = isinstance(patch.get("analyzer"), dict) and "capture384" in patch["analyzer"] and "rate" not in patch["analyzer"]
    if turned_off and out["analyzer"]["capture384"] != "On" and out["analyzer"]["rate"] == 384000:
        out["analyzer"]["rate"] = 192000               # 384 kHz capture turned off while in use: back to the top rate that plays
    # the frequency sweep turned to an outside source and read through its window as it is (tvf.fit "Window"): its tones
    # fall between the FFT's bins, so a window whose skirts read them as noise is swapped for Kaiser 14 (unless the same
    # change names a window). Resampled onto bins (the default), any window reads them as the analyzer's own.
    tp = patch.get("tvf") if isinstance(patch.get("tvf"), dict) else {}
    was = settings.get("tvf", {})
    turned = (("source" in tp and was.get("source") != "Outside source") or ("fit" in tp and was.get("fit", "Resample") != "Window"))
    if (turned and "win" not in tp and out["tvf"]["source"] == "Outside source" and out["tvf"].get("fit") == "Window"
            and out["tvf"]["win"] in LEAKY_WINDOWS):
        out["tvf"]["win"] = default_in("tvf", "win", out["tvf"])
    if yields:
        return settled(out, {(g, k) for g, kv in patch.items() for k in kv})
    ccir_rms_detector(out, patch)
    check_consistency(out, rate, patch)
    return out


SETTLE_LOOKS_MOST = 500         # the most states settled looks at (a few hundredths of a second)


def settled(s: dict, given: set, rise: bool = True) -> dict:
    """`s` with every setting that doesn't fit the others put right, those of `given` ((group, key)) left as they are, by the
    smallest change that makes it fit (_gives_way): a setting over a bound goes to the highest three-figure value the bound
    allows, an end of a span to the value just inside the other end, a number among choices to the nearest that fits, any
    other choice to its default. One of PLAYED_LEVELS never goes louder than it was unless it stays at or under its
    default. A rule about figures (a frequency and the sample rate, a start and its stop) is met by the figures alone, never
    by another choice that takes the page out of the rule (Level control, a mode, a signal). Every rule is
    check_consistency's, which says what each one looks at, so a rule added there is followed here too. SettingsError
    where those given don't fit each other, or a level can't give way so.
    `rise` False (a page that gives way to a sequence's step, recipes.set_up): one of PLAYED_LEVELS never goes louder than it
    was, its default included. Two of them that no lower value puts right, a start above a stop with no room under it, both go
    to the lower one, and the rule is left to that page's own next change or run, which says it."""
    seen, looks, stuck = set(), 0, None
    low: Dict[Tuple[str, str], Any] = {}               # such a pair, at the lower one, while its defaults stand in for it here

    def loud(g: str, k: str, v: Any) -> bool:
        was = played(g, k, s[g][k]) if (g, k) in PLAYED_LEVELS else 0.0
        return (g, k) in PLAYED_LEVELS and played(g, k, v) > (max(was, played(g, k, SCHEMA[g][k].default)) if rise else was)

    def rules(x: dict) -> None:
        check_consistency(x)
        n = x["noise"]
        if n["weight"] == "CCIR-RMS" and n["detector"] != "RMS":
            raise SettingsError("noise", "detector", CCIR_RMS_WHY, (("noise", "detector"), ("noise", "weight")))

    def look(x: dict, moved: dict) -> Optional[dict]:
        nonlocal looks, stuck
        looks += 1
        try:
            rules(x)
            return x
        except SettingsError as e:
            err = e
        figures = err.bound is not None or err.room    # (a rule about figures: see above)
        for g, k in err.ties:
            if (g, k) in given or (figures and not _figure(SCHEMA[g][k])):
                continue
            for v in _gives_way(x, g, k, err):
                now = dict(moved, **{f"{g}.{k}": v})
                state = frozenset(now.items())
                if v == x[g][k] or loud(g, k, v) or state in seen or looks >= SETTLE_LOOKS_MOST:
                    continue
                seen.add(state)
                got = look(dict(x, **{g: dict(x[g], **{k: v})}), now)
                if got is not None:
                    return got
        pair = [t for t in err.room if t in PLAYED_LEVELS and t not in given and t not in low]
        if not rise and len(pair) == 2 and looks < SETTLE_LOOKS_MOST:
            g = pair[0][0]
            low.update(dict.fromkeys(pair, min(x[g][k] for _, k in pair)))
            return look(dict(x, **{g: dict(x[g], **{k: SCHEMA[g][k].default for _, k in pair})}), moved)
        stuck = stuck or err                           # (the first way that led nowhere: the rule that can't be met)
        return None

    out = look(s, {})
    if out is None:
        raise stuck
    for (g, k), v in low.items():
        out = dict(out, **{g: dict(out[g], **{k: v})})
    return out


def _figure(f: Field) -> bool:
    """Whether a setting is a number, typed or chosen from a list of numbers (a rate, an FFT size)."""
    return f.type == "number" or all(isinstance(c, (int, float)) and not isinstance(c, bool) for c in f.choices or ("",))


def _inside(f: Field, above: Optional[float], below: Optional[float], now: float) -> List[float]:
    """The values of a number nearest to `now` that lie strictly between `above` and `below` (None: that side is open): in
    round figures (a tenth of a decibel, three figures of anything else), then finer, where the gap holds no round one, and
    last the middle of the gap. The cycles of a burst are whole numbers: what is played is cut to them (app/gen.py)."""
    up = above is not None and now <= above
    if not up and (below is None or now < below):
        return []                                      # (it lies there already)
    edge, out = float(above if up else below), []
    if f in (SCHEMA["gen"]["on"], SCHEMA["gen"]["period"]):
        v = float(math.floor(edge) + (1 if up else -1))
        return [v] if f.lo <= v <= f.hi else []
    size = abs(edge) * (1.0 if up else 1.0 - 1e-9)     # (three figures of the value sought: 0.999 under 1)
    for n in range(4):
        step = (0.1 if f.unit.startswith("dB") else 10.0 ** (math.floor(math.log10(size)) - 2) if edge else 0.001) * 10.0 ** -n
        v = (math.floor(edge / step + 1e-9) + 1 if up else math.ceil(edge / step - 1e-9) - 1) * step
        v = min(max(round(v, 12) + 0.0, f.lo), f.hi)
        if (above is None or v > above) and (below is None or v < below):
            out.append(v)
    if above is not None and below is not None:
        out += [v for v in ((above + below) / 2.0,) if above < v < below]
    return out


def _gives_way(s: dict, g: str, k: str, err: SettingsError) -> List[Any]:
    """The values a setting that gives way is tried at, the best first (settled)."""
    f, now, out = SCHEMA[g][k], s[g][k], []
    if (g, k) in err.room:
        out += _inside(f, *err.room[(g, k)], now)
    elif err.bound is not None and (g, k) in PLAYED_LEVELS:
        out.append(err.bound if (g, k) == (err.group, err.key) else s[err.group][err.key])      # (two levels that may be equal)
    elif err.bound is not None and (g, k) == (err.group, err.key):
        step = 10.0 ** (math.floor(math.log10(err.bound)) - 2)
        v = math.floor(err.bound / step + 1e-9) * step
        out += [round(v, 6), round(v - step, 6)]       # (the second where the bound itself is out)
    elif f.type == "number":
        out.append(float(round(now)))                  # (a number of tones that isn't whole)
    if f.type == "number":
        out.append(f.default)
        if (g, k) not in PLAYED_LEVELS:
            out += [f.hi, f.lo]
    else:
        # 384 kHz is never put on unasked: whether it is offered is the controller's to say
        rest = [c for c in f.choices if c != 384000]
        out += sorted(rest, key=lambda c: abs(c - now)) if _figure(f) else [f.default] + rest
    return [v for v in out if v is not None]


CCIR_RMS_WHY = ("CCIR-RMS is read RMS (AES17-2020 5.2.7): for the quasi-peak meter choose the 468 weighting, for the "
                "average-responding one ARM")


def ccir_rms_detector(out: dict, patch: dict) -> Optional[str]:
    """CCIR-RMS is the ARM curve read RMS [AES17 5.2.7, 5.2.3]: a figure through another meter is not comparable and
    never shares its name. Turning the weighting to it turns the detector of `out` to RMS (unless the same change names
    one), returning the detector it replaced; a quasi-peak or average detector named with it is refused (SettingsError).
    Only where `patch` names either, so a project saved otherwise still loads and changes. None when nothing was turned.
    Shared by a change of settings and by a kept run analysed again."""
    npch = patch.get("noise") if isinstance(patch.get("noise"), dict) else {}
    g = out.get("noise") or {}
    if ("weight" in npch or "detector" in npch) and g.get("weight") == "CCIR-RMS" and g.get("detector") != "RMS":
        if "detector" in npch:
            raise SettingsError("noise", "detector", CCIR_RMS_WHY)
        was = g.get("detector")
        out["noise"]["detector"] = "RMS"
        return was
    return None


LEAKY_WINDOWS = ("Rectangle", "Bartlett", "Hamming", "Hann", "Flat top")   # their skirts read a tone between bins as noise


def _span(g: str, lo: str, hi: str, s: dict) -> Dict[Tuple[str, str], Tuple[Optional[float], Optional[float]]]:
    """SettingsError.room of a rule that wants g.lo under g.hi."""
    return {(g, hi): (s[g][lo], None), (g, lo): (None, s[g][hi])}


def _band_room(g: str, s: dict, fs: float) -> Dict[Tuple[str, str], Tuple[Optional[float], Optional[float]]]:
    """SettingsError.room of a custom band's edges: each far enough from the other for the band to hold an FFT bin, where
    the page has a rule for it (empty_band_words)."""
    lo, hi = float(s[g]["lo"]), min(float(s[g]["hi"]), fs / 2)
    step = fs / s[g]["fft"] if g in ("thd", "noise") else 0.0
    if not step:
        return _span(g, "lo", "hi", s)
    return {(g, "hi"): (math.ceil(lo / step - 1e-9) * step, None), (g, "lo"): (None, math.floor(hi / step + 1e-9) * step)}


def empty_band_words(g: dict, fs: float, n: Optional[int] = None) -> Optional[str]:
    """A Custom band that holds no FFT bin centre at the group's FFT size (or `n`, a run's own) and the rate: the words
    that refuse it (no reading can be taken from a band with nothing in it), else None."""
    if g.get("band") != "Custom" or not g.get("lo", 0) < g.get("hi", 0):
        return None
    n = int(n or g.get("fft") or 0)
    if n <= 0 or not fs:
        return None
    step = fs / n
    lo, hi = float(g["lo"]), min(float(g["hi"]), fs / 2)
    if math.ceil(lo / step - 1e-9) * step <= hi + 1e-9:
        return None
    return (f"the band {lo:g}–{float(g['hi']):g} Hz holds no FFT bin at {n} points ({step:.3g} Hz apart): "
            "widen it or choose a larger FFT")


def check_consistency(s: dict, rate: Optional[int] = None, patch: Optional[dict] = None) -> None:
    """Refuse settings that don't fit together (SettingsError). `patch`, the change being made: the limits a digital
    source sets (the PCM folding frequency, a digital sweep's stop) are checked only where it names the dac group or,
    for a stop, the sweep's own group, so a project saved before those limits still takes changes on its other pages
    (the program's own rule, as for 384 kHz capture in validate_patch). None checks every limit.

    Each refusal names every setting its rule looks at (SettingsError.ties), so that a new project, whose defaults give
    way to what it is given, can start with settings that fit together (settled)."""
    rate_ = ("analyzer", "rate")
    named = (lambda *gs: True) if patch is None else (lambda *gs: any(g in patch for g in gs))
    if s["analyzer"]["rate"] == 384000 and s["analyzer"].get("capture384") != "On":
        raise SettingsError("analyzer", "rate", "384 kHz is capture only and off until 384 kHz sample rate is turned on (analyzer.capture384)",
                            (("analyzer", "capture384"), rate_))
    d = s.get("dac")
    if isinstance(d, dict):
        # (384 kHz itself is refused where it is asked for, in validate_patch: see there)
        reach = DAC_READ_SHARE * float(d.get("capture") or _DT.CAPTURE_RATE_DEFAULT)
        if float(d.get("bandEdge") or 0.0) > reach + 1e-6:
            raise SettingsError("dac", "bandEdge", f"at most {reach / 1000:g} kHz at a capture rate of {int(d['capture']) // 1000} kHz "
                                                   "(the analyzer reads to 0.45 of its rate)",
                                (("dac", "bandEdge"), ("dac", "capture")), reach)
        # [AES17 3.2 NOTE, 3.3 NOTE 1]: the folding frequency, half the sampling rate, is the highest upper band-edge;
        # a PCM stream played to the DAC can carry nothing above it
        if dac_digital(s) and d.get("format", "PCM") == "PCM" and named("dac"):
            fold = float(d["rate"]) / 2.0
            if float(d.get("bandEdge") or 0.0) > fold + 1e-6:
                raise SettingsError("dac", "bandEdge", f"at most {fold / 1000:g} kHz at a sample rate of {2 * fold / 1000:g} kHz "
                                                       "(half the rate, the folding frequency)",
                                    (("dac", "bandEdge"), ("dac", "rate"), ("dac", "format"), ("dac", "source")), fold)
    nyq = (rate or s["analyzer"]["rate"]) / 2
    for g in ("thd", "noise", "tvf", "tvl"):
        if s[g]["band"] == "Custom" and not s[g]["lo"] < s[g]["hi"]:
            raise SettingsError(g, "hi", "the band's upper edge must be above its lower edge", ((g, "hi"), (g, "lo"), (g, "band")),
                                room=_band_room(g, s, 2 * nyq))
    for g in ("noise",):
        if s[g]["avgType"] == "Cross-correlation" and dac_digital(s):
            # (never taken and left dormant: a converter project's runs read no averaging type)
            raise SettingsError(g, "avgType", "Cross-correlation is not offered with a DAC as the signal source: its runs read "
                                              "the converter measurements' own averaging. Choose Power, or the analyzer's generator "
                                              "under Signal source", ((g, "avgType"), ("dac", "source")))
    if s["thd"]["avgType"] == "Synchronous" and s["thd"]["round"] == "Off" and s["thd"]["wave"] == "Sine":
        raise SettingsError("thd", "avgType", "Synchronous averaging needs Round to FFT bin On: a tone between bins has a different "
                                              "phase in every block, and averaging the blocks in time would cancel it",
                            (("thd", "avgType"), ("thd", "round"), ("thd", "wave")))
    if s["thd"]["wave"] == "Sine" and s["thd"]["freq"] >= nyq * 0.95:
        raise SettingsError("thd", "freq", f"below {nyq * 0.95:g} Hz at this sample rate", (("thd", "freq"), rate_, ("thd", "wave")), nyq * 0.95)
    if s["thd"]["fund"] == "Typed" and s["thd"]["fundHz"] >= nyq * 0.95:
        raise SettingsError("thd", "fundHz", f"below {nyq * 0.95:g} Hz at this sample rate", (("thd", "fundHz"), rate_, ("thd", "fund")), nyq * 0.95)
    for g in ("thd", "noise"):
        words = empty_band_words(s[g], 2 * nyq)
        if words:
            raise SettingsError(g, "lo", words, ((g, "band"), (g, "fft"), (g, "hi"), (g, "lo"), rate_), room=_band_room(g, s, 2 * nyq))
    gn = s["gen"]
    if gn["signal"] not in ("White noise", "Pink noise", "File") and gn["freq"] >= nyq * 0.9:
        raise SettingsError("gen", "freq", f"below {nyq * 0.9:g} Hz at this sample rate", (("gen", "freq"), rate_, ("gen", "signal")), nyq * 0.9)
    if gn["signal"] == "Burst" and not gn["on"] < gn["period"]:
        raise SettingsError("gen", "period", "more cycles in the period than the burst is on for",
                            (("gen", "period"), ("gen", "on"), ("gen", "signal")), room=_span("gen", "on", "period", s))
    if s["trend"]["signal"] == "Tone" and s["trend"]["freq"] >= nyq * 0.95:
        raise SettingsError("trend", "freq", f"below {nyq * 0.95:g} Hz at this sample rate", (("trend", "freq"), rate_, ("trend", "signal")),
                            nyq * 0.95)
    mo = s["maxout"]
    if mo["startLevel"] > mo["top"]:
        raise SettingsError("maxout", "startLevel", "'Start generator level' can't be above 'Stop generator level'",
                            (("maxout", "startLevel"), ("maxout", "top")), mo["top"])
    if mo["mode"] != "Across frequency" and mo["freq"] >= nyq * 0.45:
        raise SettingsError("maxout", "freq", f"below {nyq * 0.45:g} Hz at this sample rate, so its second harmonic is read",
                            (("maxout", "freq"), rate_, ("maxout", "mode")), nyq * 0.45)
    for g in ("fr", "tvf", "zout", "xtalk", "imp", "cmrr") + (("maxout",) if mo["mode"] == "Across frequency" else ()):
        if not s[g]["start"] < s[g]["stop"]:
            raise SettingsError(g, "stop", "'Stop frequency' must be above 'Start frequency'",
                                ((g, "start"), (g, "stop")) + ((("maxout", "mode"),) if g == "maxout" else ()),
                                room=_span(g, "start", "stop", s))
        if g in DAC_GROUP_READS and dac_digital(s):
            # a digital run's sweep plays at the DAC's rate, under 0.49 of it (app.dacsource._points), and is captured
            # at dac.capture, read to DAC_READ_SHARE of it [design 2.3, 12.8]: the analyzer's own rate is no part of it
            if not named("dac", g):
                continue
            top = DAC_READ_SHARE * float(d.get("capture") or _DT.CAPTURE_RATE_DEFAULT)
            if d.get("format", "PCM") == "PCM":
                top = min(top, 0.49 * float(d["rate"]))
            if s[g]["stop"] >= top:
                raise SettingsError(g, "stop", f"below {top:g} Hz at this DAC's sample rate and the analyzer sample rate",
                                    ((g, "stop"),) + tuple(("dac", k) for k in ("rate", "capture", "format", "source")), top)
            continue
        if s[g]["stop"] >= nyq * 0.98:
            raise SettingsError(g, "stop", f"below {nyq * 0.98:g} Hz at this sample rate",
                                ((g, "stop"), rate_) + ((("maxout", "mode"),) if g == "maxout" else ()), nyq * 0.98)
    t = s["tvl"]
    if by_gen(t) and not t["from"] < t["to"]:
        raise SettingsError("tvl", "to", "'Stop generator level' must be above 'Start generator level'",
                            (("tvl", "from"), ("tvl", "to"), ("tvl", "drive")), room=_span("tvl", "from", "to", s))
    if by_v(t) and not t["fromV"] < t["toV"]:
        raise SettingsError("tvl", "toV", "'Stop DUT output level' must be above 'Start DUT output level'",
                            (("tvl", "fromV"), ("tvl", "toV"), ("tvl", "drive")), room=_span("tvl", "fromV", "toV", s))
    if by_w(t) and not t["fromW"] < t["toW"]:
        raise SettingsError("tvl", "toW", "'Stop DUT output level' must be above 'Start DUT output level'",
                            (("tvl", "fromW"), ("tvl", "toW"), ("tvl", "drive")), room=_span("tvl", "fromW", "toW", s))
    m = s["imd"]
    of_std = (("imd", "mode"), ("imd", "std"))
    if m["mode"] == "Frequency":
        if m["std"] in ("Multitone", "NPR"):
            raise SettingsError("imd", "mode", "Multitone and NPR fill the band already: against frequency is for two tones", of_std)
        if m["std"] in ("DIM30", "DIM100"):
            raise SettingsError("imd", "mode", "DIM's two frequencies are fixed: at one level, or against level", of_std)
        if m["std"] == "Three-tone":
            raise SettingsError("imd", "mode", "Three tones have no rule for moving together across the band: at one level, or against level", of_std)
        if not m["fStart"] < m["fStop"]:
            raise SettingsError("imd", "fStop", "'Stop frequency' must be above 'Start frequency'",
                                (("imd", "fStart"), ("imd", "fStop"), ("imd", "mode")), room=_span("imd", "fStart", "fStop", s))
    if m["std"] == "Custom":
        if not m["f1"] < m["f2"]:
            raise SettingsError("imd", "f2", "the upper tone must be above the lower one", (("imd", "f1"), ("imd", "f2"), ("imd", "std")),
                                room=_span("imd", "f1", "f2", s))
        if m["f2"] >= nyq * 0.9:
            raise SettingsError("imd", "f2", f"below {nyq * 0.9:g} Hz at this sample rate", (("imd", "f2"), rate_, ("imd", "std")), nyq * 0.9)
    if m["std"] == "Multitone" and m.get("mtSpacing") == "Number of tones" and float(m["mtCount"]) != int(m["mtCount"]):
        raise SettingsError("imd", "mtCount", "a whole number of tones", (("imd", "mtCount"), ("imd", "mtSpacing"), ("imd", "std")))
    if m["std"] == "Three-tone":
        # the middle tone lies between the other two, where they leave it a place
        between = {("imd", "tf2"): (m["tf1"], m["tf3"])} if m["tf1"] < m["tf3"] else {}
        if not m["tf1"] < m["tf2"]:
            raise SettingsError("imd", "tf2", "the middle tone must be above the lower one", (("imd", "tf1"), ("imd", "tf2"), ("imd", "std")),
                                room={**_span("imd", "tf1", "tf2", s), **between})
        if not m["tf2"] < m["tf3"]:
            raise SettingsError("imd", "tf3", "the upper tone must be above the middle one", (("imd", "tf2"), ("imd", "tf3"), ("imd", "std")),
                                room={**_span("imd", "tf2", "tf3", s), **between})
        if m["tf3"] >= nyq * 0.9:
            raise SettingsError("imd", "tf3", f"below {nyq * 0.9:g} Hz at this sample rate", (("imd", "tf3"), rate_, ("imd", "std")), nyq * 0.9)
    if m["mode"] == "Sweep":
        for a, b in (("from", "to"), ("fromV", "toV"), ("fromW", "toW")):
            if not m[a] < m[b]:
                raise SettingsError("imd", b, "'Stop generator level' must be above 'Start generator level'" if b == "to" else "'Stop DUT output level' must be above 'Start DUT output level'",
                                    (("imd", a), ("imd", b), ("imd", "mode")), room=_span("imd", a, b, s))
    if s["wave"]["freq"] > WAVE_MAX * 2 * nyq * 1.0001:
        raise SettingsError("wave", "freq", f"at most {WAVE_MAX * 2 * nyq:g} Hz at this sample rate: a square wave needs its 9th harmonic",
                            (("wave", "freq"), rate_), WAVE_MAX * 2 * nyq)
    if s["tvl"]["freq"] >= nyq * 0.95:
        raise SettingsError("tvl", "freq", f"below {nyq * 0.95:g} Hz at this sample rate", (("tvl", "freq"), rate_), nyq * 0.95)


def wiring(path: dict) -> dict:
    mixed = path["mode"] == "Mixed"
    out_w = path["out"] if mixed else path["mode"]
    in_w = path["in"] if mixed else path["mode"]
    chans = {"Left": "L", "Right": "R", "Both": "LR"}[path["chan"]]
    return {"out": out_w.lower(), "in": in_w.lower(), "channels": chans, "mixed": mixed}


for _keys in SHARED_RUN_KEYS.values():            # what sits before the inputs changes every run
    _keys += [("path", "pad"), ("path", "extL"), ("path", "extR"), ("analyzer", "outRange")]
# The DAC measurements [design 12.4]: every run-kind field of the dac group changes what plays, for the DAC-only
# measurements and for the DAC-capable ones (whose digital runs read them; a run from the analyzer's outputs has
# source among them, so a change of source marks it too). The DAC-only ones play nothing from the analyzer: the
# attenuator after its outputs and its output range are no part of them, nor analyzer.rate (they capture at
# dac.capture, among the dac group's fields); the inputs' wiring, the gain before them and the range waits are.
DAC_RUN_KEYS = [("dac", k) for k, f in SCHEMA["dac"].items() if f.kind == "run"]
# The dac group's analysis fields (band edge, notch Q, the clock gate): every digital run is read with them, so a change
# is applied to the run on show (the controller analyses it again with them), whichever page it is on
DAC_ANALYSIS_KEYS = [k for k, f in SCHEMA["dac"].items() if f.kind == "analysis"]
# What a digital run of a DAC-capable measurement reads of its own page's group (app.dacsource): the stepped tones of
# the frequency and crosstalk sweeps, and how long Readings over time runs and how often it reads. Its report page says them.
DAC_GROUP_READS = {"tvf": ("start", "stop", "pts", "perOct", "count", "list", "spacing"),
                   "xtalk": ("start", "stop", "pts"), "trend": ("duration", "every")}
# What a digital run reads of the shared groups besides the dac group: the inputs' wiring, the gain before them and the
# range waits; never the attenuator after the analyzer's outputs, their range, analyzer.rate or the load
DAC_SHARED_KEYS = [("path", "mode"), ("path", "in"), ("analyzer", "settle"), ("path", "extL"), ("path", "extR")]
for _m in DAC_CAPABLE:
    SHARED_RUN_KEYS[_m] += DAC_RUN_KEYS
for _m in DAC_ONLY:                               # (the dac measurement's own group is its own, not shared)
    SHARED_RUN_KEYS[_m] = list(DAC_SHARED_KEYS) + ([] if _m == "dac" else DAC_RUN_KEYS)


def dac_own_reads(meas: str) -> tuple:
    """The fields of its own page a digital run of the DAC-capable `meas` reads (app.dacsource, app.dacanalyse): its
    DAC_GROUP_READS, and Noise & hum's mains frequency (every digital run is analysed with it)."""
    return tuple(DAC_GROUP_READS.get(meas, ())) + (("mains",) if meas == "noise" else ())


def as_route_reads(meas: str, group: str, g: dict, s: Optional[dict]) -> dict:
    """A page's group as its run's route reads it, for the rules that say which settings matter: a digital run of the
    Stepped frequency sweep plays its tones from the DAC whatever tvf.source holds (the engine's rule, engine.dac_run),
    so a source left at "Outside source" behind a digital Signal source is read as the generator's."""
    if meas == "tvf" and group == "tvf" and dac_digital(s or {}) and (g or {}).get("source") == "Outside source":
        return dict(g, source="The analyzer")
    return g


def dac_reads(meas: str, s: Optional[dict]) -> bool:
    """Whether a run of `meas` with settings `s` is a digital one, read with the dac group (engine.dac_run's rule)."""
    return meas in DAC_ONLY or (meas in DAC_CAPABLE and dac_digital(s or {}))


# A setting a run's record does not hold whose value the run was made with is known all the same: the version that made
# it had no such setting and always worked one way. The IMD summation method was kept with each run from 11 November
# 2026 (before 0.1.0); a run made before added every product as a power, but for difference tones read against both
# tones, whose orders it added as voltages (IEC's DFD). Such a run is worked out with that value wherever its figures are
# worked out again, never with today's, and says the value is inferred (the owner's decision of 11 December 2026).
INFERRED_WHY = {("imd", "sum"): {"Powers": "Made before runs saved it: always worked out as it was made.",
                                 "Voltages": "Made before runs saved it: always worked out as it was made."}}
INFERRED_WORD = "inferred"
# beside the settings a run is worked out again with (Controller._analysis_settings, with_inferred): the values put in
# that its record did not hold, {"group.key": value}, so what lists those settings still says they were inferred
INFERRED_KEY = "_inferred"


def inferred(snapshot: Optional[dict], meas: Optional[str]) -> Dict[Tuple[str, str], Any]:
    """{(group, key): value} of the settings a run of `meas` whose record (its settings, `snapshot`) does not hold them
    was made with all the same (INFERRED_WHY): an IMD run of the analyzer's own outputs (never a converter's, never a
    record of another page that holds an imd group), its record's imd group without `sum`, or no imd group at all; only
    where the setting applies under the run's own settings. {} for any other run, a record that holds them, or none."""
    if meas != "imd" or not isinstance(snapshot, dict):
        return {}
    snapshot = renamed_keys(snapshot)
    if dac_reads("imd", snapshot):
        return {}                                      # (a converter's IMD run was never made without the setting)
    g = snapshot.get("imd")
    g = {} if g is None else g
    if not isinstance(g, dict) or "sum" in g:
        return {}
    mine = dict({k: f.default for k, f in SCHEMA["imd"].items() if k != "sum"}, **g)
    try:
        if not SCHEMA["imd"]["sum"].relevant(mine):
            return {}
    except (KeyError, TypeError, ValueError):
        return {}
    diff = mine.get("std") == "CCIF" or (mine.get("std") == "Custom" and mine.get("kind") == "Difference")
    return {("imd", "sum"): "Voltages" if diff and mine.get("ccifRef") == "Both tones" else "Powers"}


def inferred_said(meas: str, snapshot: Optional[dict]) -> List[dict]:
    """The settings of `meas`'s own group the run's record does not hold and that are inferred (inferred()), as a run
    lists them: [{group, key, label, value, said, why}], `said` the value with the word "inferred" ("Powers
    (inferred)"), `why` its hover (at most 12 words)."""
    pairs = inferred(snapshot, meas)
    mark = snapshot.get(INFERRED_KEY) if isinstance(snapshot, dict) else None
    for gk, v in (mark.items() if isinstance(mark, dict) else ()):
        g, _, k = str(gk).partition(".")
        if (g, k) in INFERRED_WHY and v in INFERRED_WHY[(g, k)]:
            pairs.setdefault((g, k), v)
    out = []
    for (g, k), v in pairs.items():
        if g != meas:
            continue
        out.append({"group": g, "key": k, "label": SCHEMA[g][k].label, "value": v, "said": f"{v} ({INFERRED_WORD})",
                    "why": INFERRED_WHY[(g, k)][v]})
    return out


def with_inferred(snapshot: dict, meas: Optional[str]) -> dict:
    """A copy of a run's settings with each inferred value (inferred()) put in where its record does not hold it, and
    named beside them (INFERRED_KEY)."""
    out = copy.deepcopy(snapshot)
    for (g, k), v in inferred(snapshot, meas).items():
        out.setdefault(g, {})[k] = v
        out.setdefault(INFERRED_KEY, {})[f"{g}.{k}"] = v
    return out


def not_used_by(meas: str, snapshot: Optional[dict], results: Optional[dict]) -> Tuple[Tuple[str, str], ...]:
    """The settings a kept run of `meas` holds that it did not act on, read from the run itself rather than from its
    settings: the wait for the input to settle (dac.settleS) on a digital run through test files whose record does not
    say it waited (a run kept before that route waited, which held the default and waited for nothing; or one with the
    wait at 0). (group, key) pairs; () where nothing is known not to have acted."""
    snap = snapshot or {}
    d = snap.get("dac") or {}
    if not dac_reads(meas, snap) or d.get("source") != "Test files":
        return ()
    rec = (((results or {}).get("dac") or {}).get("record") or {}) if isinstance(results, dict) else {}
    if isinstance(rec, dict) and rec.get("settleS") is not None:
        return ()
    return (("dac", "settleS"),)


def changes(meas: str, settings: dict, snapshot: Optional[dict], unused: Sequence[Tuple[str, str]] = ()) -> dict:
    """The settings of `meas` changed since the run on show (whose settings are `snapshot`), split by what a change
    needs: {"run": [...], "applied": [...]}, each item {"group", "key", "label", "was", "recorded", "used"}: `was` is the
    value the run on show had, or the setting's default where its record does not hold it (`recorded` false: a run made
    before the setting existed, which an earlier version may not have read as that default does); `used` false where the
    run on show did not read it (not relevant under the run's own settings, or of the other route: a DAC's settings on a
    run from the analyzer's outputs, the analyzer's on a DAC run; or among `unused`, what not_used_by reads from the
    run itself). Which settings are listed does not depend on either."""
    out = {"run": [], "applied": []}
    if not snapshot:
        return out
    snapshot = renamed_keys(snapshot)                    # a run an earlier version kept, under today's keys
    g, g0 = settings[meas], snapshot.get(meas)
    if g0 is None and inferred(snapshot, meas):
        g0 = {}                                       # (no group of its page kept: a run that recorded none of them)
    if g0 is None:
        return out
    # by route: a digital run (the next one, or the one on show) reads only dac_own_reads of its own page, and of the
    # shared groups only DAC_SHARED_KEYS and the dac group's
    dig_now = meas in DAC_CAPABLE and dac_digital(settings)
    dig_shown = meas in DAC_CAPABLE and dac_digital(snapshot)
    reads = dac_own_reads(meas)
    dig_run = dac_reads(meas, snapshot)                   # the run on show was digital (a DAC-only page's always is)

    def read_by_run(group: str, key: str, f: Field) -> bool:
        """Whether the run on show read group.key: relevant under its own settings, and of its route. A rule that
        reads a view setting says where the control shows, not what the run read: the view settings are today's."""
        if (group, key) in unused:
            return False
        if f.relevant is not None:
            mine = dict({k: x.default for k, x in SCHEMA[group].items()}, **(snapshot.get(group) or {}))
            mine.update({k: v for k, v in (settings.get(group) or {}).items() if k in SCHEMA[group] and SCHEMA[group][k].kind == "view"})
            mine = as_route_reads(meas, group, mine, snapshot)
            try:
                if not f.relevant(mine):
                    return False
            except (KeyError, TypeError, ValueError):
                pass
        if group == meas and group != "dac":
            return not (dig_run and meas in DAC_CAPABLE and key not in reads)
        if group == "dac":
            return dig_run or key == "source"
        return not dig_run or (group, key) in DAC_SHARED_KEYS

    inf = inferred(snapshot, meas)

    def item(group: str, key: str, f: Field, have: dict) -> dict:
        out = {"group": group, "key": key, "label": f.label, "was": have.get(key, inf.get((group, key), f.default)),
               "recorded": key in have, "used": read_by_run(group, key, f)}
        if key not in have and (group, key) in inf:
            # (a value the run's record does not hold but was made with all the same: said so, and why)
            out.update(inferred=True, inferredWord=INFERRED_WORD, inferredWhy=INFERRED_WHY[(group, key)][inf[(group, key)]])
        return out
    # the Stepped frequency sweep's one Signal source row is dac.source and tvf.source together: where the project's
    # source changed, the sweep's own is listed with it whatever the route, so the row says and puts back both
    pair = meas == "tvf" and (settings.get("dac") or {}).get("source") != (snapshot.get("dac") or {}).get("source", SCHEMA["dac"]["source"].default)
    gr = as_route_reads(meas, meas, g, settings)
    for key, f in SCHEMA[meas].items():
        if f.kind not in ("run", "analysis"):
            continue
        if f.relevant is not None and not f.relevant(gr):
            continue
        if g.get(key) != g0.get(key, inf.get((meas, key), f.default)):   # a run from before a setting existed had its default
            # (a value inferred for a run whose record does not hold it is that run's own whatever is set now: it is
            # worked out again with it, so today's applies to the next run, as a setting of the run kind does)
            kind = "run" if f.kind == "run" or (key not in g0 and (meas, key) in inf) else "applied"
            if kind == "run" and dig_now and key not in reads and not (pair and key == "source"):
                continue                              # the next run is digital and doesn't read it
            if kind == "applied" and dig_shown and key not in reads:
                if dig_now:
                    continue                          # neither the run on show nor the next reads it
                kind = "run"                          # the run on show can't take it; the next, from the analyzer, does
            out[kind].append(item(meas, key, f, g0))
    analogue = meas in DAC_CAPABLE and not (dac_digital(settings) or dac_digital(snapshot))
    for group, key in SHARED_RUN_KEYS[meas]:
        if analogue and group == "dac" and key != "source":
            continue                                  # a run from the analyzer's outputs plays nothing the dac group sets
        if dig_now and group != "dac" and (group, key) not in DAC_SHARED_KEYS:
            continue                                  # the next run is digital: nothing plays from the analyzer's outputs
        f = SCHEMA[group][key]
        if f.relevant is not None and not f.relevant(settings[group]):
            continue
        if snapshot.get(group, {}).get(key) is not None and settings[group][key] != snapshot[group][key]:
            out["run"].append(item(group, key, f, snapshot[group]))
    if meas != "dac" and dac_reads(meas, snapshot):   # (the dac page's own group is listed above, as its own)
        d, d0 = settings.get("dac") or {}, snapshot.get("dac") or {}
        for key in DAC_ANALYSIS_KEYS:
            f = SCHEMA["dac"][key]
            if d.get(key) != d0.get(key, f.default):
                out["applied"].append(item("dac", key, f, d0))
    return out


# What Undo to a run's value puts back together. A setting that decides what is played goes back with everything the run saved
# that decides it: its page's own, the signal path's, the analyzer's rate and output range, the DAC's (what_plays); one of
# them back alone would play neither what the run played nor what the page showed. One that says only how the result is taken
# or read, or what is shown, goes back alone.
LOAD_GROUP = tuple(("session", k) for k in ("load", "loadWatts", "loadTol", "rated", "ratedUnit", "ratedLoad"))
# the settings that need a new run and yet play nothing otherwise: the input's range and the waits after it, the averages, what a
# page that only listens is read by; and two that only allow or guard (a run with nothing connected, the divider's rating), which no
# other setting's Undo brings back
READ_NOT_PLAYED = {(m, "range") for m in SCHEMA if "range" in SCHEMA[m]} | {(m, k) for m in SCHEMA for k in ("avg", "navg") if k in SCHEMA[m]} \
    | {("noise", k) for k in ("fft", "floors", "settleTime", "input", "inputOhms")} \
    | {("trend", k) for k in ("what", "win", "band", "lo", "hi", "weight", "weightUser")} \
    | {("analyzer", "settle"), ("analyzer", "relock"), ("dac", "capture"), ("dac", "settleS"), ("zout", "openOk"), ("path", "extMaxV")}


def decides(group: str, key: str) -> str:
    """What a setting of a page, the signal path, the analyzer or the DAC decides, one of three: "played", what the generator or
    a DAC plays; "read", only how the result is taken or worked out; "shown", only what is shown or written beside it. A
    setting that needs a new run plays, unless READ_NOT_PLAYED has it."""
    kind = SCHEMA[group][key].kind
    return "shown" if kind in ("view", "label") else "read" if kind == "analysis" or (group, key) in READ_NOT_PLAYED else "played"


def what_plays(meas: str) -> Tuple[Tuple[str, str], ...]:
    """The settings that decide what a run of `meas` plays: its own page's, and of the groups it shares those it reads."""
    own = [(meas, k) for k in SCHEMA[meas]]
    return tuple(gk for gk in dict.fromkeys(own + SHARED_RUN_KEYS[meas]) if gk[0] != "session" and decides(*gk) == "played")


def goes_with(meas: str, group: str, key: str, snapshot: dict) -> Tuple[Tuple[str, str], ...]:
    """The settings that go back to the values of a run (made with `snapshot`) with group.key on `meas`'s page, itself among
    them; () where it goes back alone. The load, its ratings and the rated output are one group, and one with the level where
    the run's was a target in watts."""
    plays = what_plays(meas)
    load = LOAD_GROUP if (snapshot.get(meas) or {}).get("drive") == "Output watts" and not dac_reads(meas, snapshot) else ()
    if (group, key) in LOAD_GROUP:
        return LOAD_GROUP + (plays if load else ())
    return plays + load if (group, key) in plays else ()


def back_to_run(meas: str, group: str, key: str, settings: dict, snapshot: dict) -> Tuple[Dict[Tuple[str, str], Any], List[str]]:
    """What Undo of group.key to the value of the run whose settings are `snapshot` puts back with it ({(group, key): the run's
    value}, goes_with), and the labels of those the run did not save although they applied to it: without them what it
    played is not known, and the Undo is not offered. One of the page's own that didn't apply to the run goes back where the
    run saved it; one of another page stays."""
    snap = renamed_keys(snapshot)
    out: Dict[Tuple[str, str], Any] = {}
    unsaved: List[str] = []
    digital = dac_reads(meas, snap)
    held: Dict[str, dict] = {}
    for g, k in goes_with(meas, group, key, snap):
        f, have = SCHEMA[g][k], snap.get(g) if isinstance(snap.get(g), dict) else {}
        if g == "dac" and not digital:                 # (a run from the analyzer's outputs: that it was, and no more of the DAC)
            if k == "source":
                out[(g, k)] = have.get(k, f.default)   # (one from before the DAC page came from the analyzer's outputs)
            continue
        if digital and g in ("path", "analyzer") and (g, k) not in DAC_SHARED_KEYS:
            continue
        applied = not (digital and g == meas and meas in DAC_CAPABLE and k not in dac_own_reads(meas)) and (g, k, have.get("plan")) != ("tvl", "step", "Custom")
        if applied and f.relevant is not None:
            if g not in held:
                held[g] = as_route_reads(meas, g, dict({x: y.default for x, y in SCHEMA[g].items()}, **have), snap)
            try:
                applied = bool(f.relevant(held[g]))
            except (KeyError, TypeError, ValueError):
                pass
        if k not in have:
            if applied:
                unsaved.append(f.label)
            continue
        if not applied:
            try:
                check_value(g, k, have[k])
            except SettingsError:
                continue
        out[(g, k)] = have[k]
    return out, unsaved


UNDO_ALL_WORDS = "Undo puts back everything that decides what this run played."


def undo_unsaved_words(labels: Sequence[str]) -> str:
    """Why Undo to a run's value is not offered (back_to_run): "this run did not save “Load power rating”, which goes with this
    setting"."""
    names = [f"“{x}”" for x in dict.fromkeys(labels)]
    many = len(names) > 1
    return f"this run did not save {', '.join(names[:-1]) + ' and ' if many else ''}{names[-1]}, which {'go' if many else 'goes'} with this setting"
