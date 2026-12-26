import numpy as np
import pytest

from qa403 import QA403, AboveCeiling, AnalyzerBusy, AnalyzerNotFound, NotArmed, NotConnected, Unplugged
from qa403.fake import FakeAnalyzer
from qa403.measure import analyse_noise, analyse_tone


def connected(fake=None, **kw):
    fake = fake or FakeAnalyzer()
    kw.setdefault("settle_s", 0.0)
    kw.setdefault("relock_s", 0.0)
    qa = QA403(fake, **kw)
    qa.connect()
    return qa, fake


def input_writes(fake):
    return [v for r, v in fake.writes if r == 5]


def test_connect_starts_at_rest_and_reads_calibration():
    qa, fake = connected()
    assert fake.writes[0][0] == 0                               # the link check on the scratch register first
    assert fake.writes[1:4] == [(8, 0), (6, 0), (5, 7)]         # then streaming off, output -12, input +42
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


def test_the_ceiling_holds_between_the_samples_too():
    # a 16 kHz sine at 48 kHz sampled at 0 and +-0.866 of its peak: scaled so its samples just reach the 0 dBV ceiling's
    # peak it would play 1.25 dB over the ceiling; refused, played or looped (it was accepted on its samples)
    qa, fake = connected(via6_s=None)
    qa.set_input_range(6)
    qa.arm(0.0)
    n = 16384
    x = np.sin(2 * np.pi * 16000 * np.arange(2 * 2048 + n) / 48000)
    over = x / np.abs(x).max() * np.sqrt(2)
    with pytest.raises(AboveCeiling):
        qa.record_waveform(n, left=over)
    loop = over[:3 * 64]                                         # 64 cycles: a loop of whole cycles
    with pytest.raises(AboveCeiling):
        qa.live(block=2048, waveform=(loop, np.zeros_like(loop)))
    assert fake.streams == 0                                     # nothing was played
    fits = x * np.sqrt(2)                                        # its true peak at the ceiling's: plays
    rec = qa.record_waveform(n, left=fits)
    assert analyse_tone(rec.left, rec.fs, 16000.0).level_dbv == pytest.approx(0.0, abs=0.05)
    with qa.live(block=2048, waveform=(fits[:3 * 64], np.zeros(3 * 64))) as live:
        live.next_block()


def test_a_refusal_by_a_hair_says_by_how_much():
    # a peak 0.02 % over the ceiling read "1.414 V peak, above the +0.0 dBV ceiling (1.414 V peak)": the same figure
    # either side of "above"
    qa, fake = connected(via6_s=None)
    qa.set_input_range(6)
    qa.arm(0.0)
    n = 16384
    x = np.sqrt(2) * np.sin(2 * np.pi * 1000 * np.arange(2 * 2048 + n) / 48000)    # 48 frames a cycle: a sample on each crest
    with pytest.raises(AboveCeiling, match=r"1\.414 V peak, 0\.00174 dB above the \+0\.0 dBV ceiling \(1\.414 V peak\)"):
        qa.record_waveform(n, left=x * 1.0002)
    with pytest.raises(AboveCeiling, match=r"under 0\.001 dB above"):
        qa.record_waveform(n, left=x * 1.00005)
    with pytest.raises(AboveCeiling, match=r"1\.587 V peak, 1 dB above"):
        qa.record_waveform(n, left=x * 10 ** (1 / 20))
    assert fake.streams == 0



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


def test_overload_is_the_block_s_own_not_the_lead_in_s():
    # a spike that clips the input in the lead-in or the dwell, both thrown away, leaves the analysed block clean: it
    # read overloaded (and Level & distortion on Auto re-ranged two ranges up for it)
    qa, fake = connected(via6_s=None)
    qa.set_input_range(0)
    qa.arm(0.0)
    fake.pops = [(100, 5.0)]                                     # 100 frames into every stream: the lead-in
    rec = qa.record(16384, tone_hz=1000, tone_dbv=-10.0, channels="LR")
    assert not rec.overloaded and rec.adc_peak_fraction == pytest.approx(0.295, abs=0.01)
    assert qa.record(16384, tone_hz=1000, tone_dbv=-10.0, channels="LR", dwell_s=1.0).overloaded is False
    fake.pops = [(2048 * 2 + 100, 5.0)]                          # in the dwell before the block
    assert not qa.record(16384, tone_hz=1000, tone_dbv=-10.0, channels="LR", dwell_s=1.0).overloaded
    fake.pops = [(2048 + 100, 5.0)]                              # in the block itself
    assert qa.record(16384, tone_hz=1000, tone_dbv=-10.0, channels="LR").overloaded
    lead = 2048 + 16384 + 2048
    fake.pops = [(100, 5.0)]                                     # all of it kept: the lead-in counts
    wave = np.zeros(lead)
    assert qa.record_waveform(16384, left=wave, keep_all=True).overloaded
    assert not qa.record_waveform(16384, left=wave).overloaded


def test_a_recording_says_how_long_after_the_range_change_its_stream_began():
    qa, fake = connected(settle_s=0.2)
    qa.set_input_range(6)
    rec = qa.record(2048)
    assert 0.2 <= rec.since_change_s < 0.3 and rec.block_start == 2048
    later = qa.record(2048)                                     # no change since: counted from the same one
    assert later.since_change_s > rec.since_change_s


def test_output_range_choice():
    qa = QA403(FakeAnalyzer())
    assert qa.output_range_for(np.sqrt(2) * 10 ** (-20 / 20)) == -12
    assert qa.output_range_for(np.sqrt(2) * 10 ** (-5 / 20)) == -2
    assert qa.output_range_for(np.sqrt(2)) == 8
    assert qa.output_range_for(np.sqrt(2) * 10 ** (12 / 20)) == 18
    with pytest.raises(AboveCeiling):
        qa.output_range_for(20.0)


def test_distortion_is_measured_through_the_chain():
    qa, fake = connected(FakeAnalyzer(distortion=(0.0, 1e-3)))
    qa.set_input_range(6)
    qa.arm(0.0)
    rec = qa.record(65536, tone_hz=1000, tone_dbv=0.0)
    r = analyse_tone(rec.left, rec.fs, rec.tone_hz)
    expected = 20 * np.log10(1e-3 * 2 / 4)                      # a3 * A^2 / 4 with A = 1.414 V peak
    assert dict(r.harmonics_dbc)[3] == pytest.approx(expected, abs=0.1)
    assert r.thd_db == pytest.approx(expected, abs=0.1)


def _line_db(rec, hz):
    """A line's level in dB below the tone at 0 dBV, from a flat-top-windowed spectrum of the left input."""
    x = rec.left * np.hanning(len(rec.left))
    mag = np.abs(np.fft.rfft(x)) * 2 / np.sum(np.hanning(len(rec.left))) / np.sqrt(2)
    k = int(round(hz * len(rec.left) / rec.fs))
    return 20 * np.log10(max(float(mag[k - 3:k + 4].max()), 1e-15))


def test_distortion_above_nyquist_is_filtered_not_folded_back():
    # A 15 kHz tone's third harmonic is at 45 kHz, above 24 kHz: the analyzer's anti-alias filter takes it away. Worked
    # out sample by sample at 48 kHz it folded back to 3 kHz as a line of its own (and onto CCIF's 12.5 kHz point's
    # products). Below the Nyquist frequency the products are kept: a 5 kHz tone's third harmonic is still at 15 kHz.
    for clip in (None, 1.6):
        qa, fake = connected(FakeAnalyzer(distortion=(0.0, 1e-3), noise=False, dut_clip_v=clip))
        qa.set_input_range(6)
        qa.arm(0.0)
        rec = qa.record(65536, tone_hz=15000, tone_dbv=0.0)
        assert _line_db(rec, 48000 - 3 * rec.tone_hz) < -150, clip         # was -66 dB with the cubic alone
        assert _line_db(rec, 48000 - 5 * rec.tone_hz + 48000) < -150, clip  # H5 at 75 kHz: it folded to 21 kHz
        rec = qa.record(65536, tone_hz=5000, tone_dbv=0.0)
        if clip is None:
            assert _line_db(rec, 3 * rec.tone_hz) == pytest.approx(20 * np.log10(1e-3 * 2 / 4), abs=0.1)
        else:
            assert _line_db(rec, 3 * rec.tone_hz) > -60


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
    assert fr.delay_frames == pytest.approx(fake.latency, abs=0.01)         # the real unit's 46.3036 frames at 48 kHz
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


# -- the link check, the LINK keepalive and the status registers ----------------------------------------------------------
import threading  # noqa: E402
import time  # noqa: E402

from qa403 import protocol as P  # noqa: E402
from qa403.errors import TransferError  # noqa: E402


class StaleFake(FakeAnalyzer):
    """Answers the scratch register wrongly `bad` times (a stale answer left by a program that died mid-exchange)."""

    def __init__(self, bad=1, **kw):
        super().__init__(**kw)
        self.bad = bad

    def read_register(self, reg):
        value = super().read_register(reg)
        if reg == P.REG_SCRATCH and self.bad > 0:
            self.bad -= 1
            return value ^ 0xFFFF
        return value


def test_connect_reads_firmware_serial_and_telemetry():
    qa, fake = connected()
    assert qa.firmware == 60
    assert qa.telemetry["usbVolts"] == 4.85 and qa.telemetry["usbMilliamps"] == 870
    assert qa.telemetry["temperatureC"] == 31.5
    assert qa.serial_register is None                           # the simulator's serial register reads 0
    fake.status[P.REG_SERIAL] = 0x1234ABCD
    qa._read_identity()
    assert qa.serial_register == "1234_ABCD"


def test_status_registers_are_read_only_and_others_refused():
    P.pack_read(P.REG_TEMPERATURE)
    with pytest.raises(ValueError):
        P.pack_write(P.REG_TEMPERATURE, 1)
    for reg in (7, 0x0F):                                       # the QA401's LED register; the bootloader unlock
        with pytest.raises(ValueError):
            P.pack_write(reg, 3)
        with pytest.raises(ValueError):
            P.pack_read(reg)


def test_link_check_tries_twice_then_gives_up():
    qa, fake = connected(StaleFake(bad=1))                      # one stale answer: the second try passes
    assert qa.connected
    fake = StaleFake(bad=5)
    with pytest.raises(TransferError):
        QA403(fake, settle_s=0.0, relock_s=0.0).connect()
    assert not fake.is_open                                     # and the analyzer is let go


def test_keepalive_writes_the_scratch_register_and_reads_status():
    qa, fake = connected()
    fake.status[P.REG_TEMPERATURE] = 402
    n = len(fake.writes)
    assert qa.keepalive()
    assert [r for r, _ in fake.writes[n:]] == [P.REG_SCRATCH]
    assert qa.telemetry["temperatureC"] == 40.2 and qa.link_error is None


def test_keepalive_during_a_continuous_stream():
    qa, fake = connected()
    with qa.live(block=2048) as live:
        live.next_block()
        assert qa.keepalive()                                   # pings while it streams, as QuantAsylum's app does
        fake.ping_in_streams = False
        assert not qa.keepalive()                               # unless the transport has stopped allowing it
    assert {r for r, _ in fake.stream_writes} == {P.REG_SCRATCH}   # nothing but the scratch register meanwhile
    assert qa.keepalive()


def test_a_ping_that_fails_in_a_live_session_stops_only_that_session_s_pings():
    # one failed ping during a live stream stopped the LINK ping in every later stream of the connection (the transport's
    # switch was turned off for good); it stops the keepalive's pings for the rest of that session only
    class Flaky(FakeAnalyzer):
        fail_once = True
        def read_register(self, reg):
            if reg == P.REG_SCRATCH and self.streaming and self.fail_once:
                self.fail_once = False
                raise TransferError("one ping failed during a stream (simulated)")
            return super().read_register(reg)
    fake = Flaky(wiring={"IN L": "OUT L", "IN R": None}, realtime=True)
    qa, _ = connected(fake, keepalive_s=0.05)
    pings = lambda: sum(1 for r, _ in fake.stream_writes if r == P.REG_SCRATCH)      # noqa: E731
    with qa.live(block=4096) as live:
        deadline = time.monotonic() + 3
        while fake.fail_once and time.monotonic() < deadline:
            live.next_block()
        assert not fake.fail_once
        n = pings()
        for _ in range(6):
            live.next_block()
        assert pings() == n                                      # none for the rest of it
    assert fake.ping_in_streams
    fake.stream_writes.clear()
    with qa.live(block=4096) as live:
        for _ in range(12):
            live.next_block()
    assert pings() >= 2                                          # the next session pings again
    qa.close()


def test_a_live_stream_reads_the_status_registers_once_a_second_as_the_protocol_notes_say():
    # docs/protocol.md said only register 0 was touched while streaming: the keepalive reads the status registers too
    class Logged(FakeAnalyzer):
        def read_register(self, reg):
            if self.streaming:
                self.reads.append(reg)
            return super().read_register(reg)
    fake = Logged(wiring={"IN L": "OUT L", "IN R": None}, realtime=True)
    fake.reads = []
    qa, _ = connected(fake, keepalive_s=0.25)
    with qa.live(block=4096) as live:
        for _ in range(30):                                      # about 2.5 s
            live.next_block()
    qa.close()
    assert {P.REG_SCRATCH, P.REG_USB_MV, P.REG_USB_MA, P.REG_TEMPERATURE} == set(fake.reads)
    assert 1 <= fake.reads.count(P.REG_TEMPERATURE) <= 4 < fake.reads.count(P.REG_SCRATCH)
    assert "status registers (0x11, 0x12, 0x16" in open(__file__.replace("tests/test_analyzer.py", "docs/protocol.md")).read()


def test_acquisitions_keep_link_lit():
    qa, fake = connected()
    fake.last_ping = -1e9
    qa.record(2048)
    assert (P.REG_SCRATCH in [r for r, _ in fake.writes[-6:]])


def test_keepalive_thread_runs_stops_and_reports_an_unplug():
    lost = threading.Event()
    qa, fake = connected(keepalive_s=0.2, on_lost=lambda e: lost.set())
    n = sum(1 for r, _ in fake.writes if r == P.REG_SCRATCH)
    time.sleep(0.7)
    assert sum(1 for r, _ in fake.writes if r == P.REG_SCRATCH) >= n + 2
    fake.is_open = False                                        # unplugged
    assert lost.wait(2.0)
    qa.close()
    qa2, fake2 = connected(keepalive_s=0.2)
    qa2.close()
    k = len(fake2.writes)
    time.sleep(0.5)
    assert len(fake2.writes) == k                               # the thread stopped with the connection


def test_acquisitions_wait_for_the_clock_after_a_rate_change():
    qa, fake = connected(sample_rate=96000, relock_s=0.4)
    assert qa.rate_written and 0 < qa.clock_settling() <= 0.4
    seen = []
    qa.wait_for_clock(progress=seen.append)
    assert seen and qa.clock_settling() == 0
    qa2, _ = connected(sample_rate=192000, relock_s=0.4)
    left, t = qa2.clock_settling(), time.monotonic()
    qa2.record(2048)
    assert left > 0.1 and time.monotonic() - t >= left - 0.02   # record() waited for it too
    assert qa2.clock_settling() == 0
    qa3, _ = connected(sample_rate=48000, relock_s=0.0)
    assert qa3.clock_settling() == 0


def test_a_pinned_output_range_stays_put_and_refuses_what_does_not_fit():
    fake = FakeAnalyzer(wiring={"IN L": "OUT L", "IN R": "OUT R"})
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(0.0, output="unbalanced")
    qa.set_input_range(6)
    qa.record(8192, tone_hz=1000, tone_dbv=-30.0, channels="L")
    assert qa.output_range == -12                                  # Auto: the smallest that fits
    qa.output_pin = 8
    r1 = qa.record(8192, tone_hz=1000, tone_dbv=-30.0, channels="L")
    assert qa.output_range == 8 and r1.output_range == 8
    qa.record(8192)                                                 # silent: it stays pinned too
    assert qa.output_range == 8
    qa.output_pin = -12
    with pytest.raises(AboveCeiling, match="pinned"):
        qa.record(8192, tone_hz=1000, tone_dbv=0.0, channels="L")   # 1.41 V peak needs +8
    qa.output_pin = None
    qa.record(8192, tone_hz=1000, tone_dbv=0.0, channels="L")
    assert qa.output_range == 8


def test_384_khz_is_capture_only_and_has_to_be_asked_for():
    from qa403.errors import CaptureOnly
    from qa403.transport import stream_depth
    with pytest.raises(ValueError):
        QA403(FakeAnalyzer(), sample_rate=384000, relock_s=0)                 # not by accident
    assert P.sample_rate_index(384000, capture_only=True) == 3 and P.RATE_CODES[3] == 384000
    with pytest.raises(ValueError):
        P.sample_rate_index(384000)
    fake = FakeAnalyzer()
    with QA403(fake, sample_rate=384000, relock_s=0, capture_384=True) as qa:
        assert fake.registers[P.REG_SAMPLE_RATE] == 3 and qa.capture_only and qa.rate_written
        rec = qa.record(16384)
        assert rec.fs == 384000 and len(rec.left) == 16384 and not rec.overloaded
        assert fake.in_flight_asked == stream_depth(384000) == 38 and fake.voiced_at_384 == 0
        qa.arm(0.0)
        for play in (lambda: qa.record(16384, tone_hz=1000.0, tone_dbv=-20.0),
                     lambda: qa.record_waveform(16384, left=np.full(16384 + 2 * 2048 * 8, 0.1)),
                     lambda: qa.live(block=8192, tone_hz=1000.0, tone_dbv=-20.0)):
            with pytest.raises(CaptureOnly):
                play()
        with qa.live(block=8192, queue_blocks=4, wait_when_full=True) as sess:  # listening is fine, and only zeros go out
            blk = sess.next_block(timeout=5)
            assert blk is not None and len(blk.left) == 8192
        assert fake.voiced_at_384 == 0
    quiet = FakeAnalyzer()
    with QA403(quiet, sample_rate=192000, relock_s=0, capture_384=True) as qa:   # the flag alone changes nothing below 384 kHz
        qa.arm(0.0)
        rec = qa.record(16384, tone_hz=1000.0, tone_dbv=-20.0)
        assert rec.fs == 192000 and quiet.in_flight_asked == stream_depth(192000) == 19 and not qa.capture_only


def test_a_block_s_start_and_end_are_told_with_how_long_it_should_take():
    qa, fake = connected()
    told = []
    qa.on_capture = told.append
    rec = qa.record(4 * 2048)                                                                        # silent: no arming needed
    assert len(told) == 2 and told[1] is None and rec.left.size == 4 * 2048
    assert told[0] >= 4 * 2048 / qa.sample_rate and told[0] < 4 * 2048 / qa.sample_rate + 2.0     # the block and its lead-in
    qa.on_capture = None
    qa.record(2048)                                                                                # nobody listening: no fuss


# -- the simulated analyzer sped up (the self-test's shards) -------------------------------------------------------------
def test_a_simulated_analyzer_sped_up_gives_the_same_data_only_sooner():
    """realtime=n paces the simulation n times faster than the real analyzer (python -m app --smoke runs most of its
    shards so): a recording is the same, sample for sample, unpaced, at real time or sped up; only the wait shortens."""
    assert (FakeAnalyzer(realtime=False).speed, FakeAnalyzer(realtime=True).speed, FakeAnalyzer(realtime=8).speed) == (0.0, 1.0, 8.0)
    got, took = {}, {}
    for r in (False, True, 50.0):
        qa, fake = connected(FakeAnalyzer(realtime=r, seed=3))
        qa.arm(0.0)
        t0 = time.monotonic()
        rec = qa.record(16384, tone_hz=1000.0, tone_dbv=-10.0, channels="LR")
        took[r] = time.monotonic() - t0
        got[r] = np.concatenate([rec.left, rec.right])
        qa.close()
    assert np.array_equal(got[False], got[True]) and np.array_equal(got[True], got[50.0])
    assert took[True] >= 16384 / 48000 and took[50.0] < took[True] / 4


def test_what_a_live_stream_used_up_never_shifts_the_captures_after_it():
    """Each stream of the simulated analyzer has noise of its own: a live session read for three blocks and left
    running a moment (how many chunks it makes meanwhile depends on its pace: its producer runs ahead of its reader by
    the queue), then a recording, give the same blocks and the same recording, sample for sample, unpaced, at real time
    and sped up. With one generator for all streams, the recording after it differed with the pace (and with the load)."""
    blocks, got, made = {}, {}, {}
    for r in (False, True, 50.0):
        qa, fake = connected(FakeAnalyzer(realtime=r, seed=3))
        qa.arm(0.0)
        with qa.live(block=4096, tone_hz=1000.0, tone_dbv=-10.0, channels="LR", queue_blocks=4, wait_when_full=True) as sess:
            read = [sess.next_block() for _ in range(3)]
            time.sleep(0.2)                                   # the producer runs on meanwhile, as far as its pace lets it
        made[r] = fake.stream_chunks
        blocks[r] = np.concatenate([np.concatenate([b.left, b.right]) for b in read])
        rec = qa.record(16384, tone_hz=1000.0, tone_dbv=-10.0, channels="LR")
        got[r] = np.concatenate([rec.left, rec.right])
        qa.close()
    assert len(set(made.values())) > 1                        # the live sessions did make different amounts
    assert np.array_equal(blocks[False], blocks[True]) and np.array_equal(blocks[True], blocks[50.0])
    assert np.array_equal(got[False], got[True]) and np.array_equal(got[True], got[50.0])


def test_the_waits_after_a_range_change_follow_a_sped_up_simulation():
    """QA403.pace: a simulated analyzer sped up n times waits out settle_s n times sooner, timed on its own clock, and the
    app's watching for the inputs to settle says the wait in the analyzer's seconds; the real one, or an unpaced
    simulation, waits it in full."""
    from app import engine as E
    from app import settings as ST
    qa, _ = connected(FakeAnalyzer(realtime=40.0), settle_s=2.0)
    assert qa.pace == 40.0
    qa.set_input_range(6)
    t0 = time.monotonic()
    qa.record(4096)
    assert time.monotonic() - t0 < 1.0                       # 2 s of settling at 40 times: 50 ms, and the record itself
    qa.set_input_range(12)
    t0 = time.monotonic()
    got = E.wait_settled(E.Ctx(qa, ST.defaults()), 4.0, 20.0)
    assert got["waitedS"] >= 4.0 and got["settled"] and time.monotonic() - t0 < 1.5
    slow, _ = connected(FakeAnalyzer(realtime=False), settle_s=0.3)
    assert slow.pace == 1.0
    slow.set_input_range(6)
    t0 = time.monotonic()
    slow.record(4096)
    assert time.monotonic() - t0 >= 0.29


def test_a_sped_up_simulation_waits_for_its_live_reader_rather_than_drop_a_block():
    """Sped up, a live session's blocks come faster than real time: it waits for a slow reader instead of dropping
    blocks (what is read is the same at any speed), except a queue of one, which nobody reads (the idle tone's)."""
    qa, _ = connected(FakeAnalyzer(realtime=50.0))
    with qa.live(block=4096, queue_blocks=2) as sess:
        assert sess.wait_when_full
        for _ in range(6):
            assert sess.next_block() is not None
            time.sleep(0.03)                                  # a reader slower than the blocks come
        assert sess.stats.dropped == 0
    idle = qa.live(block=4096, queue_blocks=1)
    assert not idle.wait_when_full
    idle.stop()
    real, _ = connected(FakeAnalyzer(realtime=True))
    with real.live(block=4096, queue_blocks=2) as sess:
        assert not sess.wait_when_full                        # at real time, as the real analyzer: never held up


def test_every_block_read_counts_in_what_the_inputs_reached():
    """qa.reach: the highest RMS at the device and the largest peak on the analyzer's own inputs, over every block read
    since reach_reset(), each input on its own; the gain before the inputs divided out of the first, not the second."""
    import math
    qa, fake = connected()
    qa.set_input_range(18)
    qa.arm(6.0)
    assert qa.reach_summary() == {}
    qa.record(32768, tone_hz=1000, tone_dbv=0.0)
    r = qa.reach_summary()
    assert r["L"]["rmsDbv"] == pytest.approx(0.0, abs=0.02) and r["L"]["peakV"] == pytest.approx(math.sqrt(2), abs=0.01)
    assert r["R"]["rmsDbv"] < -90                                    # the tone went to OUT L only
    qa.record(32768, tone_hz=1000, tone_dbv=-20.0)                   # a quieter block doesn't lower what was reached
    assert qa.reach_summary()["L"]["rmsDbv"] == pytest.approx(0.0, abs=0.02)
    qa.reach_reset()
    qa.ext_db = (-20.0, -20.0)                                       # a 20 dB divider before the inputs
    qa.record(32768, tone_hz=1000, tone_dbv=-6.0)
    r = qa.reach_summary()
    assert r["L"]["rmsDbv"] == pytest.approx(14.0, abs=0.02)         # at the device
    assert r["L"]["peakV"] == pytest.approx(math.sqrt(2) * 10 ** (-6 / 20), abs=0.01)    # on the input itself


def test_the_top_rms_reads_a_low_tone_s_own_rms():
    """A tone that doesn't fit the tenth of a second a whole number of times reads its own RMS (plain windows read a
    33 Hz tone 0.16 dB high and a 12.5 Hz one 0.37 dB high), and the analyzer's offset is not counted."""
    import math
    from qa403.analyzer import top_rms
    fs = 48000
    t = np.arange(fs) / fs
    for f, tol in ((33.0, 0.01), (47.0, 0.01), (12.5, 0.15), (1000.0, 0.001)):
        x = math.sqrt(2) * np.sin(2 * np.pi * f * t + 0.3) + 0.05
        assert 20 * math.log10(top_rms(x, fs)) == pytest.approx(0.0, abs=tol), f
    burst = np.zeros(fs)
    burst[30000:30000 + 4800] = math.sqrt(2) * np.sin(2 * np.pi * 1000 * t[:4800])        # 0.1 s at 1 V in silence
    assert top_rms(burst, fs) > 0.7
    assert top_rms(np.zeros(100), fs) == 0.0 and top_rms(np.array([]), fs) == 0.0


def test_the_top_rms_reads_a_multitone_near_its_own_rms():
    """A multitone or NPR held under a load's rating was called over it: Hann windows a tenth of a second long read a
    multitone about 1 dB over its RMS (6.61 V for 5.91 V, 5.46 W for 4.37 W into 8 ohm), since their weights add up to
    only half of that; a plain tenth of a second reads 0.37 dB over. Windows twice as long read it within 0.3 dB, NPR
    within 0.6, and a tone as before."""
    import math
    from app import engine as E  # noqa: F401  (app.imd imports through the engine)
    from app import imd as I
    from qa403.analyzer import top_rms
    for std, n, fs, most in (("Multitone", 32768, 48000, 0.3), ("Multitone", 65536, 48000, 0.3), ("NPR", 65536, 48000, 0.6),
                             ("Multitone", 65536, 96000, 0.3)):
        unit, _ = I.periodic_wave(std, I.periodic_plan(std, fs, n), n)
        x = 6.0 * np.tile(unit, 2)
        over = 20 * math.log10(top_rms(x, fs) / float(np.sqrt(np.mean((x - x.mean()) ** 2))))
        assert 0.0 <= over < most, (std, n, fs, over)


# -- a block past what the inputs take stops the outputs there and then (safety2-6) ------------------------------------

def test_a_block_past_the_inputs_limit_disarms_and_nothing_plays_until_cleared():
    # a 34 dB amplifier at 0 dBV: 50.1 V RMS, 70.9 V peak on the inputs, past the 40 V peak the app lets them take
    qa, fake = connected(FakeAnalyzer(wiring={"IN L": "OUT L", "IN R": "OUT R"}, dut_gain_db=34.0))
    qa.set_input_range(42)
    qa.arm(0.0)
    rec = qa.record(8192, tone_hz=1000, tone_dbv=0.0, channels="L")
    assert rec.over_input and not qa.armed and qa.ceiling_dbv is None
    over = qa.input_over
    assert over["channel"] == "L" and over["peakV"] == pytest.approx(70.9, abs=0.2)
    words = "IN L read 70.9 V peak, more than the 40 V peak this app lets the analyzer's inputs take: the outputs were silenced."
    assert over["words"] == words
    with pytest.raises(NotArmed) as e:
        qa.record(8192, tone_hz=1000, tone_dbv=-40.0)
    assert str(e.value) == words
    qa.arm(0.0)                                         # arming alone doesn't lift it: the hookup is to be confirmed again
    assert not qa.armed
    with pytest.raises(NotArmed):
        qa.record(8192, tone_hz=1000, tone_dbv=-40.0)
    assert not qa.record(8192).over_input               # listening needs no output
    qa.input_over = None                                # what the app does once the hookup is confirmed afresh
    qa.arm(0.0)
    assert not qa.record(8192, tone_hz=1000, tone_dbv=-20.0).over_input and qa.armed


def test_a_block_under_the_inputs_limit_plays_on():
    qa, fake = connected(FakeAnalyzer(wiring={"IN L": "OUT L", "IN R": "OUT R"}, dut_gain_db=20.0))
    qa.set_input_range(42)
    qa.arm(0.0)
    for _ in range(2):                                  # +20 dBV: 10 V RMS, 14.1 V peak
        assert not qa.record(8192, tone_hz=1000, tone_dbv=0.0, channels="LR").over_input
    assert qa.armed and qa.input_over is None


def _streams_logged(fake):
    """Each stream handed to the simulated analyzer: (any output sample not zero, frames)."""
    from qa403 import protocol as P
    log, inner = [], fake._stream

    def _stream(out):
        fl, fr = P.deinterleave_out(out)
        log.append((bool(np.any(fl) or np.any(fr)), len(fl)))
        return inner(out)
    fake._stream = _stream
    return log


@pytest.mark.parametrize("meanwhile", ["disarmed", "input over", "ceiling lowered", "pad added"])
def test_a_tone_is_checked_again_right_before_it_plays(meanwhile):
    """The settle and clock waits come between the first check and the stream: whatever changed meanwhile is caught
    there, and nothing plays."""
    qa, fake = connected(settle_s=0.05)
    qa.set_input_range(6)
    qa.arm(0.0)
    log = _streams_logged(fake)
    real_sleep = qa._sleep

    def sleep(s):                                               # what happens during the wait after the range change
        if meanwhile == "disarmed":
            qa.disarm()
        elif meanwhile == "input over":
            qa.input_over = {"channel": "L", "peakV": 41.0, "words": "IN L read 41 V peak."}
        elif meanwhile == "ceiling lowered":
            qa.arm(-20.0)
        else:
            qa.pad_db = 20.0
        real_sleep(s)
    qa._sleep = sleep
    with pytest.raises((NotArmed, AboveCeiling)) as e:
        qa.record(8192, tone_hz=1000, tone_dbv=-10.0)
    assert not any(tone for tone, _ in log) and not qa.playing
    if meanwhile == "disarmed":
        assert "nothing played" in str(e.value)
    qa.close()


def test_playing_is_said_while_a_block_with_a_signal_is_in_flight():
    qa, fake = connected()
    qa.set_input_range(6)
    qa.arm(0.0)
    seen, inner = [], fake._stream

    def _stream(out):
        seen.append(qa.playing)
        return inner(out)
    fake._stream = _stream
    assert not qa.playing
    qa.record(8192, tone_hz=1000, tone_dbv=-10.0)
    qa.record(8192)                                             # silent: nothing plays
    assert seen == [True, False] and not qa.playing
    fake.unplug_during_next_stream()
    with pytest.raises(Unplugged):
        qa.record(8192, tone_hz=1000, tone_dbv=-10.0)
    assert not qa.playing
    qa.close()
