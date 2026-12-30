"""A DSD record's blocks are timed on what lies in the audio band [design 7.3]: a 1-bit stream's own noise over 20 kHz
leaked into each block's phase, which is fitted with no window, while the scatter it is held against is read from the noise
beside the tone, so a sound record was flagged. A lost or repeated DoP frame is found as before, with its size, and a PCM
record is timed exactly as it was. The records are computed here; the whole check is run on the simulated analyzer."""
import dataclasses
import json
import math

import numpy as np
import pytest

from conftest import run_native_dir

from dac import filters as FL
from dac import model as M
from dac.clock import blocks as BK
from dac.clock import fit as F

FS = 192000
CARRIER = 176400                       # DoP's frames for DSD64 a second: sixteen DSD samples a channel each [DoP 1.1 §2]
TONE = 1000.0
N = int(1.4 * FS)
ZERO_DB_V = 1.5                        # the output at 0 dB SA-CD, volts RMS (the demo's DSD DAC's)
LEVEL_DB = -60.0


def _band_noise(rng, rms, lo=30000.0, hi=70000.0):
    X = np.fft.rfft(rng.standard_normal(N))
    f = np.fft.rfftfreq(N, 1.0 / FS)
    X[(f < lo) | (f > hi)] = 0.0
    u = np.fft.irfft(X, N)
    return u * rms / float(np.std(u))


def _record(rng, noise_db, at=None, frames=0):
    """A tone 60 dB under 0 dB SA-CD with the noise of a quiet analyzer and band noise at noise_db dB SA-CD; from `at` (a
    share of the record) on, the DAC's signal is `frames` DoP frames ahead (a frame lost) or behind (one played twice)."""
    t = np.arange(N) / FS
    if at is not None:
        t = t + np.where(np.arange(N) >= int(at * N), frames / CARRIER, 0.0)
    amp = ZERO_DB_V * math.sqrt(2.0) * 10.0 ** (LEVEL_DB / 20.0)
    x = amp * np.sin(2.0 * np.pi * TONE * t + 0.3) + rng.standard_normal(N) * 10e-9 * math.sqrt(FS / 2.0)
    return x + _band_noise(rng, ZERO_DB_V * 10.0 ** (noise_db / 20.0))


def _check(x, **kw):
    fit = dataclasses.replace(F.unity(FS, FS), rate=CARRIER)
    return BK.block_check(x, FS, TONE, fit, rate=CARRIER, **kw)


@pytest.mark.parametrize("noise_db", [-55, -50, -45, -40, -35, -30])
def test_a_sound_dsd_record_is_not_flagged_for_its_noise_over_the_band(noise_db):
    words = []
    for i in range(40):
        x = _record(np.random.default_rng((1, i, -noise_db)), noise_db)
        words.append(_check(x, band_limited=True).word)
    count = {w: words.count(w) for w in sorted(set(words))}
    print("noise", noise_db, "dB SA-CD:", count)
    assert "failed" not in count, count
    assert count.get("confirmed", 0) >= 36, count


def test_the_same_records_were_flagged_as_captured():
    # why the band limit is there: the fault it cures, on the same records
    bad = sum(_check(_record(np.random.default_rng((1, i, 35)), -35)).word != "confirmed" for i in range(10))
    assert bad >= 5


BLOCK = 0.17                           # [design 7.3]: a block; an edge of one is at 3 of them


@pytest.mark.parametrize("frames", [1, -1])
@pytest.mark.parametrize("at", [0.3, 0.5, 0.75, 3 * BLOCK * FS / N])
def test_a_dop_frame_lost_or_repeated_is_found_with_its_size(at, frames):
    rep = _check(_record(np.random.default_rng((2, int(1000 * at))), -35, at, frames), band_limited=True)
    assert rep.word == "failed", rep.text
    steps = [fl for fl in rep.flagged if fl["kind"] == "slip"]
    assert steps, rep.flagged
    total = sum(float(fl["stepS"]) for fl in steps) * CARRIER
    assert abs(total) == pytest.approx(1.0, abs=0.05), (total, rep.flagged)


def test_the_filter_moves_nothing_in_time_and_meets_the_standard_low_pass():
    k = np.zeros(4001)
    k[2000] = 1.0
    for fs in (96000, 192000, 384000):
        h, half = BK._band_limited(k, fs)
        assert len(h) == len(k) - 2 * half and int(np.argmax(h)) == 2000 - half
        assert h == pytest.approx(h[::-1], abs=1e-12)
        g = np.abs(np.fft.rfft(h, 1 << 16)) ** 2
        assert FL.lowpass_template_ok(np.fft.rfftfreq(1 << 16, 1.0 / fs), g), fs
    # a capture that reaches no higher than 24 kHz holds nothing to take off, and a record shorter than the filter stays
    assert BK._band_limited(k, 48000)[1] == 0 and BK._band_limited(k[:50], 192000)[1] == 0


def test_the_ends_the_filter_takes_are_said():
    rep = _check(_record(np.random.default_rng(3), -35), band_limited=True)
    _, half = BK._band_limited(np.zeros(4001), FS)
    assert rep.unread_s == pytest.approx((half / FS, half / FS))
    assert rep.to_json()["bandLimitHz"] == FL.LOWPASS_EDGE_HZ
    assert rep.t_s[0] == pytest.approx(half / FS + rep.block_s / 2, abs=2.0 / FS)      # counted from the record's own start


def test_a_pcm_record_is_timed_exactly_as_before(monkeypatch):
    """Digit for digit: the default reads the samples as given, and the callers ask for the band limit on a DSD part only."""
    import app.dacanalyse as DA
    x = _record(np.random.default_rng(4), -50)
    want = json.dumps(_check(x).to_json(), sort_keys=True)
    monkeypatch.setattr(BK, "_band_limited", lambda *a: pytest.fail("a PCM record was band-limited"))
    assert json.dumps(_check(x, band_limited=False).to_json(), sort_keys=True) == want and "bandLimitHz" not in want
    asked = []

    def check(x, fs, f, fit, **kw):
        asked.append(kw)
        raise ValueError("enough")
    monkeypatch.setattr(BK, "block_check", check)
    line = M.Line(freq=TONE, cycles=1, amp=0.5, phase=0.0, role="tone", channel="L")
    for fmt in ("pcm", "dsd"):
        sp = M.spec("sine", 48000 if fmt == "pcm" else 2822400, bits=24 if fmt == "pcm" else 1, fmt=fmt, level=-6.0, freq=TONE)
        monkeypatch.setattr(DA, "_strong_tone", lambda part: (TONE, "L", (), None))
        cap = M.Capture(fs=FS, left=x, right=x, input_range=12, overloaded=False, spec=sp, digest="", meta={})
        part = M.Part(name=f"{fmt}:t0", spec=sp, sent=type("S", (), {"lines": (line,)})(), capture=cap,
                      grid=type("G", (), {"fit": F.unity(FS, FS)})())
        assert DA._block_check(part, False)[0] is None
    assert [bool(kw["band_limited"]) for kw in asked] == [False, True]


def test_the_demos_dsd_dac_passes_its_check_and_its_level_sweep_starts(tmp_path, monkeypatch):
    from app.controller import Controller
    from app.store import Store
    import dac.native as NA
    from conftest import need_native
    monkeypatch.setenv(NA.ENV_DIR, run_native_dir())
    NA.reset()
    need_native("the compiled DSD modulator")
    ctl = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    try:
        ctl.connect()
        ctl.new_project("x", {"dut": "none"})
        ctl.patch_settings({"path": {"mode": "Unbalanced"}, "dac": {"format": "DSD", "source": "Audio device", "device": "sim-dsd"}})
        hk = ctl.hookup_info()
        ctl.confirm_hookup([True] * len(hk["checks"]), by="Sam", key=hk["key"])
        job = ctl.wait_job(ctl.run("dac")["id"], 900)
        assert job["state"] == "done", job
        d = ctl.results("dac")["results"]["dac"]
        d = d.get("dac") or d
        cont = next(c for r in d["results"] if r["procedure"] == "path.continuity" for c in r["checks"])
        assert cont["word"] == "confirmed", cont["detail"]
        slip = next(x for r in d["results"] if r["procedure"] == "path.continuity" for x in r["readings"])
        assert any("20 kHz is taken off" in n for n in slip["notes"]), slip["notes"]
        job = ctl.run("tvl")                                     # (refused while the device's check had failed)
        ctl.cancel_job(job["id"])
    finally:
        ctl.shutdown()
        NA.reset()
