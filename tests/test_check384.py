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


def test_a_stray_line_is_found_with_its_frequency_and_judged_by_its_level():
    fs = 384000
    x = _noise(fs, 1.37, -110.0)
    hz, dbv = CK.largest_line(x, fs)
    assert dbv - 0 < CK.LINE_LIMIT_DB                                # noise alone on the 0 dBV range: under the limit
    t = np.arange(len(x)) / fs
    y = x + 10 ** (-95 / 20) * math.sqrt(2) * np.sin(2 * math.pi * 63210.0 * t)
    hz, dbv = CK.largest_line(y, fs)
    assert hz == pytest.approx(63210.0, abs=20.0) and dbv == pytest.approx(-95.0, abs=0.5)
    rows = CK.quiet_rows({}, {"L": (hz, dbv, 0), "R": (hz, dbv - 20, 18)}, {"lost": 0, "seconds": 20.0}, {})
    line = {r["id"]: r for r in rows}
    assert line["line|L"]["verdict"] == "fail" and line["line|L"]["value"] == pytest.approx(-95.0, abs=0.5)
    assert line["line|R"]["verdict"] == "pass" and line["line|R"]["value"] == pytest.approx(-133.0, abs=0.5)  # re +18 dBV
    # under 20 kHz is not looked at: the audio band's lines are the characterisation's (its power-line figure)
    z = x + 10 ** (-60 / 20) * math.sqrt(2) * np.sin(2 * math.pi * 1000.0 * t)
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


def _part(passed=True, firmware=60, made="2026-12-16T10:00:00Z", key="quiet"):
    """A part kept whole: every figure this version reads for it, each passed (or the first failed)."""
    rows = [_row(id=k, verdict="pass") for k in CK.expected_ids(key)]
    if not passed:
        rows[0]["verdict"] = "fail"
    return {"made": made, "firmware": firmware, "passed": passed, "rows": rows, "notes": []}


def test_availability_follows_what_is_kept_for_this_unit_and_firmware():
    st = CK.state(None, connected=False, firmware=None)
    assert not st["available"] and st["case"] == "noAnalyzer" and st["words"] == "No analyzer connected"
    st = CK.state(None, connected=True, firmware=60)
    assert not st["available"] and st["case"] == "notChecked" and st["words"] == "Not checked on this analyzer"
    st = CK.state({"quiet": _part()}, connected=True, firmware=60)
    assert not st["available"] and st["case"] == "partMissing" and "Part 2 of 2 (with a DAC)" in st["words"]
    st = CK.state({"quiet": _part(), "dac": _part(passed=False, made="2026-12-14T09:00:00Z", key="dac")}, connected=True, firmware=60)
    assert not st["available"] and st["case"] == "failed" and st["words"] == "Its 384 kHz check failed on 14 Dec 2026"
    st = CK.state({"quiet": _part(firmware=59), "dac": _part(key="dac")}, connected=True, firmware=60)
    assert not st["available"] and st["case"] == "otherFirmware" and st["words"] == "Checked with other firmware"
    st = CK.state({"quiet": _part(), "dac": _part(key="dac")}, connected=True, firmware=CK.FIRMWARE_UNREAD)
    assert not st["available"] and st["case"] == "otherFirmware"
    st = CK.state({"quiet": _part(), "dac": _part(key="dac")}, connected=True, firmware=60)
    assert st["available"] and st["case"] == "passed" and st["checkedAt"] == "2026-12-16T10:00:00Z"
    # a part whose rows don't all pass is not passed, whatever its flag says (kept by hand, or by a fault)
    bad = _part()
    bad["rows"].append(_row(verdict="not read"))
    assert not CK.state({"quiet": bad, "dac": _part(key="dac")}, connected=True, firmware=60)["available"]
    # whole only: a part with one passing row, a row missing, a figure not finite: failed, never available
    one = dict(_part(), rows=[_row(id="blocks")])
    short = _part(key="dac")
    short["rows"] = short["rows"][1:]
    nan = _part()
    nan["rows"][0]["value"] = float("nan")
    for p in (one, short, nan):
        k = "dac" if p is short else "quiet"
        st = CK.state({k: p, ("quiet" if k == "dac" else "dac"): _part(key="quiet" if k == "dac" else "dac")},
                      connected=True, firmware=60)
        assert not st["available"] and st["case"] == "failed"
    # a member of the wrong shape: not made, never an error
    for odd in ("x", [], {"rows": "x", "made": "2026-12-16"}, {"rows": [1, 2], "made": "2026-12-16"}, {"rows": []}):
        st = CK.state({"quiet": odd, "dac": _part(key="dac")}, connected=True, firmware=60)
        assert not st["available"] and st["parts"]["quiet"] == "none"
    assert CK.state("garbage", connected=True, firmware=60)["case"] == "notChecked"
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
            "THDN_TOL_DB", "STREAM_S", "CHANNEL_APART_DB"} <= set(names)
    assert CK.RATE_TOL_PPM == 1000.0 and CK.HZ_TOL_PPM == 100.0 and CK.LINE_LIMIT_DB == -100.0
    for t in CK.TOLERANCES:
        assert t["from"] and isinstance(t["value"], (int, float)) and abs(t["value"]) == abs(getattr(CK, t["name"]))


def test_what_was_not_measured_is_said_in_plain_words():
    assert len(CK.NOT_MEASURED) == 4
    text = " ".join(CK.NOT_MEASURED)
    assert "86" in text and "173 kHz" in text and "above 192 kHz" in text and "polarity" in text


def test_a_part_saved_by_an_earlier_version_is_shown_and_exported_with_todays_not_measured_words():
    # (0.47.0 reworded one line; a part keeps the list it was saved with, which nothing reads: the view and the CSV
    # give the program's own list)
    old = "The level calibration at 384 kHz beyond the check's own two tones."
    rec = CK.record([], 60)
    rec["notMeasured"] = [old if "level calibration" in x else x for x in rec["notMeasured"]]
    v = CK.view({"quiet": rec}, CK.state({"quiet": rec}, connected=True, firmware=60), 60)
    assert v["notMeasured"] == list(CK.NOT_MEASURED) and old not in v["notMeasured"]
    assert "The level calibration at 384 kHz, beyond the two tones of part 2 (with a DAC)." in v["notMeasured"]
    text = CK.csv_text(v)
    assert old not in text and "beyond the two tones of part 2 (with a DAC)" in text


def test_thd_n_leaves_out_the_slow_wander_round_the_tone_as_the_dac_tests_do():
    fs, n = 192000, 1 << 19
    t = np.arange(n) / fs
    a = math.sqrt(2) * 0.5
    clean = a * np.sin(2 * math.pi * 997.0 * t) + _noise(fs, n / fs, -126.0)[:n]
    # a slow wander of gain and phase between two free clocks (docs/bench-log.md: parts in a million over half a second)
    wander = a * (1 + 7e-6 * np.sin(2 * math.pi * 1.3 * t)) * np.sin(2 * math.pi * 997.0 * t + 3e-5 * np.sin(2 * math.pi * 2.1 * t)) \
        + _noise(fs, n / fs, -126.0, seed=2)[:n]
    c, w = CK.tone_figures(clean, fs, 997.0), CK.tone_figures(wander, fs, 997.0)
    assert abs(c["thdnDb"] - w["thdnDb"]) < 0.5, (c, w)


def test_a_tone_is_found_hundreds_of_ppm_away_and_the_work_is_bounded():
    fs = 192000
    n = 5 * fs
    t = np.arange(n) / fs
    got = CK.tone_figures(0.1 * math.sqrt(2) * np.sin(2 * math.pi * 19100.0 * (1 + 210e-6) * t), fs, 19100.0, level_only=True)
    assert got["levelDbv"] == pytest.approx(-20.0, abs=0.01) and got["hz"] == pytest.approx(19100.0 * (1 + 210e-6), rel=1e-7)
    assert CK.tone_figures(_noise(fs, 1.0, -120.0), fs, 997.0)["levelDbv"] is None or True     # (noise: no crash)
    import time as _t
    t0 = _t.monotonic()
    long = 0.5 * np.sin(2 * math.pi * 997.0 * np.arange(20 * 384000) / 384000)     # 20 s at 384 kHz
    assert CK.tone_figures(long, 384000, 997.0)["levelDbv"] is not None and _t.monotonic() - t0 < 30


def test_each_lost_block_is_counted_once_up_to_the_last_block_wanted(monkeypatch):
    """A block the reader dropped shows as a gap in the blocks' count and in the session's dropped count: counted once;
    stalls of the output after the last block wanted are not counted; anything but a late block goes up."""
    from types import SimpleNamespace
    from qa403.errors import TransferError, Unplugged
    monkeypatch.setattr(CK, "STREAM_S", 4 * CK.STREAM_BLOCK / 384000)          # four blocks wanted

    class Live:
        def __init__(self, seq, after=None):
            self.seq, self.after = list(seq), after
            self.stats = SimpleNamespace(dropped=0, underruns=0)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            self.stats.underruns += 5                                          # stalls as the stream stopped: not counted
            self.stats.dropped += 7

        def next_block(self, timeout=None):
            if not self.seq:
                raise self.after
            i = self.seq.pop(0)
            if i == "drop":
                self.stats.dropped += 1
                i = self.seq.pop(0)
            return SimpleNamespace(index=i, segment=1, frame_start=i * CK.STREAM_BLOCK, left=np.zeros(CK.STREAM_BLOCK), at=0.0)

    def ctx(live):
        return SimpleNamespace(qa=SimpleNamespace(sample_rate=384000, live=lambda **kw: live), should_stop=None,
                               block_clock=lambda b: (b.frame_start + len(b.left)) / 384000.0)
    blocks, rate = CK._stream(ctx(Live([0, 1, "drop", 3, 4])))
    assert blocks["lost"] == 1 and blocks["gaps"] == 1 and blocks["stalls"] == 0
    blocks, _ = CK._stream(ctx(Live([0, 1], after=TransferError("no block"))))
    assert blocks["late"] == 2 and blocks["lost"] == 2
    with pytest.raises(Unplugged):
        CK._stream(ctx(Live([0], after=Unplugged("gone"))))


def test_the_stream_s_own_error_a_first_block_late_and_an_overload_are_told_apart(monkeypatch):
    from types import SimpleNamespace
    from qa403.errors import TransferError
    monkeypatch.setattr(CK, "STREAM_S", 3 * CK.STREAM_BLOCK / 384000)

    class Live:
        def __init__(self, seq, error=None, over=()):
            self.seq, self.error, self.over = list(seq), None, set(over)
            self._err = error
            self.stats = SimpleNamespace(dropped=0, underruns=0)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def next_block(self, timeout=None):
            if not self.seq:
                self.error = self._err
                raise TransferError("no live block within 5 s")
            i = self.seq.pop(0)
            return SimpleNamespace(index=i, segment=1, frame_start=i * CK.STREAM_BLOCK, left=np.zeros(CK.STREAM_BLOCK),
                                   at=0.0, overloaded=i in self.over)

    def ctx(live):
        return SimpleNamespace(qa=SimpleNamespace(sample_rate=384000, live=lambda **kw: live), should_stop=None,
                               block_clock=lambda b: (b.frame_start + len(b.left)) / 384000.0)
    with pytest.raises(OSError):                                    # the stream's own error: not a late block
        CK._stream(ctx(Live([0, 1], error=OSError("USB transfer failed"))))
    blocks, _ = CK._stream(ctx(Live([2, 3, 4])))                     # two dropped before the first block read
    assert blocks["gaps"] == 2 and blocks["lost"] == 2
    with pytest.raises(ValueError, match="overloaded"):
        CK._stream(ctx(Live([0, 1, 2], over={1})))
