"""The signal generator: every signal as a loop, the live generator playing a loop, and the page playing one."""
import math
import struct

import numpy as np
import pytest

from app import engine as E
from app import gen as G  # noqa: I100  (the engine first: it registers the measurement modules)
from app import settings as ST
from app.readings import readings_rows
from qa403 import QA403
from qa403 import signals
from qa403.fake import FakeAnalyzer


def bench(**kw):
    qa = QA403(FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, **kw), relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    return qa


def play(qa, **g):
    s = ST.validate_patch(ST.defaults(), {"gen": dict({"duration": 1.0, "fft": 8192, "level": -10.0}, **g)})
    raw = G.acquire(E.Ctx(qa, s))
    return raw, G.analyse(raw, s), s


def test_every_signal_is_a_loop_with_its_peak_at_one():
    fs, n = 48000, 8192
    for kind in signals.LOOP_KINDS:
        x, hz = signals.loop_wave(kind, fs, n)
        assert signals.true_peak_of(x) == pytest.approx(1.0, abs=1e-6) and np.max(np.abs(x)) <= 1.0 and len(x) >= 16, kind   # its true peak, between samples
        assert (hz is None) == (kind in ("White noise", "Pink noise")), kind
    sq, f = signals.loop_wave("Square", fs, n, f=1000.0)
    sp = np.abs(np.fft.rfft(sq)) / (n / 2)
    k = int(round(f * n / fs))
    assert sp[3 * k] / sp[k] == pytest.approx(1 / 3, rel=1e-6) and sp[2 * k] < 1e-9 and sp[int(0.47 * n)] < 1e-9   # odd harmonics, none aliased
    tri, _ = signals.loop_wave("Triangle", fs, n, f=1000.0)
    assert np.abs(np.fft.rfft(tri))[3 * k] / np.abs(np.fft.rfft(tri))[k] == pytest.approx(1 / 9, rel=1e-6)
    pink, _ = signals.loop_wave("Pink noise", fs, 1 << 16)
    p = np.abs(np.fft.rfft(pink)) ** 2
    assert 10 * math.log10(p[2000] / p[4000]) == pytest.approx(3.01, abs=0.01)                                    # 3 dB an octave
    b, hz = signals.loop_wave("Burst", fs, n, f=1000.0, on=5, period=20, down_db=20.0)
    assert len(b) == 20 * 48 and hz == 1000.0 and np.max(np.abs(b[5 * 48 + 2:])) == pytest.approx(0.1, rel=1e-3)
    am, _ = signals.loop_wave("AM", fs, n, f=1000.0, mod_hz=100.0, depth=50.0)
    a = np.abs(np.fft.rfft(am))
    assert a[k + int(round(100 * n / fs))] / a[k] == pytest.approx(0.25, rel=0.02)                                 # sidebands at depth / 2
    with pytest.raises(ValueError):
        signals.loop_wave("Chirp", fs, n)


def exact_loop_peak(x):
    """A loop's peak between its samples by brute force: its trigonometric interpolant summed directly, finely round
    the crests of a 64x copy."""
    n = len(x)
    X = np.fft.rfft(x)
    w = np.full(len(X), 2.0)
    w[0] = 1.0
    if n % 2 == 0:
        w[-1] = 1.0
    k = np.arange(len(X))
    a = np.abs(signals._oversampled(x, 64))
    best = float(a.max())
    for c in np.argsort(-a)[:40]:
        t = c / 64 + np.linspace(-1 / 64, 1 / 64, 41)
        best = max(best, float(np.abs(np.real(np.exp(2j * np.pi * np.outer(t, k) / n) @ (X * w)) / n).max()))
    return best


def test_a_loop_s_peak_between_samples_is_read_finely_enough_for_the_ceiling():
    # white noise to 20 kHz at 48 kHz: an 8x copy alone read its peak 0.28 % low, under the ceiling check's own reading,
    # so the generator's noise at 0 dBV was refused on Auto
    for kind, n in (("White noise", 8192), ("White noise", 32768), ("Pink noise", 16384)):
        x, _ = signals.loop_wave(kind, 48000, n, noise_top_hz=20000.0)
        assert exact_loop_peak(x) == pytest.approx(1.0, abs=1e-6), (kind, n)
        assert signals.true_peak_of(x, periodic=False) <= 1.0 + 1e-9, (kind, n)   # the check's estimate, never over it


def test_noise_at_the_ceiling_plays_on_auto():
    for kind, fft in (("White noise", 8192), ("White noise", 32768), ("Pink noise", 16384)):
        # the loop is scaled to the ceiling's peak by the estimate the check uses (or finer): it was refused on Auto
        # (the first look on +42 dBV) by a few hundredths of a dB
        raw, r, s = play(bench(realtime=50), signal=kind, level=ST.CEILING_DBV, range="Auto", fft=fft, noiseTop="20 kHz")
        assert raw.meta["played_s"] > 0 and raw.meta["input_range"] < 42 and np.max(np.abs(raw.arrays["L"])) > 0.5, (kind, fft)


def test_the_live_generator_plays_a_loop_without_a_break():
    qa = bench()
    n = 4096
    x, hz = signals.loop_wave("Square", 48000, n, f=1000.0)
    peak = math.sqrt(2) * 10 ** (-10 / 20)
    with qa.live(block=n, waveform=(x * peak, -x * peak), waveform_hz=hz, tone_dbv=-10.0) as sess:
        blocks = [b for b in (sess.next_block() for _ in range(6)) if b.settled]
    assert len(blocks) >= 3 and all(b.tone_hz == hz and b.channels == "LR" for b in blocks)
    a, b = blocks[-2], blocks[-1]
    assert np.allclose(a.left, b.left, atol=3e-3)                              # the loop is a block long: every block the same
    assert np.allclose(a.left, -a.right, atol=3e-3)                            # the right channel upside down
    assert np.max(np.abs(a.left)) == pytest.approx(peak, rel=0.01)
    from qa403.errors import AboveCeiling
    with pytest.raises(AboveCeiling):
        qa.live(block=n, waveform=(x * 3.0, x * 3.0))


def test_the_page_plays_a_signal_and_shows_what_came_back(tmp_path):
    qa = bench()
    raw, r, s = play(qa, signal="Square", freq=1000.0, fund="Generator")
    assert r["meas"] == "gen" and r["signal"]["kind"] == "Square" and r["signal"]["playedS"] >= 1.0
    L = r["channels"]["L"]
    h = {x["n"]: x["dbc"] for x in L["harmonics"]}
    assert h[3] == pytest.approx(-9.54, abs=0.1) and h[5] == pytest.approx(-13.98, abs=0.1) and h[2] is None
    assert L["peakV"] == pytest.approx(math.sqrt(2) * 10 ** (-10 / 20), rel=0.02)    # held to the peak of a sine at the level
    assert "graph" in r and r["graph"]["bands"]["f"] and r["graph"]["waveform"]
    assert readings_rows("gen", r)[0][0] == "Played"
    # the right channel a quarter cycle ahead, and a sine's level is its RMS
    raw, r, s = play(qa, signal="Sine", freq=1000.0, phaseR=90.0)
    assert r["channels"]["L"]["level"] == pytest.approx(-10.0, abs=0.05)
    x, y = raw.arrays["L"][-1].astype(float), raw.arrays["R"][-1].astype(float)
    k = int(round(raw.meta["f"] * 8192 / 48000))
    lead = np.angle(np.fft.rfft(y)[k] / np.fft.rfft(x)[k], deg=True)
    assert lead == pytest.approx(90.0, abs=1.0)
    # noise has no fundamental; its level reads about 10 dB under a sine's with the same peak
    raw, r, s = play(qa, signal="Pink noise")
    assert r["signal"]["hz"] is None and -26 < r["channels"]["L"]["level"] < -16
    # a file, looped; the wrong rate is refused
    path = tmp_path / "t.wav"
    tone = (0.5 * np.sin(2 * np.pi * 440 * np.arange(4800) / 48000) * 32767).astype("<i2")
    stereo = np.column_stack([tone, tone]).tobytes()
    def wav(rate):
        return (b"RIFF" + struct.pack("<I", 36 + len(stereo)) + b"WAVE" + b"fmt " + struct.pack("<IHHIIHH", 16, 1, 2, rate, rate * 4, 4, 16)
                + b"data" + struct.pack("<I", len(stereo)) + stereo)
    path.write_bytes(wav(48000))
    fl, fr, rate = signals.read_wav(path)
    assert rate == 48000 and len(fl) == 4800 and np.max(np.abs(fl)) == pytest.approx(0.5, rel=1e-3)
    raw, r, s = play(qa, signal="File", file=str(path), fund="Strongest peak")
    assert r["channels"]["L"]["peakHz"] == pytest.approx(440.0, abs=6) and "t.wav" in r["signal"]["text"]
    path.write_bytes(wav(44100))
    with pytest.raises(E.MeasureError, match="44100 Hz"):
        play(qa, signal="File", file=str(path))
    with pytest.raises(E.MeasureError, match="No file"):
        play(qa, signal="File", file="")
    with pytest.raises(ST.SettingsError):
        ST.validate_patch(ST.defaults(), {"gen": {"signal": "Burst", "on": 50, "period": 20}})
    pytest.importorskip("matplotlib")
    from app import plots
    assert plots.render_png("gen", r, s, view="bands", width=500, height=260)[:4] == b"\x89PNG"


def test_the_right_channels_phase_is_exact_and_reported_and_noise_has_no_tone_readings():
    """A66: whole frames of lead gave 75 degrees for 90 at 10 kHz; A71: white noise read THD+N +28 dB against a random bin."""
    from app import gen as G
    from qa403 import QA403
    from qa403.fake import FakeAnalyzer
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"})
    qa = QA403(fake, relock_s=0)
    qa.connect(); qa.arm(0.0, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"gen": {"signal": "Sine", "freq": 10000.0, "level": -10.0, "phaseR": 90.0, "fft": 32768, "duration": 1.0}})
    r = G.analyse(G.acquire(E.Ctx(qa, s)), s)
    assert r["signal"]["phaseR"] == 90.0 and r["match"]["deg"] == pytest.approx(90.0, abs=1.0)
    s2 = ST.validate_patch(s, {"gen": {"signal": "White noise", "phaseR": 0.0}})
    r2 = G.analyse(G.acquire(E.Ctx(qa, s2)), s2)
    assert r2["toneless"] and r2["channels"]["L"]["thdn"] is None and r2["channels"]["L"]["snr"] is None and r2["channels"]["L"]["harmonics"] == []
    assert r2["channels"]["L"]["level"] is not None and any("No tone" in c["text"] for c in r2["checks"])
    # a noise the generator played and heard back is a signal found, with no tone: not 'no signal found', no warning
    for kind in ("White noise", "Pink noise"):
        s3 = ST.validate_patch(s, {"gen": {"signal": kind, "phaseR": 0.0, "fft": 8192}})
        r3 = G.analyse(G.acquire(E.Ctx(qa, s3)), s3)
        assert r3["toneless"] and r3["noSignal"] is False and not any(r3["channels"][c].get("noSignal") for c in "LR")
        assert [c["text"][:26] for c in r3["checks"] if c["level"] != "ok"] == [], r3["checks"]
        assert sum(c["text"].startswith("No tone in this signal") for c in r3["checks"]) == 1
        assert not any("no signal found" in str(cell) for row in readings_rows("gen", r3) for cell in row)


def test_am_and_fm_name_the_modulation_rate_they_play():
    """The loop is one block long, so 1 Hz asked played 5.86 Hz with an 8k block while the text said 'at 1 Hz'."""
    qa = bench()
    raw, r, s = play(qa, signal="AM", freq=1000.0, modHz=1.0, depth=50.0, fft=8192)
    x, _ = signals.loop_wave("AM", 48000, 8192, f=1000.0, mod_hz=1.0, depth=50.0)
    X = np.abs(np.fft.rfft(x))
    k = int(np.argmax(X))
    played = (int(np.argmax(X[k + 1:k + 200])) + 1) * 48000 / 8192                 # the sideband's distance from the carrier
    assert r["signal"]["modHz"] == pytest.approx(played, rel=1e-3)
    assert f"AM 50 % at {played:.4g} Hz" in r["signal"]["text"] and " at 1 Hz" not in r["summary"]
    assert any(c["text"].startswith(f"The modulation plays at {played:.4g} Hz") for c in r["checks"])
    raw, r, s = play(qa, signal="FM", freq=1000.0, modHz=93.75, deviation=100.0, fft=8192)     # on a bin: as typed, nothing said
    assert "at 93.75 Hz" in r["signal"]["text"] and not any("modulation plays" in c["text"] for c in r["checks"])


def test_the_modulation_rate_is_placed_as_a_tone_is_and_the_guide_says_so():
    """The guide said modHz moves to the nearest multiple of the rate over fft; on a bin that repeats within 256 frames
    it goes to the one beside it (375 Hz on 131072 at 48 kHz is bin 1024 and plays 374.634 Hz, as a tone would)."""
    from pathlib import Path
    step = 48000 / 131072
    assert 375.0 / step == 1024 and G.played_mod_hz({"modHz": 375.0}, 48000, 131072) == pytest.approx(1023 * step)
    assert G.played_mod_hz({"modHz": 1500.0}, 48000, 8192) == pytest.approx(1494.140625)
    assert G.played_mod_hz({"modHz": 1.0}, 48000, 8192) == pytest.approx(48000 / 8192)            # the nearest, a long period
    guide = (Path(__file__).resolve().parents[1] / "docs" / "api.md").read_text(encoding="utf-8")
    assert "moved to the nearest multiple of the rate over `fft`" not in guide
    assert "the one beside it when the nearest would repeat within 256 frames" in guide and "plays 374.634 Hz" in guide
    assert signals.MIN_PERIOD_FRAMES == 256


def test_the_level_says_peak_as_a_sine_and_gives_the_signals_own_rms():
    """Noise at -10 dBV (peak as a sine) is -20.3 dBV RMS: the summary read 'at -10.0 dBV ... back -20.3', a loss that isn't there."""
    qa = bench()
    for kind, kw in (("White noise", {}), ("Square", {"freq": 1000.0}), ("Burst", {"freq": 1000.0, "on": 10, "period": 100, "down": "Silent"})):
        raw, r, s = play(qa, signal=kind, **kw)
        x = raw.arrays["L"].astype(float).ravel()
        back = 20 * math.log10(float(np.sqrt(np.mean((x - x.mean()) ** 2))))
        # a straight loopback returns what played; a burst on in 10 of 100 cycles is 10 dB under its sine (the block
        # isn't a whole number of its periods, so it is held to that instead)
        assert r["signal"]["rmsDbv"] == pytest.approx(-20.0 if kind == "Burst" else back, abs=0.2)
        said = f"-10.0 dBV peak as a sine ({r['signal']['rmsDbv']:+.1f} dBV RMS)"
        assert said in r["summary"] and said in readings_rows("gen", r)[0][1]
    raw, r, s = play(qa, signal="Sine", freq=1000.0)
    assert "at -10.0 dBV for" in r["summary"] and "peak as a sine" not in r["summary"]


def _mono_wav(path, x, fs=48000):
    d = (np.clip(x, -1, 1) * 32767).astype("<i2").tobytes()
    path.write_bytes(b"RIFF" + struct.pack("<I", 36 + len(d)) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, fs, fs * 2, 2, 16)
                     + b"data" + struct.pack("<I", len(d)) + d)
    return str(path)


def _outputs_volts(fake):
    """What the simulated outputs played, volts at the device (balanced: both legs), the whole session."""
    from qa403 import protocol as P
    out_range = P.OUTPUT_RANGES_DBV[fake.registers.get(P.REG_OUTPUT_RANGE, 0)]
    left = np.concatenate([P.deinterleave_out(ch)[0] for ch in fake.stream_out])
    return P.dac_to_volts(left, out_range, fake.cal.dac_db[out_range][1]) * 2


def test_a_looped_file_is_scaled_by_the_loops_own_peak_flat_tops_and_seam_included(tmp_path):
    """time2-14: at 0 dBV (1.414 V peak, the ceiling) a 100 Hz square file played 1.808 V and a hard-limited programme
    1.995 V, and a sine cut a quarter cycle short overshot at its seam: a flat top's samples all tie, so the overshoot at
    its ends was never looked at. A loop over 2^21 frames was read as if it didn't repeat, the same way: 1.000 for a
    square whose loop peaks at 1.28, so it played 2 dB over the level and passed the driver's ceiling check."""
    fs, top = 48000, math.sqrt(2)
    t = np.arange(fs)
    rng = np.random.default_rng(3)
    nz = rng.standard_normal(fs)
    nz /= np.abs(nz).max()
    files = {"square.wav": np.sign(np.sin(2 * np.pi * 100 * t / fs + 1e-9)), "limited.wav": np.clip(nz, -0.3, 0.3) / 0.3,
             "cut.wav": np.sin(2 * np.pi * 1000 * np.arange(fs - 12) / fs)}
    for name, x in files.items():
        left, right, hz, text = G.build(dict(ST.defaults()["gen"], signal="File", level=0.0, file=_mono_wav(tmp_path / name, x)), fs, 8192, "LR")
        assert top * 0.99 < exact_loop_peak(left) <= top * 1.001, name
    # a file over 2^21 frames: 45 s of the square, whole cycles, so one period read exactly is the loop's peak
    long_sq = np.where((np.arange(45 * fs) // 240) % 2 == 0, 1.0, -1.0)
    path = _mono_wav(tmp_path / "long.wav", long_sq)
    left, right, hz, text = G.build(dict(ST.defaults()["gen"], signal="File", level=0.0, file=path), fs, 8192, "LR")
    assert len(left) > (1 << 21) and top * 0.99 < exact_loop_peak(left[:4800]) <= top * 1.001
    # through the simulated analyzer, at the ceiling and 6 dB under: it plays, and the outputs stay at the level's peak
    for level in (0.0, -6.0):
        fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"})
        fake.keep_stream_out = True
        qa = QA403(fake, relock_s=0)
        qa.connect()
        qa.arm(ST.CEILING_DBV, output="balanced")
        raw, r, s = play(qa, signal="File", file=path, level=level, duration=1.0, fft=8192, range="12")
        v = _outputs_volts(fake)
        steady = v[len(v) // 2 // 480 * 480:][:4800]                    # ten whole cycles: the loop's own peak, read exactly
        assert np.max(np.abs(steady)) > 0.5 * top * 10 ** (level / 20)
        assert signals.true_peak_of(steady) <= top * 10 ** (level / 20) * 1.001, level


def test_the_driver_refuses_a_long_loop_over_the_ceiling_between_its_samples():
    """The live session's ceiling check read a loop over 2^21 frames as a record that doesn't repeat, its flat tops at
    their samples: a square at 1.40 V passed a 1.414 V ceiling, and played 1.79 V."""
    from qa403.errors import AboveCeiling
    qa = bench()
    qa.arm(0.0, output="balanced")
    sq = 1.40 * np.where((np.arange((1 << 21) + 4800) // 240) % 2 == 0, 1.0, -1.0)
    with pytest.raises(AboveCeiling):
        qa.live(block=8192, waveform=(sq, sq))
    ok = sq * (math.sqrt(2) / 1.40) / signals.true_peak_of(sq / 1.40)
    with qa.live(block=8192, waveform=(ok, ok)) as sess:
        assert sess.next_block() is not None


def test_play_for_plays_whole_blocks_and_the_result_says_how_long_the_outputs_carried_it():
    """time2-15: Play for 3 s with a 131072 block played 5.86 s (two whole blocks, the lead-in, the output queued ahead
    of the inputs) and the result said 'for 5.46 s', the blocks alone."""
    from qa403 import protocol as P
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, realtime=8)
    fake.keep_stream_out = True
    qa = QA403(fake, relock_s=0, settle_s=0.1)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    raw, r, s = play(qa, signal="Sine", freq=1000.0, level=-10.0, duration=3.0, fft=131072, avg=1, range="6")
    left = np.concatenate([P.deinterleave_out(ch)[0] for ch in fake.stream_out]).astype(float)
    carried = np.count_nonzero(np.abs(left) > 1e-7) / 48000
    assert carried == pytest.approx(5.86, abs=0.1)
    assert r["signal"]["playedS"] == pytest.approx(carried, abs=0.1) and f"for {r['signal']['playedS']:.3g} s" in readings_rows("gen", r)[0][1]


def test_two_tones_name_the_second_tone_they_play():
    """time2-16: 'Played 984.375 Hz and 7000 Hz' at 192 kHz on a 4096 block while 6984.375 Hz played: both tones go to
    bins, only the first was named there."""
    g = dict(ST.defaults()["gen"], signal="Two tones", freq=1000.0, f2=7000.0, ratio=1.0)
    left, right, hz, text = G.build(g, 192000, 4096, "LR")
    assert "984.375 Hz and 6984.38 Hz" in text and "7000 Hz" not in text
    X = np.abs(np.fft.rfft(left))
    assert sorted(np.argsort(-X)[:2] * 192000 / 4096) == pytest.approx([hz, 6984.375])
    qa = bench()
    raw, r, s = play(qa, signal="Two tones", freq=100.0, f2=150.0, ratio=1.0, fft=4096)
    assert r["signal"]["hz2"] == pytest.approx(signals.bin_centred(150.0, 48000, 4096)) and "152.344 Hz" in r["signal"]["text"]
    assert any(c["text"].startswith("The second tone plays at 152.3 Hz, +1.6 % from the 150 Hz asked") for c in r["checks"])
    raw, r, s = play(qa, signal="Two tones", freq=1000.0, f2=7000.0, fft=32768)
    assert not any("second tone" in c["text"] for c in r["checks"])


def test_the_run_records_the_gain_named_before_the_inputs():
    """Same rule as Level & distortion: the readings are divided by path.extL / extR, and the run says by how much (it
    recorded [0, 0] with -20 dB named before both inputs)."""
    s = ST.validate_patch(ST.defaults(), {"gen": {"duration": 1.0, "fft": 8192, "level": -10.0}, "path": {"extL": -20.0, "extR": -20.0}})
    r = G.analyse(G.acquire(E.Ctx(bench(), s)), s)
    assert r["extDb"] == [-20.0, -20.0]


def test_an_output_left_silent_has_no_distortion_snr_or_gain_on_its_input():
    """A sine on the left output only: the right input read THD+N +31.9 dB and SNR -31.9 dB off a tone it never had."""
    qa = bench()
    s = ST.validate_patch(ST.defaults(), {"path": {"chan": "Left"}, "gen": {"duration": 1.0, "fft": 8192, "level": -10.0, "signal": "Sine"}})
    r = G.analyse(G.acquire(E.Ctx(qa, s)), s)
    L, R = r["channels"]["L"], r["channels"]["R"]
    assert r["signal"]["channels"] == "L" and L["thdn"] is not None and L["snr"] is not None
    for k in ("thd", "thdn", "snr", "sinad", "gain", "fundamental", "volts", "watts"):
        assert R[k] is None, k
    assert R["harmonics"] == [] and R["level"] is not None
    rows = {row[0]: row for row in readings_rows("gen", r)}
    assert rows["THD+N"][2] == "—" and rows["SNR"][2] == "—" and rows["RMS level"][2] != "—"


def test_a_signal_that_is_not_one_steady_tone_gets_no_reading_against_one():
    """time2-17: through a plain cable a burst read THD+N 199 % and 'two peaks +/-7 uV' (the median cycle, the silence),
    AM and FM 'hum 50 %' (their sidebands at multiples of 60 Hz), two tones 'THD 91 %' (the second tone, the first's
    seventh harmonic). Only the level, the wideband reading, the true peak, the crest and the spectrum stand."""
    qa = bench()
    for g in ({"signal": "Burst", "on": 10, "period": 200, "down": "Silent", "fft": 32768}, {"signal": "Burst", "on": 10, "period": 200, "down": 20.0, "fft": 32768},
              {"signal": "AM", "modHz": 100.0, "depth": 50.0}, {"signal": "FM", "modHz": 100.0, "deviation": 100.0},
              {"signal": "Two tones", "freq": 1000.0, "f2": 7000.0}):
        raw, r, s = play(qa, **g)
        assert r["notOneTone"] is True and r["noSignal"] is False, g
        assert sum("is not one steady tone" in k["text"] or "are not one steady tone" in k["text"] for k in r["checks"]) == 1, g
        assert not any(k["text"].startswith("No tone stands clear") for k in r["checks"]), g
        for c in "LR":
            ch = r["channels"][c]
            for k in ("thd", "thdn", "snr", "sinad", "enob", "thdBound", "thdnLevel", "made", "noiseLevel", "density", "spurs"):
                assert ch[k] is None, (g, c, k)
            assert ch["harmonics"] == [] and not ch.get("noSignal")
            assert ch["level"] is not None and ch["peakV"] == pytest.approx(0.447, rel=0.02) and ch["crest"] is not None, g
            if g["signal"] in ("Burst", "AM"):
                assert ch["peakPos"] is None and ch["peakNeg"] is None and ch["asym"] is None
        # the report's rows say nothing of hum or distortion
        assert not any("hum" in str(cell).lower() for row in readings_rows("gen", r) for cell in row[1:]), g
    raw, r, s = play(qa, signal="Burst", on=10, period=200, down=20.0, fft=32768)
    assert r["recovery"] is not None                                      # a burst's recovery stands
    raw, r, s = play(qa, signal="Sine")
    assert not r.get("notOneTone") and r["channels"]["L"]["thdn"] is not None and r["channels"]["L"]["snr"] is not None
    assert r["channels"]["L"]["made"] is not None and r["channels"]["L"]["noiseLevel"] is not None and r["channels"]["L"]["density"] is not None


def test_noise_names_no_noise_alone_no_density_and_no_strongest_line():
    """time2-18: white noise through a cable read 'noise -28.4 dBV' beside a level of -21.3 and a density, against a
    random bin taken as the tone, and the Level tile named 'the strongest line, 18.38 kHz'. The whole band is the signal."""
    qa = bench()
    for n in (8192, 32768, 131072):
        raw, r, s = play(qa, signal="White noise", fft=n)
        assert r["toneless"] and r["fundamentalHz"] is None, n
        for c in "LR":
            assert r["channels"][c]["noiseLevel"] is None and r["channels"][c]["density"] is None, (n, c)
            assert r["channels"][c]["level"] is not None


def test_a_noise_that_did_not_come_back_is_said():
    """api-07-b16-1: white noise at -29 dBV RMS played into IN L with IN R's lead out read IN R at -117 dBV, its own
    floor, with nothing said. A noise loops once a block, so what came back of it repeats from block to block and the
    input's own noise doesn't: the share that repeats is given, and an input with little of it is said, in the checks
    and the readings."""
    qa = QA403(FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": None}), relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    for kind, avg in (("White noise", 1), ("Pink noise", 2)):
        _, r, _ = play(qa, signal=kind, level=-20.0, avg=avg)
        L, R = r["channels"]["L"], r["channels"]["R"]
        assert L["repeats"] > 99 and R["repeats"] < 5, (L["repeats"], R["repeats"])
        warn = [c["text"] for c in r["checks"] if c["level"] == "warn"]
        assert len(warn) == 1 and warn[0].startswith("IN R: little of the noise played came back") and "dBV" in warn[0], warn
        rows = {row[0]: row[1:] for row in readings_rows("gen", r)}
        assert rows["RMS level"][1].endswith("(little of the noise played)") and "little" not in rows["RMS level"][0]
        assert rows["THD+N"] == ["— (no tone in this signal)"] * 2 and rows["SNR"] == ["— (no tone in this signal)"] * 2
    # both leads in: nothing said
    _, r, _ = play(bench(), signal="White noise", level=-20.0)
    assert all(r["channels"][c]["repeats"] > 99 for c in "LR") and not [c for c in r["checks"] if c["level"] == "warn"]


class _OpenWithHum(dict):
    """IN R has no lead (the fake drives nothing into it) but picks up the fake's hum, as an open input does."""
    def get(self, k, d=None):
        if k == "IN R":
            import inspect
            return None if inspect.stack()[1].function == "driven" else "OUT R"
        return super().get(k, d)


def test_an_open_inputs_hum_isnt_counted_as_noise_that_came_back():
    """api-f06-b18-1: white noise at -20 dBV into IN L, IN R open but picking up 1 mV of hum: with a 32k FFT a block
    holds 40.96 cycles of 60 Hz, so the hum repeated from block to block and IN R read 'repeats 96.86', no warning.
    The steady lines are taken out of what repeats: the share is of the noise played, so the warning is given."""
    for hz in (60.0, 50.0):
        for n in (8192, 32768):
            qa = QA403(FakeAnalyzer(wiring=_OpenWithHum({"IN L": "OUT L±"}), hum=[(hz, 1e-3)]), relock_s=0)
            qa.connect()
            qa.arm(ST.CEILING_DBV, output="balanced")
            _, r, _ = play(qa, signal="White noise", level=-20.0, fft=n)
            L, R = r["channels"]["L"], r["channels"]["R"]
            assert L["repeats"] > 99 and R["repeats"] < 5, (hz, n, L["repeats"], R["repeats"])
            assert any(c["level"] == "warn" and c["text"].startswith("IN R: little of the noise played came back") for c in r["checks"]), (hz, n)
    # a steady line of the input's own beside the noise played: in the power, not in what repeats
    rng = np.random.default_rng(1)
    loop = rng.standard_normal(32768)
    t = np.arange(2 * 32768) / 48000
    hum = 3.0 * np.sqrt(2) * np.sin(2 * np.pi * 60 * t)                   # 9 times the noise's power
    a, b = loop + hum[:32768] + 0.01 * rng.standard_normal(32768), loop + hum[32768:] + 0.01 * rng.standard_normal(32768)
    x, p = G.repeat_terms(a - a.mean(), b - b.mean())
    assert x / p == pytest.approx(0.1, abs=0.01)
    x, p = G.repeat_terms(hum[:32768], hum[32768:])                       # the hum alone repeats 97 % sample by sample
    assert x / p < 0.001


def test_a_signal_with_no_one_tone_carries_no_check_about_the_tones_reading():
    """api-f09 (b19-gen-toneless-leak-check): white noise into IN L, IN R open with 1 mV of mains hum, 8k FFT: beside
    'No tone in this signal: THD, THD+N and SNR don't apply' the result said 'The tone's leakage through Hann stands too
    far over ... so the right input's THD, THD+N and SNR read nothing' and 'Through Hann the tone leaks ten times over the
    noise out to ±19.8 Hz ... so THD+N's notch was widened', of a hum line read as the tone. Two tones, AM and a burst
    kept the one about the notch. The checks that hold only of one steady tone read are left out by what they are about."""
    tone_words = ("The tone", "Through Hann the tone", "No tone stands clear", "THD reads above THD+N")
    carried = []
    for sig in ("White noise", "Pink noise", "Two tones", "AM", "Burst"):
        for hz in (60.0, 50.0):
            for n in (8192, 32768):
                qa = QA403(FakeAnalyzer(wiring=_OpenWithHum({"IN L": "OUT L±"}), hum=[(hz, 1e-3)]), relock_s=0)
                qa.connect()
                qa.arm(ST.CEILING_DBV, output="balanced")
                raw, r, s = play(qa, signal=sig, level=-20.0, fft=n)
                assert r.get("toneless") or r.get("notOneTone"), sig
                said = [k["text"] for k in r["checks"]]
                assert not [t for t in said if t.startswith(tone_words) or "notch was widened" in t or "leakage" in t], (sig, hz, n, said)
                assert not any(G.one_tone_only(k) for k in r["checks"]), (sig, hz, n, said)
                # read as one tone, as the THD page would, the same blocks carry those checks, each marked as about the tone
                thd = E.analyse_thd(E.Raw("thd", raw.fs, raw.arrays, raw.meta), G.as_thd(s))["checks"]
                of_tone = [k for k in thd if k["text"].startswith(tone_words) or "notch was widened" in k["text"] or "leakage" in k["text"]]
                assert all(G.one_tone_only(k) for k in of_tone), (sig, hz, n, [k["text"] for k in thd])
                carried += [k["text"] for k in of_tone]
    # a hum read by Resample at 8k gives no widened notch (its stated notch is the resampled lobe); at 32k the 60 Hz hum
    # between bins still leaks past the ±10 Hz notch, so both the leakage check and the widened-notch one are carried
    # (and so their marking is tested)
    assert any("notch was widened" in t for t in carried) and any("leakage" in t for t in carried), carried


def test_a_noise_lists_none_of_its_bins_as_other_peaks():
    """b18-gen-noise-tiles: white noise stopped at 20 kHz listed the bins at 19.97 kHz as a spur, 94 dB over the floor
    above the band. The noise played is the signal: its bins are no other peaks, and none is listed."""
    qa = bench()
    for kind in ("White noise", "Pink noise"):
        for n in (8192, 32768):
            _, r, _ = play(qa, signal=kind, fft=n)
            assert r["toneless"] and all(r["channels"][c]["spurs"] is None for c in "LR"), (kind, n, [r["channels"][c]["spurs"] for c in "LR"])


def test_a_modulated_signals_sidebands_are_not_read_as_mains_gate_b18_n4():
    """FM at 100 Hz with 500 Hz deviation on a plain loopback said 'A line stands at 50.08 Hz and none near 60 Hz: the
    mains here reads 50 Hz': its sidebands, at multiples of the modulation rate, read as mains."""
    qa = bench()
    for g in ({"signal": "FM", "modHz": 100.0, "deviation": 500.0, "fft": 131072, "duration": 3.0},
              {"signal": "FM", "modHz": 60.0, "deviation": 300.0, "fft": 131072, "duration": 3.0}):
        raw, r, s = play(qa, **g)
        assert s["noise"]["mains"] == 60 and r["notOneTone"] is True, g
        assert not any("the mains here reads" in k["text"] for k in r["checks"]), (g, [k["text"] for k in r["checks"]])
    # the check itself is analyse_thd's, marked, and the generator leaves it out
    s = ST.validate_patch(ST.defaults(), {"gen": {"signal": "FM", "modHz": 100.0, "deviation": 500.0, "fft": 131072, "duration": 3.0, "level": -10.0}})
    raw = G.acquire(E.Ctx(qa, s))
    r = E.analyse_thd(E.Raw("thd", raw.fs, raw.arrays, raw.meta), G.as_thd(s))
    assert any(k.get("about") == "mains" for k in r["checks"])


def test_a_burst_or_a_wide_fm_isnt_said_to_wander_or_to_want_a_smaller_fft():
    """A burst's on and off, and an FM's swing, spread the spectrum as a tone that wanders does: beside 'not one steady
    tone ... left blank' the result said 'The tone wanders within the block (wow, drift or modulation) ... A smaller
    FFT keeps it within the lobe' and 'THD and SNR can't be read. A smaller FFT reads them', of a plain cable."""
    qa = bench()
    for g in ({"signal": "Burst", "on": 10, "period": 1000, "down": "Silent", "fft": 32768}, {"signal": "Burst", "on": 10, "period": 1000, "down": 20.0, "fft": 32768},
              {"signal": "FM", "modHz": 10.0, "deviation": 1000.0, "fft": 32768}):
        raw, r, s = play(qa, **g)
        assert r["notOneTone"] is True, g
        assert not any(k["text"].startswith(("No tone stands clear of the noise in the band", "The tone wanders within the block", "The tone spreads so far"))
                       or "smaller FFT" in k["text"] for k in r["checks"]), (g, [k["text"] for k in r["checks"]])
        for c in "LR":
            ch = r["channels"][c]
            assert ch.get("spreadHz") is None and not ch.get("spreadCrowded") and not ch.get("spreadOver"), (g, c)
