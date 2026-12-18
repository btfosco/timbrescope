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
    # the pilot's level known before it plays, from the DAC's full scale at the device: behind the input with the most gain
    monkeypatch.setattr(DS, "full_scale_volts", lambda d, levels: (2.0, "levels"))
    sent = types.SimpleNamespace()
    assert lst._pilot_peak_known(sent) == pytest.approx(2.0 * 10 ** (T.PILOT_DBFS / 20) * np.sqrt(2) * 10 ** (max(ext) / 20))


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
