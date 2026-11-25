"""A reading from a DSD test file lies wholly within the stream's signal proper [design 4.3]: a further record that
would run into the fade-out (or past the file's end) is asked for again (FILE_ENDED_WORDS), one that ends where the
signal proper ends is taken, and a record of the same play past that end is not taken.

The listener (app.dacsource._FileListener) is driven with a stand-in analyzer that records silence and a header read
placed by hand: where each record lies in the file is then known exactly, from the header's fit. The files are
written by dac.sink.files.write_set as a run writes them, as DSF and as DSDIFF."""
from types import SimpleNamespace

import numpy as np
import pytest

import dac.native as N
from app import dacsource as DS
from dac import model as M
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

    def __init__(self):
        self.input_range = 0

    def set_input_range(self, r):
        self.input_range = int(r)

    def record(self, n):
        z = np.zeros(int(n))
        return SimpleNamespace(left=z, right=z, overloaded=False, input_range=self.input_range, since_change_s=None,
                               adc_peak_fraction=0.0)


def _setup(tmp_path, fmt, monkeypatch, past_steady_s):
    """A listener whose further record of the reading starts so that it ends past_steady_s after the stream's signal
    proper ends (0: exactly there)."""
    spec = M.spec("sine", DSD64, bits=1, fmt="dsd", freq=1000.0, level=-6.0, seed=2)
    cache = tmp_path / "cache"
    man = FS.write_set(tmp_path / fmt, [("dsd:t", spec, SECONDS, "one")], fmt, cache_dir=cache)
    e = man.files[0]
    stream = FS.dsd_stream(spec, SECONDS, "one", cache_dir=cache)
    proper = stream.bits.shape[0] - stream.lead - stream.tail
    assert e.signal_frames > proper                 # the file's signal holds the fade-in and the tail besides
    plan = Plan("dsd:t", spec, seconds=SECONDS, ranges="one")
    n_read = record_frames(SECONDS, stream, FS_CAPTURE)
    periods, read_s = reading_periods(SECONDS, stream)
    qa = _Analyzer()
    fl = DS._FileListener(SimpleNamespace(qa=qa, check=lambda: None), None, 50.0, tmp_path / fmt)
    fl._listen = lambda seq, before: 0.1
    fl._range_for = lambda *a, **k: 0
    span = DS._chunks((H.header_seconds() + DS.READ_LEAD_S) * FS_CAPTURE + n_read)
    # the further record starts at capture frame `span`: placed there so it ends past_steady_s after the signal proper
    start_file = e.signal_at + proper - n_read * DSD64 / FS_CAPTURE + past_steady_s * DSD64
    fit = M.ClockFit.of(FS_CAPTURE, DSD64, a0=start_file / DSD64 - span / FS_CAPTURE)
    hr = SimpleNamespace(start=0, fit=fit, number=e.number, pilot_end=None, words="", named_by="header",
                         capture_frame=lambda f: 1e12,       # the span never holds the reading: a further record
                         to_json=lambda: {"number": e.number})
    monkeypatch.setattr(H, "read_header", lambda *a, **k: hr)
    return fl, plan, e, stream, n_read, periods, read_s


@pytest.mark.parametrize("fmt", ["dsf", "dsdiff"])
def test_a_further_record_into_the_fade_out_is_asked_for_again(tmp_path, monkeypatch, fmt):
    fl, plan, e, stream, n_read, periods, read_s = _setup(tmp_path, fmt, monkeypatch, 0.01)
    with pytest.raises(DS._Again) as a:
        fl._take(plan, e, stream, [], None, n_read, periods, read_s)
    assert a.value.why == DS.FILE_ENDED_WORDS.format(number=e.number)


@pytest.mark.parametrize("fmt", ["dsf", "dsdiff"])
def test_a_further_record_ending_where_the_signal_proper_ends_is_taken(tmp_path, monkeypatch, fmt):
    # half a DSD sample before the end: where the signal proper ends, to within the arithmetic's rounding
    fl, plan, e, stream, n_read, periods, read_s = _setup(tmp_path, fmt, monkeypatch, -0.5 / DSD64)
    cap, k, notes, _ = fl._take(plan, e, stream, [], None, n_read, periods, read_s)
    assert len(cap.left) == n_read
    # a record of the same play after it would run past the signal proper's end: not taken
    assert fl._more(plan, stream, 0, [], n_read, periods, read_s, ()) is None
