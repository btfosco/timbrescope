import numpy as np
import pytest

from qa403 import QA403, AboveCeiling, AnalyzerBusy, AnalyzerNotFound, NotArmed, NotConnected, Unplugged
from qa403.fake import FakeAnalyzer
from qa403.measure import analyse_noise, analyse_tone


def connected(fake=None, **kw):
    fake = fake or FakeAnalyzer()
    kw.setdefault("settle_s", 0.0)
    qa = QA403(fake, **kw)
    qa.connect()
    return qa, fake


def input_writes(fake):
    return [v for r, v in fake.writes if r == 5]


def test_connect_starts_at_rest_and_reads_calibration():
    qa, fake = connected()
    assert fake.writes[:3] == [(8, 0), (6, 0), (5, 7)]          # streaming off, output -12, input +42
    assert not any(r == 9 for r, _ in fake.writes)             # already at 48 kHz: the rate isn't rewritten
    assert qa.calibration.adc_db[0][0] == pytest.approx(9.6, abs=1e-5)
    assert qa.input_range == 42 and qa.attenuator_in


def test_close_returns_to_rest_and_lets_go():
    qa, fake = connected()
    qa.set_input_range(6)
    qa.arm()
    qa.close()
    assert fake.writes[-3:] == [(8, 0), (6, 0), (5, 7)]
    assert not fake.is_open and not qa.armed
    qa.close()


def test_missing_busy_and_not_connected():
    with pytest.raises(AnalyzerNotFound):
        QA403(FakeAnalyzer(present=False)).connect()
    with pytest.raises(AnalyzerBusy):
        QA403(FakeAnalyzer(busy=True)).connect()
    with pytest.raises(NotConnected):
        QA403(FakeAnalyzer()).record(2048)


def test_silent_recording_needs_no_arming():
    qa, fake = connected()
    qa.set_input_range(6)
    rec = qa.record(32768)
    assert rec.output_range is None and rec.tone_hz is None and len(rec.left) == 32768
    assert analyse_noise(rec.right, rec.fs).rms_dbv == pytest.approx(-113.0, abs=0.5)


def test_a_tone_needs_arming_and_respects_the_ceiling():
    qa, fake = connected()
    qa.set_input_range(6)
    with pytest.raises(NotArmed):
        qa.record(32768, tone_hz=1000, tone_dbv=-10)
    qa.arm(0.0)
    with pytest.raises(AboveCeiling):
        qa.record(32768, tone_hz=1000, tone_dbv=0.5)
    assert fake.streams == 0                                    # nothing was played
    qa.set_input_range(12)
    qa.arm(6.0)                                                 # a higher ceiling, asked for explicitly
    rec = qa.record(32768, tone_hz=1000, tone_dbv=3.0)
    assert analyse_tone(rec.left, rec.fs, rec.tone_hz).level_dbv == pytest.approx(3.0, abs=0.02)


def test_loopback_reads_the_level_played():
    qa, fake = connected()
    qa.set_input_range(6)
    qa.arm(0.0)
    rec = qa.record(131072, tone_hz=1000, tone_dbv=0.0)
    r = analyse_tone(rec.left, rec.fs, rec.tone_hz)
    assert r.level_dbv == pytest.approx(0.0, abs=0.02)
    assert rec.output_range == 8 and rec.tone_hz == pytest.approx(1000.122, abs=1e-3)
    assert analyse_noise(rec.right, rec.fs).rms_dbv < -100      # the tone went to OUT L only
    assert not rec.overloaded


def test_tone_on_the_right_output():
    qa, fake = connected(FakeAnalyzer(wiring={"IN L": None, "IN R": "OUT R"}))
    qa.set_input_range(6)
    qa.arm(0.0)
    rec = qa.record(32768, tone_hz=1000, tone_dbv=-6.0, channels="R")
    assert analyse_tone(rec.right, rec.fs, rec.tone_hz).level_dbv == pytest.approx(-6.0, abs=0.02)
    assert analyse_noise(rec.left, rec.fs).rms_dbv < -100


def test_overload_is_flagged():
    qa, fake = connected()
    qa.set_input_range(0)
    qa.arm(6.0)
    fits = qa.record(32768, tone_hz=1000, tone_dbv=0.0)        # peaks at 93 % of the 0 dBV range's full scale
    assert not fits.overloaded and fits.adc_peak_fraction == pytest.approx(0.935, abs=0.01)
    clipped = qa.record(32768, tone_hz=1000, tone_dbv=3.0)
    assert clipped.overloaded


def test_output_range_choice():
    assert QA403.output_range_for(np.sqrt(2) * 10 ** (-20 / 20)) == -12
    assert QA403.output_range_for(np.sqrt(2) * 10 ** (-5 / 20)) == -2
    assert QA403.output_range_for(np.sqrt(2)) == 8
    assert QA403.output_range_for(np.sqrt(2) * 10 ** (12 / 20)) == 18
    with pytest.raises(AboveCeiling):
        QA403.output_range_for(20.0)


def test_distortion_is_measured_through_the_chain():
    qa, fake = connected(FakeAnalyzer(distortion=(0.0, 1e-3)))
    qa.set_input_range(6)
    qa.arm(0.0)
    rec = qa.record(65536, tone_hz=1000, tone_dbv=0.0)
    r = analyse_tone(rec.left, rec.fs, rec.tone_hz)
    expected = 20 * np.log10(1e-3 * 2 / 4)                      # a3 * A^2 / 4 with A = 1.414 V peak
    assert dict(r.harmonics_dbc)[3] == pytest.approx(expected, abs=0.1)
    assert r.thd_db == pytest.approx(expected, abs=0.1)


def test_attenuated_to_zero_goes_through_plus6_and_stays_clean():
    qa, fake = connected()                                      # at rest: +42 dBV
    qa.set_input_range(0)
    assert input_writes(fake)[-2:] == [1, 0]                    # +6, then 0
    rec = qa.record(65536)                                      # covers the second after the change
    assert analyse_noise(rec.right, rec.fs).rms_dbv == pytest.approx(-116.7, abs=1.0)


def test_switching_straight_to_zero_gives_the_burst_the_routing_avoids():
    qa, fake = connected(via6_s=None)
    qa.set_input_range(0)
    assert input_writes(fake)[-1:] == [0] and 1 not in input_writes(fake)
    rec = qa.record(65536)
    assert analyse_noise(rec.right, rec.fs).rms_dbv > -60


def test_zero_right_after_the_attenuator_comes_out_waits_first():
    qa, fake = connected()                                      # at rest: +42 dBV
    qa.set_input_range(6)                                       # the attenuator comes out ...
    qa.set_input_range(0)                                       # ... and 0 dBV is asked for straight away
    assert input_writes(fake)[-2:] == [1, 0]
    rec = qa.record(65536)
    assert analyse_noise(rec.right, rec.fs).rms_dbv == pytest.approx(-116.7, abs=1.0)


def test_without_the_wait_the_quick_change_bursts():
    qa, fake = connected(via6_s=None)
    qa.set_input_range(6)
    qa.set_input_range(0)
    rec = qa.record(65536)
    assert analyse_noise(rec.right, rec.fs).rms_dbv > -60


def test_low_ranges_switch_to_zero_directly():
    qa, fake = connected()
    qa.set_input_range(18)
    qa.set_input_range(0)
    assert input_writes(fake)[-2:] == [3, 0]


def test_unplug_during_a_tone_disarms():
    qa, fake = connected()
    qa.set_input_range(6)
    qa.arm(0.0)
    fake.unplug_during_next_stream()
    with pytest.raises(Unplugged):
        qa.record(32768, tone_hz=1000, tone_dbv=0.0)
    assert not qa.armed
    qa.close()


def test_block_lengths():
    qa, fake = connected()
    for bad in (1000, 3000, 0):
        with pytest.raises(ValueError):
            qa.record(bad)


def test_96k():
    qa, fake = connected(sample_rate=96000)
    assert (9, 1) in fake.writes and qa.rate_written
    qa.set_input_range(6)
    qa.arm(0.0)
    rec = qa.record(65536, tone_hz=1000, tone_dbv=-3.0)
    assert rec.fs == 96000
    assert analyse_tone(rec.left, rec.fs, rec.tone_hz).level_dbv == pytest.approx(-3.0, abs=0.02)


def test_any_waveform_follows_the_same_rules():
    from qa403 import signals
    from qa403.measure import frequency_response
    qa, fake = connected()
    qa.set_input_range(6)
    n = 65536
    full, block = signals.log_sweep(10, 22000, 0.0, qa.sample_rate, n)
    with pytest.raises(NotArmed):
        qa.record_waveform(n, left=full)
    qa.arm(0.0)
    with pytest.raises(AboveCeiling):
        qa.record_waveform(n, left=full * 1.2)
    with pytest.raises(ValueError):
        qa.record_waveform(n, left=full[:-10])
    rec = qa.record_waveform(n, left=full)
    assert rec.output_range == 8
    fr = frequency_response(block, rec.left, rec.fs)
    assert fr.delay_frames == pytest.approx(46, abs=0.05)
    assert np.allclose(fr.gain_db, 0.0, atol=0.05)
    whole = qa.record_waveform(n, left=full, keep_all=True)
    assert len(whole.left) == len(full)


def test_balanced_output_halves_each_leg_and_the_device_sees_the_level():
    qa, fake = connected(FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": None}))
    qa.set_input_range(6)
    qa.arm(0.0, output="balanced")
    rec = qa.record(65536, tone_hz=1000, tone_dbv=0.0)
    assert analyse_tone(rec.left, rec.fs, rec.tone_hz).level_dbv == pytest.approx(0.0, abs=0.02)
    assert rec.output_wiring == "balanced" and rec.output_range == -2          # each leg at -6.02 dBV
    with pytest.raises(AboveCeiling):
        qa.record(32768, tone_hz=1000, tone_dbv=0.5)                          # the ceiling is at the device


def test_unbalanced_is_the_default_and_wiring_names_are_checked():
    qa, fake = connected()
    qa.set_input_range(6)
    qa.arm(0.0)
    assert qa.output_wiring == "unbalanced" and qa.leg_scale == 1.0
    rec = qa.record(32768, tone_hz=1000, tone_dbv=0.0)
    assert rec.output_wiring == "unbalanced" and rec.input_wiring == "unbalanced" and rec.output_range == 8
    with pytest.raises(ValueError):
        qa.arm(0.0, output="differential")
    with pytest.raises(ValueError):
        QA403(FakeAnalyzer(), input_wiring="both")
    assert qa.record(32768).output_wiring is None


def test_a_silent_recording_puts_the_outputs_on_their_quietest_range():
    """The silent outputs' own noise follows their range (on the 10 Nov loopback, -112 dBV on -12 dBV up to -98 dBV
    on +18), so a noise reading after a loud tone mustn't inherit the tone's range."""
    qa, fake = connected()
    qa.arm(0.0)
    qa.record(16384, tone_hz=1000, tone_dbv=0.0)
    assert qa.output_range == 8
    qa.disarm()
    qa.record(16384)
    assert qa.output_range == -12 and fake.writes[-1] == (6, 0)
    n = len(fake.writes)
    qa.record(16384)
    assert len(fake.writes) == n                                # already there: nothing rewritten


def test_a_silent_live_session_uses_the_quietest_output_range():
    qa, fake = connected(FakeAnalyzer(realtime=False))
    qa.arm(0.0)
    qa.record(16384, tone_hz=1000, tone_dbv=0.0)
    qa.disarm()
    with qa.live(block=8192) as s:
        assert s.next_block(timeout=5) is not None
    assert qa.output_range == -12
