"""What the times of a single acquisition's transfers say of frames that may be missing (issue #11): planted times, made by
a device modelled here, so nothing depends on how busy the computer is. The device plays what it was given, one transfer
after the other at its own clock; where the next was not there in time, the frames that fell due are the loss. A freeze of
the whole program also delays when an arrival is noticed; a pause of the device delays everything after it.

A transfer is 2048 frames: 42.7 ms at 48 kHz, 10.7 at 192, 5.3 at 384. 0.2 s of them are kept with the analyzer: 5, 19 and
38. The expected values are the model's own record of what fell due, never the code's."""
import numpy as np
import pytest

from app import engine as E
from app import settings as ST
from qa403 import QA403, arrivals
from qa403 import protocol as P
from qa403 import transport as T
from qa403.errors import Silenced, TransferError
from qa403.fake import FakeAnalyzer
from tests import late_analyzer as LA

CHUNK = 2048
DEPTH = {48000: 5, 96000: 10, 192000: 19, 384000: 38}
LEAD = {48000: 1, 96000: 2, 192000: 4, 384000: 8}


def device(count, fs, held=(), frozen=True, ppm=0.0, start=0.0, late=(), pause=(), depth=None, scatter=0.0):
    """([(handed over, noticed)], [(transfer, frames that fell due before it)]). held {transfer: s that the program stands
    still before it hands it over}, `frozen`: nothing is noticed meanwhile either; ppm: how fast the device's clock is; start:
    s from the first hand-over until the device begins; late {transfer: s noticed late}; pause {transfer: s that the device
    pauses in it}."""
    one = CHUNK / fs / (1 + ppm * 1e-6)
    held, late, pause, depth = dict(held), dict(late), dict(pause), depth or DEPTH[fs]
    rng = np.random.default_rng(1)
    t, end = 100.0, 100.0 + start
    handed, seen, lost, freezes = [], [], [], []
    for k in range(count):
        if k >= depth:
            t = max(t, seen[k - depth])
        if k in held:
            if frozen:
                freezes.append((t, t + held[k]))
            t += held[k]
        handed.append(t)
        t += 2e-5                                                  # (handing one over takes a moment)
        if k and handed[k] > end:
            lost.append((k, (handed[k] - end) * fs))
        end = max(end, handed[k]) + one + pause.get(k, 0.0)
        a = end + late.get(k, 0.0) + (abs(rng.normal(0, scatter)) if scatter else 0.0)
        seen.append(next((b for a0, b in freezes if a0 < a < b), a))
    seen = [next((b for a0, b in freezes if a0 < a < b), a) for a in seen]
    return list(zip(handed, seen)), lost


def told(times, fs, lead=None, frames=None):
    """(transfer of the record it is told before, frames) of each loss; the block without its lead-in and tail."""
    lead = LEAD[fs] if lead is None else lead
    got = arrivals.of_acquisition(fs, times, lead * CHUNK, (len(times) - 2 * lead) * CHUNK if frames is None else frames)
    return [(e["frame"] // CHUNK + lead, e["frames"]) for e in got]


def near(got, lost, within):
    assert len(got) == len(lost), (got, lost)
    for (k, frames), (k0, truly) in zip(got, lost):
        assert k == k0 and abs(frames - truly) <= within, (got, lost)


# -- the start ---------------------------------------------------------------------------------------------------------------

def test_a_freeze_as_the_stream_begins_is_a_queue_that_ran_dry():
    """The program stands still for 0.5 s with ten transfers handed over (107 ms): 75000 frames fell due. Everything that had
    arrived is noticed at once when it goes on, so the first arrivals say nothing of it: the hand-overs do."""
    times, lost = device(40, 192000, {10: 0.5})
    assert [k for k, _ in lost] == [10] and 75000 < lost[0][1] < 76000
    near(told(times, 192000), lost, 200)


@pytest.mark.parametrize("whole", [True, False])
def test_the_same_over_the_real_transport(whole):
    qa, devices = LA.single(192000, {10: 0.5}, whole)
    rec = qa.record(32 * CHUNK)
    assert rec.repeated and len(devices) == 2                      # noticed, and so made again
    assert max(m for _, m in devices[0].lost) > 40000


@pytest.mark.parametrize("fs, k, frames", [(96000, 1, 3000), (96000, 1, 5000), (192000, 3, 9000)])
def test_a_loss_that_begins_in_the_part_thrown_away_and_reaches_into_the_block_is_told(fs, k, frames):
    times, lost = device(40, fs, {k: k * CHUNK / fs + frames / fs})
    (k0, truly), = lost
    assert k0 == k < LEAD[fs] and k * CHUNK + truly > LEAD[fs] * CHUNK       # it does reach in
    e, = arrivals.of_acquisition(fs, times, LEAD[fs] * CHUNK, 30 * CHUNK)
    assert e["frame"] == 0 and abs(e["frames"] - truly) < 100


def test_a_step_of_the_devices_own_in_the_block_is_told_from_half_a_transfer_on():
    """Every transfer handed over in time. In the part thrown away: not told, a real unit's first ones may come unevenly."""
    at = lambda k, s: told(device(60, 48000, pause={k: s})[0], 48000)              # noqa: E731
    assert at(0, 0.05) == []                                                       # before the block's first frame
    assert [f for _, f in at(1, 0.05)] == pytest.approx([2400], abs=2) == [f for _, f in at(3, 0.05)]
    assert at(2, 0.01) == [] and [f for _, f in at(20, 0.01)] == pytest.approx([480], abs=2)


def test_a_device_that_begins_late_makes_no_later_hold_up_look_dry():
    times, lost = device(200, 48000, {50: 0.15}, start=0.1)
    assert lost == [] and told(times, 48000) == []


def test_small_gaps_before_each_of_the_first_transfers_are_all_told():
    """Nine transfers, the queue empty for 2 ms before each of the second to the seventh: the arrivals never settle."""
    times, lost = device(9, 48000, {k: 0.002 for k in range(1, 7)}, frozen=False, depth=1)
    assert [k for k, _ in lost] == [1, 2, 3, 4, 5, 6]
    got = arrivals.of_acquisition(48000, times, 2 * CHUNK, 5 * CHUNK)
    assert {e["frame"] // CHUNK + 2 for e in got} >= {3, 4, 5, 6}
    assert sum(e["frames"] or e["withinFrames"] for e in got) >= sum(m for k, m in lost if k > 2) - 100


# -- the end -----------------------------------------------------------------------------------------------------------------

def test_a_queue_that_ran_dry_just_before_the_end_is_told_and_one_after_it_is_not():
    times, lost = device(30, 192000, {25: 0.5})                    # the block is transfers 4 to 25
    near(told(times, 192000), lost, 200)
    times, lost = device(30, 192000, {26: 0.5})
    assert lost[0][0] == 26 and told(times, 192000) == []          # all of it in the tail
    times, lost = device(8, 48000, {4: 0.3})                       # a short record, one transfer of the block after it
    near(told(times, 48000, lead=2), lost, 100)


def test_callbacks_that_come_late_at_the_end_with_the_queue_never_empty_are_no_loss():
    times, lost = device(20, 192000, late={17: 0.005, 18: 0.005, 19: 0.005})
    assert lost == [] and told(times, 192000) == []
    times, lost = device(40, 48000, late=dict(zip(range(34, 40), (0.005, 0.009, 0.007, 0.012, 0.006, 0.008))))
    assert lost == [] and told(times, 48000) == []


# -- two clocks --------------------------------------------------------------------------------------------------------------

LONGEST = [(48000, 4096), (384000, 11250)]       # 8388608 frames, the most a measurement may hold, are 175 s at 48 kHz; a DAC's
#                                                  acquisition of 60 s is 23 million at 384 kHz


@pytest.mark.parametrize("fs, count", LONGEST)
@pytest.mark.parametrize("ppm", [-200, -100, 100, 200])
def test_a_clock_that_differs_is_no_loss_and_hides_none(fs, count, ppm):
    clean, lost = device(count, fs, ppm=ppm, scatter=2e-4)
    assert lost == [] and told(clean, fs) == []
    busy, lost = device(count, fs, {count - 60: 0.15}, ppm=ppm, scatter=2e-4)        # shorter than what is queued
    assert lost == [] and told(busy, fs) == []
    dry, lost = device(count, fs, {count - 60: 0.4}, ppm=ppm, scatter=2e-4)
    near(told(dry, fs), lost, fs * 0.002)


def test_the_longest_record_the_app_takes_is_no_longer_than_these():
    assert E.MAX_FRAMES == 4096 * CHUNK
    assert ST.SCHEMA["dac"]["acquisitionS"].hi * 384000 <= 11250 * CHUNK


# -- when a transfer counts as handed over -----------------------------------------------------------------------------------------

def test_a_transfer_counts_as_handed_over_once_its_input_half_is():
    """The output half can be taken and the input half held up: until that one is there nothing can be received."""
    given = []

    def refuse(ep, k):
        if ep == P.EP_DATA_IN:
            given.append(T.time.monotonic())
        return False
    dev = LA.Device(48000, refuse=refuse)
    t = T.UsbTransport()
    t._usb1, t._h, t._ctx, t.ping_in_streams = dev.usb1, dev, dev, False
    times = []
    t.stream(bytes(8 * P.CHUNK_BYTES), 5, times=times)
    assert len(times) == len(given) == 8 and all(q >= g for (q, _), g in zip(times, given))


# -- transfers that don't come back ---------------------------------------------------------------------------------------------

def test_nothing_runs_on_a_connection_with_transfers_still_pending():
    dev = LA.Device(48000)
    t = T.UsbTransport()
    t._usb1, t._h, t._ctx, t.ping_in_streams = dev.usb1, dev, dev, False
    calls = [0]

    def stop():
        calls[0] += 1
        dev.stuck = calls[0] > 6
        return dev.stuck
    with pytest.raises(Silenced):                                  # (what ended it is said first)
        t.stream(bytes(16 * P.CHUNK_BYTES), 5, stop=stop)
    handed = len(dev.handed)
    for again in (lambda: t.stream(bytes(8 * P.CHUNK_BYTES), 5), lambda: t.open_stream(lambda n: bytes(n * P.CHUNK_BYTES), 5)):
        with pytest.raises(TransferError, match="To play or record again, disconnect the analyzer, then connect it again"):
            again()
    assert len(dev.handed) == handed


# -- where only a part of a record is used -------------------------------------------------------------------------------------------

def lossy_analyzer(fs=48000, **kw):
    fake = FakeAnalyzer(seed=1, **kw)
    qa = QA403(fake, sample_rate=fs, relock_s=0, settle_s=0)
    qa.connect()
    qa.arm(0.0)
    return qa, fake


@pytest.mark.parametrize("meas, patch", [("imd", {"imd": {"std": "Multitone", "level": -20.0}}),
                                         ("xtalk", {"xtalk": {"method": "Sweep"}})])
def test_a_place_is_counted_in_the_frames_that_the_run_uses(meas, patch, monkeypatch):
    """Both throw away what they read first (the settling), after the driver's own lead-in: a loss there is none of the
    run's, and one in the rest has its place counted from the first frame that is used."""
    s = ST.validate_patch(ST.defaults(), dict({"analyzer": {"settle": 0.1}}, **patch))
    qa, fake = lossy_analyzer()
    real = QA403.record_waveform
    lead, used_of = CHUNK, []
    monkeypatch.setattr(QA403, "record_waveform", lambda self, n, **k: (used_of.append((n, k)), real(self, n, **k))[1])
    raw = E.ACQUIRE[meas](E.Ctx(qa, s))
    whole = max(n for n, _ in used_of)                             # (the probes before the sweep are shorter)
    pre = whole - max(np.asarray(x).shape[-1] for x in raw.arrays.values() if np.asarray(x).shape[-1] <= whole)
    assert 0 < pre < whole and pre % CHUNK == 0
    for place, used in ((lead + pre // 2, False), (lead + pre + 4 * CHUNK, True)):
        qa, fake = lossy_analyzer()
        stream = fake.stream

        def lose(out, in_flight=None, started=None, stop=None, stop_gate=None, times=None):
            if len(out) // P.FRAME_BYTES >= whole:
                fake.lose_in = [{"frame": place, "frames": 3000}]
            return stream(out, in_flight, started, stop, stop_gate, times)
        fake.stream = lose
        raw = E.ACQUIRE[meas](E.Ctx(qa, s))
        got = raw.meta.get("acquisitionLosses") or []
        if not used:
            assert got == [] and raw.meta["acquisitions"]["withLosses"] == 0
        else:
            assert got and {e["frame"] for e in got} == {(place // CHUNK) * CHUNK - lead - pre}

