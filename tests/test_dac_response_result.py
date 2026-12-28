"""What a run of Impulse & step response says where there is nothing to be measured: a recording the analyzer may have lost
part of, one on which its input was overloaded, one whose mark is missing, one that lost samples, and a channel with
nothing on it. None gives a figure as measured, and each says what was found. And the result of a recording analysed again
is the one it gave the first time.

The recordings are the file route's own (tests/test_dac_response_run.py), of the simulated DAC, with the fault put into
them; the one with a loss is made by the modelled device of tests/late_analyzer.py, whose transfers come late."""
import copy
import json

import numpy as np
import pytest

from app import dacanalyse as DA
from app import dacsource as DS
from app import engine as E
from app import present as PR
from dac import names as NM
from qa403 import acquisitions as A
from qa403 import protocol as P
from qa403 import transport as T
from tests import late_analyzer as LA

import test_dac_file_player as FP
import test_dac_response_run as RUN
from dac.sim import SimulatedDac

M, PART = "impulse", "irsweep"
_native_dir = RUN._native_dir


@pytest.fixture(scope="module")
def heard(tmp_path_factory):
    """One whole recording of the file, and its settings."""
    s = RUN.settings({"levels": "-40, -60"})
    raw, _ = RUN.acquired(tmp_path_factory.mktemp("heard"), s)
    return raw, s


def changed(raw, fault):
    """The recording with `fault`(left, right) put into it, as a run of its own."""
    out = copy.deepcopy(raw)
    x = [np.array(out.arrays[f"{PART}:{c}"]) for c in "LR"]
    x = fault(*x) or x
    for c, v in zip("LR", x):
        out.arrays[f"{PART}:{c}"] = v
    return out


def place(raw, seconds):
    """The recording's frame at `seconds` of the signal."""
    return int(seconds * raw.fs - raw.meta["parts"][0]["meta"]["playedFrom"] * raw.fs / 48000)


def nothing_measured(res, words, channels="LR"):
    readings = [r for p in res["dac"]["results"] for r in p["readings"] if r["channel"] and r["channel"] in channels]
    assert len(readings) == 9 * len(channels)
    for r in readings:
        assert r["value"] is None and words in r["reason"], r
    if channels == "LR":
        assert not res["dac"]["record"]["response"]["whole"] and not res["dac"]["record"]["response"]["channels"]
        json.dumps(res)
        PR.present(M, {"results": res, "settings": RUN.settings(), "measurement": M})


def continuity(res):
    k, = [k for k in res["dac"]["paths"] if k["name"] == "continuity"]
    return k


def test_a_recording_that_may_have_lost_a_part_is_not_analysed_as_if_it_were_whole(tmp_path):
    """The file plays once, so its recording is not made again: the analyzer's transfers come 0.5 s late in the sweep, where
    0.2 s of them are queued."""
    s = RUN.settings({"levels": "-40, -60"})
    fake, qa = FP._settling()
    fake.realtime = False
    real, devices = fake.stream, []
    asked = []
    play = DS.demo_player(tmp_path / "files", SimulatedDac(noise_v=3e-6, ppm=37.0), qa=qa, stop_first=True)

    def stream(out, in_flight=None, started=None, stop=None, stop_gate=None, times=None):
        w = A._NOW.what if isinstance(A._NOW.what, dict) else {}
        if not (A.used() and w.get("part") == PART and len(out) > 120 * P.CHUNK_BYTES):
            return real(out, in_flight, started, stop, stop_gate, times)
        dev = LA.Device(qa.sample_rate)
        middle = len(out) // P.CHUNK_BYTES // 2
        dev.late = {middle: 0.5}
        t = T.UsbTransport()
        t._usb1, t._h, t._ctx, t.ping_in_streams = dev.usb1, dev, dev, False
        devices.append(dev)
        got = P.deinterleave_in(t.stream(bytes(len(out)), in_flight, None, stop, stop_gate, times))
        k = (np.asarray(got[1], np.int64) >> 12 << 12) + (np.asarray(got[0], np.int64) >> 12)
        # what the analyzer would have sent, had it lost nothing, and of that the frames it did send
        data = real(out + bytes(len(out) // 2 // P.CHUNK_BYTES * P.CHUNK_BYTES), in_flight, started, stop, stop_gate, None)
        return np.frombuffer(data, dtype=f"V{P.FRAME_BYTES}")[k].tobytes()
    fake.stream = stream

    def pause(words, extra):
        asked.append(extra["number"])
        play(extra["number"])
    raw = E.ACQUIRE[M](FP._ctx(qa, s, tmp_path, pause=pause))
    # (the first play only gave the input range)
    assert set(asked) == {1} and len(devices) == 1 and devices[0].lost, "recorded once, with a loss, and not again for it"
    res = E.ANALYSE[M](raw, s)
    assert res["acquisitions"] == {"repeated": 0, "withLosses": 1}
    assert [e["acquisition"] for e in res["losses"]] == [DS.part_words(PART)]
    lost = sum(n for _, n in devices[0].lost)
    assert res["losses"][0]["frames"] > 0.95 * lost > 0.1 * raw.fs
    nothing_measured(res, "part of a recording may be missing")
    k = continuity(res)
    assert (k["word"], k["reason"]) == ("not shown", "acquisition-lost-here")


def test_a_recording_that_overloaded_the_input_gives_no_figure(heard):
    raw, s = heard
    bad = copy.deepcopy(raw)
    bad.meta["parts"][0]["overloaded"] = True
    res = DA.analyse(bad, s)
    nothing_measured(res, "input was overloaded")
    assert (continuity(res)["word"], continuity(res)["reason"]) == ("cannot tell", "overloaded")


@pytest.mark.parametrize("mark", ["start", "end"])
def test_a_missing_mark_is_said_with_what_to_do(heard, mark):
    raw, s = heard
    at = raw.meta["parts"][0]
    lay = DS.plans(M, s)[0]
    from dac.signals import response as SR
    a, b = getattr(SR.layout(lay.spec), f"{mark}_mark")
    noise = np.random.default_rng(1).normal(0.0, 3e-6, (2, len(raw.arrays[f"{PART}:L"])))

    def cut(x, y):
        k = slice(max(0, place(raw, a / 48000) - 200), None if mark == "end" else place(raw, b / 48000) + 200)
        x[k], y[k] = noise[0][k], noise[1][k]
    res = DA.analyse(changed(raw, cut), s)
    nothing_measured(res, f"the {mark} mark of the test file was not found")
    k = continuity(res)
    assert (k["word"], k["reason"]) == ("cannot tell", "mark-missing") and "Play the whole file" in k["detail"]
    said = NM.describe("continuity", k["word"], k["reason"])
    assert "Play the whole file" in said["do"] and at["name"] == PART


@pytest.mark.parametrize("lost", [24, 48, 480])
def test_samples_lost_in_the_recording_give_no_figure(heard, lost):
    raw, s = heard
    from dac.signals import response as SR
    lay = SR.layout(DS.plans(M, s)[0].spec)
    k = place(raw, sum(lay.silences[0]) / 2 / 48000)
    res = DA.analyse(changed(raw, lambda x, y: [np.delete(v, np.s_[k:k + lost]) for v in (x, y)]), s)
    nothing_measured(res, f"{lost} frames lost between the start mark and the sweep")
    assert (continuity(res)["word"], continuity(res)["reason"]) == ("failed", "timing-step")
    assert "or the DAC's clock moved there" in continuity(res)["detail"]


@pytest.mark.parametrize("dead", ["L", "R"])
def test_a_channel_of_zeros_says_so_and_leaves_the_other_its_figures(heard, dead):
    raw, s = heard
    whole = DA.analyse(raw, s)
    res = DA.analyse(changed(raw, lambda x, y: (x * (dead != "L"), y * (dead != "R"))), s)
    nothing_measured(res, "no signal on this input", dead)
    good = "LR".replace(dead, "")
    for r in [r for p in whole["dac"]["results"] for r in p["readings"] if r["channel"] == good]:
        assert RUN.reading(res, r["key"], good)["value"] == pytest.approx(r["value"], rel=1e-9), r["key"]
    assert continuity(res)["word"] == "confirmed"


def test_a_mark_in_the_noise_is_said_to_be_that(heard):
    raw, s = heard
    rng = np.random.default_rng(2)
    res = DA.analyse(changed(raw, lambda x, y: (x + rng.normal(0, 0.5, len(x)), y + rng.normal(0, 0.5, len(y)))), s)
    nothing_measured(res, "too close to the noise")
    assert continuity(res)["reason"] == "mark-noisy" and "DAC peak level" in continuity(res)["detail"]


def test_a_recording_analysed_again_gives_the_same_result(heard):
    raw, s = heard
    first = DA.analyse(raw, s)
    DA.clear_cache()
    again = DA.analyse(copy.deepcopy(raw), json.loads(json.dumps(s)))
    assert json.dumps(first["dac"]["results"], sort_keys=True) == json.dumps(again["dac"]["results"], sort_keys=True)
    assert first["dac"]["record"]["response"] == again["dac"]["record"]["response"]
