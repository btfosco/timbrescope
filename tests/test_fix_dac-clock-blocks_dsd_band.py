"""A DSD record's blocks are timed on what lies in the audio band [design 7.3]: a 1-bit stream's own noise over 20 kHz
leaked into each block's phase, which is fitted with no window, while the scatter it is held against is read from the noise
beside the tone, so a sound record was flagged. A lost or repeated DoP frame is found as before, with its size, and a PCM
record is timed exactly as it was. The records are computed here; the whole check is run on the simulated analyzer."""
import dataclasses
import json
import math
from pathlib import Path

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


def _record(rng, noise_db, at=None, frames=0, a=(0.0, 1.0, 0.0)):
    """A tone 60 dB under 0 dB SA-CD with the noise of a quiet analyzer and band noise at noise_db dB SA-CD; from `at` (a
    share of the record) on, the DAC's signal is `frames` DoP frames ahead (a frame lost) or behind (one played twice).
    a: the DAC's clock against the analyzer's, as a clock fit has it."""
    t = np.arange(N) / FS
    t = a[0] + a[1] * t + a[2] * t ** 2
    if at is not None:
        t = t + np.where(np.arange(N) >= int(at * N), frames / CARRIER, 0.0)
    amp = ZERO_DB_V * math.sqrt(2.0) * 10.0 ** (LEVEL_DB / 20.0)
    x = amp * np.sin(2.0 * np.pi * TONE * t + 0.3) + rng.standard_normal(N) * 10e-9 * math.sqrt(FS / 2.0)
    return x + _band_noise(rng, ZERO_DB_V * 10.0 ** (noise_db / 20.0))


def _check(x, fit=None, **kw):
    fit = fit or dataclasses.replace(F.unity(FS, FS), rate=CARRIER)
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
    assert total == pytest.approx(frames, abs=0.05), (total, rep.flagged)              # (a lost frame: the DAC ahead)


@pytest.mark.parametrize("frames", [1, -1])
@pytest.mark.parametrize("at", [0.3, 0.75])
def test_the_slip_is_placed_and_timed_on_a_clock_that_drifts(at, frames):
    """60 ppm off, and moving by 0.4 ppm a second: the slip's size and sign, where it lies in the record as given, and how
    long after the rate changed, all read on what the low-pass leaves."""
    a = (0.0, 1.0 + 60e-6, 0.2e-6)
    x = _record(np.random.default_rng((5, int(1000 * at))), -35, at, frames, a)
    fit = dataclasses.replace(F.unity(FS, FS), rate=CARRIER, a=a)
    rep = _check(x, fit, band_limited=True, since_change_s=2.0)
    steps = [fl for fl in rep.flagged if fl["kind"] == "slip"]
    assert rep.word == "failed" and steps, rep.text
    assert sum(float(fl["stepS"]) for fl in steps) * CARRIER == pytest.approx(frames, abs=0.05), rep.flagged
    where = at * N / FS
    assert any(abs(float(fl["tS"]) - where) <= rep.block_s for fl in steps), (where, rep.flagged)
    assert [fl["slipAtS"] for fl in steps] == [pytest.approx(where, abs=2e-4)] * len(steps), (where, rep.flagged)       # (the filter takes 0.65 ms)
    since = [fl["sinceChangeS"] - fl["slipAtS"] for fl in steps]
    assert since == [pytest.approx(2.0, abs=1e-6)] * len(steps), rep.flagged
    clean = _check(_record(np.random.default_rng((5, 1)), -35, a=a), fit, band_limited=True)
    assert clean.word == "confirmed", clean.text


@pytest.mark.parametrize("fs", [96000, 192000, 384000])
def test_the_filter_leaves_the_tones_the_dsd_runs_time_by_at_their_level(fs):
    # (their level sweeps and noise records use 997 Hz to 1 kHz, their frequency sweeps go up to 20 kHz)
    k = np.zeros(4001)
    k[2000] = 1.0
    h, half = BK._band_limited(k, fs)
    n = np.arange(len(h)) - (2000 - half)
    f = np.concatenate([[997.0], np.arange(20.0, 20001.0, 20.0)])
    g = np.cos(2.0 * np.pi / fs * np.outer(f, n)) @ h
    assert g == pytest.approx(np.ones(len(f)), abs=1e-4), fs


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
    assert f"The first and last {BK._t(half / FS)} of the record were not timed, because the low-pass filter uses them." in rep.text
    assert "under one cycle" not in rep.text


def _square(n, noise=1e-5, seed=7):
    t = np.arange(n) / FS
    own = tuple(100.0 * k for k in range(3, 200, 2))
    x = sum(4.0 / math.pi / k * np.sin(2 * np.pi * 100.0 * k * t + 0.0) for k in range(1, 200, 2) if 100.0 * k < 20000.0)
    return x + noise * np.random.default_rng(seed).standard_normal(n), own


def test_what_the_low_pass_cuts_is_not_called_a_part_of_a_cycle():
    """A square's blocks move by whole cycles: only what they leave for that is under one cycle of the tone."""
    x, own = _square(int(1.43 * FS))
    fit = dataclasses.replace(F.unity(FS, FS), rate=CARRIER)
    rep = BK.block_check(x, FS, 100.0, fit, rate=CARRIER, own=own, band_limited=True)
    _, half = BK._band_limited(np.zeros(4001), FS)
    assert rep.word == "confirmed", rep.text
    first, last = (u - half / FS for u in rep.unread_s)
    assert 0.0 <= first < 0.01 and 0.0 <= last < 0.01 and max(first, last) > 0
    assert f"the first {BK._t(first)} and last {BK._t(last)} of the remaining record, each under one cycle of the tone" in rep.text
    assert f"The first and last {BK._t(half / FS)} of the record were not timed" in rep.text


def test_blocks_that_stop_where_the_low_pass_does_do_not_claim_the_records_end():
    n = int(1.43 * FS)
    x = _record(np.random.default_rng(8), -60)[:n]
    k = np.arange(len(x))
    late = len(x) - int(0.02 * FS)                                       # (a break in the last frames only the second reading holds)
    x = np.where(k >= late, np.roll(x, -40), x)
    rep = _check(x, band_limited=True)
    _, half = BK._band_limited(np.zeros(4001), FS)
    assert rep.word == "failed", rep.text
    assert "end where the record ends" not in rep.text
    assert f"These blocks end {BK._t(half / FS)} before the end of the record, because the low-pass filter uses that part." in rep.text


def test_aligned_blocks_say_what_the_low_pass_took_and_what_their_cycles_left():
    """A square's blocks move by whole cycles, so read up to the end they still stop short of the filter's last sample."""
    n = int(1.43 * FS)
    x, own = _square(n + 200)
    k = np.arange(n)
    x = np.where(k >= n - int(0.02 * FS), x[k + 40], x[k])               # (a break in the last frames only the second reading holds)
    fit = dataclasses.replace(F.unity(FS, FS), rate=CARRIER)
    rep = BK.block_check(x, FS, 100.0, fit, rate=CARRIER, own=own, band_limited=True)
    cut = BK._band_limited(np.zeros(4001), FS)[1] / FS
    rest = rep.unread_s[1] - cut
    assert rep.word == "failed" and 1.0 / FS < rest < 0.01, (rep.text, rest)
    assert f"These blocks end {BK._t(cut + rest)} before the end of the record." in rep.text, rep.text
    assert f"The low-pass filter uses the last {BK._t(cut)}" in rep.text and f"leaves another {BK._t(rest)} unread" in rep.text, rep.text
    assert "because the low-pass filter uses that part" not in rep.text, rep.text


# ---- a PCM record: words and figures as before the band limit ------------------------------------------------------------

BEFORE = Path(__file__).parent / "data" / "dac_block_check_pcm_before.json"


def _pcm(i):
    """One PCM record and how it is asked, by its number: tones, squares, slips, a line beside, short and long records."""
    r = np.random.default_rng((9, i))
    fs = (48000, 96000, 192000)[i % 3]
    f = (41.0, 100.0, 997.0, 6000.0)[i // 3 % 4]
    m = int((0.4, 0.93, 1.43)[i % 5 % 3] * fs)
    t = np.arange(m) / fs
    if i % 4 == 1:
        t = t + (np.arange(m) > 0.61 * m) * (1 + i % 3) / 48000.0                     # (frames lost)
    if i % 4 == 2:
        t = t + (np.arange(m) > m - 0.03 * fs) * 2 / 48000.0                          # (lost in the last frames)
    own = tuple(k * f for k in range(3, 40, 2)) if i % 2 and f < 1000 else ()
    x = np.sin(2 * np.pi * f * t + 0.2) + sum(f / o * np.sin(2 * np.pi * o * t + 0.2 * o / f) for o in own if o < fs / 2)
    x = x + 1e-4 * np.sin(2 * np.pi * 7993.0 * t) * (i % 3 == 0) + 10.0 ** (-6 + i % 3) * r.standard_normal(m)
    kw = dict(others=(7993.0,) if i % 3 == 0 else (), own=own, fitted=i % 3, single_clock=i % 7 == 0)
    return x, fs, f, kw


def _pcm_reports():
    out = []
    for i in range(48):
        x, fs, f, kw = _pcm(i)
        try:
            out.append(BK.block_check(x, fs, f, F.unity(fs, fs), **kw).to_json())
        except ValueError as e:
            out.append(str(e))
    return json.loads(json.dumps(out))


def _alike(a, b, at=""):
    if isinstance(a, dict) and isinstance(b, dict):
        assert sorted(a) == sorted(b), at
        for k in a:
            _alike(a[k], b[k], f"{at}.{k}")
    elif isinstance(a, list) and isinstance(b, list):
        assert len(a) == len(b), at
        for i, (x, y) in enumerate(zip(a, b)):
            _alike(x, y, f"{at}[{i}]")
    elif isinstance(a, float) and isinstance(b, (int, float)):
        assert a == pytest.approx(b, rel=1e-6, abs=1e-14), at                          # (another machine's last digits)
    else:
        assert a == b, at


def test_a_pcm_record_has_the_words_and_figures_it_had():
    """Held against the reports this file's records got from the block check as it was before the band limit came in
    (commit dcfb9dd3), saved in tests/data: every word the same, every figure within a machine's rounding. Written by
    running this file as a script on that commit's dac/clock/blocks.py."""
    was = json.loads(BEFORE.read_text())
    now = _pcm_reports()
    text = " ".join(r["text"] for r in was if isinstance(r, dict))
    for said in ("each under one cycle of the tone", "These blocks end where the record ends"):
        assert said in text                                                            # (both sentences are held)
    assert {r["word"] for r in was if isinstance(r, dict)} >= {"confirmed", "failed"}
    _alike(was, now)


def test_only_a_dsd_part_is_band_limited(monkeypatch):
    """The default reads the samples as given, and the callers ask for the band limit on a DSD part only."""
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
        assert any("everything above 20 kHz is filtered out" in n for n in slip["notes"]), slip["notes"]
        job = ctl.run("tvl")                                     # (refused while the device's check had failed)
        ctl.cancel_job(job["id"])
    finally:
        ctl.shutdown()
        NA.reset()


if __name__ == "__main__":
    BEFORE.write_text(json.dumps(_pcm_reports(), indent=1, sort_keys=True) + "\n")
