"""384 kHz capture's check, the parts that need no analyzer: its readings of a record, its verdicts, how it is kept
and how availability follows from what is kept (the owner, 15 December 2026: offered once the analyzer's own check has
passed, greyed out when it was never run or failed)."""
import math

import numpy as np
import pytest

from app import check384 as CK
from app.store import Store


def _noise(fs, secs, dbv, seed=1):
    rng = np.random.default_rng(seed)
    n = int(fs * secs)
    return rng.normal(0.0, 10 ** (dbv / 20) * math.sqrt((fs / 2) / 19980.0), n)


def test_the_noise_of_a_band_is_read_the_same_at_either_rate():
    for fs in (192000, 384000):
        x = _noise(fs, 1.37, -110.0)
        assert CK.band_dbv(x, fs, 20.0, 20000.0) == pytest.approx(-110.0, abs=0.2)
        assert CK.band_dbv(x, fs, 20.0, 80000.0) == pytest.approx(-110.0 + 10 * math.log10(79980 / 19980), abs=0.2)


def test_a_stray_line_is_found_with_its_frequency_and_noise_alone_stays_under_the_limit():
    fs = 384000
    x = _noise(fs, 1.37, -110.0)
    hz, db = CK.largest_line(x, fs)
    assert db < CK.LINE_LIMIT_DB                                    # noise alone: no line over the limit
    t = np.arange(len(x)) / fs
    y = x + 10 ** (-115 / 20) * math.sqrt(2) * np.sin(2 * math.pi * 63210.0 * t)
    hz, db = CK.largest_line(y, fs)
    assert hz == pytest.approx(63210.0, abs=20.0) and db > CK.LINE_LIMIT_DB
    # under 20 kHz is not looked at: the audio band's lines are the characterisation's (its power-line figure)
    z = x + 10 ** (-100 / 20) * math.sqrt(2) * np.sin(2 * math.pi * 1000.0 * t)
    assert CK.largest_line(z, fs)[1] < CK.LINE_LIMIT_DB


def test_a_tone_is_read_for_level_frequency_and_thd_n_alike_at_both_rates():
    got = {}
    for fs in (192000, 384000):
        n = 1 << (18 if fs == 192000 else 19)
        t = np.arange(n) / fs
        a = 10 ** (-6.0 / 20) * math.sqrt(2)
        x = a * np.sin(2 * math.pi * 997.0 * t) + a * 10 ** (-80 / 20) * np.sin(2 * math.pi * 2991.0 * t) + _noise(fs, n / fs, -120.0)[:n]
        got[fs] = CK.tone_figures(x, fs, 997.0)
        assert got[fs]["levelDbv"] == pytest.approx(-6.0, abs=0.01)
        assert got[fs]["hz"] == pytest.approx(997.0, abs=0.001)
        assert got[fs]["thdnDb"] == pytest.approx(-80.0, abs=1.0)
    assert abs(got[192000]["levelDbv"] - got[384000]["levelDbv"]) < 0.01
    # a rate that isn't what it says moves the frequency read
    n = 1 << 19
    t = np.arange(n) / (384000 * (1 + 500e-6))
    off = CK.tone_figures(math.sqrt(2) * 0.5 * np.sin(2 * math.pi * 997.0 * t), 384000, 997.0)
    assert (off["hz"] / 997.0 - 1) * 1e6 == pytest.approx(-500.0, rel=0.02)


def test_the_true_rate_comes_from_when_the_blocks_arrived():
    frames = np.arange(1, 200) * 32768
    on_time = frames / 384000.0 + 0.002 * np.abs(np.sin(frames))    # late now and then, never early
    r = CK.true_rate(list(on_time), list(frames), 384000)
    assert abs(r["ppm"]) < 5
    slow = frames / (384000.0 * (1 - 300e-6))
    assert CK.true_rate(list(slow), list(frames), 384000)["ppm"] == pytest.approx(-300.0, abs=1.0)
    assert CK.true_rate([0.1], [32768], 384000)["ppm"] is None        # too few blocks: can't be told


def _row(**kw):
    r = {"id": "x", "figure": "f", "where": "", "input": "", "at384": None, "at192": None, "value": 0.0, "unit": "dB",
         "limit": "±1 dB", "verdict": "pass"}
    r.update(kw)
    return r


def _part(passed=True, firmware=60, made="2026-12-16T10:00:00Z"):
    return {"made": made, "firmware": firmware, "passed": passed, "rows": [_row(verdict="pass" if passed else "fail")],
            "notes": []}


def test_availability_follows_what_is_kept_for_this_unit_and_firmware():
    st = CK.state(None, connected=False, firmware=None)
    assert not st["available"] and st["case"] == "noAnalyzer" and st["words"] == "No analyzer connected"
    st = CK.state(None, connected=True, firmware=60)
    assert not st["available"] and st["case"] == "notChecked" and st["words"] == "Not checked on this analyzer"
    st = CK.state({"quiet": _part()}, connected=True, firmware=60)
    assert not st["available"] and st["case"] == "partMissing" and "With a DAC" in st["words"]
    st = CK.state({"quiet": _part(), "dac": _part(passed=False, made="2026-12-14T09:00:00Z")}, connected=True, firmware=60)
    assert not st["available"] and st["case"] == "failed" and st["words"] == "Its 384 kHz check failed on 14 Dec 2026"
    st = CK.state({"quiet": _part(firmware=59), "dac": _part()}, connected=True, firmware=60)
    assert not st["available"] and st["case"] == "otherFirmware" and st["words"] == "Checked with other firmware"
    st = CK.state({"quiet": _part(), "dac": _part()}, connected=True, firmware=CK.FIRMWARE_UNREAD)
    assert not st["available"] and st["case"] == "otherFirmware"
    st = CK.state({"quiet": _part(), "dac": _part()}, connected=True, firmware=60)
    assert st["available"] and st["case"] == "passed" and st["checkedAt"] == "2026-12-16T10:00:00Z"
    # a part whose rows don't all pass is not passed, whatever its flag says (kept by hand, or by a fault)
    bad = _part()
    bad["rows"].append(_row(verdict="not read"))
    assert not CK.state({"quiet": bad, "dac": _part()}, connected=True, firmware=60)["available"]
    # every case's words fit the control: twelve words at most
    for words in [CK.state(p, connected=c, firmware=60)["words"] for p, c in
                  ((None, False), (None, True), ({"quiet": _part()}, True), ({"dac": _part()}, True))]:
        assert len(words.split()) <= 12


def test_the_check_is_kept_per_unit_beside_the_characterisation(tmp_path):
    store = Store(tmp_path / "p", config_dir=tmp_path / "c")
    CK.keep(store, "SER1", "quiet", _part())
    CK.keep(store, "SER1", "dac", _part(passed=False))
    assert set(CK.kept(store, "SER1")) == {"quiet", "dac"} and CK.kept(store, "SER1")["dac"]["passed"] is False
    assert CK.kept(store, "SER2") is None                     # another unit: nothing
    # kept under the characterisation's own key, so that nothing reads it as a unit's baselines
    allb = store.baselines()
    assert set(allb) == {"dacCharacterisations"} and "check384" in allb["dacCharacterisations"]["SER1"]
    with pytest.raises(ValueError):
        CK.keep(store, "", "quiet", _part())                   # a unit whose serial can't be read keeps nothing
    with pytest.raises(ValueError):
        CK.keep(store, "SER1", "other", _part())


def test_every_tolerance_names_where_it_comes_from():
    names = [t["name"] for t in CK.TOLERANCES]
    assert {"NOISE_TOL_DB", "LINE_LIMIT_DB", "LOST_BLOCKS_MOST", "RATE_TOL_PPM", "LEVEL_TOL_DB", "HZ_TOL_PPM",
            "THDN_TOL_DB", "STREAM_S"} <= set(names)
    for t in CK.TOLERANCES:
        assert t["from"] and isinstance(t["value"], (int, float)) and t["value"] == getattr(CK, t["name"])


def test_what_was_not_measured_is_said_in_plain_words():
    assert len(CK.NOT_MEASURED) == 3
    text = " ".join(CK.NOT_MEASURED)
    assert "86" in text and "173 kHz" in text and "above 192 kHz" in text
