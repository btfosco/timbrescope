"""Recipes: a kind of device, measured whole.

A recipe is a list of steps, run in order as one job. Each step is a measurement with the settings it should run with
(given outright, or by the name of a saved setup), and optionally a load to connect first, something to ask the person
at the bench before it runs, something for them to type that is kept with the run (the mains voltage, the bias, the
tap), a limit to grade it against (none given: the project's own limit for that measurement; false: not graded, as a
sweep taken up to clipping shouldn't be), and whether a fail ends the recipe. The same measurement can appear as often as
wanted, with different settings each time.

The built-in ones each take a kind of device through what is usually measured of it, in an order that builds up
slowly: noise first, a low-level reading, then the sweeps and the power. They are a starting point: a recipe can be
copied and the copy changed, and recipes of one's own are kept with the app, for every project.

A step's settings are applied to the project as if they had been set on the measurement's page, so the page shows what
was measured. Two values may be given relative to the project instead of outright: {"timesLoad": 2} is twice the load
named on the Project page, {"ceiling": True} is the project's ceiling, and {"rated": -3, "unit": "W", "else": 1} is
the device's rated output (Project page) 3 dB down, in watts, or 1 W when none is given.

Loads. A step with a `load` stops first, outputs off, for that load to be connected, and the Project page's load
follows it; Continue is the person's word that it is. A recipe ends with the hookup withdrawn whenever it stopped to
ask anything, since the bench is no longer as it was confirmed.
"""
from __future__ import annotations

import copy
import math
import re
from typing import Any, Dict, List, Optional

from . import settings as ST

FAIL_ACTIONS = ("continue", "stop")
MAX_STEPS = 40
STEP_KEYS = ("name", "meas", "settings", "preset", "load", "ask", "note", "limit", "onFail")


class RecipeError(ValueError):
    pass


def _step(name: str, meas: str, settings: Optional[dict] = None, limit=None, ask: str = "",
          note: str = "", load: Optional[float] = None, on_fail: str = "continue", preset: str = "") -> dict:
    return {"name": name, "meas": meas, "settings": settings or {}, "preset": preset, "load": load, "ask": ask, "note": note,
            "limit": limit, "onFail": on_fail}


def _input_overload() -> dict:
    """Input overload, after the output's own limit: the volume turned down until the output is 10 dB or more under
    where it clipped, then the input raised until THD+N rises through 1 %: the level the input stage takes (Metzler,
    Audio Measurement Handbook, p.89). The input is the generator's level at the end, as far as the project's ceiling."""
    return _step("Input overload, the volume turned down", "maxout",
                 {"maxout": {"mode": "One frequency", "freq": 1000.0, "metric": "THD+N", "target": 1, "startLevel": -20.0,
                             "top": {"ceiling": True}, "range": "Auto", "fft": 16384}},
                 ask="Turn the volume down until the output is about a third of what it reached in the step before (10 dB under "
                     "where it clipped), so that the input stage meets its limit first. The steps after this one set their own "
                     "level at the output: the volume can stay there.")


def _line_stage(valve: bool) -> dict:
    v = valve
    return {
        "id": "line-valve" if v else "line-solid", "name": "Line stage, valve" if v else "Line stage, solid-state", "device": "line",
        "about": ("A line stage or preamplifier, at 1 V out into the load named on the Project page: its noise and hum, gain and "
                  "balance, response, distortion across the band and against level, the most it gives, crosstalk and output "
                  "impedance. " + ("The limits are what a healthy valve stage meets: 0.5 % THD+N at 1 V, ±0.5 dB."
                                   if v else "The limits are what a good solid-state stage meets: 0.01 % THD+N at 1 V, ±0.1 dB.")),
        "needs": "The load the stage normally works into (10 kΩ to 100 kΩ), and another for the output impedance step.",
        "session": {"dut": "device"},
        "steps": [
            _step("Noise and hum, as S/N against 1 V", "noise", {"noise": {"range": "Auto", "fft": 32768, "avg": 8, "band": "20-20k", "weight": "A", "input": "Shorted",
                                                                        "grade": "S/N against the reference", "snrRef": 0.0}},
                  limit=75.0 if v else 95.0, ask="Set any tone controls flat (or switched out) and any loudness switch off. "
                  "Short the stage's inputs, with its volume where it will be used."),
            _step("Gain and distortion at 1 V", "thd", {"thd": {"wave": "Sine", "freq": 1000.0, "drive": "Output volts", "outV": 1.0, "range": "Auto",
                                                               "fft": 32768, "avg": 1, "band": "20-20k", "weight": "None", "xtalk": "Off"}},
                  limit=-46.0 if v else -80.0, ask="Connect the analyzer's outputs to the stage's inputs again."),
            _step("Response", "fr", {"fr": {"method": "Chirp", "start": 10.0, "stop": 23000.0, "drive": "Output volts", "outV": 1.0,
                                            "range": "Auto", "len": 262144, "smooth": "24"}}, limit=0.5 if v else 0.1),
            # near rated output, as the handbook states it (pp.86, 98): 3 dB under it, or 1 V when the project gives none
            _step("Distortion across the band, 3 dB under rated output (1 V if none is given)", "tvf", {"tvf": {"start": 20.0, "stop": 20000.0, "pts": "3", "drive": "Output volts",
                                                               "outV": {"rated": -3.0, "unit": "V", "else": 1.0},
                                                               "range": "Auto", "fft": 32768, "settle": 0.05}}, limit=-40.0 if v else -74.0),
            _step("Distortion against level", "tvl", {"tvl": {"freq": 1000.0, "drive": "Output volts", "fromV": 0.1, "toV": 20.0, "step": 2.0,
                                                             "plan": "Steps", "stopAt": 3, "range": "Auto", "fft": 16384}}, limit=False),
            _step("Maximum output at 1 %", "maxout", {"maxout": {"mode": "One frequency", "freq": 1000.0, "metric": "THD+N", "target": 1,
                                                                "startLevel": -30.0, "top": {"ceiling": True}, "range": "Auto", "fft": 16384}}),
            _input_overload(),
            _step("Crosstalk", "xtalk", {"xtalk": {"method": "Stepped", "start": 20.0, "stop": 20000.0, "pts": "1", "drive": "Output volts",
                                                   "outV": 1.0, "range": "Auto", "fft": 32768}}, limit=-50.0 if v else -80.0),
            _step("Output impedance", "zout", {"zout": {"side": "Output", "load2": {"timesLoad": 10.0}, "start": 20.0, "stop": 20000.0, "pts": "1", "drive": "Output volts",
                                                        "outV": 0.5, "range": "Auto", "fft": 16384, "show": "Impedance"}}),
        ],
    }


def _power_amp(valve: bool) -> dict:
    v = valve
    steps = [
        _step("Noise and hum, as S/N against the rated output", "noise",
              {"noise": {"range": "Auto", "fft": 32768, "avg": 8, "band": "20-20k", "weight": "A", "input": "Shorted",
                         "grade": "S/N against the reference", "snrRef": {"ratedDbv": 0.0, "else": 9.03}}},        # no rated output named: 1 W into 8 ohm
              limit=85.0 if v else 100.0, ask="Set any tone controls flat (or switched out) and any loudness switch off. Short the amplifier's inputs. " + ("Its load stays connected: a valve amplifier is never "
              "run without one." if v else "Its load stays connected.")),
        _step("Gain and distortion at 1 W", "thd", {"thd": {"wave": "Sine", "freq": 1000.0, "drive": "Output watts", "outW": 1.0, "range": "Auto",
                                                           "fft": 32768, "avg": 1, "band": "20-20k", "weight": "None", "xtalk": "Off"}},
              limit=-40.0 if v else -70.0, ask="Connect the analyzer's outputs to the amplifier's inputs again.",
              note="Mains volts, and the bias if you read it" if v else ""),
        _step("Response at 1 W", "fr", {"fr": {"method": "Chirp", "start": 10.0, "stop": 23000.0, "drive": "Output watts", "outW": 1.0,
                                               "range": "Auto", "len": 262144, "smooth": "24"}}, limit=1.0 if v else 0.25),
        _step("Distortion across the band at half rated power (1 W if none is given)", "tvf", {"tvf": {"start": 20.0, "stop": 20000.0, "pts": "3", "drive": "Output watts",
                                                                  "outW": {"rated": -3.0103, "unit": "W", "else": 1.0},
                                                                  "range": "Auto", "fft": 32768, "settle": 0.05}}, limit=-30.0 if v else -60.0),
        _step("Distortion against power", "tvl", {"tvl": {"freq": 1000.0, "drive": "Output watts", "fromW": 0.01, "toW": 200.0, "step": 2.0,
                                                         "plan": "Steps", "stopAt": 10 if v else 3, "range": "Auto", "fft": 16384}}, limit=False),
        _step("Power at 1 % distortion", "maxout", {"maxout": {"mode": "One frequency", "freq": 1000.0, "metric": "THD+N", "target": 1,
                                                              "startLevel": -30.0, "top": {"ceiling": True}, "range": "Auto", "fft": 16384}}),
    ]
    if v:
        steps += [
            _step("Power at 3 % distortion", "maxout", {"maxout": {"mode": "One frequency", "freq": 1000.0, "metric": "THD+N", "target": 3,
                                                                  "startLevel": -30.0, "top": {"ceiling": True}, "range": "Auto", "fft": 16384}}),
            _step("Power at 10 % distortion", "maxout", {"maxout": {"mode": "One frequency", "freq": 1000.0, "metric": "THD+N", "target": 10,
                                                                   "startLevel": -30.0, "top": {"ceiling": True}, "range": "Auto", "fft": 16384}}),
        ]
    # power bandwidth (IHF, FTC): the power at the rated distortion an octave apart across the band; its edges are where it
    # falls to half the power at 1 kHz, and to half the rated power when one is given (maxout's bandwidth, ratedBandwidth).
    # It drives the amplifier to that distortion at every frequency: asked first.
    pct = 3 if v else 1
    steps.append(_step("Power bandwidth", "maxout", {"maxout": {"mode": "Across frequency", "start": 20.0, "stop": 20000.0, "pts": "1", "metric": "THD+N",
                                                                "target": pct, "startLevel": -30.0, "top": {"ceiling": True}, "range": "Auto", "fft": 16384}},
                       ask=f"Next the amplifier is driven to {pct} % distortion at each octave from 20 Hz to 20 kHz, a few seconds at each: its load must "
                           "take the full power. Let a hot amplifier rest first."))
    steps += [
        _step("Intermodulation at 1 W", "imd", {"imd": {"std": "SMPTE", "mode": "Single", "drive": "Output watts", "outW": 1.0, "range": "Auto",
                                                       "fft": 65536}}, limit=-30.0 if v else -60.0),
    ]
    if not v:
        steps.append(_step("High-frequency intermodulation at 1 W", "imd", {"imd": {"std": "CCIF", "mode": "Single", "drive": "Output watts",
                                                                                 "outW": 1.0, "range": "Auto", "fft": 65536}}, limit=-60.0))
    # separation, part of the standard battery for anything stereo (Metzler, AMH p.85): each channel driven alone at 1 W,
    # the other listening into its own load; the worst across the band is graded
    steps.append(_step("Crosstalk at 1 W", "xtalk", {"xtalk": {"method": "Stepped", "start": 20.0, "stop": 20000.0, "pts": "1", "drive": "Output watts",
                                                               "outW": 1.0, "range": "Auto", "fft": 32768}}, limit=-40.0 if v else -60.0))
    steps.append(_step("Output impedance and damping factor", "zout",
                       {"zout": {"side": "Output", "load2": {"timesLoad": 2.0 if v else 0.5}, "start": 20.0, "stop": 20000.0, "pts": "1", "drive": "Output watts",
                                 "outW": 0.5, "range": "Auto", "fft": 16384, "show": "Damping factor"}}))
    return {
        "id": "amp-valve" if v else "amp-solid", "name": "Valve power amplifier" if v else "Solid-state power amplifier", "device": "amp",
        "about": ("A power amplifier into the load named on the Project page, built up slowly: noise and hum, a reading at 1 W, "
                  "response and distortion at 1 W, then distortion against power up to where it "
                  + ("reaches 10 %, the power at 1, 3 and 10 % distortion (a valve amplifier's rating is often its 10 % point), "
                     "the power bandwidth at 3 %, intermodulation, crosstalk, and the output impedance from a second load twice the first: on one tap, the load never off."
                     if v else "reaches 3 %, the power at 1 %, the power bandwidth at 1 %, both kinds of intermodulation, crosstalk, and the damping factor from a "
                     "second load half the first.")),
        "needs": "A power load of the amplifier's rated impedance, rated for its full power with room to spare, and a second one "
                 + ("twice that" if v else "half that") + " for the last step.",
        "session": {"dut": "device"},
        "steps": steps,
    }


def _headphone(valve: bool) -> dict:
    v = valve
    steps = [
        _step("Noise and hum, as S/N against 1 V", "noise", {"noise": {"range": "Auto", "fft": 32768, "avg": 8, "band": "20-20k", "weight": "A", "input": "Shorted",
                                                                    "grade": "S/N against the reference", "snrRef": 0.0}},
              limit=80.0 if v else 95.0, ask="Set any tone controls flat (or switched out). Short the amplifier's inputs, with its volume where it will be used."
              + (" Its load stays connected." if v else "")),
        _step("Gain and distortion at 1 V", "thd", {"thd": {"wave": "Sine", "freq": 1000.0, "drive": "Output volts", "outV": 1.0, "range": "Auto",
                                                           "fft": 32768, "avg": 1, "xtalk": "Off"}}, limit=-46.0 if v else -80.0,
              ask="Connect the analyzer's outputs to the amplifier's inputs again."),
        _step("Response", "fr", {"fr": {"method": "Chirp", "start": 10.0, "stop": 23000.0, "drive": "Output volts", "outV": 1.0, "range": "Auto",
                                        "len": 262144}}, limit=0.5 if v else 0.1),
        _step("Distortion against level", "tvl", {"tvl": {"freq": 1000.0, "drive": "Output volts", "fromV": 0.05, "toV": 20.0, "step": 2.0,
                                                         "plan": "Steps", "stopAt": 3 if v else 1, "range": "Auto", "fft": 16384}}, limit=False),
        _step("Maximum output at 1 %", "maxout", {"maxout": {"mode": "One frequency", "freq": 1000.0, "metric": "THD+N", "target": 1,
                                                            "startLevel": -30.0, "top": {"ceiling": True}, "range": "Auto", "fft": 16384}}),
    ]
    if v:
        steps.append(_step("Maximum output at 3 %", "maxout", {"maxout": {"mode": "One frequency", "freq": 1000.0, "metric": "THD+N", "target": 3,
                                                                         "startLevel": -30.0, "top": {"ceiling": True}, "range": "Auto", "fft": 16384}}))
    steps += [
        _input_overload(),
        _step("Crosstalk", "xtalk", {"xtalk": {"method": "Stepped", "start": 20.0, "stop": 20000.0, "pts": "1", "drive": "Output volts",
                                               "outV": 1.0, "range": "Auto", "fft": 32768}}, limit=-50.0 if v else -70.0),
        _step("Output impedance", "zout", {"zout": {"side": "Output", "load2": {"timesLoad": 2.0 if v else 0.1}, "start": 20.0, "stop": 20000.0, "pts": "1",
                                                    "drive": "Output volts", "outV": 0.5, "range": "Auto", "fft": 16384, "show": "Impedance"}}),
    ]
    return {
        "id": "headphone-valve" if v else "headphone-solid",
        "name": "Headphone amplifier, valve" if v else "Headphone amplifier, solid-state", "device": "headphone",
        "about": ("A headphone amplifier as electronics, into the resistor named on the Project page (300 Ω or 32 Ω are usual): noise, "
                  "a reading at 1 V, response, distortion against level, the most it gives at 1 %"
                  + (" and at 3 %, crosstalk, and its output impedance from a second resistor twice the first, the load never off. "
                     "The limits are what a healthy valve amplifier meets: 0.5 % THD+N at 1 V, ±0.5 dB. A valve amplifier without an "
                     "output transformer has tens of ohms of output impedance, made for headphones of 300 Ω and more: measure it into "
                     "the load it was made for." if v else
                     ", crosstalk, and its output impedance from a second resistor a tenth of the first. The limits are what a good "
                     "solid-state amplifier meets: 0.01 % THD+N at 1 V, ±0.1 dB.")),
        "needs": "A resistor in place of the headphone on each channel, and a second pair " + ("twice that." if v else "a tenth of that."),
        "session": {"dut": "device"},
        "steps": steps,
    }


def _phono(valve: bool, mc: bool) -> dict:
    """A phono stage at a cartridge's level: 5 mV at 1 kHz for moving magnet, 0.5 mV for moving coil. The generator is
    shaped by the inverse RIAA curve where it sweeps, so the stage sees what a cartridge sends and its output stays
    level; the response is read against the RIAA curve. The limits fit the kind: a valve stage's passive equalisers
    and its noise are not held to a solid-state stage's figures."""
    v = valve
    lv = -66.0 if mc else -46.0
    mv = "0.5 mV" if mc else "5 mV"
    kind = "valve" if v else "solid-state"
    lim = {  # (moving magnet, moving coil)
        "noise": (60.0, 50.0) if v else (70.0, 60.0), "thd": (-45.0, -35.0) if v else (-55.0, -40.0), "riaa": 1.0 if v else 0.5,     # noise: S/N (A, re the output for the nominal input), dB
        "tvf": (-40.0, -30.0) if v else (-50.0, -35.0), "xtalk": (-40.0, -35.0) if v else (-50.0, -40.0)}
    pick = lambda key: lim[key][1 if mc else 0]                # noqa: E731
    return {
        "id": "phono-" + ("valve" if v else "solid") + ("-mc" if mc else ""),
        "name": f"Phono stage, {kind}" + (", moving coil" if mc else ""), "device": "phono",
        "about": (f"A {kind} phono stage at a {'moving-coil' if mc else 'moving-magnet'} cartridge's level, {mv} at 1 kHz: its noise and hum with the "
                  "inputs shorted, gain, balance and distortion, how closely it follows the RIAA curve, distortion across the band, "
                  "the input it takes before it overloads, and crosstalk. Where the generator sweeps it is shaped by the inverse "
                  f"RIAA curve, as a cartridge's signal is. The limits are what a sound {kind} stage meets: within {lim['riaa']:g} dB of the curve."
                  + ("" if mc else " For a moving-coil input, the recipe beside this one runs the same at 0.5 mV.")),
        "needs": ("Unbalanced leads to the stage's inputs and from its outputs, and two shorting plugs for its inputs. No load: "
                  "the analyzer's input is what it is built to drive." + (" An attenuator of 20 to 40 dB between the analyzer and the "
                  "stage: the analyzer's 100 Ω outputs lose 10 dB into a 47 Ω input and their own noise shows at this level." if mc else "")
                  + " With an attenuator at the stage's inputs, type what it takes away under Attenuator after the outputs (Signal "
                    "path): the levels here stay the stage's."),
        "session": {"dut": "device"},
        "steps": [
            # the gain first: the noise step after it is graded as S/N against the output the stage gives for the cartridge's
            # nominal level (the measured gain x 5 mV, or 0.5 mV), so stages of different gain are graded alike (C10)
            _step(f"Gain and distortion at {mv}", "thd", {"thd": {"wave": "Sine", "freq": 1000.0, "drive": "Generator", "level": lv, "range": "Auto",
                                                                   "fft": 65536, "avg": 4, "band": "20-20k", "weight": "None", "xtalk": "Off"}},
                  limit=pick("thd"), ask="Connect the analyzer's outputs to the stage's inputs, with its gain and loading as they will be used."
                  + (" Let it warm up for a quarter of an hour first." if v else "")),
            _step(f"Noise and hum, inputs shorted, as S/N against the output for {mv}", "noise",
                  {"noise": {"range": "Auto", "fft": 65536, "avg": 8, "band": "20-20k", "weight": "A", "input": "Shorted",
                             "grade": "S/N against the reference", "snrRef": {"fromGain": {"mv": 0.5 if mc else 5.0, "else": lv + 40.0}}}},
                  limit=pick("noise"), ask="Take the analyzer's outputs off the stage's inputs and put shorting plugs in them."),
            _step("RIAA accuracy", "fr", {"fr": {"method": "Chirp", "start": 10.0, "stop": 23000.0, "drive": "Generator", "level": lv, "emph": "RIAA inv",
                                                 "target": "RIAA", "range": "Auto", "len": 262144, "sweeps": 4, "smooth": "24"}}, limit=lim["riaa"],
                  ask="Take the shorting plugs out and connect the analyzer's outputs to the stage's inputs again."),
            _step("Distortion across the band", "tvf", {"tvf": {"emph": "RIAA inv", "start": 20.0, "stop": 20000.0, "pts": "3", "drive": "Generator",
                                                               "level": lv, "range": "Auto", "fft": 32768, "settle": 0.05}}, limit=pick("tvf")),
            _step("Overload: the input for 1 % THD", "maxout", {"maxout": {"mode": "One frequency", "freq": 1000.0, "metric": "THD", "target": 1,
                                                                          "startLevel": lv - 6.0, "top": -26.0 if mc else -6.0, "range": "Auto", "fft": 16384}}),
            _step("Crosstalk", "xtalk", {"xtalk": {"method": "Stepped", "start": 20.0, "stop": 20000.0, "pts": "1", "drive": "Generator",
                                                   "level": lv, "range": "Auto", "fft": 32768}}, limit=pick("xtalk")),
        ],
    }


def _analyzer() -> dict:
    return {
        "id": "analyzer", "name": "Check the analyzer", "device": "analyzer",
        "about": "Cables only, each output to its input. Reads the analyzer's own noise (and the floor of every input range, the "
                 "outputs' own noise on every output range, and how long the inputs take to settle after a range change), its "
                 "distortion (and how long its attenuator takes to release), its response (and its own output-to-input delay), its "
                 "low corner from a 50 Hz square, and its crosstalk, and grades noise and distortion against QuantAsylum's published "
                 "figures with 3 dB to spare (-115 dBV, -105 dB THD+N; the sheet reads them with the inputs shorted and at -2 dBV, so "
                 "a healthy unit sits a little inside them here). The readings are kept as the analyzer's baseline, flagged where a "
                 "mark failed, and later readings say how far above its own they stand; the waits after a range or rate change come "
                 "from what it timed.",
        "needs": "Nothing but the loopback cables.",
        "session": {"dut": "none"},
        "steps": [
            _step("Its noise, the floor of every input range, the outputs' own noise, the inputs' settling", "noise",
                  {"noise": {"range": 0, "fft": 32768, "avg": 8, "band": "20-20k", "weight": "None", "floors": "Every range",
                             "settleTime": "Measure", "outputs": "Every range"}}, limit=-112.0),
            _step("Level and distortion at 0 dBV, the attenuator's release", "thd",
                  {"thd": {"wave": "Sine", "freq": 1000.0, "drive": "Generator", "level": 0.0, "range": 6, "fft": 131072, "avg": 1,
                           "band": "20-20k", "weight": "None", "xtalk": "On", "release": "Measure"}}, limit=-102.0),
            _step("Response, and its own delay", "fr", {"fr": {"method": "Chirp", "start": 10.0, "stop": 23000.0, "drive": "Generator", "level": 0.0, "range": 6,
                                                               "len": 131072, "smooth": "24"}}, limit=0.1),
            _step("Its low corner: a 50 Hz square", "wave", {"wave": {"shape": "Square", "freq": 50.0, "drive": "Generator", "vpp": 2.0, "range": 6,
                                                                       "fft": 65536}}, limit=False),
            _step("Crosstalk", "xtalk", {"xtalk": {"method": "Stepped", "start": 20.0, "stop": 20000.0, "pts": "1", "drive": "Generator",
                                                   "level": 0.0, "range": "Auto", "fft": 32768}}, limit=-100.0),
        ],
    }


def _quick() -> dict:
    return {
        "id": "quick", "name": "Quick check", "device": None,
        "about": "Level & distortion, Frequency response and Noise & hum, each as its page stands: the three that say most, "
                 "in under a minute.",
        "needs": "Whatever the pages are set for.",
        "session": {},
        "steps": [_step("Level and distortion", "thd"), _step("Response", "fr"), _step("Noise and hum", "noise")],
    }


def builtin() -> List[dict]:
    out = [_analyzer(), _line_stage(True), _line_stage(False), _power_amp(True), _power_amp(False), _headphone(True), _headphone(False),
           _phono(True, False), _phono(False, False), _phono(True, True), _phono(False, True), _quick()]
    for r in out:
        r["kind"] = "builtin"
    return out


# Recipes still to come would be listed here: shown where recipes are offered, greyed out, not to be run. None just now.
PLANNED: List[dict] = []


def slug(name: str, taken) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", str(name).lower()).strip("-")[:40] or "recipe"
    out, k = base, 2
    while out in taken:
        out, k = f"{base}-{k}", k + 1
    return out


def check(recipe: Any) -> dict:
    """A recipe as it will be kept: every step a known measurement, its settings ones that exist (their values are
    checked when the step runs, against the project as it then stands). Raises RecipeError saying what is wrong."""
    if not isinstance(recipe, dict):
        raise RecipeError("a recipe is an object: {name, about, steps: [...]}")
    name = str(recipe.get("name") or "").strip()
    if not name:
        raise RecipeError("a recipe needs a name")
    steps = recipe.get("steps")
    if not isinstance(steps, list) or not steps:
        raise RecipeError("a recipe needs at least one step")
    if len(steps) > MAX_STEPS:
        raise RecipeError(f"a recipe holds {MAX_STEPS} steps at most")
    out_steps = []
    for i, st in enumerate(steps):
        where = f"step {i + 1}"
        if not isinstance(st, dict):
            raise RecipeError(f"{where}: a step is an object: {{meas, name, settings, load, ask, note, limit, onFail}}")
        unknown = [k for k in st if k not in STEP_KEYS and k != "title"]        # title: what public() adds, on its way back
        if unknown:
            raise RecipeError(f"{where}: no such field {unknown[0]!r}: a step has " + ", ".join(STEP_KEYS))
        m = st.get("meas")
        if m not in ST.MEASUREMENTS:
            raise RecipeError(f"{where}: no measurement {m!r}: " + ", ".join(ST.MEASUREMENTS))
        if m == "imp":
            raise RecipeError(f"{where}: Impedance needs the jig in place of a device: it runs on its own")
        settings = st.get("settings") or {}
        if not isinstance(settings, dict):
            raise RecipeError(f"{where}: settings is an object of groups: {{\"{m}\": {{...}}}}")
        for g, kv in settings.items():
            if g not in ST.SCHEMA or g in ("session", "analyzer", "limits"):
                raise RecipeError(f"{where}: settings can't set {g!r}: a step sets its measurement's group, or \"path\"")
            if not isinstance(kv, dict):
                raise RecipeError(f"{where}: settings.{g} is an object of settings")
            for k in kv:
                if k not in ST.SCHEMA[g]:
                    raise RecipeError(f"{where}: no setting {g}.{k}")
        load = st.get("load")
        if load is not None:
            try:
                load = float(load)
            except (TypeError, ValueError):
                raise RecipeError(f"{where}: load is a number of ohms, or left out") from None
            if not 0.1 <= load <= 1e6:
                raise RecipeError(f"{where}: load is between 0.1 Ω and 1 MΩ")
        limit = st.get("limit")
        if limit is not None and limit is not False:
            try:
                limit = float(limit)
            except (TypeError, ValueError):
                raise RecipeError(f"{where}: limit is a number, or left out") from None
            if m not in ST.SCHEMA["limits"]:
                raise RecipeError(f"{where}: {ST.TITLES[m]} has no limit to set")
        on_fail = st.get("onFail") or "continue"
        if on_fail not in FAIL_ACTIONS:
            raise RecipeError(f"{where}: onFail is \"continue\" or \"stop\"")
        out_steps.append({"name": str(st.get("name") or ST.TITLES[m]).strip()[:80], "meas": m, "settings": copy.deepcopy(settings),
                          "preset": str(st.get("preset") or "").strip()[:80], "load": load, "ask": str(st.get("ask") or "").strip()[:300],
                          "note": str(st.get("note") or "").strip()[:80], "limit": limit, "onFail": on_fail})
    session = recipe.get("session") or {}
    return {"name": name[:80], "about": str(recipe.get("about") or "").strip()[:1000], "needs": str(recipe.get("needs") or "").strip()[:300],
            "device": recipe.get("device") if recipe.get("device") in ("line", "amp", "headphone", "analyzer", "phono") else None,
            "session": {"dut": session["dut"]} if isinstance(session, dict) and session.get("dut") in ("none", "device") else {},
            "steps": out_steps}


def resolve(value: Any, settings: dict, prior: Optional[dict] = None) -> Any:
    """A step's setting as a plain value: {"timesLoad": x} is x times the project's load, {"ceiling": True} its ceiling,
    {"fromGain": {"mv": x, "else": y}} the output (dBV) the device gives for x mV in, from the gain a step before measured
    (`prior`: {"gainDb": ...} from the job's last Level & distortion run), `else` when none has."""
    if isinstance(value, dict):
        if "fromGain" in value:
            fg = value["fromGain"]
            gain = (prior or {}).get("gainDb")
            if gain is None:
                if "else" not in fg:
                    raise RecipeError("this step needs the device's gain from a Level & distortion step before it")
                return fg["else"]
            return round(20 * math.log10(float(fg["mv"]) / 1000.0) + float(gain), 3)
        if "timesLoad" in value:
            load = float((settings.get("session") or {}).get("load") or 0.0)
            if load <= 0:
                raise RecipeError("this step needs the load named on the Project page")
            return round(load * float(value["timesLoad"]), 6)
        if value.get("ceiling"):
            return ST.ceiling(settings)
        if "ratedDbv" in value:
            # {"ratedDbv": dB, "else": x}: the rated output (Project page) in dBV, that many dB up or down; `else` when
            # the project gives none
            from . import engine as E
            dbv = E.rated_dbv(settings)
            if dbv is None:
                if "else" not in value:
                    raise RecipeError("this step needs the rated output on the Project page")
                return value["else"]
            return round(dbv + float(value["ratedDbv"]), 3)
        if "rated" in value:
            # {"rated": dB, "unit": "W" | "V", "else": x}: the rated output (Project page) that many dB up or down, in watts
            # or volts; `else` when the project gives none
            from . import engine as E
            dbv = E.rated_dbv(settings)
            if dbv is None:
                if "else" not in value:
                    raise RecipeError("this step needs the rated output on the Project page")
                return value["else"]
            dbv += float(value["rated"])
            if value.get("unit", "V") == "W":
                load = float((settings.get("session") or {}).get("load") or 0.0)
                if load <= 0:
                    raise RecipeError("this step needs the load named on the Project page")
                return float(f"{10 ** (dbv / 10) / load:.4g}")
            return float(f"{10 ** (dbv / 20):.4g}")
        raise RecipeError(f"a setting's value is a plain one, {{\"timesLoad\": x}}, {{\"ceiling\": true}} or {{\"rated\": dB, ...}}, not {value!r}")
    return value


def step_patch(step: dict, settings: dict, prior: Optional[dict] = None) -> Dict[str, dict]:
    """The settings patch a step applies before it runs, its relative values worked out against the project (and the
    job's earlier results, `prior`)."""
    return {g: {k: resolve(v, settings, prior) for k, v in kv.items()} for g, kv in (step.get("settings") or {}).items()}


def public(recipe: dict) -> dict:
    """A recipe for the window and the API: what it is, and its steps with their measurement's title."""
    out = {k: copy.deepcopy(recipe.get(k)) for k in ("id", "name", "kind", "device", "about", "needs", "session", "from")}
    out["steps"] = [dict(copy.deepcopy(st), title=ST.TITLES.get(st["meas"], st["meas"])) for st in recipe.get("steps") or []]
    return out
