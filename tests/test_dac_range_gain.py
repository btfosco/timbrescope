"""A DAC run's input range read from the pilot (Test files) is picked from the level on the analyzer's inputs (0.41.0):
the recordings are in volts at the device (the driver divides them by the Probe / preamp gain), so each input's gain
before it is put back before the larger is taken, as Square & triangle response's range does. In 0.40.0 a +20 dB
preamp left the range 20 dB low. With no gain entered nothing changes."""
import types

import numpy as np
import pytest

from app import dacsource as DS
from dac import capture as CP
from dac import run as RUN
from dac import thresholds as T

FS = 48000


def pilot(amp, n=FS // 10):
    return amp * np.sin(2 * np.pi * T.PILOT_HZ * np.arange(n) / FS)


def listener(ext):
    lst = DS._FileListener.__new__(DS._FileListener)
    lst.qa = types.SimpleNamespace(ext_db=ext, input_range=42)
    lst.fs, lst.ch, lst._span_top, lst._pilot_seen, lst.d, lst.levels = FS, None, False, None, {}, {}
    return lst


@pytest.mark.parametrize("ext", [(0.0, 0.0), (0.0, 20.0), (20.0, 20.0), (-20.0, 0.0)])
def test_the_pilot_s_level_and_peak_are_put_back_on_the_inputs(ext, monkeypatch):
    left, right = pilot(1.0), pilot(0.5)                  # volts at the device
    on_inputs = max(1.0 * 10 ** (ext[0] / 20), 0.5 * 10 ** (ext[1] / 20))
    lst = listener(ext)
    assert DS._FileListener._pilot_rms(left, right, FS, ext) == pytest.approx(on_inputs / np.sqrt(2), rel=0.02)
    assert DS._FileListener._pilot_rms(left, right, FS) == pytest.approx(1.0 / np.sqrt(2), rel=0.02)   # (the onset's own)
    lst._record = lambda n: types.SimpleNamespace(left=left, right=right, overloaded=False)
    rms, peak, _ = lst._probe([])
    assert peak == pytest.approx(on_inputs, rel=0.01) and rms == pytest.approx(1.0 / np.sqrt(2), rel=0.02)
    # the pilot's level known before it plays, from each channel's full scale at the device (L2 by channel, raised by
    # L1), each with its own gain: the larger on the inputs; with only one L2 kept, that one behind the input with the
    # most gain (as earlier versions took it, so a run with no gain entered reads as on main). (0.40.0 took L2, the
    # quieter channel's, with no gain.)
    sent = types.SimpleNamespace()
    lst.levels = {"l1Dbfs": 0.0, "l2V": 1.0, "l2VByChannel": {"L": 1.0, "R": 2.0}}
    want = max(1.0 * 10 ** (ext[0] / 20), 2.0 * 10 ** (ext[1] / 20)) * 10 ** (T.PILOT_DBFS / 20) * np.sqrt(2)
    assert lst._pilot_peak_known(sent) == pytest.approx(want)
    lst.levels = {"l1Dbfs": 0.0, "l2V": 1.0}
    assert lst._pilot_peak_known(sent) == pytest.approx(1.0 * 10 ** (max(ext) / 20) * 10 ** (T.PILOT_DBFS / 20) * np.sqrt(2))


@pytest.mark.parametrize("ext,clipped", [((0.0, 0.0), False), ((-20.0, 0.0), True), ((0.0, -20.0), False)])
def test_a_clipped_pilot_is_told_on_the_analyzer_s_volts(ext, clipped):
    """Whether the pilot reached the analyzer's full scale: each input's volts put back on the analyzer (its gain before
    it) before the record's own full scale is worked out. The record clipped; IN L's signal is the louder at the device,
    but behind -20 dB IN R's pilot is the louder on the analyzer, at its full scale: the pilot clipped (0.40.0 read it
    whole, from the device's volts). With no gain, or the divider before IN R, the clip was the signal's."""
    n = 4000
    pil = np.r_[np.full(n // 2, 1.0), np.zeros(n // 2)]                    # the pilot, then the signal
    left = np.r_[np.zeros(n // 2), np.full(n // 2, 5.0)]                   # IN L: the signal, 5 V at the device
    right = pil.copy()                                                     # IN R: the pilot, 1 V at the device
    lst = listener(ext)
    rec = types.SimpleNamespace(left=left, right=right, overloaded=True, adc_peak_fraction=1.0)
    hr = types.SimpleNamespace(pilot_end=n // 2)
    lst.fs = n / 2 / T.PILOT_S                                             # (the pilot's whole length before its end)
    assert lst._pilot_clipped(rec, hr) is clipped


def test_a_preamp_s_gain_raises_the_range_the_pilot_asks_for():
    left, right = pilot(1.0), pilot(1.0)
    bare = listener((0.0, 0.0))
    bare._record = lambda n: types.SimpleNamespace(left=left, right=right, overloaded=False)
    pre = listener((20.0, 20.0))
    pre._record = bare._record
    p0, p20 = bare._probe([])[1], pre._probe([])[1]
    assert CP.lowest_range(CP.peak_dbv(p20)) >= CP.lowest_range(CP.peak_dbv(p0)) + 18


def test_the_span_s_peaks_are_shared_by_the_inputs_as_the_analyzer_reads_them():
    """dac.run's split of the analyzer's reported peak between the signal and the pilots: by each input's volts on the
    inputs, so the louder at the analyzer decides it, not the louder at the device."""
    r = RUN.Runner.__new__(RUN.Runner)
    r.qa = types.SimpleNamespace(ext_db=(0.0, 20.0))
    r._peak_v = lambda rec: 10.0
    left = np.r_[np.full(100, 1.0), np.full(100, 0.2)]      # IN L: the pilot loud at the device, the signal quiet
    right = np.r_[np.full(100, 0.1), np.full(100, 0.5)]     # IN R, behind +20 dB: 1 V then 5 V on the input
    sig, pil = r._span_peaks(types.SimpleNamespace(left=left, right=right), (100, 200))
    assert sig == pytest.approx(10.0) and pil == pytest.approx(2.0)
