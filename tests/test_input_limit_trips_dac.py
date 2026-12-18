"""No block past the analyzer's inputs' limit is lost with a DAC (0.41.0): the 384 kHz check's part with a DAC says a
trip in its own acquisition, before the way back to the rate it began at (which at the same rate changes nothing and
said nothing), and a DAC run whose feed can't be put back after a trip says it all the same: the alert, the log line,
the hookup withdrawn, and nothing plays until it is confirmed anew.

Demo mode only: the simulated analyzer, unpaced, a simulated DAC on the test-file route played by the simulated player;
nothing reaches the computer's audio devices."""
import pytest

from app import dacsource as DS
from app import engine as E
from app.controller import ApiError, Controller
from tests.test_check384_flow import _dac_ready, _make, _native_dir, _run, _short  # noqa: F401  (fixtures used)

OVER = ((70.0, False), (0.0, False))


def _said(c, where):
    a = c.alerts.get("inputLimit")
    assert a and a["count"] == 1 and a["where"].startswith(where), c.alerts
    assert sum(1 for e in c.log() if e["kind"] == "hookup" and e["text"].startswith("Hookup withdrawn: IN L read 70")) == 1
    assert c.hookup is None and not c.hookup_info()["confirmed"]
    with pytest.raises(ApiError) as e:
        c.run("thd")
    assert e.value.code in ("hookup_not_confirmed", "dac_hookup_not_confirmed")


def test_the_384_check_with_a_dac_says_a_trip_before_its_way_back(tmp_path, monkeypatch):
    c = _make(tmp_path)
    try:
        c.patch_settings({"analyzer": {"rate": 192000}})       # the way back to 192 kHz changes nothing, and said nothing
        _dac_ready(c)
        real = DS.acquire

        def tripping(ctx, meas):
            if meas == DS.CHECK384:
                ctx.qa._inputs_read(OVER)
                raise E.MeasureError("IN L read 70 V peak, more than the 40 V peak this app lets the analyzer's inputs take.")
            return real(ctx, meas)
        monkeypatch.setattr(DS, "acquire", tripping)
        j = _run(c, "dac")
        assert j["state"] == "failed", j
        _said(c, "The 384 kHz check")
    finally:
        c.shutdown()


def test_a_dac_run_whose_feed_can_t_be_put_back_after_a_trip_says_it(tmp_path, monkeypatch):
    c = _make(tmp_path)
    try:
        _dac_ready(c)
        real_ctx = Controller._dac_ctx

        def failing_done(self, *a, **kw):
            done = real_ctx(self, *a, **kw)

            def broken():
                done()
                raise RuntimeError("the DAC's feed couldn't be put back")
            return broken
        monkeypatch.setattr(Controller, "_dac_ctx", failing_done)

        def tripping(ctx):
            ctx.qa._inputs_read(OVER)
            raise E.MeasureError("IN L read 70 V peak, more than the 40 V peak this app lets the analyzer's inputs take.")
        monkeypatch.setitem(E.ACQUIRE, "noise", tripping)
        j = c.wait_job(c.run("noise", show=False)["id"], 120)
        assert j["state"] == "failed", j
        _said(c, "Noise & hum")
    finally:
        c.shutdown()
