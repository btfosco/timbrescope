"""The test-file route [design 4.3; design T16, files through the route]: the audible header, heard back through a
simulated DAC on its own clock; the file sink and its manifest; files that read back bit for bit.

Nothing plays a sound: the header is rendered by dac.sim's SimulatedDac and captured with dac.sim.capture. Every file
lives in tmp_path; anything that runs the DSD modulator points TIMBRESCOPE_NATIVE_DIR at a temporary folder first and
is skipped, saying why, when no C compiler can build the compiled loop.

Where the expected figures come from: the header's layout, one second of 997 Hz at -20 dBFS, eight symbols of 100 ms
of four tones (1200, 1600, 2000 and 2400 Hz) carrying a 12-bit number and a 4-bit check (the sum of its three 4-bit
groups modulo 16), then half a second of idle that is dither alone, never all-zero codes [design 4.3]; a mute after
1024 zero samples on one common chip, the design's example [design 4.3]; levels against a full-scale sine
[AES17 3.12.1]; WAV, DSF and DSDIFF as files [design 4.3, 5.5; DSF 1.01; DSDIFF 1.5]; the runner's record and
margins [design 7.2, 8.2]. The header and its reading are the program's own [design 4.3]; the tolerance of 4 capture
frames on the signal's start is this file's own."""
import hashlib
import json
import math

import numpy as np
import pytest

from conftest import need_native

from dac import model as M
from dac import thresholds as T
from dac.errors import OpenRefused, Refused
from dac.files import dop, dsdiff, dsf, wav
from dac.files import header as H
from dac.files.manifest import MANIFEST_NAME, FileEntry, Manifest, file_digest, header_layout
from dac import run as RUN
from dac.signals import make
from dac.sim import faults as F
from dac.sim.dac import SimulatedDac, capture
from dac.sink import files as FS
from dac.sink.base import OpenRequest, array_feed, signal_feed
from pathlib import Path  # noqa: E402
from conftest import run_native_dir  # noqa: E402

FS_CAPTURE = 192000
DSD64 = 2822400
START_TOL_FRAMES = 4          # this file's tolerance: the signal's start lands within 4 capture frames of the truth


# ---------------------------------------------------------------------------------------------------------------------
# Fixtures and helpers
# ---------------------------------------------------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path):
    # whatever a test touches, nothing is built outside a temporary folder
    import os
    if "TIMBRESCOPE_NATIVE_DIR" not in os.environ:
        monkeypatch.setenv("TIMBRESCOPE_NATIVE_DIR", str(tmp_path / "native"))


@pytest.fixture(scope="module")
def native(tmp_path_factory):
    folder = Path(run_native_dir())
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("TIMBRESCOPE_NATIVE_DIR", str(folder))
        from dac import native as N
        N.reset()
        need_native("the compiled modulator loop")
        yield folder
        N.reset()


def _ended(codes, tail_word=None):
    """frames(a, n) over `codes`, giving zeros (or `tail_word` frames) past the end, as a played file ends."""
    codes = np.asarray(codes, dtype=np.int64)

    def frames(a, n):
        out = np.zeros((n, codes.shape[1]), dtype=np.int64)
        if tail_word is not None:
            out[:] = tail_word[(a + np.arange(n)) % len(tail_word)]
        k = max(0, min(n, len(codes) - a))
        if k:
            out[:k] = codes[a:a + k]
        return out
    return frames


def _heard(codes, rate, bits, *, ppm=100.0, start_s=0.137, t0=0.05, seconds=2.8, carrier="pcm", dsd=None,
           tail_word=None, filt="sharp"):
    """Play codes on a simulated DAC at `ppm` and capture them at 192 kHz with the analyzer's floor; returns the
    capture (left, right) and the truth: the capture frame at which the DAC plays frame k of the codes."""
    dac = SimulatedDac(ppm=ppm, filter=filt, dsd=dsd, seed=5)
    dac.play(rate=rate, bits=bits, frames=_ended(codes, tail_word), lines=[], start_s=start_s, length=len(codes),
             carrier=carrier)
    left, right = capture(dac, FS_CAPTURE, t0, int(seconds * FS_CAPTURE), analyzer_noise_dbv=-116.0, seed=3)

    def truth(k, at_rate):
        return (start_s + (k / at_rate) / (1.0 + ppm * 1e-6) - t0) * FS_CAPTURE
    return (left, right), truth


def _longest_run(mask):
    best = run = 0
    for v in mask:
        run = run + 1 if v else 0
        best = max(best, run)
    return best


# ---------------------------------------------------------------------------------------------------------------------
# The header's layout and code
# ---------------------------------------------------------------------------------------------------------------------

def test_layout_is_spec_43():
    # one second of pilot, eight symbols of 100 ms, half a second of idle [design 4.3], at any rate
    for rate in (44100, 48000, 96000, 192000, DSD64):
        assert H.header_frames(rate) == round(2.3 * rate)
        assert H.symbol_span(0, rate) == (rate, rate + rate // 10)
        assert H.symbol_span(7, rate)[1] == round(1.8 * rate)
    assert H.header_seconds() == pytest.approx(2.3)
    assert (H.PILOT_HZ, H.PILOT_DBFS, H.PILOT_S) == (997.0, -20.0, 1.0)
    assert H.TONES_HZ == (1200.0, 1600.0, 2000.0, 2400.0)
    # the tones lie on bins of 100 ms: whole cycles in a symbol
    assert all(abs(f * T.HEADER_SYMBOL_S - round(f * T.HEADER_SYMBOL_S)) < 1e-12 for f in H.TONES_HZ)
    # the header's constants are the thresholds' own objects
    assert H.TONES_HZ is T.HEADER_TONES_HZ and H.IDLE_S is T.HEADER_IDLE_S


def test_symbols_carry_the_number_then_its_check_most_significant_first():
    # 2730 = 0xAAA: bits 1010 1010 1010, check (10 + 10 + 10) mod 16 = 14 = 1110 (the check of [design 4.3], by hand)
    assert H.check_of(2730) == 14
    assert H.header_symbols(2730) == [2, 2, 2, 2, 2, 2, 3, 2]
    assert H.header_symbols(0) == [0] * 8
    assert H.header_symbols(4095) == [3, 3, 3, 3, 3, 3, 3, 1]       # check (15 * 3) mod 16 = 13 = 1101
    assert H.header_symbols(1) == [0, 0, 0, 0, 0, 1, 0, 1]
    for n in range(4096):
        assert H.decode_symbols(H.header_symbols(n)) == (n, H.check_of(n), True)
    # any one symbol changed is caught by the check
    for n in (0, 1, 2730, 4095, 1234):
        s = H.header_symbols(n)
        for j in range(8):
            for v in range(4):
                if v != s[j]:
                    bad = list(s)
                    bad[j] = v
                    assert H.decode_symbols(bad)[2] is False
    with pytest.raises(ValueError):
        H.header_symbols(4096)
    with pytest.raises(ValueError):
        H.header_symbols(-1)


def test_pcm_header_level_tones_and_determinism():
    rate, bits = 48000, 24
    c = H.header_codes(2730, rate, bits, 7)
    assert c.dtype == np.int32 and c.shape == (H.header_frames(rate), 2)
    assert np.array_equal(c, H.header_codes(2730, rate, bits, 7))
    assert not np.array_equal(c, H.header_codes(2730, rate, bits, 8))           # dither from the seed
    assert not np.array_equal(c[:, 0], c[:, 1])                                # each channel its own dither
    fs = 2.0 ** (bits - 1)
    # the pilot's steady middle at -20 dBFS [design 4.3] (RMS against a full-scale sine [AES17 3.12.1]), within 0.01 dB
    mid = c[rate // 4: 3 * rate // 4, 0].astype(float) / fs
    rms_dbfs = 20 * math.log10(np.sqrt(np.mean(mid ** 2)) * math.sqrt(2.0))
    assert rms_dbfs == pytest.approx(-20.0, abs=0.01)
    # each symbol's middle is its own tone, at the pilot's level
    for j, s in enumerate(H.header_symbols(2730)):
        a, b = H.symbol_span(j, rate)
        x = c[a + 1200:b - 1200, 0].astype(float)
        spec = np.abs(np.fft.rfft(x * np.hanning(x.size)))
        f = np.fft.rfftfreq(x.size, 1.0 / rate)
        assert abs(f[int(np.argmax(spec))] - H.TONES_HZ[s]) < 30.0
        assert 20 * math.log10(np.sqrt(np.mean((x / fs) ** 2)) * math.sqrt(2)) == pytest.approx(-20.0, abs=0.02)
    # shaped ends: the pilot starts and ends near zero, not with a step
    assert np.max(np.abs(c[:3, 0])) < 0.01 * 0.1 * fs
    p = rate
    assert np.max(np.abs(c[p - 3:p + 3, 0])) < 0.01 * 0.1 * fs


@pytest.mark.parametrize("bits", [16, 17, 24])
def test_idle_is_dither_never_all_zero_codes(bits):
    rate = 48000
    c = H.header_codes(5, rate, bits, 1)
    idle = c[H.symbol_span(7, rate)[1]:]
    assert idle.shape[0] == rate // 2
    # dither alone, TPDF of one 16-bit LSB peak quantised (a 16-bit file's own LSB; shifted into a wider one)
    step = 1 << (bits - 16)
    assert np.all(idle % step == 0) and np.abs(idle // step).max() <= 1
    assert np.any(idle != 0)
    # never a run of all-zero frames a muting DAC could count to its limit (1024 samples on one common chip, the example
    # of [design 4.3]), in the file and in a chain that keeps only 16 bits of it (a 16-bit player or transport, rounding
    # to nearest)
    kept16 = np.round(c.astype(float) / step).astype(np.int64)
    for codes in (c, kept16):
        zero_frames = np.all(codes == 0, axis=1)
        assert _longest_run(zero_frames) < 64
        assert np.mean(np.any(codes[H.symbol_span(7, rate)[1]:] != 0, axis=1)) > 0.3


# ---------------------------------------------------------------------------------------------------------------------
# Reading the header back through a simulated DAC
# ---------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("number, rate, bits", [(0, 44100, 16), (1, 48000, 24), (2730, 96000, 24),
                                                (4095, 48000, 16)])
def test_header_heard_through_a_dac_at_plus_100_ppm(number, rate, bits):
    head = H.header_codes(number, rate, bits, 3)
    after = make(M.spec("sine", rate, bits=bits, freq=997.0, level=-1.0)).frames(0, rate // 2)   # a loud 997 Hz too
    (left, right), truth = _heard(np.vstack([head, after]), rate, bits)
    got = H.read_header((left, right), FS_CAPTURE, rate)
    assert got.number == number and got.check_ok and got.words == "" and got.named_by == "header"
    assert got.symbols == tuple(H.header_symbols(number))
    assert min(got.margins_db) > 60.0
    want = truth(H.header_frames(rate), rate)
    assert abs(got.start_exact - want) <= START_TOL_FRAMES
    assert abs(got.start - want) <= START_TOL_FRAMES
    assert got.fit.ppm == pytest.approx(100.0, abs=0.05)
    assert got.fit.source.startswith("tone")
    assert got.note == ""
    # any frame of the file maps to the capture through the fit
    assert abs(got.capture_frame(rate // 2) - truth(rate // 2, rate)) <= START_TOL_FRAMES
    json.dumps(got.to_json(), allow_nan=False)


def test_a_corrupted_symbol_fails_the_check_and_the_user_names_the_file(tmp_path):
    rate, bits = 48000, 24
    good, other = H.header_codes(1234, rate, bits, 3), H.header_codes(1234 ^ (3 << 4), rate, bits, 3)
    a, b = H.symbol_span(3, rate)                 # symbol 4 (bits 5 and 4 of the number) from another header
    assert H.header_symbols(1234)[3] != H.header_symbols(1234 ^ (3 << 4))[3]
    bad = good.copy()
    bad[a:b] = other[a:b]
    (left, right), truth = _heard(np.vstack([bad, good[-rate // 4:]]), rate, bits)
    got = H.read_header((left, right), FS_CAPTURE, rate)
    assert got.number is None and got.named_by == "user"
    assert not got.check_ok
    assert got.words.endswith(H.NAMED_BY_USER + ".") and "check failed" in got.words
    # the symbol was heard clearly, only the check catches it
    assert got.symbols[3] == H.header_symbols(1234 ^ (3 << 4))[3]
    # the timing still stands: it comes from the pilot
    assert abs(got.start_exact - truth(H.header_frames(rate), rate)) <= START_TOL_FRAMES


def test_no_pilot_gives_none_with_the_words():
    rng = np.random.default_rng(4)
    noise = 0.01 * rng.standard_normal((FS_CAPTURE * 3, 2))
    got = H.read_header(noise, FS_CAPTURE, 48000)
    assert got.number is None and got.start is None and got.fit is None
    assert got.words.endswith(H.NAMED_BY_USER + ".")
    assert "pilot" in got.words
    with pytest.raises(ValueError):
        got.capture_frame(0)


def _previous_then_header(number, rate, bits, prev_level, gap_s, prev_s=1.0):
    """The end of the previous file of a set (a 997 Hz tone at prev_level dBFS), a player's gap of gap_s, then this
    file's header and a little of its signal, as a player playing the set in order gives them."""
    prev = make(M.spec("sine", rate, bits=bits, freq=997.0, level=prev_level)).frames(0, int(prev_s * rate))
    gap = np.zeros((int(round(gap_s * rate)), 2), dtype=np.int64)
    head = H.header_codes(number, rate, bits, 3)
    after = make(M.spec("sine", rate, bits=bits, freq=997.0, level=-1.0)).frames(0, rate // 4)
    return np.vstack([prev, gap, head, after]), prev.shape[0] + gap.shape[0]


@pytest.mark.parametrize("number, prev_level, gap_s", [(1234, 0.0, 0.0), (7, -1.0, 0.3), (7, -1.0, 1.0),
                                                       (4095, -60.0, 1.0)])
def test_a_previous_files_997_hz_tail_before_the_header(number, prev_level, gap_s):
    # gapless at 0 dBFS, the previous tone's fall into the -20 dBFS pilot looks like the pilot's end: the "symbols"
    # then lie in the pilot, where 1200 Hz always wins, and every file read as a valid file 0. After a gap of a
    # second, the previous tone's end was the only fall tried, and the header went unread. Each fall is tried, and a
    # read whose symbols are not at the pilot's level, or still hold 997 Hz, is not taken.
    rate, bits = 48000, 24
    codes, at = _previous_then_header(number, rate, bits, prev_level, gap_s)
    (left, right), truth = _heard(codes, rate, bits, start_s=0.05, t0=0.0, seconds=len(codes) / rate + 0.1)
    got = H.read_header((left, right), FS_CAPTURE, rate)
    assert got.number == number and got.check_ok and got.words == ""
    assert abs(got.start_exact - truth(at + H.header_frames(rate), rate)) <= START_TOL_FRAMES


def test_a_misplaced_read_never_passes_as_a_valid_number():
    # the previous tone at 0 dBFS, gapless into the -20 dBFS pilot, and the capture ends inside this header's symbols:
    # nothing can be read, and what is said is not "file 0, check passed"
    rate, bits = 48000, 24
    codes, at = _previous_then_header(1234, rate, bits, 0.0, 0.0)
    cut = at + H.symbol_span(2, rate)[0]
    (left, right), _ = _heard(codes[:cut], rate, bits, start_s=0.05, t0=0.0, seconds=cut / rate + 0.06)
    got = H.read_header((left, right), FS_CAPTURE, rate)
    assert got.number is None and not got.check_ok
    assert got.words.endswith(H.NAMED_BY_USER + ".")
    # and a 997 Hz tone that steps down 25 dB (a level sweep, say) is never read as file 0: the "symbols" lie in the
    # quieter tone, where 1200 Hz (the tone nearest 997 Hz) always wins, but far under the "pilot's" level
    long_pilot = np.vstack([make(M.spec("sine", rate, bits=bits, freq=997.0, level=-20.0)).frames(0, rate),
                            make(M.spec("sine", rate, bits=bits, freq=997.0, level=-45.0)).frames(0, 3 * rate)])
    (left, right), _ = _heard(long_pilot, rate, bits, start_s=0.05, t0=0.0, seconds=len(long_pilot) / rate + 0.1)
    got = H.read_header((left, right), FS_CAPTURE, rate)
    assert got.number is None and "not the header's symbols" in got.words


@pytest.mark.parametrize("channels", ["LR"])
def test_an_inverting_dac_still_gives_the_exact_start(channels):
    # a DAC (or a lead) that inverts both channels shifts the fit's phase by half a pilot cycle; the edge chooses
    # among half cycles, so the start stays within this file's 4 frames and the inversion is reported
    rate, bits = 48000, 24
    head = H.header_codes(1234, rate, bits, 3)
    after = make(M.spec("sine", rate, bits=bits, freq=997.0, level=-1.0)).frames(0, rate // 2)
    codes = np.vstack([head, after])
    flipped = F.apply(codes, bits, F.fault("polarity", channels=channels))
    assert np.array_equal(flipped[:, 0], -codes[:, 0])
    (left, right), truth = _heard(flipped, rate, bits)
    got = H.read_header((left, right), FS_CAPTURE, rate)
    assert got.number == 1234 and got.inverted is True and got.note == ""
    assert abs(got.start_exact - truth(H.header_frames(rate), rate)) <= START_TOL_FRAMES
    assert abs(got.capture_frame(rate // 2) - truth(rate // 2, rate)) <= START_TOL_FRAMES
    assert got.to_json()["inverted"] is True
    # the same header not inverted says so
    (left, right), truth = _heard(codes, rate, bits)
    plain = H.read_header((left, right), FS_CAPTURE, rate)
    assert plain.inverted is False
    assert abs(plain.start_exact - truth(H.header_frames(rate), rate)) <= START_TOL_FRAMES
    # one channel of a mono capture, inverted
    got = H.read_header(-left, FS_CAPTURE, rate)
    assert got.number == 1234 and got.inverted is True
    assert abs(got.start_exact - truth(H.header_frames(rate), rate)) <= START_TOL_FRAMES


def test_a_late_capture_and_a_dac_with_its_own_delay():
    # the capture misses the pilot's first 0.55 s; the minimum-phase filter delays everything a little (the fit's
    # time includes the DAC's own delay, so the start is where the DAC put the signal)
    rate, bits = 48000, 24
    head = H.header_codes(77, rate, bits, 1)
    (left, right), truth = _heard(np.vstack([head, head[-rate // 4:]]), rate, bits, ppm=-250.0, start_s=0.0,
                                  t0=0.55, seconds=2.2, filt="minimum")
    got = H.read_header((left, right), FS_CAPTURE, rate)
    assert got.number == 77
    delay = got.start_exact - truth(H.header_frames(rate), rate)
    assert 0.0 < delay < 4.0 * FS_CAPTURE / rate      # a few of the DAC's frames, never a pilot cycle (193 frames)
    assert got.fit.ppm == pytest.approx(-250.0, abs=0.05)


def test_dsd_header_heard_through_the_dacs_dsd_path(native):
    bits = H.header_dsd(2730, DSD64, "quiet", 1)
    assert bits.dtype == np.uint8 and bits.shape == (H.header_frames(DSD64), 2)
    assert bits.shape[0] % 16 == 0
    assert np.array_equal(bits, H.header_dsd(2730, DSD64, "quiet", 1))
    words = dop.pack(bits, 0)
    pattern = dop.pack(dop.silence_bits(4096, 2), dop.next_start(0, len(words)))
    (left, right), truth = _heard(words, dop.carrier_rate(DSD64), 24, carrier="dop", tail_word=pattern,
                                  dsd={"accepts": True, "level_db": -6.0})
    got = H.read_header((left, right), FS_CAPTURE, DSD64)
    assert got.number == 2730 and got.check_ok
    assert abs(got.start_exact - truth(H.header_frames(DSD64), DSD64)) <= START_TOL_FRAMES
    assert got.fit.ppm == pytest.approx(100.0, abs=0.05)
    # the idle is the modulator fed zero, never the silence pattern
    idle = bits[H.symbol_span(7, DSD64)[1]:]
    pat = dop.silence_bits(idle.shape[0], 2)
    assert _longest_run(np.all(idle[:200000] == pat[:200000], axis=1)) < 64


# ---------------------------------------------------------------------------------------------------------------------
# The file sink, the manifest, files read back
# ---------------------------------------------------------------------------------------------------------------------

PCM_PLANS = [
    ("t1", M.spec("sine", 48000, bits=24, freq=997.0, level=-1.0, seed=11), 0.3),
    ("n1", M.spec("lowlevel-dithered", 48000, bits=17, params={"n_bits": 16}, seed=12), 0.25),
    ("zero", M.spec("zero", 44100, bits=16, seed=13), 0.2),
]


def test_three_pcm_signals_as_wav_read_back_bit_for_bit(tmp_path):
    man = FS.write_set(tmp_path, [{"name": n, "spec": s, "seconds": t} for n, s, t in PCM_PLANS], "wav")
    assert man.order() == [1, 2, 3]
    assert (tmp_path / MANIFEST_NAME).is_file()
    again = Manifest.read(tmp_path)
    assert again.to_json() == man.to_json()
    for (name, spec, seconds), e in zip(PCM_PLANS, man.files):
        sig = make(spec)
        assert e.name == name and e.spec == spec.to_json() and e.seconds == seconds
        codes, rate, width = wav.read_wav(tmp_path / e.path)
        assert rate == spec.rate and width == e.bits == (16 if spec.bits <= 16 else 24)
        assert codes.shape == (e.frames, 2)
        h = H.header_frames(rate)
        assert e.header_frames == e.signal_at == h
        assert np.array_equal(codes[:h], H.header_codes(e.number, rate, width, spec.seed))
        body = codes[h:] >> (width - spec.bits)
        assert np.array_equal(codes[h:], body << (width - spec.bits))          # the low bits are zero
        n = body.shape[0]
        assert np.array_equal(body, sig.frames(0, n))                          # bit for bit
        # at least as long as the readings a run takes from one play of it, so no dither repeats within them
        assert n >= FS.play_seconds(seconds, sig, "two") * rate and n == e.signal_frames
        # the digests
        assert e.digest == sig.digest
        assert e.frames_digest == M.digest(spec, body)
        assert e.file_digest == "sha256:" + hashlib.sha256((tmp_path / e.path).read_bytes()).hexdigest()
        assert e.as_sent is not None and "thdnDb" in e.as_sent
    assert man.files[0].format == "PCM 48 kHz 24-bit WAV"
    assert man.files[2].format == "PCM 44.1 kHz 16-bit WAV"
    assert any("17-bit codes travel in a 24-bit WAV" in t for t in man.files[1].notes)
    assert man.verify(tmp_path) == []
    # a file changed on disk is caught
    p = tmp_path / man.files[1].path
    raw = bytearray(p.read_bytes())
    raw[-7] ^= 1
    p.write_bytes(bytes(raw))
    assert man.verify(tmp_path) == [f"File 2 ({man.files[1].path}) has changed since it was written."]


def _run_needs_s(seconds, sent, ranges):
    """What the runner takes from one play, worked out here from dac.run's own figures at every capture rate: the
    record (whole periods, [design 8.2]'s margins) and the gap per capture, three captures on two ranges, and the
    wait."""
    caps = 3 if ranges == "two" else 1
    return max(caps * (RUN.record_frames(seconds, sent, fs) / fs + RUN.DSD_SPARE_S) + RUN.DSD_WAIT_S
               for fs in (48000, 96000, 192000))


def test_files_hold_every_reading_the_runner_takes_from_them(tmp_path):
    # A reading is whole periods of the signal (a 997 Hz tone or digital zero with a 1.4 s plan reads 2.000 s) plus
    # [design 8.2]'s margins, three times on two ranges [design 7.2], after the wait: the files once held the plan's
    # seconds and a half, 1.9 s, against the 6 s the runner records from them.
    plans = [RUN.Plan("t1", M.spec("sine", 44100, bits=16, freq=997.0, level=-1.0, seed=3), seconds=1.4),
             RUN.Plan("zero", M.spec("zero", 48000, bits=16, seed=4), seconds=1.4),
             RUN.Plan("t1 one range", M.spec("sine", 48000, bits=16, freq=997.0, level=-1.0, seed=5), seconds=0.3,
                      ranges="one")]
    man = FS.write_set(tmp_path, plans, "wav")
    for plan, e in zip(plans, man.files):
        sig = make(plan.spec)
        held = e.signal_frames / e.rate
        periods, read_s = RUN.reading_periods(plan.seconds, sig)
        assert read_s > plan.seconds + 0.5                          # the case that rounds up most
        assert held >= read_s
        for fs in (48000, 96000, 192000):
            assert held >= (3 if plan.ranges == "two" else 1) * RUN.record_frames(plan.seconds, sig, fs) / fs
        assert held >= _run_needs_s(plan.seconds, sig, plan.ranges)
        assert e.seconds == plan.seconds
        codes, rate, width = wav.read_wav(tmp_path / e.path)
        assert codes.shape[0] - H.header_frames(rate) == e.signal_frames
    assert man.files[0].signal_frames / 44100 > 3 * 2.0              # three records of 2 s and more
    with pytest.raises(ValueError):
        FS.play_seconds(1.4, make(plans[0].spec), "three")


@pytest.mark.parametrize("fmt, reader", [("dsf", dsf.read_dsf), ("dsdiff", dsdiff.read_dsdiff)])
def test_a_dsd_signal_as_dsf_and_dsdiff_reads_back_equal_to_the_stream(native, tmp_path, fmt, reader):
    from dac.dsd import render as R
    spec = M.spec("sine", DSD64, bits=1, fmt="dsd", freq=1000.0, level=-6.0, seed=2)
    seconds = 0.2
    man = FS.write_set(tmp_path / fmt, [("dsd:t", spec, seconds, "one")], fmt, cache_dir=tmp_path / "cache")
    e = man.files[0]
    stream = FS.dsd_stream(spec, seconds, "one", cache_dir=tmp_path / "cache")
    bits, rate = reader(tmp_path / fmt / e.path)
    assert rate == DSD64 and e.container == fmt and e.bits == 1
    assert e.path.endswith(".dsf" if fmt == "dsf" else ".dff")
    h = H.header_frames(DSD64)
    assert np.array_equal(bits[:h], H.header_dsd(e.number, DSD64, stream.profile, spec.seed))
    # the stream from its fade-in on, unchanged; its lead of silence pattern is left out [design 4.3]
    lead_pattern = stream.lead - (e.signal_at - h)
    assert 0 < lead_pattern < stream.lead and lead_pattern % 16 == 0
    assert np.array_equal(stream.bits[:lead_pattern], dop.silence_bits(lead_pattern, 2))
    assert np.array_equal(bits[h:], stream.bits[lead_pattern:])
    # the signal proper, whole, where the manifest says
    proper = stream.bits[stream.lead:stream.bits.shape[0] - stream.tail]
    assert np.array_equal(bits[e.signal_at:e.signal_at + proper.shape[0]], proper)
    assert proper.shape[0] >= seconds * DSD64
    # long enough for what the runner takes from one play of it, the stream's own period counted
    assert proper.shape[0] >= _run_needs_s(seconds, stream, "one") * DSD64
    assert e.digest == stream.digest and e.frames_digest == M.digest(spec, bits[h:])
    assert e.file_digest == file_digest(tmp_path / fmt / e.path)
    assert e.format == f"DSD64 (2.8224 MHz) {fmt.upper()}"
    assert e.as_sent["profile"]["name"] == stream.profile
    # nothing between the header's idle and the signal proper is the silence pattern
    gap = bits[h - 8192:e.signal_at]
    assert _longest_run(np.all(gap == dop.silence_bits(gap.shape[0], 2), axis=1)) < 64


def test_the_sink_lists_one_device_and_has_no_readback(tmp_path):
    sink = FS.FileSink(tmp_path, fmt="wav")
    devs = sink.list_devices()
    assert [d.name for d in devs] == ["Test files"] and devs[0].id == FS.DEVICE_ID
    assert sink.kind == "files" and 48000 in devs[0].rates and DSD64 in devs[0].rates
    with pytest.raises(OpenRefused) as e:
        sink.open(OpenRequest("some-other-device", 48000, 24))
    assert e.value.code == "gone"
    with pytest.raises(OpenRefused) as e:
        sink.open(OpenRequest(FS.DEVICE_ID, 48000, 32))
    assert e.value.code == "format"
    st = sink.open(OpenRequest(FS.DEVICE_ID, 48000, 24))
    with pytest.raises(Refused) as e:
        st.readback()
    assert e.value.code == "no_readback" and "rate and word length only" in e.value.words
    with pytest.raises(ValueError):
        FS.FileSink(tmp_path, fmt="flac")


def test_streams_write_numbered_files_and_keep_the_manifest(tmp_path):
    sink = FS.FileSink(tmp_path, fmt="wav")
    sig = make(M.spec("sine", 48000, bits=16, freq=997.0, level=-3.0, seed=4))
    with sink.open(OpenRequest(FS.DEVICE_ID, 48000, 16)) as st:
        e1 = st.play(signal_feed(sig), seconds=0.1, name="Tone at -3 dBFS")
        # an array played once is written whole; one shorter than the reading asked is refused; with no reading
        # asked, one shorter than the default reading says it holds only its own length
        codes = np.tile(np.array([[5, -5], [-5, 5]], dtype=np.int32), (2400, 1))
        e2 = st.play(array_feed(codes, 16), name="codes")
        assert e2.seconds == pytest.approx(0.1) and e2.seconds * 48000 <= e2.signal_frames
        assert any("less than the default reading" in t for t in e2.notes)
        with pytest.raises(ValueError):
            st.play(array_feed(codes, 16), seconds=1.0)
        # looped, it is written for the readings a run takes from one play
        e3 = st.play(array_feed(codes, 16, loop=True), seconds=0.1)
        assert st.status().frames_played == e1.frames + e2.frames + e3.frames
        assert st.status().playing is False
    assert (e1.number, e2.number, e3.number) == (1, 2, 3)
    assert e1.path == "0001-tone-at-3-dbfs.wav"
    assert e1.signal_frames == math.ceil(FS.play_seconds(0.1, sig, "two") * 48000)
    assert e2.signal_frames == codes.shape[0] and e2.spec is None
    assert e3.signal_frames == math.ceil(_run_needs_s(0.1, FS._sent_for_length(None, 48000), "two") * 48000)
    got, _, _ = wav.read_wav(tmp_path / e3.path)
    assert np.array_equal(got[H.header_frames(48000):], np.tile(codes, (200, 1))[:e3.signal_frames])
    # a second sink on the folder carries the set on; replace starts it again and removes only its files
    other = tmp_path / "keep.txt"
    other.write_text("not ours")
    s2 = FS.FileSink(tmp_path)
    with s2.open(OpenRequest(FS.DEVICE_ID, 48000, 16)) as st:
        assert st.play(signal_feed(sig), seconds=0.05).number == 4
    assert Manifest.read(tmp_path).order() == [1, 2, 3, 4]
    s3 = FS.FileSink(tmp_path, replace=True, first=10)
    assert s3.manifest.files == [] and not (tmp_path / e1.path).exists() and other.exists()
    with s3.open(OpenRequest(FS.DEVICE_ID, 48000, 16)) as st:
        assert st.play(signal_feed(sig), seconds=0.05).number == 10


def test_a_written_file_is_heard_back_through_a_dac(tmp_path):
    # the route end to end: write a set, play its file through a simulated DAC, read the header, cut the signal
    spec = M.spec("sine", 48000, bits=24, freq=997.0, level=-20.0, seed=9)
    man = FS.write_set(tmp_path, [("t20", spec, 0.2)], first=42)
    e = man.entry(42)
    codes, rate, bits = wav.read_wav(tmp_path / e.path)
    (left, right), truth = _heard(codes, rate, bits, seconds=3.4)
    got = H.read_header((left, right), FS_CAPTURE, rate)
    assert got.number == 42 and man.entry(got.number).name == "t20"
    assert abs(got.capture_frame(e.signal_at) - truth(e.signal_at, rate)) <= START_TOL_FRAMES


def test_manifest_json_round_trip_and_refusals(tmp_path):
    e = FileEntry(number=7, name="t1", path="0007-t1.wav", digest="sha256:aa", frames_digest="sha256:bb",
                  file_digest="", spec=M.spec("sine", 48000).to_json(), seconds=1.4, format="PCM 48 kHz 24-bit WAV",
                  container="wav", rate=48000, bits=24, signal_bits=24, frames=200, header_frames=100, signal_at=100,
                  signal_frames=100, as_sent={"thdnDb": -150.0, "nan": float("nan")})
    m = Manifest(files=[e])
    p = m.write(tmp_path)
    assert p.name == MANIFEST_NAME
    back = Manifest.read(p)
    assert back.entry(7).signal_spec() == M.spec("sine", 48000)
    assert back.entry(7).as_sent == {"thdnDb": -150.0, "nan": None}
    assert back.by_name("t1").number == 7 and back.next_number() == 8
    assert back.verify(tmp_path) == ["File 7 (0007-t1.wav) is missing."]
    with pytest.raises(ValueError):
        back.entry(8)
    with pytest.raises(ValueError):
        m.add(e)
    (tmp_path / "bad.json").write_text("{not json")
    with pytest.raises(ValueError):
        Manifest.read(tmp_path / "bad.json")
    with pytest.raises(ValueError):
        FileEntry.from_json(dict(e.to_json(), container="mp3"))


# ---------------------------------------------------------------------------------------------------------------------
# A folder named by the caller: nothing of theirs is ever deleted or written over

T20 = ("t20", M.spec("sine", 48000, bits=24, freq=997.0, level=-20.0, seed=9), 0.05)


def _refused_in_the_way(folder, *names):
    with pytest.raises(Refused) as e:
        FS.write_set(folder, [T20], "wav")
    assert e.value.code == FS.IN_THE_WAY == "files_in_the_way"
    for n in names:
        assert n in e.value.words, (n, e.value.words)
    return e.value


def test_a_manifest_of_someone_elses_is_refused_and_nothing_is_deleted(tmp_path):
    # a web app's manifest.json: the folder is someone's own, not a set of test files
    web = tmp_path / "web"
    web.mkdir()
    (web / MANIFEST_NAME).write_text(json.dumps({"name": "My web app", "icons": []}))
    _refused_in_the_way(web, MANIFEST_NAME)
    assert json.loads((web / MANIFEST_NAME).read_text()) == {"name": "My web app", "icons": []}
    assert sorted(p.name for p in web.iterdir()) == [MANIFEST_NAME]                # nothing written
    # a manifest of the set's own shape that lists the person's notes: neither is deleted
    mine = tmp_path / "mine"
    mine.mkdir()
    (mine / "notes.txt").write_text("my notes")
    fake = {"version": 1, "header": header_layout(),
            "files": [{"number": 1, "path": "notes.txt", "container": "wav", "rate": 48000, "bits": 24,
                       "frames": 1, "headerFrames": 0, "signalAt": 0, "signalFrames": 1,
                       "fileDigest": file_digest(mine / "notes.txt")}]}
    (mine / MANIFEST_NAME).write_text(json.dumps(fake))
    _refused_in_the_way(mine, MANIFEST_NAME, "notes.txt")
    assert (mine / "notes.txt").read_text() == "my notes" and (mine / MANIFEST_NAME).exists()
    # an entry pointing outside the folder: refused, the file outside untouched
    out = tmp_path / "outside.txt"
    out.write_text("outside")
    away = tmp_path / "away"
    away.mkdir()
    fake["files"][0].update(path="../outside.txt", fileDigest=file_digest(out))
    (away / MANIFEST_NAME).write_text(json.dumps(fake))
    _refused_in_the_way(away, "../outside.txt")
    assert out.read_text() == "outside" and (away / MANIFEST_NAME).exists()
    # carrying a set on (no replace) is refused the same way: the manifest would be written over
    with pytest.raises(Refused) as e:
        FS.FileSink(web)
    assert e.value.code == FS.IN_THE_WAY and (web / MANIFEST_NAME).exists()


def test_a_set_of_the_programs_own_is_refused_once_its_files_are_not_as_written(tmp_path):
    man = FS.write_set(tmp_path, [T20], "wav")
    f = tmp_path / man.files[0].path
    # changed since: whoever changed it owns it now, so it is not deleted as part of the set
    f.write_bytes(f.read_bytes()[:-2] + b"\x00\x01")
    _refused_in_the_way(tmp_path, f.name)
    assert f.exists()
    # a manifest of another layout of header (another program's, or a later version's): refused
    FS.write_set(tmp_path / "two", [T20], "wav")
    d = json.loads((tmp_path / "two" / MANIFEST_NAME).read_text())
    d["header"]["pilotHz"] = 1000.0
    (tmp_path / "two" / MANIFEST_NAME).write_text(json.dumps(d))
    _refused_in_the_way(tmp_path / "two", MANIFEST_NAME)
    d["header"]["pilotHz"], d["version"] = H.PILOT_HZ, 99
    (tmp_path / "two" / MANIFEST_NAME).write_text(json.dumps(d))
    _refused_in_the_way(tmp_path / "two", MANIFEST_NAME)


def test_a_file_under_a_name_the_set_would_take_is_never_written_over(tmp_path):
    squat = tmp_path / "0001-t20.wav"
    squat.write_bytes(b"someone's recording")
    _refused_in_the_way(tmp_path, "0001-t20.wav")
    assert squat.read_bytes() == b"someone's recording" and not (tmp_path / MANIFEST_NAME).exists()
    # a stream on the sink refuses it too, file by file
    sink = FS.FileSink(tmp_path)
    with sink.open(OpenRequest(FS.DEVICE_ID, 48000, 24)) as st:
        with pytest.raises(Refused) as e:
            st.play(signal_feed(make(T20[1])), seconds=0.05, name="t20")
    assert e.value.code == FS.IN_THE_WAY and squat.read_bytes() == b"someone's recording"


def test_the_programs_own_earlier_set_is_replaced_and_the_rest_of_the_folder_left(tmp_path):
    first = FS.write_set(tmp_path, [T20, ("t60", M.spec("sine", 48000, bits=24, freq=997.0, level=-60.0, seed=2), 0.05)])
    keep = tmp_path / "keep.txt"
    keep.write_text("mine")
    old = {f.path: (tmp_path / f.path).read_bytes() for f in first.files}
    second = FS.write_set(tmp_path, [("t30", M.spec("sine", 48000, bits=24, freq=997.0, level=-30.0, seed=3), 0.05)])
    assert [f.path for f in second.files] == ["0001-t30.wav"]
    assert not (tmp_path / "0002-t60.wav").exists() and not (tmp_path / "0001-t20.wav").exists()
    assert keep.read_text() == "mine" and Manifest.read(tmp_path).order() == [1]
    # writing the same set again replaces its files under the same names
    third = FS.write_set(tmp_path, [T20])
    assert [f.path for f in third.files] == ["0001-t20.wav"] and (tmp_path / "0001-t20.wav").read_bytes() == old["0001-t20.wav"]
    assert FS.earlier_set(tmp_path).order() == [1] and FS.earlier_set(tmp_path / "none") is None


class _DiskFull(OSError):
    pass


def _half_written(monkeypatch, where, after=0):
    """A write that fails part way: `where` (a module attribute) raises after `after` good calls, as a disk filling up
    would, once the file is already on disk."""
    mod, name = where
    real, calls = getattr(mod, name), []

    def failing(*a, **k):
        calls.append(1)
        if len(calls) > after:
            raise _DiskFull(28, "No space left on device")
        return real(*a, **k)
    monkeypatch.setattr(mod, name, failing)
    return calls


@pytest.mark.parametrize("where", ["digest", "manifest"])
def test_a_file_that_fails_before_its_manifest_entry_leaves_nothing_in_the_way(tmp_path, monkeypatch, where):
    """A file written but never listed would carry the set's own name with no entry, and every later write into the
    folder would be refused as someone else's. It is removed with the failure; the next write goes through."""
    folder = tmp_path / "set"
    T60 = ("t60", M.spec("sine", 48000, bits=24, freq=997.0, level=-60.0, seed=2), 0.05)
    with monkeypatch.context() as mp:
        if where == "digest":           # the file is on disk; its digest can't be read
            _half_written(mp, (FS, "file_digest"), after=0)
        else:                           # the first file is kept; the second's manifest can't be written
            _half_written(mp, (Manifest, "write"), after=1)
        with pytest.raises(_DiskFull):
            FS.write_set(folder, [T20, T60], "wav")
    names = sorted(p.name for p in folder.iterdir())
    if where == "digest":               # no file; at most the stream's closing manifest, listing none
        assert names == [MANIFEST_NAME] and Manifest.read(folder).order() == []
    else:
        assert names == ["0001-t20.wav", MANIFEST_NAME] and Manifest.read(folder).order() == [1]
    again = FS.write_set(folder, [T20, T60], "wav")
    assert again.order() == [1, 2] and FS.earlier_set(folder).order() == [1, 2]
    # a stream on the sink: the failed file's entry is not kept in the set in hand either, so the number is reused
    sink = FS.FileSink(tmp_path / "sink")
    with monkeypatch.context() as mp:
        _half_written(mp, (Manifest, "write"), after=0)
        with pytest.raises(_DiskFull):          # the play, then the stream's closing manifest, both fail
            with sink.open(OpenRequest(FS.DEVICE_ID, 48000, 24)) as st:
                st.play(signal_feed(make(T20[1])), seconds=0.05, name="t20")
    assert sink.manifest.order() == [] and list((tmp_path / "sink").iterdir()) == []
    with sink.open(OpenRequest(FS.DEVICE_ID, 48000, 24)) as st:
        st.play(signal_feed(make(T20[1])), seconds=0.05, name="t20")
    assert sink.manifest.order() == [1] and Manifest.read(tmp_path / "sink").order() == [1]


@pytest.mark.parametrize("fmt", ["dsf", "dsdiff"])
def test_a_dsd_file_that_fails_before_its_manifest_entry_leaves_nothing_in_the_way(native, tmp_path, monkeypatch, fmt):
    spec = M.spec("sine", DSD64, bits=1, fmt="dsd", freq=1000.0, level=-6.0, seed=2)
    plan = ("dsd:t", spec, 0.2, "one")
    with monkeypatch.context() as mp:
        _half_written(mp, (FS, "file_digest"), after=0)
        with pytest.raises(_DiskFull):
            FS.write_set(tmp_path / fmt, [plan], fmt, cache_dir=tmp_path / "cache")
    assert [p.name for p in (tmp_path / fmt).iterdir()] == [MANIFEST_NAME]
    assert Manifest.read(tmp_path / fmt).order() == []
    assert FS.write_set(tmp_path / fmt, [plan], fmt, cache_dir=tmp_path / "cache").order() == [1]
