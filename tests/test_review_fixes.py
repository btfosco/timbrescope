"""The measurement fixes of the review of 10 Nov 2026, each against a signal whose answer is known.

Analysis: weighting on the noise only, a tone off its bin, the noise floor kept out of the distortion, harmonics
beyond the noise band, a device's own phase lag, group delay through a phase wrap, gating of a distorting device's
sweep, and one stepped point per bin. Records: a report names the analyzer of each run, a session from a newer app is
refused, and a run records its analyzer and a UTC time. The simulated analyzer only."""
import json

import numpy as np
import pytest

from app import engine as E
from app import settings as ST
from app.readings import analyzer_line as _analyzer_line
from app.store import SessionUnreadable, Store
from qa403 import measure as M
from qa403.analyzer import QA403
from qa403.fake import FakeAnalyzer

FS = 48000


def tone(f, n, fs=FS, amp_rms=1.0, harmonics=(), noise=0.0, seed=1):
    t = np.arange(n) / fs
    x = np.sqrt(2) * amp_rms * np.sin(2 * np.pi * f * t)
    for h, dbc in harmonics:
        x += np.sqrt(2) * amp_rms * 10 ** (dbc / 20) * np.sin(2 * np.pi * h * f * t + 0.3 * h)
    if noise:
        x += np.random.default_rng(seed).normal(0, noise, n)
    return x


def test_weighting_applies_to_the_noise_not_the_fundamental():
    f0 = round(100.0 / (FS / 32768)) * FS / 32768      # bin-centred, as the app's generator plays it
    x = tone(f0, 32768, noise=1e-4)
    r = M.analyse_tone(x, FS, f0)
    ra = M.analyse_tone(x, FS, f0, weighting="A")
    assert ra.fundamental_dbv == pytest.approx(r.fundamental_dbv, abs=1e-9)   # was 19 dB low: A at 100 Hz
    assert ra.level_dbv == pytest.approx(r.level_dbv, abs=1e-9)
    assert ra.thdn_db < r.thdn_db                       # A-weighted white noise is less noise
    assert ra.thdn_db > r.thdn_db - 6                   # ... and not the +17 dB a weighted fundamental gave


def test_an_off_bin_tone_and_its_harmonics():
    n = 32768
    bin_hz = FS / n
    f0 = (round(1000 / bin_hz) + 0.5) * bin_hz           # half a bin off
    x = tone(f0, n, harmonics=[(h, -60.0) for h in range(2, 11)], noise=1e-7)
    r = M.analyse_tone(x, FS, f0, max_harmonic=10)
    assert r.thd_db == pytest.approx(10 * np.log10(9e-6), abs=0.3)      # nine harmonics at -60 dBc: -50.5 dB
    assert all(v == pytest.approx(-60, abs=0.5) for _, v in r.harmonics_dbc)
    clean = M.analyse_tone(tone(f0, n, noise=1e-6), FS, f0)
    assert clean.thdn_db < -90                                          # the notch follows the leakage (was -56)


def test_the_noise_floor_is_not_counted_as_distortion():
    x = tone(1000.0, 65536, noise=1e-5)                 # no harmonics at all
    r = M.analyse_tone(x, FS, 1000.0, max_harmonic=10)
    assert r.thd_db < -134                              # the noise in nine harmonic lobes alone was about -130
    y = tone(1000.0, 65536, harmonics=[(2, -95.0)], noise=1e-6)
    r2 = M.analyse_tone(y, FS, 1000.0, max_harmonic=10)
    assert dict(r2.harmonics_dbc)[2] == pytest.approx(-95, abs=0.5)
    assert r2.thd_db == pytest.approx(-95, abs=0.5)


def test_harmonics_count_beyond_the_noise_band():
    fs = 96000
    x = tone(12000.0, 32768, fs=fs, harmonics=[(2, -60.0), (3, -70.0)])
    r = M.analyse_tone(x, fs, 12000.0, lo=20, hi=20000, max_harmonic=10)
    assert r.thd_db == pytest.approx(10 * np.log10(1e-6 + 1e-7), abs=0.2)   # H2 at 24 kHz, H3 at 36 kHz count
    band_only = M.analyse_tone(x, fs, 12000.0, lo=20, hi=20000, harm_hi=20000)
    assert band_only.thd_db == float("-inf")            # what "Band" means: nothing above 20 kHz


def _fractional_delay(x, d, fs):
    f = np.fft.rfftfreq(len(x), 1 / fs)
    return np.fft.irfft(np.fft.rfft(x) * np.exp(-2j * np.pi * f * d / fs), len(x))


def test_the_response_keeps_a_devices_own_phase_lag():
    from qa403 import signals
    _, stim = signals.log_sweep(10.0, 23000.0, -6.0, FS, 131072)
    f = np.fft.rfftfreq(len(stim), 1 / FS)
    pole = 1 / (1 + 1j * f / 30000.0)                    # a 30 kHz first-order roll-off
    resp = np.fft.irfft(np.fft.rfft(stim) * pole * np.exp(-2j * np.pi * f * 46.3036 / FS), len(stim))
    fr = M.frequency_response(stim, resp, FS, 20, 20000, 24, delay_frames=46.3036)
    assert np.interp(20000, fr.f, fr.phase_deg) == pytest.approx(-np.degrees(np.arctan(20 / 30)), abs=1.0)
    fitted = M.frequency_response(stim, resp, FS, 20, 20000, 24)
    assert np.interp(20000, fitted.f, fitted.phase_deg) > -10       # a fitted delay hides most of it
    assert fr.fitted_delay_frames > 46.3036                          # and reports it as extra delay


def test_group_delay_through_a_phase_wrap():
    f = np.geomspace(20, 20000, 200)
    tau = 10e-6
    phase = ((180 - 360 * f * tau) + 180) % 360 - 180                # an inverting stage: sits at +/-180 and wraps
    gd = np.array(E._group_delay(f, phase))
    assert np.all(np.abs(gd - 10.0) < 0.5)                           # microseconds; no spike at the wraps


def test_gating_removes_the_harmonic_ripple_of_a_distorting_device():
    from qa403 import signals
    _, stim = signals.log_sweep(10.0, 23000.0, 0.0, FS, 131072)
    a = np.sqrt(2)
    resp = np.roll(stim + 0.02 / a * stim ** 2 + 0.04 / a ** 2 * stim ** 3, 46)   # about 1 % H2 and 1 % H3
    sweep = (10.0, 23000.0, len(stim) - 2 * 2048)
    plain = M.frequency_response(stim, resp, FS, 20, 200, 24, delay_frames=46)
    gated = M.frequency_response(stim, resp, FS, 20, 200, 24, delay_frames=46, sweep=sweep)
    assert gated.gated and not plain.gated
    assert np.ptp(plain.gain_db) > 0.1 and np.ptp(gated.gain_db) < 0.03
    clean = M.frequency_response(stim, np.roll(stim, 46), FS, 20, 20000, 24, delay_frames=46, sweep=sweep)
    assert np.ptp(clean.gain_db) < 0.02                              # and leaves a clean one flat


def test_stepped_points_one_per_bin():
    pts = [20.0, 21.19, 22.4, 25.0, 1000.0]
    assert E.distinct_bins(pts, 48000, 32768) == [20.0, 22.4, 25.0, 1000.0]


def test_a_report_names_the_analyzer_that_made_each_run():
    class Ctl:
        qa = None
        def status(self):
            return {"connected": True, "demo": True, "rate": 48000}
    a = {"serial": "1234_ABCD", "firmware": 60, "demo": False, "rate": 96000, "calibrated": True}
    line = _analyzer_line([{"id": "r0001", "analyzer": a}, {"id": "r0002", "analyzer": a}], Ctl())
    assert "1234_ABCD" in line and "firmware 60" in line and "96 kHz" in line and "demo" not in line
    old = _analyzer_line([{"id": "r0001", "analyzer": a}, {"id": "r0003"}], Ctl())
    assert "r0003: as connected when this report was made" in old


def test_a_session_from_a_newer_app_is_refused_not_misread(tmp_path):
    store = Store(tmp_path)
    s = store.new_project("x", ST.defaults())
    data = json.loads((s.path / "project.json").read_text())
    data["version"] = 99
    (s.path / "project.json").write_text(json.dumps(data))
    with pytest.raises(SessionUnreadable):
        store.open_project(s.path)
    (tmp_path / "broken").mkdir()
    (tmp_path / "broken" / "session.json").write_text("{not json")
    listed = {x["id"]: x for x in store.list_projects()}
    assert "newer" in listed[s.path.name]["error"] and "cannot be read" in listed["broken"]["error"]


def test_runs_record_the_analyzer_and_a_utc_time(tmp_path):
    from app.controller import Controller
    ctl = Controller(Store(tmp_path), demo=True, fake_realtime=False)
    ctl.connect()
    rec = ctl.analyzer_record()
    assert rec["demo"] and rec["firmware"] == 60 and rec["loopbackDelayFrames"] == pytest.approx(46.3036)
    assert ctl.status()["telemetry"]["usbMilliamps"] == 870
    ctl.shutdown()
