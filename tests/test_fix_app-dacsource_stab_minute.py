"""The gain stability's readings a minute apart [AES17 6.2.5; design errata E9] on the direct route (app.dacsource):
each reading timed and scheduled at its capture's first frame, on the stream's frames, so that set to read every
60 s no two readings are more than a minute apart, the first two included."""
import json

import pytest

import dac.native as N
from app import dacanalyse as DA
from app import dacsource as DS
from app import engine as E
from app import settings as ST
from qa403.analyzer import QA403
from qa403.fake import FakeAnalyzer


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


def _run(tmp_path, duration, every, read_s=0.3):
    s = ST.defaults()
    d = dict(s.get("dac") or {})
    d.update(source="Audio device", device="sim-sharp-filter", acquisitionS=read_s, rate=48000, bits=24, capture=48000,
             format="PCM")
    s["dac"] = d
    s["noise"]["mains"] = 50
    s["trend"].update(duration=duration, every=every)
    fake = FakeAnalyzer(realtime=False, seed=5)
    qa = QA403(fake, sample_rate=48000, settle_s=0.02, relock_s=0.0)
    qa.connect()
    ctx = E.Ctx(qa=qa, settings=s)
    ctx.dac_state_dir = tmp_path / "state"
    raw = DS.acquire(ctx, "trend")
    return s, raw, [r for r in raw.meta["parts"] if r["name"].startswith("stab:")]


def test_readings_set_a_minute_apart_are_never_more_than_a_minute_apart(tmp_path):
    s, raw, rows = _run(tmp_path, 180.0, 60.0)
    assert len(rows) == 4
    at = [r["meta"]["atS"] for r in rows]
    gaps = [b - a for a, b in zip(at, at[1:])]
    assert at[0] == 0.0
    assert max(gaps) <= 60.0, gaps
    # not much less either: each reading close to its minute
    assert min(gaps) > 59.0, gaps
    # each time is the capture's first frame on the stream's count, the same point in every reading
    starts = [r["meta"]["playedFrom"] for r in rows]
    for k in range(1, len(rows)):
        assert at[k] == pytest.approx((starts[k] - starts[0]) / 48000.0, abs=1e-9)
    res = DA.analyse(raw, s)
    text = json.dumps(res["dac"]["results"])
    assert "more than a minute" not in text


def test_a_spacing_shorter_than_the_capture_still_reads_in_order_and_on_the_streams_count(tmp_path):
    """Readings asked closer than a capture lasts: they follow one another as fast as they can be made."""
    _, _, rows = _run(tmp_path, 1.2, 0.6)
    at = [r["meta"]["atS"] for r in rows]
    starts = [r["meta"]["playedFrom"] for r in rows]
    assert at[0] == 0.0 and all(b > a for a, b in zip(at, at[1:]))
    assert at[-1] == pytest.approx((starts[-1] - starts[0]) / 48000.0, abs=1e-9)
