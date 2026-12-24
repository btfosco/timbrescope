"""[design F4/F5 5; design 7.3]: a run's record states the averages each reading rests on, the effective number
counting. A low-pass band sum (dac.clock.coherent.band_sum's lowpass) reads the remainder in blocks long enough to
keep a 20 Hz line's main lobe whole [AES17 5.2.5]; on a short record those blocks are longer than the default and so
fewer. The checks K1 and K5, which read THD+N, dynamic range and idle noise through that low-pass, name the block they
used in their record's "remainderBlocks", so the part's points list it beside the default block's.

A 1000 Hz tone at 48 kHz played for one period (20015 frames, 0.417 s) on a 192 kHz grid: 80060 samples, default block
16384, low-pass block 32768 (192000 x 2.5 / 20 = 24000, the next power of two). Three periods (240180 samples): both
32768, nothing to add. Simulated DAC and analyzer only."""
import os

import numpy as np
import pytest

from app import dacanalyse as DA
from dac import meas
from dac import signals
from dac.clock import coherent as C
from dac.meas import checks as K
from dac.model import Capture, MeasInput, spec
from dac.run import analyse_part
from dac.sim.dac import SimulatedDac, capture, lines_of
from conftest import run_native_dir  # noqa: E402

RATE = 48000
FS = 192000
FULL_V = 2.0


@pytest.fixture(scope="module", autouse=True)
def _native_dir(tmp_path_factory):
    old = os.environ.get("TIMBRESCOPE_NATIVE_DIR")
    os.environ["TIMBRESCOPE_NATIVE_DIR"] = run_native_dir()
    yield
    if old is None:
        os.environ.pop("TIMBRESCOPE_NATIVE_DIR", None)
    else:
        os.environ["TIMBRESCOPE_NATIVE_DIR"] = old


def _part(name, level, periods, seed=1, fit=None):
    sig = signals.make(spec("sine", RATE, level=level, freq=1000.0))
    dac = SimulatedDac(filter="sharp", noise_v=3e-6)
    dac.play(rate=sig.spec.rate, bits=sig.spec.bits, frames=sig.frames, lines=lines_of(sig), start_s=0.0)
    n = int((periods * sig.period / sig.spec.rate + 0.02) * FS)
    left, right = capture(dac, FS, 0.1, n, analyzer_noise_dbv=-116.0, seed=seed)
    cap = Capture(fs=FS, left=left, right=right, input_range=6, overloaded=False, spec=sig.spec, digest=sig.digest,
                  meta={"plan": {"periods": periods}})
    return analyse_part(name, sig, cap, fit=fit)


def _inp(parts):
    st = {"dac": {"supply": "the maker's own", "control": "No volume control"}, "mainsHz": 50.0,
                        "path": {"extL": 0.0, "extR": 0.0}}
    return MeasInput(parts=dict(parts), settings=st, analyzer=None, l1_dbfs=0.0, l2_v=FULL_V, record={})


def _parts(periods):
    t1 = _part("t1", -1.0, periods)
    t60 = _part("t60", -60.0, periods, seed=2, fit=t1.grid.fit)
    return {"t1": t1, "t60": t60}


@pytest.fixture(scope="module")
def short():
    return _parts(1)


@pytest.fixture(scope="module")
def long():
    return _parts(3)


@pytest.mark.parametrize("proc", ["checks.k1_analyzer", "checks.k5_chain"])
def test_a_short_record_s_low_pass_block_is_in_the_record_and_the_points(short, proc):
    t1 = short["t1"]
    n, fs = len(t1.split.remainder["L"]), int(t1.grid.fs)
    default, lp = C.remainder_block(n, fs), C.remainder_block(n, fs, lo=K.LOW_HZ)
    assert (n, default, lp) == (80060, 16384, 32768)
    res = meas.run(proc, _inp(short))
    assert not res.readings[0].is_dash, res.readings[0]
    got = res.record.get("remainderBlocks")
    assert got == {name: {"L": [lp], "R": [lp]} for name in ("t1", "t60")}, got
    # the part's points carry the low-pass block beside the default one, with its own (fewer) averages
    points = {name: DA._remainder_points(p) for name, p in short.items()}
    DA._own_blocks([res], short, points)
    e = points["t1"]
    assert e["remainderPoints"] == default and e["remainderBlocks"] == 8
    own = [o for o in e["ownBlocks"] if o["procedure"] == proc]
    assert len(own) == 1 and own[0]["remainderPoints"] == lp and own[0]["remainderBlocks"] == 3, own
    assert own[0]["effectiveAverages"] < e["effectiveAverages"]


@pytest.mark.parametrize("proc", ["checks.k1_analyzer", "checks.k5_chain"])
def test_a_long_record_reads_the_default_block_and_adds_nothing(long, proc):
    t1 = long["t1"]
    n, fs = len(t1.split.remainder["L"]), int(t1.grid.fs)
    assert C.remainder_block(n, fs) == C.remainder_block(n, fs, lo=K.LOW_HZ) == 32768
    res = meas.run(proc, _inp(long))
    assert not res.readings[0].is_dash, res.readings[0]
    assert "remainderBlocks" not in res.record


def test_the_low_pass_still_reads_a_20_hz_line_whole_on_a_short_record():
    """The earlier fault stays fixed: a 1 V RMS 20 Hz line on 0.5 s at 96 kHz reads 0 dB within 0.1 dB through the
    low-pass [AES17 5.2.5], in the longer block it names."""
    from dac.model import Split
    fs, n = 96000, 48000
    x = np.sqrt(2.0) * np.sin(2.0 * np.pi * 20.0 * np.arange(n) / fs + 0.3)
    z = np.zeros(n)
    sp = Split(method="period-average", lines={"L": [], "R": []}, coherent={"L": z, "R": z},
               remainder={"L": x, "R": z})
    p = C.band_sum(sp, "L", K.LOW_HZ, 20000.0, fs=fs, lowpass=True)
    assert abs(10.0 * np.log10(p)) < 0.1
    assert C.remainder_block(n, fs, lo=K.LOW_HZ) == 16384 > C.remainder_block(n, fs) == 8192


def test_the_low_pass_block_of_a_half_second_at_96_khz():
    """0.5 s at 96 kHz (48000 samples): the default reads 8192-point blocks, the low-pass 16384-point ones, fewer
    averages; at 1.4 s the two are the same and nothing is named."""
    assert C.lowpass_block(48000, 96000, K.LOW_HZ) == 16384
    assert C.lowpass_block(int(1.4 * 96000), 96000, K.LOW_HZ) is None
    d = DA._remainder_averages(48000, 96000, DA.REMAINDER_WINDOW)
    lp = DA._remainder_averages(48000, 96000, DA.REMAINDER_WINDOW, 16384)
    assert d[0] == 8192 and lp[0] == 16384 and lp[3] < d[3]
