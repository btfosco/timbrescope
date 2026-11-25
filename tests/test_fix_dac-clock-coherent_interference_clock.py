"""Lines near mains multiples and the USB frame rates are marked on the grid's clock [design 8.3].

On the DAC's grid (dac.clock.resample) one ratio moves every line the DAC made; it does not move mains hum, the USB
frame-rate lines or the analyzer's own. Those arrive at their analyzer-side frequency divided by the fitted clock ratio
(dt/ds of dac.model.ClockFit), so a line of the list is marked "may include mains" where it comes within the fit's
resolution of that mapped frequency, not of the nominal one. The records are planted here on the grid, the interference
placed at the grid time the clock fit gives for its analyzer-side cycles."""
import math

import numpy as np

from dac.clock import coherent as C
from dac.model import ClockFit, GridRecord, Line, LineFit

RATE = 48000
G = 192000
F1 = 3996.5                     # 7 993 cycles in 2 s
SECONDS = 2


def _record(fit, interference_hz):
    """A distortion-free F1 tone on the grid (2 s, one period) and, analyzer side, a line at interference_hz."""
    n = G * SECONDS
    t_dac = np.arange(n) / G                                   # grid sample m is at DAC time m / G (start_t 0)
    s = fit.capture_frame(t_dac) / fit.fs_capture             # the analyzer's seconds at those instants
    x = 0.5 * np.cos(2.0 * math.pi * ((F1 * t_dac) % 1.0))
    x = x + 1e-4 * np.cos(2.0 * math.pi * ((interference_hz * s) % 1.0) + 0.7)
    g = GridRecord(fs=G, left=x, right=x.copy(), period=n, periods=1, fit=fit, start_t=0.0)
    sent = [Line(freq=F1, cycles=int(F1 * SECONDS), amp=0.5, phase=0.0, channel="L", role="tone")]
    return g, C.line_list(sent, RATE, G)


def _h2(sp, ch="L"):
    return [lf for lf in sp.lines[ch] if lf.line.role == "harmonic" and lf.line.order == 2][0]


def test_usb_line_on_the_analyzers_clock_marks_the_harmonic_it_lands_on():
    # ratio 8000 / 7993: the 8 kHz USB line lands on the grid at 7 993 Hz, the second harmonic of 3 996.5 Hz
    fit = ClockFit.of(G, RATE, ppm=(8000.0 / 7993.0 - 1.0) * 1e6, source="planted")
    g, lst = _record(fit, 8000.0)
    sp = C.split(g, None, lines=lst, mains=())               # no mains: the USB line alone
    h2 = _h2(sp)
    assert abs(h2.line.freq - 7993.0) < 1e-9
    assert h2.may_include_mains
    # with the mains too, the mapped 80th multiple of 50 Hz (4 kHz on the analyzer) lands on the tone
    sp = C.split(g, None, lines=lst)
    tone = [lf for lf in sp.lines["L"] if lf.line.role == "tone"][0]
    assert tone.may_include_mains and _h2(sp).may_include_mains


def test_on_a_unity_clock_the_same_harmonic_is_not_marked():
    # control: the clocks agree, the USB line stays at 8 kHz, 7 Hz (14 bins) from the harmonic
    fit = ClockFit.of(G, RATE, source="unity")
    g, lst = _record(fit, 8000.0)
    assert not _h2(C.split(g, None, lines=lst, mains=())).may_include_mains


def test_drift_widens_the_mapped_line_over_the_record():
    # the ratio runs from 1 at the start to 8000 / 7993 at the end of a 2 s record: the 8 kHz line sweeps the grid from
    # 8 000 Hz down to 7 993 Hz, so a line anywhere between may hold it; the mapped line at the record's middle alone
    # would be 3.5 Hz from either end
    drift = (8000.0 / 7993.0 - 1.0) * 1e6 / SECONDS
    fit = ClockFit.of(G, RATE, drift_ppm_per_s=drift, source="planted")
    n = G * SECONDS

    def lf(f):
        return LineFit(Line(freq=f, cycles=0, amp=0.0, phase=0.0, channel="L"), 1e-3, 0.0)

    got = C.mains_marks([lf(7993.0), lf(7996.0), lf(8000.0), lf(7990.0)], G, n, mains=(), clock=fit, start_t=0.0)
    assert [m.may_include_mains for m in got] == [True, True, True, False]


# ---- a period average gives back the bins the interference lies on, on the grid's clock ----------------------------------

UP = G // RATE
PERIOD = 1015                   # DAC frames: a bin every 47.29 Hz, bin 169 at 7 992.1 Hz
PERIODS = 66
PPM = 1000.0                    # the 8 kHz USB line on the grid at 8000 / 1.001 = 7 992.0 Hz, on bin 169


def _period_record(sent_bin_r):
    """66 periods on the grid at +1000 ppm: on L a period-locked tone on bin 10; on R a sent tone on sent_bin_r; on
    both, analyzer side, 1 mV of the 8 kHz USB frame-rate line."""
    fit = ClockFit.of(G, RATE, ppm=PPM, source="planted")
    pg = PERIOD * UP
    n = pg * PERIODS
    t_dac = np.arange(n) / G
    s = fit.capture_frame(t_dac) / fit.fs_capture
    usb = 1e-3 * np.cos(2.0 * math.pi * ((8000.0 * s) % 1.0) + 0.7)
    f10 = 10 * G / pg
    fr = sent_bin_r * G / pg
    left = 0.1 * np.cos(2.0 * math.pi * ((f10 * t_dac) % 1.0)) + usb
    right = 1e-3 * np.cos(2.0 * math.pi * ((fr * t_dac) % 1.0) + 0.3) + usb
    g = GridRecord(fs=G, left=left, right=right, period=pg, periods=PERIODS, fit=fit, start_t=0.0)
    sent = [Line(freq=f10, cycles=10, amp=0.1, phase=0.0, channel="L", role="tone"),
            Line(freq=fr, cycles=sent_bin_r, amp=1e-3, phase=0.3, channel="R", role="tone")]
    return g, sent, pg


def _bin_amp(x, pg, k):
    return 2.0 * abs(np.fft.rfft(x[:pg])[k]) / pg


def test_period_average_gives_the_clock_shifted_usb_line_back_to_the_remainder():
    g, sent, pg = _period_record(169)
    sp = C.split(g, None, lines=sent, method="period-average")
    # L sends nothing on bin 169: the USB line there goes to the remainder, the tone on bin 10 stays coherent
    assert _bin_amp(sp.coherent["L"], pg, 169) < 1e-5, _bin_amp(sp.coherent["L"], pg, 169)
    assert abs(_bin_amp(sp.coherent["L"], pg, 10) - 0.1) < 1e-6
    usb_left = np.sqrt(2.0 * np.mean(sp.remainder["L"] ** 2))
    assert abs(usb_left - 1e-3) < 1e-4, usb_left
    # R sends a line on bin 169: that bin is kept, the sent line in the coherent part (with what of the USB line
    # averaged in with it), and its fit is marked
    assert _bin_amp(sp.coherent["R"], pg, 169) > 0.5e-3
    r = [lf for lf in sp.lines["R"] if lf.line.channel == "R" and lf.line.amp > 0][0]
    assert r.may_include_mains


def test_period_average_bins_on_a_unity_clock_are_unchanged():
    # control: with the clocks agreeing the nominal and the mapped lists are one, and 8 kHz is 7.9 Hz (11 record bins)
    # from bin 169, so nothing is given back there
    pg = PERIOD * UP
    n = pg * PERIODS
    nominal = C.mains_bins(pg, G, n)
    assert 169 not in set(nominal.tolist())
    assert np.array_equal(C.mains_bins(pg, G, n, clock=ClockFit.of(G, RATE, source="unity")), nominal)
    assert 169 in set(C.mains_bins(pg, G, n, clock=ClockFit.of(G, RATE, ppm=PPM, source="planted")).tolist())
