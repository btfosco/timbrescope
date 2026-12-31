"""Who plays a DSD test file, and how: a player on a real device plays none, whatever its name or its manifest says; the
simulated DAC takes one by DoP up to DSD512, and above that its bits as they are, with the same output. The rates above
DSD256 are in the program's list in these tests alone."""
import dataclasses
import gc
import json
import weakref

import numpy as np
import pytest

from conftest import need_native, run_native_dir
from dac import model as M
from dac import run as RUN
from dac import thresholds as T
from dac.dsd import profiles as P
from dac.dsd import render
from dac.errors import OpenRefused, Refused
from dac.files import dop
from dac.files import header as H
from dac.files.dsdiff import open_dsdiff, write_dsdiff
from dac.files.dsf import open_dsf, write_dsf
from dac.files.manifest import MANIFEST_NAME, Manifest, file_digest
from dac.files.wav import write_wav
from dac.sim import presets
from dac.sink import base
from dac.sink import device as DV
from dac.sink import fakehal as FH
from dac.sink import files as FS
from dac.sink.base import OpenRequest
from app import dacplayer as DP
from app import dacsource as DS

DSD64 = 2822400
DAC = "usb-dac-1"


class _Now:
    """A timer that starts at once."""

    def __init__(self, s, fn, args=()):
        self.fn, self.args, self.daemon = fn, args, True

    def start(self):
        self.fn(*self.args)

    def cancel(self):
        pass


def _device(tmp_path):
    need_native("the audio ring")
    state = tmp_path / "dac" / "devices"
    # it lists DoP's carrier rate for DSD64: the words would open and play as PCM
    hal = FH.FakeHal(state / DV.FAKE_STATE_FILE, clock="manual",
                     devices=[FH.device_state(DAC, "Bench DAC", transport="usb", rates=(44100, 48000, 176400, 192000))])
    return hal, DV.DeviceSink(hal, state, guard=False)


def _bits(n=64000, ch=2):
    return np.random.default_rng(1).integers(0, 2, (n, ch), dtype=np.uint8)


def _dsd_file(path, container):
    (write_dsf if container == "dsf" else write_dsdiff)(path, _bits(), DSD64)
    return path


# --- a player on a real device ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("container", ("dsf", "dsdiff"))
@pytest.mark.parametrize("name", ("a.dsf", "a.dff", "a.wav", "a"))
def test_a_player_on_a_real_device_refuses_every_dsd_file(tmp_path, container, name):
    """By what the file holds and by its name, before the device is opened, set or played to."""
    hal, sink = _device(tmp_path)
    found, calls = hal.state(DAC), len(hal.calls)
    f = _dsd_file(tmp_path / name, container)
    p = DP.DevicePlayer(sink, DAC, folder=tmp_path / "c", timer=_Now)
    try:
        for ask in (lambda: p.prepare(f), lambda: p.play(f), lambda: p.prepare(f, lead="noise", lead_s=0.1)):
            with pytest.raises(OpenRefused) as e:
                ask()
            assert e.value.code == "not_offered" and "PCM only" in e.value.words
            assert DS._refusal_of(e.value).code == DS.CODE_FORMAT
        # nor when it is handed one as if it had been prepared
        p._start(f, p._gen)
        assert "PCM only" in p.status()["words"]
        assert p.stream is None and p.readbacks == [] and not list((tmp_path / "c").rglob("*.*"))
    finally:
        p.close()
    assert hal.state(DAC) == found and not [c for c in hal.calls[calls:] if c[0] in ("take", "rate", "format", "volume", "mute")], hal.calls


def test_a_wav_plays_on_it_as_before_whatever_its_name(tmp_path):
    hal, sink = _device(tmp_path)
    codes = (np.arange(9600).reshape(4800, 2) % 2000 - 1000).astype(np.int64)
    for name in ("a.wav", "b.WAV", "noname"):
        write_wav(tmp_path / name, codes, 44100, 16)
        p = DP.DevicePlayer(sink, DAC, folder=tmp_path / "c", timer=_Now)
        try:
            p.play(p.prepare(tmp_path / name))
            assert p.status()["words"] == "" and p.status()["startedAt"] is not None
        finally:
            p.close()


def test_macos_player_starts_on_no_dsd_file(tmp_path):
    f = _dsd_file(tmp_path / "a.wav", "dsf")
    p = DP.ComputerPlayer(popen=lambda *a, **k: pytest.fail("a player was started"), folder=tmp_path / "c")
    try:
        with pytest.raises(OpenRefused, match="PCM only"):
            p.play(f)
    finally:
        p.close()


@pytest.mark.parametrize("container, ext", (("wav", "dsf"), ("wav", "dff"), ("dsf", "wav"), ("dsf", "dff"), ("dsdiff", "dsf")))
def test_a_manifest_whose_container_is_not_its_files_name_is_no_set_of_this_program(tmp_path, monkeypatch, container, ext):
    monkeypatch.setattr(H, "header_dsd", lambda number, r, profile="quiet", seed=1: np.ones((64, 2), np.uint8))
    spec = M.spec("sine", 48000, bits=16)
    FS.write_set(tmp_path, [RUN.Plan("t", spec, seconds=0.05, ranges="one")], "wav")
    assert FS.earlier_set(tmp_path) is not None
    man = json.loads((tmp_path / MANIFEST_NAME).read_text())
    e = man["files"][0]
    (tmp_path / e["path"]).unlink()
    e["path"], e["container"] = f"0001-t.{ext}", container
    _dsd_file(tmp_path / e["path"], "dsf" if ext != "dff" else "dsdiff")
    e["fileDigest"] = file_digest(tmp_path / e["path"])
    (tmp_path / MANIFEST_NAME).write_text(json.dumps(man))
    assert Manifest.read(tmp_path).files[0].container == container
    with pytest.raises(Refused) as r:
        FS.earlier_set(tmp_path)
    assert e["path"] in r.value.words


# --- the simulation: DoP to DSD512, a file's own bits above ------------------------------------------------------------

TODAY = (2822400, 3072000, 5644800, 6144000, 11289600, 12288000)
DSD512 = (22579200, 24576000)
DSD1024 = (45158400, 49152000)
SAME_TO = 1e-6                    # of full scale
FS_CAPTURE = 192000


@pytest.fixture
def more_rates(monkeypatch):
    monkeypatch.setattr(T, "DSD_RATES", TODAY + DSD512 + DSD1024)
    for key in P.DESIGNS_TO_MEASURE:
        monkeypatch.setitem(P.PROFILES, key, dataclasses.replace(P.to_measure(*key), highest_db_sacd=3.1, snr_db=130.0,
                                                                 max_state=1e15))


@pytest.fixture
def native(monkeypatch):
    monkeypatch.setenv("TIMBRESCOPE_NATIVE_DIR", run_native_dir())
    from dac import native as NA
    NA.reset()
    need_native("the compiled modulator loop")
    yield
    NA.reset()


def _stream(rate, n=4096):
    bits = _bits(n)
    spec = M.spec("sine", rate, bits=1, fmt="dsd", level=-3.0, seed=1)
    return M.DsdStream(spec=spec, profile="quiet", rate=rate, bits=bits, lead=0, tail=0, period=0, lines=(), counts={},
                       figures={}, digest=M.digest(spec, bits))


@pytest.mark.parametrize("rate", DSD1024)
def test_dsd1024_is_never_dop_words(more_rates, tmp_path, rate):
    st = _stream(rate)
    for make in (render.dop_feed, base.signal_feed):
        with pytest.raises(OpenRefused, match="DSD1024 can't be sent over DoP"):
            make(st)
    for name, write in (("a.dsf", write_dsf), ("a.dff", write_dsdiff)):
        write(tmp_path / name, st.bits, rate)
        with pytest.raises(OpenRefused, match="DSD1024 can't be sent over DoP"):
            DP.file_frames(tmp_path / name)
    dac = presets.DSD512_DAC[1]()
    words = dop.pack(st.bits)
    with pytest.raises(OpenRefused, match="DSD1024 can't be sent over DoP"):
        dac.play(rate=rate // 16, bits=24, frames=lambda a, n: words[a:a + n], lines=[], start_s=0.0, carrier="dop")
    assert dac.truth["play"] is None


def test_dop_is_made_and_taken_at_the_carrier_rates_of_the_programs_dsd_rates_alone(tmp_path):
    for rate in (1411200, 2822400 * 3, DSD512[0]):           # (DSD512 is not in the program's list yet)
        with pytest.raises(ValueError, match="DSD rate"):
            render.dop_feed(_stream(rate))
        write_dsf(tmp_path / "a.dsf", _bits(), rate)
        with pytest.raises(ValueError, match="DSD rate"):
            DP.file_frames(tmp_path / "a.dsf")
        with pytest.raises(ValueError, match="DSD rate"):
            presets.DSD512_DAC[1]().play(rate=rate // 16, bits=24, frames=lambda a, n: np.zeros((n, 2), int), lines=[],
                                         start_s=0.0, carrier="dop")
    assert render.dop_feed(_stream(DSD64)).carrier_rate == 176400 == base.dop_carrier_rate(DSD64)


def test_the_simulated_sink_takes_no_words_made_for_another_carrier(tmp_path):
    sink = presets.demo_sink(tmp_path, guard=False)
    with sink.open(OpenRequest("sim-dsd", DSD64, 1, carrier="dop")) as st:
        other = render.dop_feed(_stream(2 * DSD64))
        bare = render.dop_feed(_stream(2 * DSD64))
        del bare.carrier_rate                                # named by its signal alone
        nameless = render.dop_feed(_stream(2 * DSD64))
        nameless.signal = None                               # and by the rate it says alone
        for feed in (other, bare, nameless):
            with pytest.raises(ValueError, match="352800 Hz on a stream opened at 176400 Hz"):
                st.play(feed)
        assert st.status().playing is False
        st.play(render.dop_feed(_stream(DSD64)))
        assert st.status().playing


def test_the_simulated_dac_remembers_the_words_of_its_plays_not_their_streams(tmp_path):
    sink = presets.demo_sink(tmp_path, guard=False)
    with sink.open(OpenRequest("sim-dsd", DSD64, 1, carrier="dop")) as st:
        sent = _stream(DSD64)
        gone = weakref.ref(sent.bits)
        feed = render.dop_feed(sent)
        words = feed.frames(0, 256)
        st.play(feed)
        assert feed.signal is sent                           # the caller's feed is left as it was
        del sent, feed
        gc.collect()
        assert gone() is None and np.array_equal(st.delivered(0, 256), words)


def _tone_file(path, rate, seconds=0.03):
    """A DSD file of a sine at -3 dB SA-CD whose last word is filled in part."""
    st = render.render(M.spec("sine", rate, bits=1, fmt="dsd", profile="quiet", level=-3.0, seed=3), seconds=seconds)
    bits = st.bits[st.lead:len(st.bits) - st.tail - 8]
    (write_dsf if path.suffix == ".dsf" else write_dsdiff)(path, bits, rate)
    return bits


def _volts(play):
    dac = presets.DSD512_DAC[1]()
    play(dac)
    return np.stack(dac.render(FS_CAPTURE, 0.0, int(0.05 * FS_CAPTURE)), axis=1), dac


@pytest.mark.parametrize("rate", TODAY + DSD512)
def test_a_files_own_bits_give_the_output_its_dop_words_give(native, more_rates, tmp_path, rate):
    """From the moment the DoP receiver has locked (32 frames, and as far as the output's filter reaches) to the end."""
    path = tmp_path / ("a.dsf" if rate % 44100 == 0 else "a.dff")
    _tone_file(path, rate)
    by_dop, a = _volts(lambda d: DP.play_through(d, path, 0.001))
    held, r = DP._dsd_file(path, "dsf" if path.suffix == ".dsf" else "dsdiff")
    by_bits, b = _volts(lambda d: DP.play_bits(d, held, r, 0.001))
    assert r == rate and a.truth["play"]["carrier"] == "dop" and b.truth["play"]["carrier"] == "dsd-file"
    assert a.truth["play"]["end_frames"] == b.truth["play"]["end_frames"]
    k = int(0.006 * FS_CAPTURE)
    noise = b.full_scale_v * np.sqrt(2.0)
    assert np.max(np.abs(by_dop[k:] - by_bits[k:])) < SAME_TO * noise
    assert np.std(by_bits[k:int(0.03 * FS_CAPTURE)]) == pytest.approx(b.full_scale_v * 10 ** ((-6.0 - 3.0) / 20), rel=0.02)
    assert a.truth["behaviours"]["dop"]["dsd_rate"] == rate == b.truth["behaviours"]["dsd_bits"]["dsd_rate"]
    assert "dop" not in b.truth["behaviours"] and b.truth["behaviours"]["dsd_bits"]["decoded"]


@pytest.mark.parametrize("rate, name", ((DSD1024[0], "a.dsf"), (DSD1024[1], "a.dff")))
def test_the_demo_plays_a_dsd1024_file_a_stretch_at_a_time(native, more_rates, tmp_path, monkeypatch, rate, name):
    bits = _tone_file(tmp_path / name, rate)
    asked = []
    real = dop.FileBits.read
    monkeypatch.setattr(dop.FileBits, "read", lambda self, a=0, n=None: asked.append(n) or real(self, a, n))
    monkeypatch.setattr(dop, "pack", lambda *a, **k: pytest.fail("DoP words were made"))
    v, dac = _volts(lambda d: DP.play_through(d, tmp_path / name, 0.001))
    assert dac.truth["play"]["rate"] == rate // 16 and dac.truth["play"]["carrier"] == "dsd-file"
    assert None not in asked and max(asked) <= 16 * ((1 << 18) + 4096)
    k = slice(int(0.006 * FS_CAPTURE), int(0.03 * FS_CAPTURE))
    assert np.std(v[k, 0]) == pytest.approx(dac.full_scale_v * 10 ** ((-6.0 - 3.0) / 20), rel=0.02)
    assert np.max(np.abs(v[int(0.045 * FS_CAPTURE):])) < 1e-4        # silent after its end
    # the bits as the file has them, then the silence pattern on the file's byte grid
    get = DP._bits_then_silence(DP._dsd_file(tmp_path / name, "dsf" if name.endswith("dsf") else "dsdiff")[0])
    n = len(bits)
    assert np.array_equal(get(n - 40, 100), np.vstack([bits[-40:], dop.silence_bits(n % 8 + 60)[n % 8:]]))
    assert np.array_equal(get(n + 3, 10), dop.silence_bits(32)[(n + 3) % 8:][:10])


def test_a_dac_that_takes_no_dsd_is_silent_on_a_files_bits_and_two_plays_are_remembered(more_rates, tmp_path):
    write_dsf(tmp_path / "a.dsf", _bits(1 << 16), DSD1024[0])
    dac = presets.DEMO_DACS[0][1]()
    dac.noise_v = 0.0
    for i in range(4):
        DP.play_through(dac, tmp_path / "a.dsf", 0.01 * i)
    assert not np.any(np.stack(dac.render(FS_CAPTURE, 0.0, 9600)))
    assert "silent" in dac.truth["behaviours"]["dsd_bits"]["words"]
    assert len(dac._segments) == 2 and dac.truth["play"]["start_s"] == 0.03


def test_a_dsd_files_bits_are_read_a_stretch_at_a_time_as_the_file_holds_them(tmp_path):
    b = _bits(100003)
    write_dsf(tmp_path / "a.dsf", b, DSD64)
    write_dsdiff(tmp_path / "a.dff", b[:100000], DSD64)
    for held, whole in ((open_dsf(tmp_path / "a.dsf")[0], b), (open_dsdiff(tmp_path / "a.dff")[0], b[:100000])):
        assert held.shape == whole.shape
        for a, n in ((0, 0), (0, 7), (5, 3), (5, 4), (8, 16), (99990, 10), (len(whole), 0), (0, len(whole))):
            assert np.array_equal(held.read(a, n), whole[a:a + n]) and held.read(a, n).dtype == np.uint8
        assert np.array_equal(held.read(9), whole[9:])
        for a, n in ((-1, 2), (0, len(whole) + 1), (4, -1)):
            with pytest.raises(ValueError):
                held.read(a, n)
