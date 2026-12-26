"""A single acquisition that lost frames says so, is taken again once where that is the same over again, and a run that
goes on with one all the same says what may be missing and is not judged (issue #11).

Three kinds of evidence. The real stream of the USB transport over the modelled device of tests/late_analyzer.py, which
loses what falls due while the computer is late, or pauses (which of the two a real unit does is not known). The simulated
analyzer (qa403.fake), told to lose frames at a place (lose_in). And lists of times written out by hand. The expected
values come from the arithmetic: a transfer is 2048 frames, and the lead-in before a block 2048, 4096 and 8192 at 48, 96
and 192 kHz."""
import json
import threading
import time
import types

import numpy as np
import pytest

import dac.native as N
from app import characterise as CH
from app import check384 as CK
from app import dacanalyse as DA
from app import engine as E
from app import limits as LM
from app import lost as LO
from app import present as PR
from app import settings as ST
from app.controller import Controller
from app.store import Store
from dac import names as NM
from qa403 import QA403
from qa403 import acquisitions as A
from qa403 import arrivals
from qa403 import protocol as P
from qa403 import signals
from qa403 import transport as T
from qa403.errors import NotArmed, Silenced
from qa403.fake import FakeAnalyzer
from tests import late_analyzer as LA

CHUNK, FS = 2048, 192000
FIELDS = {"frame", "frames", "cause", "estimated", "filled", "withinFrames", "placeWithinFrames"}


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


def analyzer(fs=48000, **kw):
    fake = FakeAnalyzer(seed=1, **kw)
    qa = QA403(fake, sample_rate=fs, relock_s=0, settle_s=0)
    qa.connect()
    qa.arm(0.0)
    return qa, fake


# -- how much is queued, and what a stop takes back --------------------------------------------------------------------------

@pytest.mark.parametrize("fs, depth", [(48000, 5), (96000, 10), (192000, 19)])
def test_every_single_acquisition_queues_a_fifth_of_a_second(fs, depth):
    qa, fake = analyzer(fs)
    for take in (lambda: qa.record(4 * CHUNK), lambda: qa.record(4 * CHUNK, tone_hz=1000.0, tone_dbv=-20.0),
                 lambda: qa.record_waveform(4 * CHUNK, left=np.full(4 * CHUNK + 2 * signals.lead_frames(fs), 0.01))):
        fake.in_flight_asked = None
        take()
        assert fake.in_flight_asked == depth


@pytest.mark.parametrize("fs, depth", [(48000, 5), (96000, 10), (192000, 19)])
def test_a_stop_takes_back_everything_that_is_queued_and_hands_nothing_more_over(fs, depth):
    """Over the real transport. The device's clock is slow enough that nothing it was given has played when the stop comes
    (a transfer takes it 4 s), so the whole queue is there to be taken back."""
    qa, devices = LA.single(fs, clock=512)
    qa.arm(0.0)

    def stop():
        while not devices or len(devices[0].handed) < 2 * depth:
            time.sleep(0.002)
        qa.disarm()
    th = threading.Thread(target=stop, daemon=True)
    th.start()
    with pytest.raises(NotArmed):
        qa.record(64 * CHUNK, tone_hz=1000.0, tone_dbv=-20.0)
    th.join()
    dev = devices[0]
    want = {(ep, k) for ep in (P.EP_DATA_OUT, P.EP_DATA_IN) for k in range(depth)}
    assert set(dev.handed) == want and len(dev.handed) == 2 * depth              # no more than were with the analyzer
    assert {(ep, k) for ep, k, _ in dev.ended} == want and {s for _, _, s in dev.ended} == {dev.usb1.TRANSFER_CANCELLED}
    assert dev.stops == 1 and dev.due == []                                      # and then the stream was stopped, once
    assert len(devices) == 2 and len(devices[1].handed) == 2                     # (the silence after a stopped tone: one pair)


def test_a_stop_while_the_last_of_it_drains_takes_that_back_too():
    qa, devices = LA.single(FS, clock=512)
    qa.arm(0.0)
    out = bytes(12 * P.CHUNK_BYTES)
    n = [0]

    def stop():
        n[0] += 1
        return n[0] > 24 + 3                                       # asked twice a chunk; then while it drains
    with pytest.raises(Silenced):
        qa.transport.stream(out, 19, stop=stop)
    assert len(devices[0].handed) == 24 and [s for *_, s in devices[0].ended] == [devices[0].usb1.TRANSFER_CANCELLED] * 24


# -- what the arrivals tell of a single acquisition --------------------------------------------------------------------------

def held_up(whole, **how):
    """A record of 0.7 s at 192 kHz over the modelled device, the program held up for 0.5 s before it hands over the 40th
    pair of transfers: with 0.2 s queued, the queue is empty for about 0.3 s, some 57000 frames."""
    qa, devices = LA.single(FS, {40: 0.5}, whole, **how)
    with A.acquiring(again=False), A.counted() as tally:
        rec = qa.record(64 * CHUNK)
    assert tally["withLosses"] == 1 and tally["repeated"] == 0 and len(devices) == 1
    assert len(rec.left) == 64 * CHUNK                                           # its full length, and no error, as before
    return rec, LA.numbers(qa, rec.left, rec.right), devices[0]


def told_truly(rec, first, frames):
    """The largest loss against the truth: the place to the transfer, the length to 10 ms (a busy computer's scatter)."""
    e = max(rec.losses, key=lambda e: e["frames"] or 0)
    assert set(e) == FIELDS and (e["cause"], e["estimated"], e["filled"]) == ("stream", True, False)
    assert frames > 40000 and abs(e["frames"] - frames) <= 1920 and e["withinFrames"] <= 1920
    assert abs(e["frame"] - first) <= 3 * CHUNK and CHUNK <= e["placeWithinFrames"] <= 24 * CHUNK


SKIP = signals.lead_frames(FS)


@pytest.mark.parametrize("whole", [False, True])
def test_frames_that_an_analyzer_drops_while_the_program_is_held_up_are_told(whole):
    rec, k, dev = held_up(whole)
    assert np.array_equal(k, LA.heard(dev.lost, SKIP, 64 * CHUNK))               # those the device never sent are missing
    first, frames = max(dev.lost, key=lambda x: x[1])
    told_truly(rec, first - SKIP, frames)


@pytest.mark.parametrize("whole", [False, True])
def test_an_analyzer_that_pauses_loses_none_and_the_arrivals_look_the_same(whole):
    rec, k, dev = held_up(whole, pauses=True)
    assert np.array_equal(k, np.arange(SKIP, SKIP + 64 * CHUNK)) and dev.lost == []
    first, frames = max(dev.paused, key=lambda x: x[1])
    told_truly(rec, first - SKIP, frames)


def times(count, fs=48000, depth=None, lost=(), late=(), noticed=()):
    """(handed over, complete) of `count` transfers, the queue `depth` deep: lost {transfer: s that the queue was empty before
    it}; late {transfer: s that it was noticed late}; noticed: as late, and every one after it too."""
    one, depth = CHUNK / fs, depth or {48000: 5, 96000: 10, 192000: 19, 384000: 38}[fs]
    lost, late, noticed = dict(lost), dict(late), dict(noticed)
    out, end, shift = [], 100.0, 0.0
    for k in range(count):
        shift += noticed.get(k, 0.0)
        at = out[k - depth][1] if k >= depth else 100.0
        if k in lost:
            at = end + lost[k]
        end = max(end, at) + one
        out.append((at, end + shift + late.get(k, 0.0)))
    return out


def of(ts, fs=48000, lead=CHUNK, frames=None):
    return arrivals.of_acquisition(fs, ts, lead, (len(ts) - 2) * CHUNK if frames is None else frames)


def test_a_steady_stream_lost_nothing_and_a_busy_computer_that_catches_up_neither():
    assert of(times(200)) == []
    assert of(times(200, late={20: 0.15, 21: 0.11, 60: 0.02, 198: 0.1, 199: 0.06})) == []
    # (two clocks that differ: tests/test_single_arrivals.py)


@pytest.mark.parametrize("fs, lead", [(48000, 1), (192000, 4)])
@pytest.mark.parametrize("k", [6, 30, 60])
def test_a_queue_that_ran_dry_is_told_with_its_place_and_its_length(fs, lead, k):
    e, = of(times(80, fs, lost={k: 0.05}), fs, lead * CHUNK, (80 - 2 * lead) * CHUNK)
    assert e == {"frame": (k - lead) * CHUNK, "frames": round(0.05 * fs), "cause": "stream", "estimated": True, "filled": False,
                 "withinFrames": 1, "placeWithinFrames": CHUNK}


def test_a_loss_near_the_end_is_told_by_when_the_transfer_was_handed_over():
    """Too few transfers follow it for the arrivals to tell a loss from delay; the hand-overs tell the length."""
    e, = of(times(20, lost={18: 0.05}))                                          # the block's last transfer, of 20 with the tail
    assert (e["frame"], e["frames"], e["estimated"], e["placeWithinFrames"]) == (17 * CHUNK, 2400, True, CHUNK)     # 0.05 s at 48 kHz
    assert of(times(20, lost={17: 0.05}))[0]["frames"] == 2400                   # (three follow: the arrivals tell the length)
    assert of(times(20, lost={19: 0.05})) == []                                  # before the tail: the block is whole
    # the same two noticed late and no more: handed over in time, so nothing can be missing
    assert of(times(20, noticed={18: 0.05})) == []


def test_what_was_thrown_away_is_dropped_and_what_reaches_into_the_block_is_kept_in_it():
    lead = 4
    lost = lambda k: of(times(80, FS, lost={k: 0.05}), FS, lead * CHUNK, 72 * CHUNK)          # noqa: E731
    short = [of(times(80, FS, lost={k: 0.01}), FS, lead * CHUNK, 72 * CHUNK) for k in (1, 2)]       # 1920 frames
    assert short == [[], []] and lost(76) == []       # in the lead-in, and after the end
    assert [e["frame"] for e in lost(2)] == [0]                                   # 9600 frames missing from its third transfer on: into the block
    at = lost(4)
    assert [(e["frame"], e["placeWithinFrames"]) for e in at] == [(0, CHUNK)]     # right before the block's first frame
    # told from the arrivals alone, just before a transfer that was noticed later still: in it, or in the one after it. Where
    # the block begins between the two, it may reach into the block
    e, = arrivals.of_acquisition(FS, times(80, FS, noticed={9: 0.05}, late={9: 0.004}), 10 * CHUNK, 60 * CHUNK)
    assert (e["frame"], e["placeWithinFrames"]) == (0, CHUNK)


def test_a_step_as_the_stream_begins_is_no_loss_where_every_transfer_was_handed_over_in_time():
    """How evenly a real analyzer's first transfers come is not known: a first one that came early would make every later one
    look late, and every run lossy."""
    assert of(times(60, noticed={1: 0.01})) == [] == of(times(60, noticed={4: 0.02}))
    assert [e["frame"] for e in of(times(60, lost={2: 0.02}))] == [CHUNK]         # (the queue empty then: a loss all the same)
    assert [e["frames"] for e in of(times(60, noticed={20: 0.02}))] == [960]      # (and a pause of the analyzer's own later on)


# -- the record ----------------------------------------------------------------------------------------------------------------

def test_a_clean_record_is_what_it_was_bit_for_bit():
    """Beside one from a transport as it was, which takes neither the depth nor the list for the times."""
    def old(fake):
        real = fake.stream
        fake.stream = lambda out: real(out)
    for take in (lambda qa: qa.record(8 * CHUNK), lambda qa: qa.record(8 * CHUNK, tone_hz=1000.0, tone_dbv=-10.0, channels="LR"),
                 lambda qa: qa.record_waveform(4 * CHUNK, left=np.full(6 * CHUNK, 0.1), keep_all=True)):
        qa, _ = analyzer(distortion=(1e-3, 1e-3))
        qa2, fake2 = analyzer(distortion=(1e-3, 1e-3))
        old(fake2)
        a, b = take(qa), take(qa2)
        assert np.array_equal(a.left, b.left) and np.array_equal(a.right, b.right) and a.losses == b.losses == []
        assert (a.block_start, a.adc_peak_fraction, a.overloaded, a.tone_hz, a.repeated) == (b.block_start, b.adc_peak_fraction, b.overloaded, b.tone_hz, False)


LOSS = {"frame": 3 * CHUNK, "frames": 3000}                          # 62.5 ms, 2 transfers into a block at 48 kHz


def test_a_record_that_lost_frames_is_taken_again_once_and_the_first_thrown_away():
    qa, fake = analyzer()
    clean = qa.record(8 * CHUNK, tone_hz=1000.0, tone_dbv=-10.0)
    n, w = fake.streams, len(fake.writes)
    fake.lose_in = [dict(LOSS, how="drop")]
    with A.counted() as t:
        rec = qa.record(8 * CHUNK, tone_hz=1000.0, tone_dbv=-10.0)
    assert fake.streams == n + 2 and t == {"repeated": 1, "withLosses": 0, "losses": []}
    assert rec.losses == [] and rec.repeated and rec.tone_hz == clean.tone_hz and rec.fs == clean.fs
    assert abs(np.abs(rec.left).max() - np.abs(clean.left).max()) < 1e-3
    assert fake.writes[w:] == []                                       # no range moved, no register written for it
    fake.lose_in = [dict(LOSS), dict(LOSS)]
    with A.counted() as t:
        rec = qa.record(8 * CHUNK, tone_hz=1000.0, tone_dbv=-10.0)
    assert fake.streams == n + 4 and (t["repeated"], t["withLosses"]) == (1, 1)               # twice at the most
    e, = rec.losses
    assert (e["frame"], e["frames"]) == (2 * CHUNK, 3000) and t["losses"] == [dict(e, of=(1000.0, -10.0), rate=48000)]


def test_the_second_plays_the_same_and_nothing_else():
    qa, fake = analyzer()
    played, real = [], fake._stream
    fake._stream = lambda out: (played.append(bytes(out)), real(out))[1]
    fake.lose_in = [dict(LOSS)]
    qa.record(8 * CHUNK, tone_hz=1000.0, tone_dbv=-10.0)
    assert len(played) == 2 and played[0] == played[1]


@pytest.mark.parametrize("gate", ["disarmed", "ceiling", "outputs", "limit", "connection", "live"])
def test_every_gate_is_asked_again_before_the_second(gate):
    """What changes between the two as another thread would change it: right after the first record is back."""
    qa, fake = analyzer()
    real, streams = QA403._play_once, []

    def once(self, *a, **k):
        rec = real(self, *a, **k)
        streams.append(fake.streams)
        if len(streams) == 1:
            if gate == "disarmed":
                qa.disarm()
            elif gate == "ceiling":
                qa.arm(-30.0)
            elif gate == "outputs":
                qa.arm(0.0, channels="R")
            elif gate == "connection":
                qa.connected = False
            elif gate == "live":
                qa._live = types.SimpleNamespace(running=True, _thread=None)
            else:
                qa.input_over = {"channel": "L", "peakV": 41.0, "read": "", "words": "past the limit"}
        return rec
    qa._play_once = once.__get__(qa)
    fake.lose_in = [dict(LOSS)]
    n = fake.streams
    if gate in ("disarmed", "limit"):                                   # (what comes next is refused, as it always was)
        rec = qa.record(8 * CHUNK, tone_hz=1000.0, tone_dbv=-10.0)
        assert rec.losses and not rec.repeated
        with pytest.raises(NotArmed):
            qa.record(8 * CHUNK, tone_hz=1000.0, tone_dbv=-10.0)
    else:
        with pytest.raises(Exception) as e:
            qa.record(8 * CHUNK, tone_hz=1000.0, tone_dbv=-10.0)
        assert type(e.value).__name__ == {"ceiling": "AboveCeiling", "outputs": "NotArmed", "connection": "NotConnected", "live": "QA403Error"}[gate]
    assert fake.streams == n + 1                                        # nothing played a second time


@pytest.mark.parametrize("change", ["scale", "pin"])
def test_the_second_is_played_by_the_output_settings_of_its_own_moment(change):
    """An attenuator put after the outputs, or an output range pinned, between the two: the second plays the same at the
    device, through what is there now."""
    qa, fake = analyzer()
    real, ranges = QA403._play_once, []

    def once(self, *a, **k):
        rec = real(self, *a, **k)
        ranges.append(rec.output_range)
        if len(ranges) == 1:
            if change == "scale":
                qa.pad_db = 6.0
            else:
                qa.output_pin = 18
        return rec
    qa._play_once = once.__get__(qa)
    played, stream = [], fake._stream
    fake._stream = lambda out: (played.append(np.frombuffer(out, "<i4").astype(float)), stream(out))[1]
    fake.lose_in = [dict(LOSS)]
    rec = qa.record(8 * CHUNK, tone_hz=1000.0, tone_dbv=-10.0)
    assert rec.repeated and len(played) == 2
    volts = [np.abs(p).max() * 10 ** (r / 20) for p, r in zip(played, ranges)]          # on the output leg, to a constant
    if change == "scale":
        assert volts[1] / volts[0] == pytest.approx(10 ** (6 / 20), rel=0.02)            # 6 dB more before 6 dB of attenuation
    else:
        assert ranges[0] < 18 == ranges[1] and volts[1] / volts[0] == pytest.approx(1.0, rel=0.02)


def test_a_record_past_the_inputs_limit_is_not_taken_again():
    qa, fake = analyzer(dut_gain_db=40.0)
    qa.set_input_range(42)
    fake.lose_in = [dict(LOSS)]
    with A.counted() as t:
        rec = qa.record(8 * CHUNK, tone_hz=1000.0, tone_dbv=0.0)          # 141 V at the peak
    assert rec.over_input and rec.losses and not rec.repeated and not qa.armed and fake.streams == 1
    assert (t["repeated"], t["withLosses"]) == (0, 1)


def test_what_is_thrown_away_is_neither_taken_again_nor_counted_and_one_no_forbids_it():
    qa, fake = analyzer()
    fake.lose_in = [dict(LOSS)]
    with A.counted() as t, A.acquiring(kept=False):
        rec = qa.record(8 * CHUNK)
    assert rec.losses and t == {"repeated": 0, "withLosses": 0, "losses": []} and fake.streams == 1
    asked = []
    fake.lose_in = [dict(LOSS)]
    with A.counted() as t, A.acquiring(again=lambda rec: asked.append(rec) or True), A.acquiring("the sweep", again=False):
        rec = qa.record(8 * CHUNK)
    assert (t["repeated"], t["withLosses"], t["losses"][0]["of"]) == (0, 1, "the sweep") and fake.streams == 2
    assert A.used() and A.may_repeat(rec)                              # all of it undone after
    fake.lose_in = [dict(LOSS)]
    with A.acquiring(again=lambda rec: asked.append(rec) or True), A.acquiring("the sweep"):
        qa.record(8 * CHUNK)
    assert fake.streams == 4 and [bool(r.losses) for r in asked] == [True]      # asked once, with the record before it


# -- a run ----------------------------------------------------------------------------------------------------------------------

QUICK = {"analyzer": {"settle": 0.1}, "thd": {"fft": 16384, "level": -6.0, "range": 6}, "noise": {"fft": 8192, "range": 0},
         "tvf": {"pts": "1", "fft": 8192, "level": -10.0, "settle": None}, "tvl": {"from": -30, "to": -10, "step": 10, "fft": 8192},
         "limits": {"on": True, "thd": -20.0, "tvf": -20.0, "tvl": -20.0, "noise": -40.0}}


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "p", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    c.new_project("Test")
    c.patch_settings(QUICK)
    c.connect()
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")
    yield c
    c.shutdown()


def run(c, m, lose=()):
    c.qa.transport.lose_in = [dict(x) for x in lose]
    j = c.wait_job(c.run(m)["id"], 90)
    assert j["state"] == "done" and c.qa.transport.lose_in == [], j
    return j, c.results(m)


def lost_checks(res):
    return [k for k in res["checks"] if k.get("id") == "run.losses"]


AT_ONE = dict(LOSS, hz=640.0)                                          # one of the sweep's points: 632.5 Hz


def test_a_sweep_whose_loss_the_repeat_cured_is_an_ordinary_run(ctl):
    j, r = run(ctl, "tvf", [AT_ONE])
    res = r["results"]
    assert res["acquisitions"] == {"repeated": 1, "withLosses": 0} and "losses" not in res and lost_checks(res) == []
    assert r["verdict"]["pass"] is True and not r.get("ungraded") and "notJudged" not in j["results"][0]
    _, clean = run(ctl, "tvf")
    assert clean["results"]["acquisitions"] == {"repeated": 0, "withLosses": 0}
    assert [k["text"] for k in clean["results"]["checks"]] == [k["text"] for k in res["checks"]]
    figures = lambda r: [(s["f"], s["L"]["thdn"] and round(s["L"]["thdn"])) for s in r["steps"]]          # noqa: E731
    assert figures(res) == figures(clean["results"]) and len(figures(res)) > 5


WORDS = ("Part of a recording may be missing: up to 62 ms at 0.09 s (632 Hz, −10 dBV). The results may be wrong. This run is not "
         "judged against limits. Run the measurement again. Closing other programs may help.")


def test_a_sweep_that_goes_on_with_a_lossy_point_says_where_and_is_not_judged(ctl):
    j, r = run(ctl, "tvf", [AT_ONE, AT_ONE])
    res = r["results"]
    assert res["acquisitions"] == {"repeated": 1, "withLosses": 1}
    assert res["losses"] == [{"frame": 4096, "frames": 3000, "cause": "stream", "estimated": True, "filled": False, "withinFrames": 1,
                              "placeWithinFrames": 2048, "acquisition": "632 Hz, −10 dBV"}]
    k, = lost_checks(res)
    assert (k["level"], k["outcome"], k["text"]) == ("warn", "cannot tell", WORDS)
    assert r["verdict"] is None and r["ungraded"] == {"L": "part of a recording may be missing"} == j["results"][0]["notJudged"]
    assert len(res["steps"]) == len(run(ctl, "tvf")[1]["results"]["steps"])              # every reading is shown
    # the results page: the notice a listening run's loss has, first of those that only advise, and "Not judged"
    p = r["present"]
    n = p["notices"][0]
    assert n == {"id": "notice:run.losses", "level": "warn", "cause": "run.losses", "action": None, "rows": n["rows"],
                 "head": "Part of a recording may be missing: up to 62 ms at 0.09 s (632 Hz, −10 dBV)",
                 "text": "Part of a recording may be missing: up to 62 ms at 0.09 s (632 Hz, −10 dBV). Run the measurement again. Closing other programs may help."}
    row, = [x for x in p["checkTable"]["run"] if x["name"] == "Recording completeness"]
    assert n["rows"] == [row["id"]] and row["labelWord"] == "inconclusive"
    assert p["grade"]["state"] == "ungraded" and p["grade"]["why"] == "part of a recording may be missing" and p["flags"][0]["text"] == n["head"]
    assert p["line"]["limit"] == "Limit not judged: part of a recording may be missing"


def test_a_limit_that_would_fail_judges_nothing_either_and_without_one_nothing_is_said_of_it(ctl):
    ctl.patch_settings({"limits": {"thd": -200.0}})
    j, r = run(ctl, "thd", [LOSS, LOSS])
    assert r["verdict"] is None and j["results"][0]["verdict"] is None and r["ungraded"] == {"L": "part of a recording may be missing"}
    assert run(ctl, "thd")[1]["verdict"]["pass"] is False
    lossy = run(ctl, "thd", [LOSS, LOSS])[1]["results"]
    assert LM.ungraded("thd", lossy, {"thd": None, "on": True}) is None
    assert LM.grade("thd", lossy, {"thd": -20.0, "on": True}, {"rules": [{"meas": "thd", "reading": "THD+N"}]}) is None


def test_every_measurement_counts_and_says_it(ctl):
    names = {"noise": "outputs silent", "thd": "999 Hz, −6 dBV", "tvl": "999 Hz, −30 dBV", "fr": "the sweep", "wave": "the wave",
             "imd": "60.1 Hz and 7 kHz, −6 dBV"}
    ctl.patch_settings({"fr": {"len": 65536, "level": -6.0, "range": 6}})
    for m, said in names.items():
        # (the wave's first acquisition is a short one that only finds the level: none of the run's)
        res = run(ctl, m, [dict(LOSS, after=1)] * 2 if m == "wave" else [LOSS, LOSS])[1]["results"]
        assert res["acquisitions"]["withLosses"] == 1 and len(lost_checks(res)) == 1, m
        if m != "tvl":
            assert [e["acquisition"] for e in res["losses"]] == [said], m
        else:
            assert res["losses"][0]["acquisition"].endswith("−30 dBV")
        assert run(ctl, m)[1]["results"]["acquisitions"] == {"repeated": 0, "withLosses": 0}, m


def test_a_saved_run_opens_with_what_it_said_and_one_of_an_earlier_version_says_nothing(ctl):
    j, r = run(ctl, "tvf", [AT_ONE, AT_ONE])
    rid = j["runIds"][0]
    rec = ctl.run_record(rid)
    assert rec["results"]["losses"] == r["results"]["losses"] and rec["verdict"] is None
    for how in ("measured", "now"):
        got = ctl.run_results(rid, analysis=how)
        assert got["results"]["acquisitions"] == {"repeated": 1, "withLosses": 1} and got["verdict"] is None
        assert [k["text"] for k in lost_checks(got["results"])] == [WORDS]
    raw = ctl.session.raw(rid)
    for k in ("acquisitions", "acquisitionLosses"):
        raw.meta.pop(k)
    old = E.ANALYSE["tvf"](raw, rec["settings"])
    assert not {"acquisitions", "losses"} & set(old) and lost_checks(old) == []
    assert LM.grade("tvf", old, rec["settings"]["limits"])["pass"] is True


def test_no_second_try_once_a_stop_is_asked_for(tmp_path):
    qa, fake = analyzer()
    s = ST.validate_patch(ST.defaults(), QUICK)
    asked = {"stop": False}
    real = fake._stream

    def stream(out):
        asked["stop"] = asked["stop"] or fake.streams == 2            # the third is under way as Stop is pressed
        return real(out)
    fake._stream = stream
    fake.lose_in = [dict(LOSS, after=2)]
    raw = E.ACQUIRE["tvf"](E.Ctx(qa, s, should_stop=lambda: asked["stop"]))
    assert raw.meta["cancelled"] and raw.meta["acquisitions"] == {"repeated": 0, "withLosses": 1} and fake.streams == 3


def test_a_sequence_goes_on_and_its_step_is_not_judged(ctl):
    rid = ctl.save_recipe({"name": "Two", "steps": [{"meas": "thd", "name": "One", "onFail": "stop", "limit": -20.0},
                                                    {"meas": "noise", "name": "Two", "limit": -40.0}]})["id"]
    ctl.qa.transport.lose_in = [dict(LOSS, hz=1000.0), dict(LOSS, hz=1000.0)]
    j = ctl.wait_job(ctl.run_recipe(rid)["id"], 90)
    assert j["state"] == "done", j
    assert [x.get("notJudged") for x in j["results"]] == [{"L": "part of a recording may be missing"}, None] and j["results"][1]["verdict"]["pass"]
    steps = ctl.recipe_runs()[0]["steps"]
    assert [x["status"] for x in steps] == ["not judged", "passed"] and steps[0]["ungraded"] == {"L": "part of a recording may be missing"}


def test_a_record_timed_from_a_change_of_range_is_not_taken_again():
    """The attenuator's release and the settling after a change are read from right after the change: a second record would
    begin when they are over."""
    qa, fake = analyzer()
    s = ST.validate_patch(ST.defaults(), {"analyzer": {"settle": 0.1}, "noise": {"fft": 8192, "range": 0, "floors": "Every range", "settleTime": "Measure"}})
    qa.disarm()
    long = []
    real = fake.stream

    def stream(out, in_flight=None, started=None, stop=None, stop_gate=None, times=None):
        if len(out) // P.FRAME_BYTES > 200000 and not long:
            fake.lose_in = [dict(LOSS)]
            long.append(fake.streams)
        return real(out, in_flight, started, stop, stop_gate, times)
    fake.stream = stream
    raw = E.ACQUIRE["noise"](E.Ctx(qa, s))
    assert long and raw.meta["acquisitions"] == {"repeated": 0, "withLosses": 1}


def test_the_wait_before_a_listening_run_is_no_part_of_its_count(ctl, monkeypatch):
    real, waits = QA403._play_once, []
    monkeypatch.setattr(QA403, "_play_once", lambda self, *a, **k: (waits.append(real(self, *a, **k)), waits[-1])[1])
    j, r = run(ctl, "pop", [LOSS])
    assert [len(w.losses) for w in waits if w.losses] == [1] and not any(w.repeated for w in waits)      # it was noticed, and only waited by
    assert r["results"]["acquisitions"] == {"repeated": 0, "withLosses": 0} and r["results"]["losses"] == [] and r["verdict"] is not None


# -- the words --------------------------------------------------------------------------------------------------------------------

def entry(frame=8192, frames=3000, within=1, acquisition="1 kHz, −10 dBV"):
    return {"frame": frame, "frames": frames, "cause": "stream", "estimated": True, "filled": False, "withinFrames": within,
            "placeWithinFrames": 2048, "acquisition": acquisition}


@pytest.mark.parametrize("losses, records, said", [
    ([entry(), entry(48000, 4800)], 1, "Parts of a recording may be missing: up to 162 ms at 2 places, the first at 0.17 s (1 kHz, −10 dBV)"),
    ([entry(), entry(acquisition="2 kHz, −10 dBV")], 2, "Parts of 2 recordings may be missing: up to 125 ms in all, the first at 0.17 s (1 kHz, −10 dBV)"),
    ([entry(acquisition="Silence (idle noise)")], 1, 'Part of a recording may be missing: up to 62 ms at 0.17 s in "Silence (idle noise)"'),
    ([entry(frames=None, within=480)], 1, "Part of a recording may be missing: up to 10 ms at 0.17 s (1 kHz, −10 dBV)"),
    ([entry(frames=None, within=None)], 1, "Part of a recording may be missing: an unknown length at 0.17 s (1 kHz, −10 dBV)")])
def test_what_the_warning_says(losses, records, said):
    k = LO.check(losses, records, 48000)
    again = "Run the measurement again. Closing other programs may help."
    assert k["text"] == f"{said}. The results may be wrong. This run is not judged against limits. {again}"
    shown = PR._analogue_check(0, k)
    n = LO.notice([shown], [{"id": "r", "members": [shown["id"]]}], PR.NOTICE_MAX)
    assert len(n["text"]) <= PR.NOTICE_MAX and n["text"].endswith(again) and n["rows"] == ["r"] and n["head"] in said
    assert shown["name"] == "Recording completeness" and shown["labelWord"] == "inconclusive"


def test_the_causes_of_several_levels_are_sentences_one_after_the_other():
    from app.controller import _levels_unjudged
    rows = [{"summary": f"{lv} dBV: THD+N", "notJudged": {"L": LO.UNGRADED}} for lv in (-30, -10)]
    assert _levels_unjudged(rows) == ("At -30 dBV: part of a recording may be missing. At -10 dBV: part of a recording may be missing")
    assert _levels_unjudged(rows + [{"summary": "0 dBV: THD+N"}]).endswith("may be missing. At 0 dBV: It has no verdict.")


# -- a DAC run --------------------------------------------------------------------------------------------------------------------

def dac_run(tmp_path, meas, part, which="", times=2, how="drop", **settings):
    """A run of a DAC on the simulated analyzer, the first `times` records of one capture's losing 3000 frames in the
    reading (`which`: "", "up" or "again"): (raw, results, the captures' names as they were recorded, each with whether
    its record was noticed to have lost some)."""
    from tests.test_dac_app_acquire import SLOW, _analyzer, _ctx, _settings
    fake, qa = _analyzer()
    s = _settings(**dict(dict(source="Audio device", device=SLOW, acquisitionS=0.3, checks="Rate, level and continuity"), **settings))
    left, seen, real = [times], [], fake.stream

    def stream(out, *a, **k):
        w = A._NOW.what if isinstance(A._NOW.what, dict) else {}
        if A.used():
            seen.append((w.get("part"), w.get("which", "")))
            if seen[-1] == (part, which) and left[0]:
                left[0] -= 1
                fake.lose_in = [{"frame": 5 * CHUNK, "frames": 3000, "how": how}]
        return real(out, *a, **k)

    def takes(out, in_flight=None, started=None, stop=None, stop_gate=None, times=None):
        return stream(out, in_flight, started, stop, stop_gate, times)
    fake.stream = takes
    play = qa._play_once

    def once(*a, **k):
        n = len(seen)
        rec = play(*a, **k)
        seen[n:] = [x + (bool(rec.losses),) for x in seen[n:]]
        return rec
    qa._play_once = once
    raw = E.ACQUIRE[meas](_ctx(qa, s, tmp_path))
    return raw, E.ANALYSE[meas](raw, s), seen


def paths(res):
    return {k["name"]: (k["word"], k.get("reason")) for k in res["dac"]["paths"]}


def test_a_dac_capture_that_plays_on_is_taken_again_and_the_run_is_clean(tmp_path):
    raw, res, seen = dac_run(tmp_path, "thd", "t1", times=1)
    assert seen[:2] == [("t1", "", True), ("t1", "", False)] and res["acquisitions"] == {"repeated": 1, "withLosses": 0}
    assert paths(res)["continuity"][0] == "confirmed" and "losses" not in res
    row = raw.meta["parts"][0]
    assert "losses" not in row["meta"]
    # the place in the signal is the second record's: later than the first's by at least the first's length
    n = len(raw.arrays["t1:L"])
    assert row["meta"]["playedFrom"] > n / raw.fs * 48000 * 0.9


def test_a_dac_capture_that_stays_lossy_is_shown_and_its_checks_are_not_judged(tmp_path):
    raw, res, _ = dac_run(tmp_path, "thd", "t1")
    assert res["acquisitions"] == {"repeated": 1, "withLosses": 1} and res["losses"][0]["acquisition"] == "Tone at −1 dB"
    assert raw.meta["parts"][0]["meta"]["losses"][0]["frame"] == 4 * CHUNK
    # no fault of the stream's is made of it: the record is not judged for a break, and the others are, as in a clean run
    cont = next(k for k in res["dac"]["paths"] if k["name"] == "continuity")
    assert (cont["word"], cont["reason"], cont["reasons"]) == ("cannot tell", "acquisition-lost-here", {"t1": "acquisition-lost-here"})
    assert not any(k.get("id") in ("stream.slip", "stream.glitch") for k in res["checks"]) and "broken" not in res["dac"]["record"]
    named = {k["name"]: k for p in res["dac"]["results"] for k in p["checks"]}
    for n in ("K2 two ranges (t1)", "K5 two methods (THD+N, t1)", "K5 split against the raw capture (t1)", "K8 power and vector averages (t1)",
              "two two-clock methods: t1"):
        assert (named[n]["word"], named[n]["reason"]) == ("not shown", "acquisition-lost-here"), n
    assert named["K5 two methods (THD+N, t0)"]["word"] == "confirmed" and named["K5 split against the raw capture (t0)"]["word"] == "confirmed"
    assert LM.ungraded("thd", res, {"thd": -20.0, "on": True}) == {"L": "part of a recording may be missing"}
    p = PR.present("thd", {"results": res, "verdict": None, "runId": None})
    assert [n["cause"] for n in p["notices"]].count("run.losses") == 1 and not any("lost-here" in n["cause"] for n in p["notices"])
    row = next(r for r in p["checkTable"]["run"] if r["name"] == "Stream continuity")
    assert row["labelWord"] == "not judged" and row["id"] in next(n for n in p["notices"] if n["cause"] == "run.losses")["rows"]


def test_the_reading_one_range_up_is_not_judged_alone(tmp_path):
    _, res, _ = dac_run(tmp_path, "thd", "t0", "up")
    cont = next(k for k in res["dac"]["paths"] if k["name"] == "continuity")
    assert cont["reasons"] == {"t0 one range up": "acquisition-lost-here"}
    assert res["losses"][0]["acquisition"] == "Tone at 0 dB, next higher input range"


@pytest.mark.parametrize("how", ["drop", "pause"])
def test_a_capture_between_two_pilots_is_not_taken_again(tmp_path, how):
    """The feed plays once, in step with its record."""
    raw, res, seen = dac_run(tmp_path, "dac", "zero", how=how, zero="Dither alone (AES17)", rate=44100, times=99)
    assert seen.count(("zero", "", True)) >= 2                # one after another with lower pilots: the last is kept, and counts
    assert res["acquisitions"] == {"repeated": 0, "withLosses": 1} and res["losses"][0]["acquisition"] == "Silence (idle noise)"
    assert [r["name"] for r in raw.meta["parts"] if r["meta"].get("losses")] == ["zero"]
    cont = next(k for k in res["dac"]["paths"] if k["name"] == "continuity")
    assert (cont["word"], cont["reason"], cont["reasons"]["zero"]) == ("cannot tell", "acquisition-lost-here", "acquisition-lost-here")
    assert paths(res)["word length (toggle)"] == ("not shown", "not-measured")                    # no toggle was played: that stands


def test_a_capture_replaced_by_one_with_lower_pilots_takes_its_loss_with_it(tmp_path):
    """The first record of the two only shows that the pilots have to play lower: nothing is read from it."""
    raw, res, seen = dac_run(tmp_path, "dac", "zero", zero="Dither alone (AES17)", times=1)
    got = [lossy for part, which, lossy in seen if (part, which) == ("zero", "")]
    assert got[0] is True and got[1:] and not any(got[1:])                                 # noticed in the first alone
    assert res["acquisitions"] == {"repeated": 0, "withLosses": 0} and "losses" not in res
    assert not any(r["meta"].get("losses") for r in raw.meta["parts"])
    cont = next(k for k in res["dac"]["paths"] if k["name"] == "continuity")
    assert cont["word"] == "confirmed"


@pytest.mark.parametrize("where, told", [("end", None), ("start", 0)])
def test_a_test_file_plays_on_so_no_capture_of_it_is_taken_again(tmp_path, monkeypatch, where, told):
    """The -60 dB file is read in two records: the one its header is in, and one on a lower range, placed from the header. Frames
    lost after the header take nothing from the second one; frames lost before it move its place in the file."""
    from tests import test_dac_file_player as FP
    fake, qa = FP._settling()
    s = FP._settings()
    FP._only(monkeypatch, "thd", ("t0", "t60"), s)
    player = FP.DS.demo_player(tmp_path / "files", FP._dac(), qa=qa, stop_first=True)
    asked, planted, real = [], [], fake.stream

    def stream(out, in_flight=None, started=None, stop=None, stop_gate=None, times=None):
        w = A._NOW.what if isinstance(A._NOW.what, dict) else {}
        if A.used() and w.get("part") == "t60":
            planted.append(1)
            if where == "end":                                       # each record of it that is used, near its end
                fake.lose_in = [{"frame": len(out) // P.FRAME_BYTES - 6 * CHUNK, "frames": 3000}]
            elif len(planted) == 1:                                  # the first alone, before the file plays in it
                fake.lose_in = [{"frame": 2 * CHUNK, "frames": 3000}]
        return real(out, in_flight, started, stop, stop_gate, times)
    fake.stream = stream

    def pause(words, details):
        asked.append(details["number"])
        player(details["number"])
    raw = E.ACQUIRE["thd"](FP._ctx(qa, s, tmp_path, pause=pause))
    assert asked == [1, 2] and len(planted) == 2                                  # each file asked for and played once
    assert raw.meta["acquisitions"] == {"repeated": 0, "withLosses": 1}
    rows = {r["name"]: r["meta"] for r in raw.meta["parts"]}
    assert "losses" not in rows["t0"] and len(rows["t60"]["losses"]) == 1
    if told is not None:
        assert rows["t60"]["losses"][0]["frame"] == told
        assert [e["frame"] for e in raw.meta["acquisitionLosses"]] == [told]          # one place, in the run's list too
    assert {e["acquisition"] for e in raw.meta["acquisitionLosses"]} == {"Tone at −60 dB"}


def test_the_checks_that_need_a_whole_record(monkeypatch):
    """Which checks are not judged, by the part whose record lost frames (the list of docs/api.md)."""
    from dac import pathcheck as PCK
    from dac.model import MeasInput, PathCheck, Result
    parts = {n: object() for n in ("t0", "t1", "ratecheck", "toggle:17", "n1", "n", "left", "right", "staircase", "known:0")}
    # (what a check is held against: tests/test_single_repeats.py, tests/test_single_references.py)
    monkeypatch.setattr(PCK, "_scale_from", lambda inp, ch=None, on=None: (None, "", False, "", ()))
    monkeypatch.setattr(PCK, "_driven", lambda p: ["L"])
    monkeypatch.setattr(PCK, "_main_line", lambda p, ch: True if p is parts["t0"] else None)
    monkeypatch.setattr(PCK, "_dop_tones", lambda inp: [])

    def judged(name, check, part, **record):
        res = Result(procedure=name, checks=[PathCheck(check, "failed", "It failed.")])
        DA._lossy_checks(res, name, MeasInput(parts=parts, settings={"dac": {"fullScaleV": 2.0}}, record=record), [(part, "")])
        return res.checks[0].reason != "acquisition-lost-here"
    for name, check, part in (("path.rate", "rate", "ratecheck"), ("path.level", "level", "t0"), ("path.toggle", "word length (toggle)", "toggle:17"),
                              ("path.sublsb", "word length (sub-LSB tone)", "sublsb"), ("path.dither", "word length (dither)", "n1"),
                              ("path.channels", "channels", "left"), ("path.deemphasis", "de-emphasis", "f:1000:-20"), ("path.dop", "dop", "dsd:t20"),
                              ("dsd.s11_lock", "lock and switching", "dsd:t20"), ("checks.k4_known", "K4 known distortion (L)", "known:0"),
                              ("lowlevel.x26", "staircase monotonic", "staircase"), ("checks.k2_ranges", "K2 two ranges (t1)", "t1")):
        assert not judged(name, check, part), check
        assert judged(name, check, "staircase" if part != "staircase" else "t1"), check
    res = Result(procedure="path.toggle", checks=[PathCheck("word length (toggle)", "not shown", "The toggle signals: not measured in this run.")])
    DA._lossy_checks(res, "path.toggle", MeasInput(parts=dict(parts, zero=object()), settings={}), [("zero", "")])
    assert res.checks[0].reason != "acquisition-lost-here"                                    # not played is not lost
    for check in ("readback", "K1 the analyzer's own figure", "K3 with and without a low-pass"):
        assert judged("checks", check, "t1"), check
    said = NM.describe("rate", "not shown", "acquisition-lost-here")
    assert said["word"] == "not judged" and said["do"] == "Run the measurement again. Closing other programs may help."


# -- the analyzer's characterisation, and the 384 kHz check ----------------------------------------------------------------------------

class _Bench:
    def __init__(self, qa):
        self.qa, self.asked = qa, []
        self.pause = lambda text, info: self.asked.append(info.get("step"))
        self.progress = lambda k, n, msg: None
        self.should_stop = lambda: False


def test_a_characterisation_notes_what_its_records_may_have_lost_with_the_part_that_read_them(monkeypatch):
    qa, fake = analyzer(192000)
    qa.disarm()
    at = {"frame": 10 * CHUNK, "frames": 9600}                                    # 50 ms
    fake.lose_in = [dict(at, after=2), dict(at, after=2)]                        # the third record of the noise, and its repeat
    out = CH.run(_Bench(qa), ["shorted"])
    note, = [n for n in out["notes"] if "may be missing" in n]
    assert note == ("Part of a recording may be missing: up to 50 ms at 0.06 s (outputs silent, 192 kHz sample rate). The figures may "
                    "be wrong. Run this part again. Closing other programs may help.")
    assert note in out["parts"]["shorted"]["notes"]
    fake.lose_in = [dict(at, after=2)]
    assert not any("may be missing" in n for n in CH.run(_Bench(qa), ["shorted"])["notes"])         # (the repeat cured it)


def test_the_json_of_a_result_holds_it(ctl):
    r = run(ctl, "thd", [LOSS, LOSS])[1]
    assert json.loads(json.dumps(r["results"]))["losses"] == r["results"]["losses"]


def test_a_baseline_read_from_a_lossy_record_is_saved_and_flagged(tmp_path):
    from tests.test_characterise_flow import _start, _through
    c = Controller(Store(tmp_path / "p", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    try:
        c.connect()
        c.qa.settle_s = 0.0
        real = []
        keep = c._keep_baseline_of
        c._keep_baseline_of = lambda results, passed, *a, **k: (real.append(dict(passed)), keep(results, passed, *a, **k))[1]
        play, once, got = QA403._play_once, [2], []

        def lossy(self, *a, **k):
            mine = k.get("tone_hz") and A._NOW.tally is not None and A._NOW.counts and once[0]
            if mine:                                                 # the first tone the baseline reads, and its repeat
                once[0] -= 1
                self.transport.lose_in = [dict(LOSS, frame=signals.lead_frames(self.sample_rate) + a[0] // 2)]
            rec = play(self, *a, **k)
            if mine:
                got.append(bool(rec.losses))
            return rec
        QA403._play_once = lossy
        try:
            j, _ = _through(c, _start(c, steps=[], baseline="unbalanced"))
        finally:
            QA403._play_once = play
        assert j["state"] == "done" and got == [True, True], j
        assert real[0]["thd"] is False and real[0]["noise"] is True
        assert {b["wiring"]: b for b in c.characterisation()["baselines"]}["unbalanced"]["state"] == "flagged"
    finally:
        c.shutdown()


def test_the_384_khz_check_is_not_judged_with_a_lossy_record_and_can_be_run_again(tmp_path):
    """Its first part, whole, on the simulated analyzer: a record of noise and the one made in its place lose 50 ms. The
    part passes neither, 384 kHz is not offered for it, and the same part run again without a loss counts."""
    from tests.test_check384_flow import _run
    c = Controller(Store(tmp_path / "p", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    try:
        c.connect()
        c.qa.settle_s = 0.0
        at = {"frame": 30 * CHUNK, "frames": 9600}
        real, lose, got = QA403._play_once, [2], []

        def lossy(self, n, *a, **k):
            if lose[0] and A._NOW.tally is not None and A.used() and self.sample_rate == 384000 and n > 64 * CHUNK:
                lose[0] -= 1
                self.transport.lose_in = [dict(at)]
                rec = real(self, n, *a, **k)
                got.append(len(rec.losses))
                return rec
            return real(self, n, *a, **k)
        QA403._play_once = lossy
        try:
            j = _run(c, "quiet")
        finally:
            QA403._play_once = real
        assert j["state"] == "done" and got == [1, 1], j
        info = c.check_384_info()
        part = next(p for p in info["parts"] if p["key"] == "quiet")
        assert part["state"] == "notJudged" and part["rows"] and {r["verdict"] for r in part["rows"]} == {"not judged"}
        assert part["notes"][0].startswith("Part of a recording may be missing: up to ")
        assert info["available"] is False and info["case"] in ("partMissing", "notJudged") and "failed" not in info["words"]
        assert _run(c, "quiet")["state"] == "done"
        part = next(p for p in c.check_384_info()["parts"] if p["key"] == "quiet")
        assert part["state"] == "passed" and {r["verdict"] for r in part["rows"]} == {"pass"}
    finally:
        c.shutdown()
