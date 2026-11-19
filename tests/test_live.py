import time

import numpy as np
import pytest

from qa403 import QA403, AboveCeiling, NotArmed, QA403Error, Unplugged
from qa403 import live as L
from qa403 import protocol as P
from qa403.fake import FakeAnalyzer
from qa403.measure import analyse_tone
from qa403.sweep import phase_against_generator

N = 4096


def setup(arm=True, ceiling=0.0, via6_s=0.0, **kw):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L", "IN R": "OUT R"}, **kw)
    qa = QA403(fake, settle_s=0.0, via6_s=via6_s)
    qa.connect()
    if arm:
        qa.arm(ceiling)
    return qa, fake


def take(live, n, settled=False, where=lambda b: True, limit=200):
    out = []
    for _ in range(limit):
        b = live.next_block()
        assert b is not None, "the session ended early"
        if (b.settled or not settled) and where(b):
            out.append(b)
            if len(out) == n:
                return out
    raise AssertionError(f"only {len(out)} matching blocks in {limit}")


def played(fake):
    """What the outputs played, as DAC fractions per slot, the whole session."""
    l, r = P.deinterleave_out(b"".join(fake.stream_out))
    return np.asarray(l, float), np.asarray(r, float)


def max_step(x):
    return float(np.max(np.abs(np.diff(x)))) if len(x) > 1 else 0.0


def check_level_and_phase(b, dbv, latency):
    for c, x in (("L", b.left), ("R", b.right)):
        if c not in b.channels:
            continue
        r = analyse_tone(x, b.fs, b.tone_hz)
        assert r.fundamental_dbv == pytest.approx(dbv, abs=0.01), (c, b.index)
        ph = phase_against_generator(x, b.tone_hz, b.fs, b.frame_start, latency, b.tone_phase)
        assert ph == pytest.approx(0.0, abs=0.05), (c, b.index)


def test_silent_live_blocks_are_consecutive_and_read_the_floor():
    qa, fake = setup(arm=False)
    qa.set_input_range(0)
    with qa.live(block=N, wait_when_full=True) as live:
        bs = take(live, 6)
    assert [b.index for b in bs] == list(range(6))
    assert [b.frame_start for b in bs] == [bs[0].frame_start + N * i for i in range(6)]
    assert all(b.tone_hz is None and b.output_range is None and b.settled and b.segment == 1 for b in bs)
    rms = 20 * np.log10(np.std(np.concatenate([b.left for b in bs])))
    assert -117.5 < rms < -114.5                        # the simulated floor, -116.7 dBV in 20 Hz-20 kHz, full band
    assert not fake.streaming and fake.writes[-1] == (P.REG_STREAM, P.STREAM_STOP)
    assert qa._live is None and not live.running


def test_a_live_tone_is_continuous_coherent_and_phase_true():
    qa, fake = setup()
    qa.set_input_range(6)
    fake.keep_stream_out = True
    with qa.live(block=N, tone_hz=1000, tone_dbv=-6.0, channels="LR", wait_when_full=True) as live:
        bs = take(live, 8, settled=True)
    assert all(b.tone_hz == pytest.approx(1000, abs=6) and b.tone_dbv == -6.0 for b in bs)
    for b in bs:
        check_level_and_phase(b, -6.0, fake.latency_frames(b.fs))
    l, r = played(fake)
    peak = np.max(np.abs(l))
    assert max_step(l) <= 2 * np.pi * 1000 / 48000 * peak * 1.05     # no click anywhere, fades included
    assert np.all(l[-L.TAIL_CHUNKS * P.CHUNK_FRAMES:] == 0)          # ends in silence


def test_a_new_frequency_fades_out_and_in_and_every_block_is_labelled_with_what_it_holds():
    qa, fake = setup()
    qa.set_input_range(6)
    fake.keep_stream_out = True
    with qa.live(block=N, tone_hz=1000, tone_dbv=-6.0, channels="L", wait_when_full=True) as live:
        before = take(live, 3, settled=True)
        f2 = live.set_tone(2000, -6.0)
        after = take(live, 3, settled=True, where=lambda b: b.tone_hz == f2)
        unsettled = live.stats.blocks - len(before) - len(after)
    for b in before + after:
        check_level_and_phase(b, -6.0, fake.latency_frames(b.fs))
    assert after[0].index > before[-1].index
    assert unsettled >= 1
    l, _ = played(fake)
    assert max_step(l) <= 2 * np.pi * 2000 / 48000 * np.max(np.abs(l)) * 1.05


def test_a_level_change_ramps_without_dipping():
    qa, fake = setup()
    qa.set_input_range(6)
    fake.keep_stream_out = True
    with qa.live(block=N, tone_hz=1000, tone_dbv=-20.0, channels="L", wait_when_full=True) as live:
        take(live, 2, settled=True)
        live.set_tone(1000, -14.0)
        new = take(live, 2, settled=True, where=lambda b: b.tone_dbv == -14.0)
    for b in new:
        check_level_and_phase(b, -14.0, fake.latency_frames(b.fs))
    assert new[0].segment == 1                           # same output range: no restart
    l, _ = played(fake)
    period = 48
    env = np.array([np.max(np.abs(l[i:i + period])) for i in range(0, len(l) - period, period)])
    a1 = np.median(env[(env > 0) & (env < np.max(env) * 0.6)])  # the -20 dBV level
    first, last = np.argmax(env >= 0.97 * a1), len(env) - 1 - np.argmax(env[::-1] >= 0.97 * a1)
    assert np.min(env[first:last + 1]) >= 0.97 * a1      # from the first full cycle to the fade-out: never below -20 dBV


def test_a_level_needing_another_output_range_restarts_with_registers_written_while_stopped():
    qa, fake = setup()
    qa.set_input_range(6)
    with qa.live(block=N, tone_hz=1000, tone_dbv=-20.0, channels="L", wait_when_full=True) as live:
        first = take(live, 2, settled=True)
        live.set_tone(1000, -1.0)                         # 1.26 V peak needs the +8 dBV output range
        new = take(live, 2, settled=True, where=lambda b: b.tone_dbv == -1.0)
    assert first[0].output_range == -12 and new[0].output_range == 8
    assert new[0].segment == 2 and live.stats.segments == 2
    for b in new:
        check_level_and_phase(b, -1.0, fake.latency_frames(b.fs))
    assert fake.stream_writes == []                       # nothing but the stream bit while streaming
    assert (P.REG_OUTPUT_RANGE, P.output_range_index(8)) in fake.writes


def test_an_input_range_change_stops_the_stream_and_goes_through_plus6():
    qa, fake = setup(arm=False, via6_s=0.1)
    qa.set_input_range(42)
    with qa.live(block=N, wait_when_full=True) as live:
        take(live, 2)
        live.set_input_range(0)
        b = take(live, 1, where=lambda b: b.input_range == 0)[0]
    assert b.segment == 2 and b.settled
    assert fake.stream_writes == []
    writes5 = [v for r, v in fake.writes if r == P.REG_INPUT_RANGE]
    assert writes5[-2:] == [P.input_range_index(6), P.input_range_index(0)]
    assert fake._risky_switch_at is None                  # 100 ms at +6 first: no burst


def test_ceiling_and_arming_are_checked_and_disarming_fades_the_output():
    qa, fake = setup(ceiling=-10.0)
    with pytest.raises(AboveCeiling):
        qa.live(block=N, tone_hz=1000, tone_dbv=-6.0)
    assert qa._live is None
    qa.set_input_range(0)
    fake.keep_stream_out = True
    with qa.live(block=N, tone_hz=1000, tone_dbv=-20.0, wait_when_full=True) as live:
        take(live, 1, settled=True)
        with pytest.raises(AboveCeiling):
            live.set_tone(1000, -6.0)
        qa.disarm()
        with pytest.raises(NotArmed):
            live.set_tone(1000, -20.0)
        quiet = take(live, 2, settled=True, where=lambda b: b.tone_hz is None)
    assert all(20 * np.log10(np.std(b.left)) < -100 for b in quiet)
    l, _ = played(fake)
    assert max_step(l) <= 2 * np.pi * 1000 / 48000 * np.max(np.abs(l)) * 1.05


def test_stopping_ends_in_silence_and_frees_the_analyzer():
    qa, fake = setup()
    fake.keep_stream_out = True
    with qa.live(block=N, tone_hz=1000, tone_dbv=-6.0, wait_when_full=True) as live:
        take(live, 2)
    l, r = played(fake)
    assert np.all(l[-L.TAIL_CHUNKS * P.CHUNK_FRAMES:] == 0) and np.all(r == 0)
    assert not fake.streaming and qa._live is None
    assert qa.record(N, tone_hz=1000, tone_dbv=-6.0).tone_hz is not None     # single acquisitions work again
    live.stop()                                                                # twice is fine


def test_an_unplug_during_live_disarms_and_is_reported():
    qa, fake = setup()
    fake.unplug_after_chunks = fake.stream_chunks + 25
    live = qa.live(block=N, tone_hz=1000, tone_dbv=-6.0, wait_when_full=True)
    with pytest.raises(Unplugged):
        for _ in range(100):
            live.next_block()
    assert not qa.armed and not live.running
    live.stop()


def test_single_acquisitions_and_ranges_wait_for_the_live_session():
    qa, fake = setup(arm=False)
    with qa.live(block=N, wait_when_full=True) as live:
        take(live, 1)
        with pytest.raises(QA403Error):
            qa.record(N)
        with pytest.raises(QA403Error):
            qa.set_input_range(0)
        with pytest.raises(QA403Error):
            qa.live(block=N)
    qa.set_input_range(0)


def test_a_slow_reader_loses_the_oldest_blocks_not_the_stream():
    qa, fake = setup(arm=False)
    with qa.live(block=N, queue_blocks=2) as live:
        time.sleep(0.3)
        a, b = live.next_block(), live.next_block()
    assert live.stats.dropped > 0 and b.index > a.index


def test_close_stops_a_live_session():
    qa, fake = setup()
    live = qa.live(block=N, tone_hz=1000, tone_dbv=-6.0, wait_when_full=True)
    take(live, 1)
    qa.close()
    assert not live.running and not fake.is_open and not fake.streaming


def test_the_generator_queues_changes_behind_a_ramp_without_a_jump():
    g = L._Generator(48000)
    g.tone(1000.0, -6.0, "L")
    parts = [g.render(300)[0]]                    # stop part-way through the fade-in
    g.tone(2000.0, -6.0, "L")
    g.tone(3000.0, -10.0, "LR")
    for _ in range(6):                            # the rest of the fade-in, then out, in, out and in again: 2100 frames
        parts.append(g.render(512)[0])
    x = np.concatenate(parts)
    assert g.f == 3000.0 and g.chans == "LR" and g.dbv == -10.0 and not g.busy
    assert max_step(x) <= 2 * np.pi * 3000 / 48000 * np.sqrt(2) * 10 ** (-6 / 20) * 1.05
    assert [h[1] for h in g.history if h[1] is not None] == [1000.0, 2000.0, 3000.0]


def test_a_fade_out_is_kept_when_the_channels_go_off_inside_the_same_chunk():
    g = L._Generator(48000)
    g.tone(1000.0, -6.0, "LR")
    g.render(4096)                                 # steady
    g.quiet()
    left, right = g.render(2048)                   # fade-out, then the channels switch off, in one chunk
    a = np.sqrt(2) * 10 ** (-6 / 20)
    assert np.max(np.abs(left[:240])) > 0.5 * a and np.max(np.abs(right[:240])) > 0.5 * a
    assert np.all(left[g.ramp_len:] == 0) and g.silent


def test_the_simulated_analyzer_can_run_in_real_time_for_demo_mode():
    fake = FakeAnalyzer(wiring={"IN L": "OUT L", "IN R": "OUT R"}, realtime=True)
    qa = QA403(fake, settle_s=0.0)
    qa.connect()
    with qa.live(block=8192) as live:
        t0 = time.monotonic()
        a = live.next_block()
        b = live.next_block()
        c = live.next_block()
        took = c.at - a.at
    assert [a.index, b.index, c.index] == [0, 1, 2]
    assert took == pytest.approx(2 * 8192 / 48000, rel=0.25)       # two blocks' worth of real time, not instantly
    assert live.stats.dropped == 0


def test_overlapping_blocks_come_sooner_and_stay_phase_true():
    qa, fake = setup()
    qa.set_input_range(6)
    hop = N // 4
    with qa.live(block=N, tone_hz=1000, tone_dbv=-6.0, channels="LR", wait_when_full=True, hop=hop) as live:
        bs = take(live, 8, settled=True)
    pairs = 0
    for a, b in zip(bs, bs[1:]):
        if b.segment == a.segment and b.index == a.index + 1:
            assert b.frame_start - a.frame_start == hop                         # a new block every quarter block
            assert np.array_equal(b.left[:N - hop], a.left[hop:])               # sharing three quarters with the last
            pairs += 1
    assert pairs >= 3
    for b in bs:
        check_level_and_phase(b, -6.0, fake.latency_frames(b.fs))                            # each still reads true
    with pytest.raises(ValueError):
        qa.live(block=N, hop=N + 1)


def test_every_live_block_counts_in_what_the_inputs_reached():
    """Live blocks count in qa.reach as single acquisitions do: the highest RMS at the device (the gain before the
    inputs divided out) and the largest peak on the inputs themselves."""
    import math
    qa, fake = setup()
    qa.set_input_range(6)
    qa.ext_db = (-6.0, -6.0)
    qa.reach_reset()
    with qa.live(block=8192, tone_hz=1000, tone_dbv=-6.0, channels="L", wait_when_full=True) as live:
        take(live, 4, settled=True)
    r = qa.reach_summary()
    assert r["L"]["rmsDbv"] == pytest.approx(0.0, abs=0.05)                  # -6 dBV played, a 6 dB divider: 0 dBV at the device
    assert r["L"]["peakV"] == pytest.approx(math.sqrt(2) * 10 ** (-6 / 20), abs=0.02)
    assert r["R"]["rmsDbv"] < -80


# -- a block past what the inputs take stops the tone, or the looped waveform, at once (safety2-6) --------------------

@pytest.mark.parametrize("what", ["tone", "waveform"])
def test_a_live_block_past_the_inputs_limit_disarms_and_fades_the_outputs_out(what):
    qa, fake = setup(dut_gain_db=34.0)                  # 0 dBV in: 70.9 V peak on the inputs
    qa.set_input_range(42)
    fake.keep_stream_out = True
    if what == "tone":
        kw = dict(tone_hz=1000, tone_dbv=0.0)
    else:
        k = np.arange(4800)
        w = np.sqrt(2) * np.sin(2 * np.pi * 10 * k / 4800)      # 100 Hz, 1 V RMS, looped
        kw = dict(waveform=(w, np.zeros_like(w)), waveform_hz=100.0, tone_dbv=0.0)
    with qa.live(block=N, wait_when_full=True, **kw) as live:
        for _ in range(200):
            live.next_block()
            if qa.input_over is not None:
                break
        assert qa.input_over is not None and qa.input_over["channel"] == "L" and not qa.armed
        quiet = take(live, 2, settled=True, where=lambda b: b.tone_hz is None)    # faded out: what follows is silence
    assert all(np.max(np.abs(b.left)) < 0.01 for b in quiet)
    l, r = played(fake)
    assert np.all(l[-4 * P.CHUNK_FRAMES:] == 0) and np.all(r == 0)
    with pytest.raises(NotArmed) as e:
        qa.live(block=N, tone_hz=1000, tone_dbv=-40.0)
    assert "the outputs were silenced" in str(e.value)


# -- a tone change while the segment ends for a register change waits for the next segment (safety2-9) ----------------

def _at_once(live, *cmds):
    """Commands landing in one batch, as a level change does when it follows a range change within a chunk."""
    with live._lock:
        live._cmds.extend(cmds)


def test_a_level_change_while_an_input_range_change_waits_doesnt_hold_the_range_change_off():
    qa, fake = setup()
    qa.set_input_range(0)
    with qa.live(block=N, tone_hz=1000, tone_dbv=-20.0, channels="L", wait_when_full=True) as live:
        take(live, 2, settled=True)
        _at_once(live, ("range", 6), ("tone", live._checked(1000, -18.0, "L"), qa.output_range))
        new = take(live, 2, settled=True, where=lambda b: b.input_range == 6)
    assert all(b.segment >= 2 and b.tone_dbv == -18.0 for b in new)      # the range changed, and the new level plays
    for b in new:
        check_level_and_phase(b, -18.0, fake.latency_frames(b.fs))
    assert fake.stream_writes == []                                     # registers only with the stream stopped


def test_two_quick_level_changes_the_first_needing_another_output_range_end_on_the_second():
    qa, fake = setup()
    qa.set_input_range(6)
    with qa.live(block=N, tone_hz=1000, tone_dbv=-30.0, channels="L", wait_when_full=True) as live:
        take(live, 2, settled=True)
        assert qa.output_range == -12
        _at_once(live, ("tone", live._checked(1000, -5.0, "L"), -2), ("tone", live._checked(1000, -20.0, "L"), -12))
        new = take(live, 2, settled=True, where=lambda b: b.segment >= 2)
        assert all(b.tone_dbv == -20.0 and b.output_range == -12 for b in new)      # the latest level, on its own range
        for b in new:
            check_level_and_phase(b, -20.0, fake.latency_frames(b.fs))
        live.set_tone(1000, -5.0)                                       # and later changes still take effect
        b = take(live, 1, settled=True, where=lambda b: b.tone_dbv == -5.0)[0]
        assert b.output_range == -2
        check_level_and_phase(b, -5.0, fake.latency_frames(b.fs))
    assert not live._registers


def test_stop_fades_out_at_once_even_while_a_register_change_waits():
    qa, fake = setup()
    qa.set_input_range(0)
    fake.keep_stream_out = True
    live = qa.live(block=N, tone_hz=1000, tone_dbv=-20.0, channels="L", wait_when_full=True)
    take(live, 2, settled=True)
    _at_once(live, ("range", 6), ("tone", live._checked(1000, -18.0, "L"), qa.output_range))
    t0 = time.monotonic()
    live.stop()
    assert time.monotonic() - t0 < 1.0 and not live.running and not live.stats.stop_late
    l, r = played(fake)
    assert np.all(l[-L.TAIL_CHUNKS * P.CHUNK_FRAMES:] == 0) and np.all(r == 0)
    assert not fake.streaming and qa._live is None and qa.armed


def test_a_stop_that_runs_out_of_time_disarms_and_says_so():
    qa, fake = setup()
    fake.keep_stream_out = True
    live = qa.live(block=N, tone_hz=1000, tone_dbv=-20.0, channels="L", wait_when_full=True)
    take(live, 2, settled=True)
    live.stop(timeout=0.0)                                              # no time at all: the fallback ends it
    assert live.stats.stop_late and not qa.armed and not live.running
    l, _ = played(fake)
    assert np.all(l[-L.TAIL_CHUNKS * P.CHUNK_FRAMES:] == 0)
