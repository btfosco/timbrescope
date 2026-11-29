"""Every record a DSD test file's part is read from lies within the stream's signal proper [design 4.3]: the retake one
range up after an overload, the reading one range up and the first range again are further records of the same play,
and one that would run past the end is not measured. Where a further record ends is placed by the header's fit, its
clock ratio included, not by the nominal rate.

The listener (app.dacsource._FileListener) is driven with a stand-in analyzer that records silence (overloading on the
ranges named) and a header read placed by hand, so where each record lies in the file is known from the header's fit;
dac.run.analyse_part is replaced by one that keeps what it is given."""
from types import SimpleNamespace

import numpy as np
import pytest

import dac.native as N
from app import dacsource as DS
from dac import model as M
from dac import run as RUN
from dac.files import header as H
from dac.run import Plan, reading_periods, record_frames
from dac.sink import files as FS

DSD64 = 2822400
FS_CAPTURE = 48000
SECONDS = 0.2


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


class _Analyzer:
    sample_rate = FS_CAPTURE

    def __init__(self, overload_on=()):
        self.input_range = 0
        self.overload_on = set(overload_on)

    def set_input_range(self, r):
        self.input_range = int(r)

    def record(self, n):
        z = np.zeros(int(n))
        return SimpleNamespace(left=z, right=z, overloaded=self.input_range in self.overload_on,
                               input_range=self.input_range, since_change_s=None, adc_peak_fraction=0.0)


def _setup(tmp_path, monkeypatch, ranges, end_readings, overload_on=(), ppm=0.0, end_dsd=0.0, nominal=False):
    """A listener whose first further record of the reading ends end_readings readings (plus end_dsd DSD samples)
    after the stream's signal proper ends (negative: before it), on a header fit with the DAC's clock ppm fast; with
    nominal, it ends there by the nominal rate, not by the DAC's clock."""
    spec = M.spec("sine", DSD64, bits=1, fmt="dsd", freq=1000.0, level=-6.0, seed=2)
    cache = tmp_path / "cache"
    man = FS.write_set(tmp_path / "dsf", [("dsd:t", spec, SECONDS, ranges)], "dsf", cache_dir=cache)
    e = man.files[0]
    stream = FS.dsd_stream(spec, SECONDS, ranges, cache_dir=cache)
    # the signal proper: the stream without its lead (silence pattern, fade-in) and its tail (fade-out, pattern)
    proper = stream.bits.shape[0] - stream.lead - stream.tail
    plan = Plan("dsd:t", spec, seconds=SECONDS, ranges=ranges)
    n_read = record_frames(SECONDS, stream, FS_CAPTURE)
    qa = _Analyzer(overload_on)
    asked = []
    ctx = SimpleNamespace(qa=qa, check=lambda: None, pause=lambda words, info: asked.append(words))
    fl = DS._FileListener(ctx, None, 50.0, tmp_path / "dsf")
    fl._listen = lambda seq, before: 0.1
    fl._range_for = lambda *a, **k: 0
    span = DS._chunks((H.header_seconds() + DS.READ_LEAD_S) * FS_CAPTURE + n_read)
    a1 = 1.0 + ppm * 1e-6
    reading = n_read / FS_CAPTURE * a1 * DSD64          # file frames one reading spans, at the DAC's clock
    placed = n_read / FS_CAPTURE * DSD64 if nominal else reading
    start_file = e.signal_at + proper - placed + end_readings * placed + end_dsd
    fit = M.ClockFit.of(FS_CAPTURE, DSD64, ppm=ppm, a0=start_file / DSD64 - a1 * span / FS_CAPTURE)
    hr = SimpleNamespace(start=0, fit=fit, number=e.number, pilot_end=None, words="", named_by="header",
                         capture_frame=lambda f: 1e12,       # the span never holds the reading: a further record
                         to_json=lambda: {"number": e.number})
    monkeypatch.setattr(H, "read_header", lambda *a, **k: hr)
    given = {}

    def analyse(name, sent, capture, **kw):
        given.update(capture=capture, **kw)
        return "part"
    monkeypatch.setattr(RUN, "analyse_part", analyse)

    def end_of(cap):
        """Where a record ends in the file, frames from the signal's first, by the header's fit."""
        return cap.meta["playedFrom"] + reading

    return SimpleNamespace(fl=fl, plan=plan, e=e, stream=stream, proper=proper, n_read=n_read, given=given,
                           asked=asked, end_of=end_of)


def test_an_overload_retake_past_the_end_is_not_the_reading(tmp_path, monkeypatch):
    # the reading ends half a reading before the signal proper's end and overloads; its retake one range up would end
    # half a reading after it
    s = _setup(tmp_path, monkeypatch, "one", -0.5, overload_on={0})
    part, _ = s.fl.part(s.plan, s.e, s.stream)
    cap = s.given["capture"]
    assert not cap.overloaded
    assert s.end_of(cap) <= s.proper
    # the file is asked for again, and the reading taken on the range up from that play
    assert len(s.asked) == 2
    # said by its track and in plain words (the file is the playback's own): why it is asked again
    # heard, and overloaded: said as that, never as not heard
    assert s.asked[1].startswith(f"Track {s.e.number}, ") and ", was heard, but it overloaded the 0 dBV range, and the part would end before its reading one range up could be taken whole" in s.asked[1]
    assert "was not heard" not in s.asked[1]
    assert cap.input_range == 6
    assert DS.OVERLOAD_REPLAY_WORDS.format(rng="0 dBV", up="+6 dBV") in cap.meta["notes"]


def test_the_range_up_and_the_first_again_past_the_end_are_not_measured(tmp_path, monkeypatch):
    # the reading ends one and a half readings before the end: the range up fits, the first range again would not
    s = _setup(tmp_path, monkeypatch, "two", -1.5)
    s.fl.part(s.plan, s.e, s.stream)
    up, again = s.given.get("up"), s.given.get("again")
    assert up is not None and s.end_of(up) <= s.proper
    assert again is None
    assert any(n.startswith("The first range read again") for n in s.given["capture"].meta["notes"])


def test_the_range_up_past_the_end_is_not_measured(tmp_path, monkeypatch):
    s = _setup(tmp_path, monkeypatch, "two", -0.5)
    s.fl.part(s.plan, s.e, s.stream)
    assert s.given.get("up") is None and s.given.get("again") is None
    assert any(n.startswith("The reading one range up") for n in s.given["capture"].meta["notes"])


def test_where_a_record_ends_follows_the_dacs_clock(tmp_path, monkeypatch):
    # by the nominal rate the reading ends ten DSD samples before the signal proper's end; with the DAC's clock 200 ppm
    # fast it ends about a hundred samples after it
    s = _setup(tmp_path, monkeypatch, "one", 0.0, ppm=200.0, end_dsd=-10.0, nominal=True)
    periods, read_s = reading_periods(SECONDS, s.stream)
    assert s.n_read / FS_CAPTURE * DSD64 * 200e-6 > 100
    with pytest.raises(DS._Again) as a:
        s.fl._take(s.plan, s.e, s.stream, [], None, s.n_read, periods, read_s)
    assert a.value.why == DS.FILE_ENDED_WORDS.format(number=s.e.number)


def test_a_track_asked_for_again_says_why_and_the_dc_it_plays_before_the_play(tmp_path, monkeypatch):
    # what to know first, as the window has it above the steps: why it is asked again, then the DC level, then the play
    s = _setup(tmp_path, monkeypatch, "one", -0.5, overload_on={0})
    s.fl.dc = {s.plan.name: "It plays a DC offset of a tenth of full scale."}
    s.fl.part(s.plan, s.e, s.stream)
    first, again = s.asked[0], s.asked[1]
    assert first.index("It plays a DC offset") < first.index(f"Play track {s.e.number}")
    assert again.index("was heard, but") < again.index("It plays a DC offset") < again.index("Stop the player")
