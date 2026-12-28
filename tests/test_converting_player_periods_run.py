"""The bench's case of issue 7 end to end: all the files of a DAC check through the simulated converting player, with a few
milliseconds of noise put into one channel of one recording. The check goes on, says what it found, and a later measurement is
not refused; with Player conversion "None" it fails as before. The quick cases are in test_converting_player_periods.py."""
import copy
import time

import numpy as np
import pytest

from app import present
from app.controller import Controller
from dac import names as NM
from test_converting_player import (CONVERTS, NONE, _analysed, _capture, _checked, _confirm, _native_dir,  # noqa: F401  (fixtures)
                                    _paths, ctl)

RECORD = "ladder:-1"


class _Every:
    """Every file of the DAC check."""
    def __contains__(self, name):
        return True


@pytest.fixture(scope="module")
def played(tmp_path_factory):
    return _capture(tmp_path_factory.mktemp("bench"), only=_Every())


def _with_noise(raw, name=RECORD, ch="R", at=1.2, long=0.008, times=3.8):
    """The run's raw with noise `times` the recording's own, for `long` seconds in one channel of one recording. The recording's
    own noise: what is left of 0.1 s of it beside its tone (12.3 ppm fast, as the simulated DAC's clock is) and ten harmonics."""
    out = copy.copy(raw)
    out.arrays = dict(raw.arrays)
    x = np.array(raw.arrays[f"{name}:{ch}"], dtype=np.float64)
    a, n = int(at * raw.fs), int(0.1 * raw.fs)
    t = np.arange(n) / raw.fs * (1 + 12.3e-6)
    A = np.stack([f(2 * np.pi * 997.0 * k * t) for k in range(1, 11) for f in (np.cos, np.sin)] + [np.ones(n)], axis=1)
    y = x[a:a + n]
    own = float(np.std(np.diff(y - A @ np.linalg.lstsq(A, y, rcond=None)[0]))) / 2 ** 0.5       # (the player's own tones left out)
    m = int(long * raw.fs)
    x[a:a + m] += np.random.default_rng(4).normal(0.0, times * own, m)
    out.arrays[f"{name}:{ch}"] = x
    return out


@pytest.fixture(scope="module")
def read(played):
    raw, s = played
    noisy = _with_noise(raw)
    return {conversion: _analysed(noisy, s, conversion) for conversion in (NONE, CONVERTS)}


def test_the_bench_s_run_fails_with_none_and_goes_on_with_the_conversion_stated(played, read):
    assert len(played[0].meta["plans"]) == 30
    was, now = (_paths(read[c][0])["continuity"] for c in (NONE, CONVERTS))
    assert was["word"] == "failed" and f"{RECORD}: a period departs from the periods beside it" in was["detail"]
    assert was["figures"]["parts"][RECORD]["blocks"] == "confirmed" and "slipS" not in was["figures"]["parts"][RECORD]["periods"]["R"]
    info = now["figures"]["parts"][RECORD]
    r = info["periods"]["R"]
    assert now["word"] == "cannot tell" and now["figures"]["smallDepartures"] == [RECORD], now["detail"]
    assert info["flags"] == [] and info["doubts"][0].startswith("Successive periods differ by up to ") and "(R)" in info["doubts"][0]
    assert 10.0 < r["worstTimes"] < 13.0 and r["judged"] == "cannot tell" and r["slipS"] < 100e-9 and r["lastingShift"]["shifted"] is False
    assert "1 has a small difference between periods" in now["detail"]
    assert Controller._dac_failed_paths(read[CONVERTS][0]) == [] and "continuity" in Controller._dac_failed_paths(read[NONE][0])
    assert not [c for c in read[CONVERTS][0]["checks"] if c["level"] == "bad"]


def test_the_page_says_it_in_its_row_and_its_whole_finding_on_demand(read):
    res, s = read[CONVERTS]
    p = present.present("dac", {"results": res, "runId": "001", "created": "2026-12-27T12:00:00", "settings": s})
    row = next(r for r in p["summary"]["rows"] if r["name"] == "Stream continuity")
    assert row["labelWord"] == "inconclusive", row
    k = next(k for k in p["checks"] if k["family"] == "continuity" and (k.get("evidence") or {}).get("shown"))
    sh = k["evidence"]["shown"]
    n = next(i for i, x in enumerate(sh["rows"]) if x[5].startswith("a small difference between periods (R)"))
    assert "−1 dBFS" in sh["rows"][n][0] and sh["more"][n].startswith("Successive periods differ by up to "), sh["rows"][n]


def test_a_later_measurement_goes_ahead(ctl, read):
    ctl.patch_settings({"dac": {"conversion": CONVERTS}})
    _confirm(ctl)
    _checked(ctl, read[CONVERTS][0])
    assert ctl._dac_not_checked("noise", ctl.settings) is None
    j = ctl.run("noise")
    end = time.monotonic() + 120
    while ctl.job_info(j["id"])["state"] not in ("done", "failed", "cancelled") and time.monotonic() < end:
        time.sleep(0.05)
    assert ctl.job_info(j["id"])["state"] == "done", ctl.job_info(j["id"])


@pytest.mark.parametrize("lost", (1, 221))
def test_frames_lost_from_the_same_recording_still_fail(played, lost):
    """Frames of 44.1 kHz taken out of the recording on both channels at 1.2 s: 221 are 5 ms."""
    raw, s = played
    out = copy.copy(raw)
    out.arrays = dict(raw.arrays)
    for ch in "LR":
        x = np.asarray(raw.arrays[f"{RECORD}:{ch}"], dtype=np.float64)
        k = np.arange(len(x), dtype=float)
        gone = np.where(k >= 1.2 * raw.fs, lost * raw.fs / 44100.0, 0.0)
        # (the recording read later by what is gone: band-limited, by its spectrum; whole samples first, the rest by phase)
        f = np.fft.rfftfreq(len(x))
        moved = np.fft.irfft(np.fft.rfft(x) * np.exp(2j * np.pi * f * gone[-1]), len(x))
        out.arrays[f"{RECORD}:{ch}"] = np.where(gone > 0, moved, x)
    got = _paths(_analysed(out, s, CONVERTS)[0])["continuity"]
    assert got["word"] == "failed" and f"{RECORD}: " in got["detail"], got["detail"]
    assert NM.short_finding(got["figures"]["parts"][RECORD]["flags"][0])
