"""Acquisition for digital runs through a simulated audio device, end to end [design 12.4, 12.3, 7.1, 7.2]: the quick
checks and thd's two-range readings. Kept apart from test_dac_app_acquire, whose helpers they use, so each file stays
quick. The expected figures are the simulated device's presets (its -47.1 ppm clock, its volume control) and the
design's rules for ranges and capture rate; nothing here is a figure from a standard."""
import json

import numpy as np
import pytest

import dac.native as N
from app import dacsource as DS
from dac import signals
from dac.model import SignalSpec
from dac.run import analyse_part
from tests.test_dac_app_acquire import FS, SLOW, _analyzer, _capture_of, _ctx, _settings, _silent_outputs


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    """Anything that may build the compiled library builds it in a temporary folder."""
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


def test_dac_quick_checks_through_a_simulated_audio_device(tmp_path):
    fake, qa = _analyzer()
    # the slow filter passes the rate-check tone (50 Hz under half the rate [design 5.3]) that a sharp one removes
    s = _settings(source="Audio device", device=SLOW, checks="Rate, level and continuity", acquisitionS=0.3,
                  zero="Dither alone (AES17)", rate=44100)
    said = []
    ctx = _ctx(qa, s, tmp_path, progress=lambda k, n, w: said.append(w))
    raw = DS.acquire(ctx, "dac")
    planned = [p.name for p in DS.plans("dac", s)]
    m = raw.meta
    assert raw.meas == "dac" and raw.fs == FS
    assert [r["name"] for r in m["parts"]] == planned
    assert m["source"] == "dac" and m["route"] == "Audio device" and m["format"] == "PCM 44.1 kHz 24-bit"
    assert m["device"]["id"] == SLOW and m["readback"]["rate"] == 44100
    assert m["status"]["playing"] is False and m["l1Dbfs"] is None and m["characterisation"] is None
    # the Raw's arrays: every part's capture, float32, and the first part's capture in blocks as 'L' and 'R'
    for name in planned:
        for c in "LR":
            a = raw.arrays[f"{name}:{c}"]
            assert a.dtype == np.float32 and a.ndim == 1 and len(a) > 0
    assert raw.arrays["L"].dtype == np.float32 and raw.arrays["L"].ndim == 2
    assert raw.arrays["L"].shape == raw.arrays["R"].shape and raw.arrays["L"].size <= len(raw.arrays["left:L"])
    # ... holding the first part's capture itself, block after block (the run's WAV)
    k = raw.arrays["L"].size
    assert k >= DS.RAW_BLOCK and np.array_equal(raw.arrays["L"].ravel(), raw.arrays["left:L"][:k])
    assert np.array_equal(raw.arrays["R"].ravel(), raw.arrays["left:R"][:k])
    assert np.max(np.abs(raw.arrays["L"])) > 0.01                # the left-only tone, not zeros
    # [design 7.1]: captured at 48 kHz where DAC work is captured at 192 kHz: the result says so
    assert m["captureAsked"] == 192000 and "48 kHz" in m["captureWords"] and "192 kHz" in m["captureWords"]
    # each part's description makes the same signal again: the digest kept is the signal's
    for row in m["parts"]:
        assert signals.make(SignalSpec.from_json(row["spec"])).digest == row["digest"]
        assert "analysis" not in row["meta"] and row["meta"]["mainsHz"] == 50.0
    json.dumps(m)                                       # the meta is plain JSON (the run's record)
    # [design 12.3; design 7.2] item 1: the first capture on the highest range, then lower
    first = m["parts"][0]
    assert first["meta"]["ranges"][0] == 42 and first["range"] < 42
    assert all(r["range"] < 42 for r in m["parts"])
    # zero has no tone: it played between pilots [design 8.5], and its pilots' fit travels in the Raw
    zero = next(r for r in m["parts"] if r["name"] == "zero")
    assert zero["meta"]["plan"]["pilots"] is True and zero["meta"]["pilotFit"]["source"].startswith("pilots")
    # the analysis can rebuild every part from the Raw alone: the tone timed by its own lines [design 8.1], zero by
    # the pilots [design 8.5]; -47.1 ppm is the simulated device's preset offset
    t20 = analyse_part("t20", signals.make(SignalSpec.from_json(m["parts"][3]["spec"])), _capture_of(raw, m["parts"][3]))
    assert t20.grid is not None and t20.grid.fit.ppm == pytest.approx(-47.1, abs=0.1)
    zp = analyse_part("zero", signals.make(SignalSpec.from_json(zero["spec"])), _capture_of(raw, zero))
    assert zp.capture.meta["analysis"]["fit"] == "pilots" and zp.grid is not None
    # the run's arrays survive the project's store (np.savez with the parts' names as keys)
    np.savez_compressed(tmp_path / "r.npz", **raw.arrays)
    with np.load(tmp_path / "r.npz") as z:
        assert set(z.files) == set(raw.arrays) and np.array_equal(z["t20:L"], raw.arrays["t20:L"])
    assert fake.source is None                          # the stream this opened is closed: the DAC detached
    assert any("Part 1 of" in w for w in said)
    _silent_outputs(fake)


def test_thd_with_an_audio_device_takes_t1_on_two_ranges(tmp_path):
    fake, qa = _analyzer()
    s = _settings(source="Audio device", device=SLOW, acquisitionS=0.3, checks="Rate, level and continuity")   # no K4 parts
    raw = DS.acquire(_ctx(qa, s, tmp_path), "thd")
    rows = {r["name"]: r for r in raw.meta["parts"]}
    assert set(rows) == {"t1", "t0", "t20", "t60", "t90", "pol:two-tone", "pol:burst"}
    t1 = rows["t1"]
    assert t1["up"] and t1["again"] and t1["upRange"] > t1["range"] and t1["againRange"] == t1["range"]
    for k in ("t1@up:L", "t1@up:R", "t1@again:L", "t1@again:R"):
        assert raw.arrays[k].dtype == np.float32
    assert t1["upMeta"]["secondRange"]["up"] == t1["upRange"]
    assert rows["t90"]["range"] <= rows["t20"]["range"] <= rows["t0"]["range"]
    # [design 7.2] items 2 and 3: every level harmonics are reported from has its reading one range up and the first
    # again
    for n in ("t0", "t20", "t60", "t90"):
        assert rows[n]["up"] and rows[n]["again"] and rows[n]["upRange"] > rows[n]["range"] == rows[n]["againRange"]
    assert not rows["pol:two-tone"]["up"]
    # the slow filter's volume control was set to unity for the run [design 6.1] and read back
    assert raw.meta["readback"]["volumeDb"] and raw.meta["device"]["volume"] is True
    _silent_outputs(fake)
