"""A request says what its rate is: the signal's own rate and its kind, PCM or DSD, from how it travels, never from how
large the number is. The two ranges meet from DSD512 on: DSD1024 by DoP would run at 2.8224 or 3.072 MHz, the bit rates
of DSD64 [DoP 1.1 §2, §3]. The rates above DSD256 are put in the list of rates here alone."""
import types

import numpy as np
import pytest

from dac import model as M
from dac import run as RUN
from dac import thresholds as T
from dac.clock import resample as RS
from dac.errors import NotBuilt, OpenRefused
from dac.files import dop
from dac.files import header as H
from dac.sim import presets
from dac.sink import base
from dac.sink import files as FS
from dac.sink.base import Device, OpenRequest, Readback, array_feed

TODAY = (2822400, 3072000, 5644800, 6144000, 11289600, 12288000)
MORE = (22579200, 24576000, 45158400, 49152000)
DSD1024 = MORE[2:]


@pytest.fixture
def more_rates(monkeypatch):
    monkeypatch.setattr(T, "DSD_RATES", TODAY + MORE)


def _stream(rate, n=4096, profile="quiet"):
    rng = np.random.default_rng(3)
    bits = (rng.random((n, 2)) < 0.5).astype(np.uint8)
    spec = M.spec("sine", rate, bits=1, fmt="dsd", level=-3.0, seed=1)
    return M.DsdStream(spec=spec, profile=profile, rate=rate, bits=bits, lead=0, tail=0, period=0,
                       lines=(), counts={}, figures={}, digest=M.digest(spec, bits))


def test_the_kind_of_a_requests_rate_is_said_by_how_it_travels(more_rates):
    for rate in TODAY + MORE[:2]:
        r = OpenRequest("d", rate, 1, carrier="dop")
        assert (r.kind, r.rate, r.device_rate, r.samples_per_frame, r.width_needed) == ("dsd", rate, rate // 16, 16, 24)
    for rate in TODAY + MORE:
        r = OpenRequest("d", rate, 1, carrier="dsd-file")
        assert (r.kind, r.device_rate, r.samples_per_frame, r.width_needed) == ("dsd", rate, 1, 1)
    # the same numbers as PCM are PCM: a carrier played as plain words, whatever DSD rate has that number
    for rate in (44100, 768000, 1411200, 2822400, 3072000):
        r = OpenRequest("d", rate, 24)
        assert (r.kind, r.device_rate, r.samples_per_frame, r.width_needed) == ("pcm", rate, 1, 24)
    with pytest.raises(NotBuilt):
        OpenRequest("d", 2822400, 1, carrier="dsd-native")


def test_a_carrier_rate_comes_in_through_a_function_that_says_so(more_rates):
    for rate in TODAY + MORE:
        assert dop.dsd_rate_of_carrier(dop.carrier_rate(rate)) == rate
    assert OpenRequest("d", dop.dsd_rate_of_carrier(176400), 1, carrier="dop").rate == 2822400
    # DSD512's carrier rates are nobody's bit rate, and DSD1024's are DSD64's: neither is taken for the signal's rate
    for wrong in (176400, 192000, 1411200, 1536000, 48000):
        with pytest.raises(ValueError, match="DSD rate"):
            OpenRequest("d", wrong, 1, carrier="dop")
    with pytest.raises(ValueError):
        dop.dsd_rate_of_carrier(0)


@pytest.mark.parametrize("rate", TODAY + MORE[:2])
def test_a_device_at_another_rate_is_told_the_signals_own_rate(more_rates, rate):
    dev = Device(id="d", name="D", transport="usb", channels=2, rates=(rate // 16,), formats=("int24",), volume=False, mute=False, dop=True)
    req = OpenRequest("d", rate, 1, carrier="dop")
    rb = dict(physical="int24", integer=True, width=24, sole_use=True, transport="usb")
    assert base.conditions(dev, req, Readback(rate=rate // 16, **rb)) == []
    (code, words), = base.conditions(dev, req, Readback(rate=44100, **rb))
    assert code == "rate" and f"not {rate // 16} Hz, the DoP carrier rate of {rate} Hz DSD" in words


@pytest.mark.parametrize("rate", DSD1024)
def test_dsd1024_over_dop_is_refused_with_its_cause(more_rates, rate):
    with pytest.raises(OpenRefused) as e:
        OpenRequest("d", rate, 1, carrier="dop")
    mhz = {45158400: "2.8224 MHz", 49152000: "3.072 MHz"}[rate]
    assert e.value.code == "not_offered"
    assert "DSD1024" in e.value.words and mhz in e.value.words and "1.536 MHz" in e.value.words
    assert "DSD512 or lower" in e.value.words and "File playback" in e.value.words


def test_a_rate_outside_the_list_is_no_dsd_rate_as_before():
    for rate in MORE:
        with pytest.raises(ValueError, match="DSD rate"):
            OpenRequest("d", rate, 1, carrier="dop")


@pytest.mark.parametrize("rate", DSD1024)
def test_a_run_at_dsd1024_on_an_audio_device_is_refused_before_anything_opens(more_rates, tmp_path, rate):
    from app import dacsource as DS
    from app import settings as ST
    s = ST.defaults()
    s["dac"].update(source="Audio device", device="sim-dsd", format="DSD", dsdRate=rate)
    sink = presets.demo_sink(tmp_path, guard=False)
    found = sink.state("sim-dsd")
    ctx = types.SimpleNamespace(settings=s, qa=None, sink=sink)
    with pytest.raises(DS.Refusal) as e:
        DS.sink_for(ctx)
    assert e.value.code == "dac_format_not_offered" and "DSD1024" in e.value.words and "DoP" in e.value.words
    assert sink.state("sim-dsd") == found
    # and so on a stream the controller lent
    lent = types.SimpleNamespace(play=None, status=None, device=sink.device("sim-dsd"), sink=sink)
    with pytest.raises(DS.Refusal) as e:
        DS.sink_for(types.SimpleNamespace(settings=s, qa=None, sink=lent))
    assert e.value.code == "dac_format_not_offered" and "DSD1024" in e.value.words


def test_no_device_takes_a_files_bits(tmp_path):
    sink = presets.demo_sink(tmp_path, guard=False)
    found = sink.state("sim-dsd")
    with pytest.raises(ValueError, match="test file"):
        sink.open(OpenRequest("sim-dsd", 2822400, 1, carrier="dsd-file"))
    assert sink.state("sim-dsd") == found


@pytest.mark.parametrize("rate", (2822400, 49152000))
@pytest.mark.parametrize("fmt", ("dsf", "dsdiff"))
def test_a_dsd_file_is_written_without_a_dop_word(more_rates, monkeypatch, tmp_path, rate, fmt):
    """At every rate, DSD1024 among them, which DoP doesn't carry here: the file holds the stream's own bits."""
    from app import dacsource as DS
    from dac.files import dsdiff, dsf
    st = _stream(rate)
    monkeypatch.setattr(dop, "pack", lambda *a, **k: pytest.fail("DoP words were made for a file"))
    monkeypatch.setattr(H, "header_dsd", lambda number, r, profile="quiet", seed=1: np.ones((64, 2), np.uint8))
    monkeypatch.setattr(FS, "dsd_stream", lambda *a, **k: st)
    plan = RUN.Plan("t", st.spec, seconds=1e-5, ranges="one")
    FS.write_set(tmp_path / "a", [plan], fmt)
    DS._write_files(tmp_path / "b", {"format": "DSD", "dsdFile": "DSDIFF" if fmt == "dsdiff" else "DSF"}, [plan], None)
    got = [next((tmp_path / k).glob("0001-t.*")).read_bytes() for k in "ab"]
    assert got[0] == got[1]
    bits, r = (dsdiff.read_dsdiff if fmt == "dsdiff" else dsf.read_dsf)(next((tmp_path / "a").glob("0001-t.*")))[:2]
    assert int(r) == rate and np.array_equal(np.asarray(bits)[64:64 + 4096], st.bits)
    if rate in TODAY:                        # a DoP feed is taken as before
        monkeypatch.undo()
        monkeypatch.setattr(H, "header_dsd", lambda number, r, profile="quiet", seed=1: np.ones((64, 2), np.uint8))
        from dac.dsd.render import dop_feed
        with FS.FileSink(tmp_path / "c", fmt=fmt).open(OpenRequest(FS.DEVICE_ID, rate, 1, carrier="dop")) as s:
            s.play(dop_feed(st), seconds=1e-5, name="t", ranges="one")
        assert next((tmp_path / "c").glob("0001-t.*")).read_bytes() == got[0]


def test_the_grid_goes_by_the_kind_of_the_rate_it_is_given():
    assert RS.grid_rate(2822400, 192000, kind="dsd") == 220500 and RS.grid_rate(49152000, 384000, kind="dsd") == 384000
    assert RS.grid_rate(1411200, 192000, kind="pcm") == 1411200 and RS.grid_rate(2822400, 192000, kind="pcm") == 2822400
    with pytest.raises(ValueError):
        RS.grid_rate(48000, 192000, kind="dop")


def test_what_a_rate_is_is_always_said():
    """An old call with a DSD rate and nothing said would get a PCM grid of megahertz."""
    with pytest.raises(TypeError, match="kind"):
        RS.grid_rate(2822400, 192000)
    with pytest.raises(TypeError, match="kind"):
        RS.to_grid(None, None, 0, 2822400)
    with pytest.raises(TypeError, match="kind"):
        RUN._grid(None, None, 0, 2822400, None, {})
    sent = _stream(5644800)
    assert RUN.record_frames(0.1, sent, 192000) < 0.2 * 192000 + 2048 * 2


def test_the_runner_counts_the_frames_its_stream_carries():
    st = _stream(2822400)
    for req, n in ((None, 16), (OpenRequest("d", 2822400, 1, carrier="dop"), 16)):
        r = RUN.Runner(types.SimpleNamespace(sample_rate=48000), types.SimpleNamespace(req=req) if req else object())
        assert r._samples_a_frame(st) == n
    sig = types.SimpleNamespace(spec=M.spec("sine", 176400))
    assert r._samples_a_frame(sig) == 1


def test_a_dop_feed_is_never_taken_for_a_files_and_the_other_way_round(tmp_path):
    st = _stream(2822400)
    feed = FS.BitsFeed(st)
    assert (feed.carrier, feed.bits, feed.channels, feed.length) == ("dsd-file", 1, 2, 4096)
    assert np.array_equal(feed.frames(16, 32), st.bits[16:48])
    with FS.FileSink(tmp_path).open(OpenRequest(FS.DEVICE_ID, 2822400, 1, carrier="dop")) as s:
        with pytest.raises(ValueError, match="opened for"):
            s.play(feed)
        with pytest.raises(ValueError, match="opened for"):
            s.play(array_feed(np.zeros((8, 2), np.int32), 24))


def test_the_simulated_receiver_reads_as_far_beyond_a_fetch_in_time_at_every_carrier():
    """What it decodes beyond each side of a fetch covers its low-pass, whose reach is a time: up to DSD256's carriers
    256 words, above them more, so a play cut into fetches is the play in one."""
    from dac.sim import dac as SD
    for rate in (176400, 192000, 352800, 384000, 705600, 768000):
        assert SD._dop_pad(rate) == SD.DOP_PAD_WORDS == 256
    assert [SD._dop_pad(r) for r in (1411200, 1536000, 2822400, 3072000)] == [512, 512, 1024, 1024]
    assert all(SD._dop_pad(r) / r >= 256 / 768000 for r in (1411200, 1536000, 2822400, 3072000))
