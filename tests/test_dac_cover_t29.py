"""[design 13.3, T29] (idle tones): "A simulated DAC with an idle tone that moves with the DC offset, its lines
under the spectrum's floor, is found by X8's sweep in the waveform and the autocorrelation; a simulated DAC without
one is not accused."

The idle tone is the simulator's own (dac.sim.dac, idle_tone with "harmonics", "from_harmonic", "from_lsb" and
"to_lsb"): a pattern repeating at |base_hz + hz_per_lsb x the DC offset| whose power is spread over the harmonics 40
to 400 of that frequency, each line at a level under the per-bin floor of the spectrum X8 reads, sounding only while
the offset lies in the top quarter of the slow sweep's span (as a DAC whose idle tone shows only over a narrow span
of offsets, [Dunn AN-5 pp. 107-108]). A sine cannot be the case: one line under the per-bin floor carries too little
power to move the waveform's statistics or the autocorrelation at any offset (the autocorrelation shows a repeating
pattern a spectrum hides [Norsworthy & Rich 1993, III]). X8 ([design 10.2 X8]; dac.meas.lowlevel.x8_idle_tones, as
it is) reads [design 5.3]'s slow offset sweep played on that DAC, captured with the analyzer's white floor, and the
same sweep on a DAC without the tone. The simulated idle pattern and its levels are the program's own [design 13.1].

The case can fail: X8 that reads only the spectrum finds nothing (the lines are asserted under the floor, and the
spectrum's own reading is a "<" bound); the waveform's or the autocorrelation's count reading zero fails it; an
accusation of the clean DAC, or of offsets where the pattern does not sound, fails it."""
import math
import os

import numpy as np
import pytest

from dac import signals
from dac import spectra as S
from dac.capture import lowest_range, peak_dbv
from dac.clock import coherent as C
from dac.clock import resample as RS
from dac.meas import lowlevel as M
from dac.model import Capture, ClockFit, MeasInput, Part, spec
from dac.sim.dac import NOISE_BAND_HZ, SimulatedDac, capture, lines_of
from conftest import run_native_dir  # noqa: E402

RATE = 48000
T0 = 0.25                       # the capture starts this long after the play, clear of the filter's start transient
SECONDS = 6.0                   # six cycles of the 1 Hz sweep: about 1.4 s at each end of its span
FULL_SCALE_V = 2.0
ANALYZER_DBV = -116.0           # the analyzer's white floor in 20 Hz to 20 kHz ([design 2.2]'s 0 dBV range)
PEAK_LSB = 65536                # the slow sweep's peak at 24 bits, -42 dBFS
SPAN_FROM_LSB = PEAK_LSB / 2.0  # the pattern sounds only in the sweep's top quarter: two of X8's eight offset bins
LINE_DBFS = -156.0              # each line: -150 dBV at a 2 V DAC, under the per-bin floor (about -148.3 dBV)
IDLE = {"base_hz": 20.0, "hz_per_lsb": 10.0 / PEAK_LSB, "harmonics": 400, "from_harmonic": 40, "dbfs": LINE_DBFS,
        "from_lsb": SPAN_FROM_LSB, "to_lsb": 2.0 * PEAK_LSB}


@pytest.fixture(scope="module", autouse=True)
def _native_dir(tmp_path_factory):
    # the resampler may build the compiled library: never under the home folder
    old = os.environ.get("TIMBRESCOPE_NATIVE_DIR")
    os.environ["TIMBRESCOPE_NATIVE_DIR"] = run_native_dir()
    yield
    if old is None:
        os.environ.pop("TIMBRESCOPE_NATIVE_DIR", None)
    else:
        os.environ["TIMBRESCOPE_NATIVE_DIR"] = old


def _x8(dac):
    """[design 5.3]'s slow offset sweep (alone, dithered at 24 bits) played on dac, captured with the analyzer's floor,
    analysed onto the DAC's grid and read by X8."""
    sig = signals.make(spec("slow-sweep", RATE, bits=24, params={"peak_lsb": PEAK_LSB}))
    dac.play(rate=RATE, bits=24, frames=sig.frames, lines=lines_of(sig), start_s=0.0)
    periods = max(2, int(math.ceil(SECONDS * RATE / sig.period)))
    n = int(math.ceil(periods * sig.period / RATE * RATE * 1.001)) + 1024
    left, right = capture(dac, RATE, T0, n, analyzer_noise_dbv=ANALYZER_DBV)
    cf = ClockFit.of(RATE, RATE, a0=T0, source="unity")
    rng = lowest_range(peak_dbv(max(float(np.max(np.abs(left))), float(np.max(np.abs(right))), 1e-6)))
    cap = Capture(fs=RATE, left=left, right=right, input_range=rng, overloaded=False, spec=sig.spec,
                  digest=sig.digest, meta={})
    g = RS.to_grid(cap, cf, sig.period, RATE, periods=periods, kind="pcm")
    part = Part(name="slow", spec=sig.spec, sent=sig, capture=cap, grid=g, split=C.split(g, sig))
    return M.x8_idle_tones(MeasInput(parts={"slow": part}, settings={"dac": {}, "mainsHz": 50.0,
                        "path": {"extL": 0.0, "extR": 0.0}}))


def _get(res, key, ch=None):
    r = res.reading(key, ch)
    assert r is not None, (key, ch, [x.key for x in res.readings])
    return r


def test_t29_an_idle_tone_moving_with_the_offset_under_the_floor_is_found_in_the_waveform_and_autocorrelation():
    dac = SimulatedDac(full_scale_v=FULL_SCALE_V, idle_tone=IDLE)
    # the tone moves with the DC offset by its stated law, across the span where it sounds
    assert dac.idle_tone_hz(SPAN_FROM_LSB) == pytest.approx(25.0) and dac.idle_tone_hz(PEAK_LSB) == pytest.approx(30.0)
    assert dac.idle_tone_lines(PEAK_LSB)[0] == pytest.approx(40 * 30.0) and dac.idle_tone_lines(0.0) == []
    res = _x8(dac)
    # dBFS re a full-scale sine [AES17 3.12.3]: its RMS is the RMS's
    line_dbv = LINE_DBFS + 20 * math.log10(FULL_SCALE_V)
    for ch in "LR":
        o = res.record["idle"]["slow"][ch]
        sp = o["spectrum"]
        # its lines under the spectrum's floor: each line, wherever it stands, is under the analyzer's white noise
        # alone in one bin of the spectrum X8 reads (its window's noise bandwidth), by more than half a decibel
        nb = int(round(RATE / sp["binHz"]))
        floor_dbv = (ANALYZER_DBV + 10 * math.log10(sp["binHz"] / NOISE_BAND_HZ)
                     + 10 * math.log10(S.nbw_bins(S.window(M.JITTER_WINDOW, nb))))
        assert line_dbv < floor_dbv - 0.5, (line_dbv, floor_dbv)
        # ... so the spectrum finds nothing: its reading is a bound
        assert _get(res, "idleLines:slow", ch).value == 0, sp
        assert _get(res, "idleSpectrum:slow", ch).bound == "<"
        # found in the waveform and in the autocorrelation
        assert _get(res, "idleWaveform:slow", ch).value >= 1, o["bins"]
        assert _get(res, "idleAutocorr:slow", ch).value >= 1, o["bins"]
        # ... only at the offsets where it sounds: the DAC is not accused at the others
        for bb in o["bins"]:
            if bb is None:
                continue
            sounds = bb["hi"] > SPAN_FROM_LSB
            if not sounds:
                assert not bb["waveform"] and not bb["autocorr"], bb
        top = [bb for bb in o["bins"] if bb is not None and bb["lo"] >= SPAN_FROM_LSB]
        assert top and all(bb["waveform"] and bb["autocorr"] for bb in top), top
    assert "stands out" in res.summary


def test_t29_a_dac_without_an_idle_tone_is_not_accused():
    res = _x8(SimulatedDac(full_scale_v=FULL_SCALE_V))
    for ch in "LR":
        for key in ("idleLines:slow", "idleWaveform:slow", "idleAutocorr:slow"):
            assert _get(res, key, ch).value == 0, (key, ch, res.record["idle"]["slow"][ch])
    assert res.summary == "Idle tones: nothing found."
