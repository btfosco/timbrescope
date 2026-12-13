"""A run is told the DAC's full scale from the last device check (its L2 raised by L1, each channel's own where the
check gave one), so a full-level tone sent on a USB frame rate is timed by itself and not set aside for the pilots
[design 8.3, 8.5]; and the kept run, analysed again (app.dacanalyse), times each part with the full scale the run gave
it, so a record is timed the same way both times.

The point is the THD-against-frequency sweep's 8 kHz step at -1 dBFS, played alone, with a -60 dBV line at 8000 Hz on
the analyzer's clock (a USB frame rate [design 8.3]) in every record. The demo slow-filter DAC (2 V RMS at full scale,
47.1 ppm slow) plays the 8000.4 Hz tone within a few hundredths of a hertz of 8000 Hz; a 3 s reading resolves 8000 Hz
from the line as sent (a bin of about 0.3 Hz), so the fit holds the peak there against the level sent. Without a device
check, and with no earlier part to read the full scale from, it is still taken again between pilots, in the run and in
the analysis. Simulated analyzer and DAC only."""
import math

import numpy as np
import pytest

import dac.native as N
from app import dacanalyse as DA
from app import dacsource as DS
from dac.sim.presets import DEMO_DACS

from tests.test_dac_app_acquire import SLOW, _analyzer, _ctx, _settings, _silent_outputs

POINT = "f:8000:-1"
READ_S = 3.0
LEVELS = {"l1Dbfs": 0.0, "l2V": 2.0, "l2VByChannel": {"L": 2.0, "R": 2.0}}


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


def _with_usb_line(qa, dbv=-60.0, hz=8000.0):
    """Every record the analyzer gives carries a line at `hz` on its own clock."""
    rec = qa.record

    def record(n, *a, **k):
        got = rec(n, *a, **k)
        fs = float(qa.sample_rate)
        t = np.arange(len(got.left))
        line = 10 ** (dbv / 20.0) * math.sqrt(2.0) * np.cos(2 * np.pi * hz * t / fs + 0.7)
        got.left = np.asarray(got.left, float) + line
        got.right = np.asarray(got.right, float) + line
        return got
    qa.record = record


def _run(tmp_path, monkeypatch, levels, route="Audio device"):
    plans = DS.plans
    monkeypatch.setattr(DS, "plans", lambda m, s, **kw: [p for p in plans(m, s, **kw) if p.name == POINT])
    fake, qa = _analyzer()
    _with_usb_line(qa)
    if route == "Test files":
        s = _settings(source="Test files", acquisitionS=READ_S)
        dac = next(make for dev, make in DEMO_DACS if dev.id == SLOW)()
        folder = tmp_path / "files"
        player = DS.demo_player(folder, dac, qa=qa)
        ctx = _ctx(qa, s, tmp_path, pause=lambda words, details: player(details["number"]))
        ctx.dac_files_dir = folder
    else:
        s = _settings(source="Audio device", device=SLOW, acquisitionS=READ_S)
        ctx = _ctx(qa, s, tmp_path)
    if levels is not None:
        ctx.dac_levels = dict(levels)
    raw = DS.acquire(ctx, "tvf")
    _silent_outputs(fake)
    return raw, s


def _again(raw, s, monkeypatch):
    """The part as the analysis of the kept run times it."""
    seen = {}
    real = DA._analysed

    def spy(*a, **k):
        got = real(*a, **k)
        if got is not None:
            seen[got[0].name] = got[0]
        return got
    monkeypatch.setattr(DA, "_analysed", spy)
    DA.clear_cache()
    DA.analyse(raw, s)
    return seen[POINT]


def _entry(raw):
    return next(e for e in raw.meta["parts"] if e["name"] == POINT)


@pytest.mark.parametrize("levels", [LEVELS, {"l1Dbfs": -1.0, "l2V": 2.0 * 10 ** (-1 / 20)}],
                         ids=["per-channel", "one-figure"])
def test_after_a_device_check_the_8_khz_point_is_timed_by_its_own_tone_in_the_run_and_again(
        tmp_path, monkeypatch, levels):
    raw, s = _run(tmp_path, monkeypatch, levels)
    meta = _entry(raw)["meta"]
    assert "retakenWithPilots" not in meta and "pilotFit" not in meta, meta
    part = _again(raw, s, monkeypatch)
    a = part.capture.meta["analysis"]
    assert a["fit"] == "own", a
    assert "USB frame rate" in a.get("note", ""), a
    assert part.grid is not None


def test_on_the_test_file_route_too(tmp_path, monkeypatch):
    raw, s = _run(tmp_path, monkeypatch, LEVELS, route="Test files")
    meta = _entry(raw)["meta"]
    assert "pilotFit" not in meta, meta
    part = _again(raw, s, monkeypatch)
    a = part.capture.meta["analysis"]
    assert a["fit"] == "own" and "USB frame rate" in a.get("note", ""), a


def test_with_no_device_check_it_is_still_timed_by_the_pilots_in_the_run_and_again(tmp_path, monkeypatch):
    raw, s = _run(tmp_path, monkeypatch, None)
    meta = _entry(raw)["meta"]
    assert "retakenWithPilots" in meta, meta
    part = _again(raw, s, monkeypatch)
    assert part.capture.meta["analysis"]["fit"] == "pilots", part.capture.meta["analysis"]
