"""The DoP check holds each channel against its own PCM full scale, reads the level and the stream comparison apart, and
says which capture it judged [design 4.4, 6.2, 9.2].

- A balance moves one channel only [design 6.1, 13.1], so the decoded tone on each channel is held against that
  channel's own PCM full scale (pcm:t0 of the same run), never the first channel's.
- The expected level is the witness of lock [design 4.4]; it is read whether or not the decoded noise and THD+N match
  the stream's own [design 6.2], and a mismatch is not put down to a cause the reading does not show.
- path.dop judges one DSD tone capture; it names it, and a burst of hiss (lock lost for a moment) in another DSD tone
  capture of the run is not passed over.

The parts are played to simulated DACs that accept DoP and captured at 192 kHz, as in tests/test_dac_dsd_meas.py. The
compiled modulator is built in a temporary folder; without a C compiler the file is skipped. The tolerances are this
file's own judgement."""
import math

import numpy as np
import pytest

from conftest import need_native

import dac.native as N
from dac import pathcheck as PC
from dac import run as RUN
from dac.dsd.render import dop_feed, render
from dac.meas import run as meas_run
from dac.model import Capture, ClockFit, MeasInput, spec
from dac.sim.dac import SimulatedDac, capture as sim_capture, lines_of
from dac.sim.faults import FaultyFeed, fault
from conftest import run_native_dir  # noqa: E402

DSD64 = 2822400
CARRIER = DSD64 // 16
FS = 192000
READ_S = 0.3
RENDER_S = 0.7
FULL_V = 2.0


@pytest.fixture(scope="module")
def native(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv(N.ENV_DIR, run_native_dir())
    N.reset()
    try:
        need_native("the compiled DSD modulator")
    except BaseException:
        mp.undo()
        raise
    yield
    N.reset()
    mp.undo()


def _dac(*, level_db=0.0, gains=(0.0, 0.0), noise_v=0.0):
    return SimulatedDac(name="Test DAC", full_scale_v=FULL_V, ppm=3.8, noise_v=noise_v, seed=13, filter="sharp",
                        channel_gain_db=gains, dsd={"accepts": True, "level_db": level_db})


class Player:
    """As tests/test_dac_dsd_meas.py's: one part after another to one simulated DAC, each captured and analysed as the
    runner would; `faults` go between the DoP words and the DAC."""

    def __init__(self, dac):
        self.dac, self.t = dac, 0.0

    def part(self, name, sent, faults=()):
        if hasattr(sent, "lead"):
            feed = dop_feed(sent)
            frames, length, lead_s = feed.frames, feed.length, sent.lead / float(sent.rate)
            if faults:
                frames = FaultyFeed(feed, list(faults), bits=24, rate=CARRIER).frames
        else:
            frames, length, lead_s = sent.frames, None, 0.0
        start = self.t + 0.05
        self.dac.play(rate=CARRIER, bits=24, frames=frames, lines=lines_of(sent), start_s=start, length=length,
                      carrier="dop")
        n = RUN.record_frames(READ_S, sent, FS)
        t0 = start + lead_s + 0.05
        left, right = sim_capture(self.dac, FS, t0, n, analyzer_noise_dbv=-140.0, seed=7)
        self.t = t0 + n / FS
        periods, read_s = RUN.reading_periods(READ_S, sent)
        plan = RUN.Plan(name, sent.spec, seconds=READ_S, ranges="one").to_json()
        plan.update(periods=periods, readingS=read_s)
        cap = Capture(fs=FS, left=left, right=right, input_range=12, overloaded=False, spec=sent.spec,
                      digest=sent.digest, meta={"plan": plan, "leadS": 0.0, "mainsHz": 50.0})
        rate = sent.rate if hasattr(sent, "lead") else sent.spec.rate
        d = self.dac
        a0 = float(d.dac_time(np.array([t0]))[0] - d.dac_time(np.array([start]))[0])
        a1 = float(d.dac_time(np.array([t0 + 1.0]))[0] - d.dac_time(np.array([t0]))[0])
        fit = ClockFit(FS, int(rate), (a0, a1, 0.0), 0.0, "pilots: the simulated DAC's own clock, given by the test")
        return RUN.analyse_part(name, sent, cap, fit=fit)


def _dsd(level):
    return render(spec("sine", DSD64, bits=1, fmt="dsd", level=level, freq=1000.0, profile="quiet", seed=1,
                       params={}), seconds=RENDER_S)


@pytest.fixture(scope="module")
def streams(native):
    from dac import signals
    return {"dsd:t20": _dsd(-20.0), "dsd:t0": _dsd(0.0),
            "pcm:t0": signals.make(spec("sine", CARRIER, bits=24, level=0.0, freq=1000.0, dither="tpdf", seed=1))}


def _inp(parts):
    return MeasInput(parts=dict(parts), settings={"dac": {"bandEdge": 20000.0, "notchQ": 3.0}, "mainsHz": 50.0,
                        "path": {"extL": 0.0, "extR": 0.0}})


def test_each_channel_is_held_against_its_own_pcm_full_scale(streams):
    """PCM full scale 2 V on the left and 1 V on the right (a balance on the PCM path); the decoded -20 dB SA-CD tone
    is 0.2 V on both. On the right it is -14 dBFS: 6 dB from either offset of [design 9.2], so not confirmed. Held
    against the left's 2 V it would read -20 dBFS and match."""
    pcm = Player(_dac(gains=(0.0, -20.0 * math.log10(2.0)))).part("pcm:t0", streams["pcm:t0"])
    dsd = Player(_dac()).part("dsd:t20", streams["dsd:t20"])
    pc = meas_run("path.dop", _inp({"dsd:t20": dsd, "pcm:t0": pcm})).checks[0]
    ch = pc.figures["channels"]
    assert ch["L"]["toneDbfs"] == pytest.approx(-20.0, abs=0.2), ch["L"]
    assert ch["R"]["toneDbfs"] == pytest.approx(-14.0, abs=0.2), ch["R"]
    assert pc.word == "cannot tell", pc.detail
    assert ch["L"]["fullScaleV"] == pytest.approx(2.0, rel=0.01), ch["L"]
    assert ch["R"]["fullScaleV"] == pytest.approx(1.0, rel=0.01), ch["R"]
    # the same DAC on both paths: both channels confirmed
    same = Player(_dac())
    ok = meas_run("path.dop", _inp({"dsd:t20": same.part("dsd:t20", streams["dsd:t20"]),
                                    "pcm:t0": same.part("pcm:t0", streams["pcm:t0"])})).checks[0]
    assert ok.word == "confirmed", ok.detail


def test_a_quiet_tone_with_extra_noise_shows_both_and_names_no_cause(streams):
    """The decoded tone 12 dB under where either offset puts it, and its noise about 3 dB over the stream's own: both
    are said; neither "locked" (the expected level is the witness of lock [design 4.4]) nor a cause of the noise."""
    sent = streams["dsd:t20"]
    own = (sent.figures.get("channels") or {}).get("L") or sent.figures
    own_noise_db = float(own["noiseDbSacd"]) - float(own["toneDbSacd"])
    tone_v = FULL_V * 10 ** ((-20.0 - 12.0) / 20.0)
    pl = Player(_dac(level_db=-12.0, noise_v=tone_v * 10 ** (own_noise_db / 20.0)))
    parts = {"dsd:t20": pl.part("dsd:t20", sent), "pcm:t0": Player(_dac()).part("pcm:t0", streams["pcm:t0"])}
    pc = meas_run("path.dop", _inp(parts)).checks[0]
    for ch, info in pc.figures["channels"].items():
        assert info["noiseDb"] - info["ownNoiseDb"] == pytest.approx(3.0, abs=1.0), info
    assert pc.word in ("cannot tell", "not shown"), pc.detail
    assert "neither 0 nor about −6 dB" in pc.detail and "above the stream's own" in pc.detail, pc.detail
    for ch, info in pc.figures["channels"].items():
        assert info["offsetDb"] == pytest.approx(-12.0, abs=0.3), info
    low = pc.detail.lower()
    assert "locked" not in low and "own noise or distortion is over" not in low, pc.detail


def test_lock_lost_in_another_dsd_capture_is_not_passed_over(streams):
    """dsd:t20 is the capture judged and plays clean; dsd:t0 of the same run loses one DoP marker [DoP 1.1 §4]: a burst
    of hiss there. The result names the capture judged and does not confirm lock for the run."""
    pl = Player(_dac())
    at = streams["dsd:t0"].lead // 16 + int(0.2 * CARRIER)
    parts = {"dsd:t20": pl.part("dsd:t20", streams["dsd:t20"]),
             "dsd:t0": pl.part("dsd:t0", streams["dsd:t0"], faults=[fault("lose-dop-marker", at=at)]),
             "pcm:t0": pl.part("pcm:t0", streams["pcm:t0"])}
    alone = PC.dop(parts["dsd:t0"], None, FULL_V)
    assert alone.word == "failed" and "lost lock" in alone.detail, alone.detail
    pc = meas_run("path.dop", _inp(parts)).checks[0]
    assert pc.word == "failed", pc.detail
    assert "dsd:t20" in pc.detail and "dsd:t0" in pc.detail and "lost lock" in pc.detail, pc.detail
    # with no fault in the other capture: confirmed, and still said on which capture
    clean = Player(_dac())
    ok_parts = {n: clean.part(n, streams[n]) for n in ("dsd:t20", "dsd:t0", "pcm:t0")}
    ok = meas_run("path.dop", _inp(ok_parts)).checks[0]
    assert ok.word == "confirmed" and "dsd:t20" in ok.detail and "dsd:t0" in ok.detail, ok.detail


def test_a_whole_record_out_of_lock_in_another_capture_is_not_passed_over(streams):
    """dsd:t20 is the capture judged and plays clean; for dsd:t0 of the same run the DAC no longer takes DoP, so that
    whole record is the hiss of [design 4.4], with no burst in it. Its own check fails; the run's is not confirmed."""
    pl = Player(_dac())
    parts = {"dsd:t20": pl.part("dsd:t20", streams["dsd:t20"])}
    pl.dac.dsd = dict(pl.dac.dsd, accepts=False)
    parts["dsd:t0"] = pl.part("dsd:t0", streams["dsd:t0"])
    pl.dac.dsd = dict(pl.dac.dsd, accepts=True)
    parts["pcm:t0"] = pl.part("pcm:t0", streams["pcm:t0"])
    alone = PC.dop(parts["dsd:t0"], None, FULL_V)
    assert alone.word == "failed", alone.detail
    assert not any(i.get("bursts") for i in alone.figures["channels"].values()), alone.figures
    pc = meas_run("path.dop", _inp(parts)).checks[0]
    assert pc.word == "failed", pc.detail
    assert "dsd:t0 L" in pc.detail and "dsd:t0 R" in pc.detail, pc.detail
    assert set(pc.figures["lockLookedAt"]) == {"dsd:t0"} and pc.figures["lockLostElsewhere"], pc.figures


def test_a_locked_tone_with_extra_noise_names_no_cause(streams):
    """The decoded tone at its expected level and its noise about 3 dB over the stream's own: the level is said, the
    noise is said to be over the stream's own, and no cause is named. A payload bit lost on the way under kept markers
    raises the noise too [design 4.2 "What proves what"; DoP 1.1 §2], so the DAC or the analyzer is not shown to be
    it."""
    sent = streams["dsd:t20"]
    own = (sent.figures.get("channels") or {}).get("L") or sent.figures
    own_noise_db = float(own["noiseDbSacd"]) - float(own["toneDbSacd"])
    tone_v = FULL_V * 10 ** (-20.0 / 20.0)
    pl = Player(_dac(noise_v=tone_v * 10 ** (own_noise_db / 20.0)))
    parts = {"dsd:t20": pl.part("dsd:t20", sent), "pcm:t0": Player(_dac()).part("pcm:t0", streams["pcm:t0"])}
    pc = meas_run("path.dop", _inp(parts)).checks[0]
    for ch, info in pc.figures["channels"].items():
        assert abs(info["offsetDb"]) < 0.3, info          # at the 0 dB offset: the level is the witness
        assert info["noiseDb"] - info["ownNoiseDb"] == pytest.approx(3.0, abs=1.0), info
    assert pc.word == "not shown", pc.detail
    assert "above the stream's own" in pc.detail, pc.detail
    low = pc.detail.lower()
    assert "the dac's or the analyzer's" not in low and "own noise or distortion is over" not in low, pc.detail


def test_the_fallback_l2_is_each_channels_own(streams):
    """No pcm:t0 in the run, so path.dop falls back on L2 [design 9.1], read at full scale: the record's L2 by channel (2 V
    left, 1 V right, a balance [design 6.1, 13.1]), not the run's one figure (the lower channel's) on both. The DAC's
    right channel is 6 dB down on DSD as on PCM, so each decoded tone is -20 dBFS against its own channel's figure."""
    dsd = Player(_dac(gains=(0.0, -20.0 * math.log10(2.0)))).part("dsd:t20", streams["dsd:t20"])
    inp = MeasInput(parts={"dsd:t20": dsd}, settings={"dac": {"bandEdge": 20000.0, "notchQ": 3.0}, "mainsHz": 50.0,
                        "path": {"extL": 0.0, "extR": 0.0}},
                    l2_v=1.0, l1_dbfs=0.0, record={"l2VByChannel": {"L": 2.0, "R": 1.0}, "l2BasisRange": {"L": 12, "R": 12}})
    pc = meas_run("path.dop", inp).checks[0]
    ch = pc.figures["channels"]
    assert ch["L"]["fullScaleV"] == pytest.approx(2.0), ch["L"]
    assert ch["R"]["fullScaleV"] == pytest.approx(1.0), ch["R"]
    assert ch["L"]["toneDbfs"] == pytest.approx(-20.0, abs=0.2), ch["L"]
    assert ch["R"]["toneDbfs"] == pytest.approx(-20.0, abs=0.2), ch["R"]
    assert pc.word == "confirmed", pc.detail


def test_a_quiet_tone_in_the_dacs_own_noise_is_not_taken_for_lost_lock(streams):
    """dsd:t60 on a noisy DAC that stays locked: its THD+N is over DOP_UNLOCKED_THDN_DB from the DAC's own noise, not
    a hiss of [design 4.4]. At -60 dB SA-CD it is looked at for bursts only, so the run does not fail on it."""
    sent = _dsd(-60.0)
    noise_v = FULL_V * 10 ** ((-60.0 - 25.0) / 20.0)
    pl = Player(_dac(noise_v=noise_v))
    parts = {"dsd:t20": pl.part("dsd:t20", streams["dsd:t20"]), "dsd:t60": pl.part("dsd:t60", sent),
             "pcm:t0": pl.part("pcm:t0", streams["pcm:t0"])}
    alone = PC.dop(parts["dsd:t60"], None, FULL_V)
    assert any((i.get("thdnDb") or 0.0) > PC.DOP_UNLOCKED_THDN_DB for i in alone.figures["channels"].values()), \
        alone.figures
    assert not any(i.get("bursts") for i in alone.figures["channels"].values()), alone.figures
    pc = meas_run("path.dop", _inp(parts)).checks[0]
    assert pc.word != "failed", pc.detail
    assert pc.figures["lockLostElsewhere"] == [], pc.figures
    assert "dsd:t60 looked at for bursts of hiss only" in pc.detail, pc.detail
