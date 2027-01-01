"""The dac settings group and the new measurements' groups [design 12.2], the 384 kHz refusal for a DAC's capture
[design 12.8], the CCIR-RMS name for the ARM curve [design Decision 13; AES17 5.2.7], the AES17-2020 second-order
notch [design Decision 8; AES17 5.2.8], and their help topics [design 12.7].

Where the expected figures come from: the fields and their defaults are the design's settings [design 12.2] with the
starting values of [design 15.2]; the AES17 fields name their clauses beside them; white noise through CCIR-RMS
+1.67 dB over unweighted, and the dithered 16-bit dynamic ranges [design Appendix B]; what a second-order notch of
Q takes from a line at r times its centre, |1 - r^2| / sqrt((1 - r^2)^2 + (r / Q)^2), worked here (-0.209 dB at
2 f0 and Q 3; -0.876 dB at Q 1.41, the 0.87 dB of [design 10.1, the 5.2.8 row]); the temperature 23 +/- 5 C
[AES17 4.1]; the window costs and recommended windows [design F4/F5 2, 3]."""
import json
import math
from pathlib import Path

import numpy as np
import pytest

from app import engine as E
from app import settings as ST
from dac import thresholds as T
from dac.checkvalues import B
from qa403 import measure as M
from qa403 import signals

ROOT = Path(__file__).resolve().parents[1]
HELP = json.loads((ROOT / "app" / "ui" / "help.json").read_text(encoding="utf-8"))["topics"]

# [design 12.2]'s dac group as the program fixes it: key -> (type, kind, default, choices or (lo, hi), topic)
DAC = {
    "source": ("enum", "run", "Analyzer outputs", ("Analyzer outputs", "Audio device", "Test files"), "dac_source"),
    "device": ("text", "run", "", None, "dac_device"),
    "player": ("enum", "run", "This computer", ("This computer", "I play them"), "dac_player"),   # [design 4.3]
    "conversion": ("enum", "run", "None", ("None", "Resampled or converted"), "dac_conversion"),   # what the person's player does
    "format": ("enum", "run", "PCM", ("PCM", "DSD"), "dac_format"),
    "rate": ("enum", "run", 48000, (44100, 48000, 88200, 96000, 176400, 192000, 352800, 384000, 705600, 768000), "dac_rate"),
    "bits": ("enum", "run", 24, (16, 24), "dac_bits"),
    "inputBits": ("number", "run", 0, (0, 32), "dac_input_bits"),          # [AES17 3.7, 5.1.3]; 8 to 32 the program's
    "dsdRate": ("enum", "run", 2822400, (2822400, 3072000, 5644800, 6144000, 11289600, 12288000, 22579200, 24576000, 45158400, 49152000), "dac_dsd_rate"),
    "transport": ("enum", "run", "DoP", ("DoP",), "dac_transport"),
    "dsdFile": ("enum", "run", "DSF", ("DSF", "DSDIFF"), "dac_dsd_file"),   # [design 4.3, 5.5]
    "dither": ("enum", "run", "Triangular", ("Triangular", "Off"), "dac_dither"),
    "zero": ("enum", "run", "Both", ("Dither alone (AES17)", "All-zero codes", "Both"), "dac_zero"),
    "profile": ("enum", "run", "Quiet", ("Quiet", "High level"), "dac_profile"),
    "modDither": ("enum", "run", "As profiled", ("As profiled", "Off"), "dac_profile"),
    "seed": ("number", "run", 1, (0, 2147483647), "dac_seed"),
    "level": ("number", "run", -1.0, (-140, 0), "dac_level"),
    # (0.50.0) the three tones the Intermodulation set's Three-tone plays
    "threeTones": ("enum", "run", "9, 10.05 and 20 kHz", ("9, 10.05 and 20 kHz", "8.6, 9.725 and 19.313 kHz"), "dac_three_tones"),
    "bandEdge": ("number", "analysis", 20000.0, (10000, 96000), "dac_band_edge"),
    "capture": ("enum", "run", 192000, (192000, 384000), "dac_capture"),
    "acquisitionS": ("number", "run", 1.4, (0.25, 60), "dac_read"),
    "settleS": ("number", "run", 2.0, (0, 30), "dac_settle"),
    "checks": ("enum", "run", "All", ("All", "Rate, level and continuity"), "dac_checks"),
    "fullScaleV": ("number", "label", 0.0, (0, 100), "dac_full_scale"),
    "output": ("enum", "label", "Unbalanced", ("Unbalanced", "Balanced"), "dac_output"),
    "control": ("enum", "label", "No volume control", ("No volume control", "Fixed (line) mode", "At maximum"), "dac_control"),
    "emphasis": ("enum", "label", "Not stated", ("Not stated", "No emphasis control", "Off, as the maker recommends", "On, as the maker recommends",
                                                 "Off (supplementary)", "On (supplementary)"), "dac_emphasis"),          # [AES17 4.4]
    "shows": ("text", "label", "", None, "dac_shows"),
    # (0.25.0: the filter, mode and firmware the DAC shows, in three fields beside the one of earlier versions)
    "shownFilter": ("text", "label", "", None, "dac_shows"),
    "shownMode": ("text", "label", "", None, "dac_shows"),
    "shownFirmware": ("text", "label", "", None, "dac_shows"),
    "shownRate": ("text", "label", "", None, "dac_answers"),
    "shownFormat": ("enum", "label", "Not asked", ("Not asked", "PCM", "DSD"), "dac_answers"),
    "volume": ("text", "label", "", None, "dac_answers"),
    "supply": ("text", "label", "", None, "dac_power"),
    "mainsV": ("number", "label", 0.0, (0, 300), "dac_power"),
    "computer": ("enum", "label", "Not stated", ("Earthed", "Mains, no earth pin", "On battery", "Not stated"), "dac_power"),
    "warmupMin": ("number", "label", 0.0, (0, 240), "dac_warmup"),   # 0.39.0: not entered until a person enters it
    "temperatureC": ("number", "label", 0.0, (0, 60), "dac_temperature"),   # [AES17 4.1]
    "notchQ": ("enum", "analysis", 3.0, (1.2, 1.41, 3.0), "dac_notch"),
    "gateExcessNs": ("number", "analysis", 100.0, (1, 100000), "dac_gate"),
    "gateMarginDb": ("number", "analysis", 10.0, (0, 40), "dac_gate"),
    "formats": ("text", "run", "", None, "dac_formats"),
    "view": ("enum", "view", "Checks", ("Checks", "Levels", "Compression", "Spectrum", "Clock"), "dac_view"),
}
GROUPS = {
    "nmod": {"what": ("enum", "run", "Both", ("Signal modulation (6.4.4)", "Low-level noise modulation (6.4.5)", "Both"), "nmod_what"),
             "view": ("enum", "view", "Signal modulation", ("Signal modulation", "Noise modulation"), "nmod_view")},
    "oob": {"what": ("enum", "run", "Out-of-band noise", ("Out-of-band noise", "Images", "Filter response", "One high tone", "Peaks and headroom",
                                                         "Impulse and step", "Compression against frequency", "All"), "oob_what"),
            "view": ("enum", "view", "Spectrum", ("Spectrum", "Images", "Filter", "Impulse", "Peaks"), "oob_view")},
    "lowlevel": {"what": ("enum", "run", "Low-level tone", ("Low-level tone", "Staircase", "Tone on an offset", "Idle tones", "Truncation", "All"),
                          "lowlevel_what"),
                 # the offsets of [design 10.2 X8] and the low-level tone's frequency [design 10.2 X6, 5.1]: the
                 # program's own defaults
                 "offsetPlan": ("enum", "run", "1/2, 1/4 and 1/8 of full scale", ("1/2, 1/4 and 1/8 of full scale", "One offset"), "lowlevel_offsets"),
                 "offset": ("number", "run", 0.5, (-1.0, 1.0), "lowlevel_offsets"),
                 "toneAt": ("enum", "run", "1 kHz", ("1 kHz", "Near 1 kHz, clear of mains and USB lines"), "lowlevel_tone_at"),
                 "view": ("enum", "view", "Waveform", ("Waveform", "Staircase", "Offsets", "Autocorrelation", "Spectrum"), "lowlevel_view")},
    "jtest": {"bits": ("enum", "run", 24, (24, 16), "jtest_bits"),
              "view": ("enum", "view", "Spectrum", ("Spectrum", "Sidebands", "Skirt"), "jtest_view")},
    "impulse": {"window": ("number", "run", 1.0, (0.001, 15.0), "impulse_window"),
                "levels": ("text", "analysis", "-40, -60, -80, -100", (), "impulse_levels"),
                "sweeps": ("enum", "run", 1, (1, 2, 4, 8, 16), "impulse_sweeps"),
                "direction": ("enum", "run", "Up", ("Up", "Down"), "impulse_direction"),
                "start": ("number", "run", 20.0, (5.0, 200.0), "impulse_start"),
                "level": ("number", "run", -20.0, (-60.0, -1.0), "impulse_level"),
                "length": ("number", "run", 0.0, (0.0, 120.0), "impulse_length"),
                "view": ("enum", "view", "Envelope", ("Envelope", "Envelope, linear time", "Impulse", "Step"), "impulse_view")},
}
# what the measurement tables were before this group came: they are registered later, all together
MEASUREMENTS = ("thd", "fr", "noise", "tvf", "tvl", "xtalk", "zout", "cmrr", "wave", "imd", "maxout", "trend", "pop", "gen", "imp", "wf")


def _check_group(group, fields):
    got = ST.SCHEMA[group]
    assert list(got) == list(fields), group
    for k, (typ, kind, default, values, topic) in fields.items():
        f = got[k]
        assert (f.type, f.kind, f.topic) == (typ, kind, topic), (group, k)
        assert f.default == default and type(f.default) in ((int, float) if typ == "number" else (type(default),)), (group, k, f.default)
        if typ == "enum":
            assert f.choices == values, (group, k)
        elif typ == "number":
            assert (f.lo, f.hi) == values, (group, k)
        assert f.label, (group, k)


def test_every_field_of_7_1_has_its_type_default_choices_and_topic():
    _check_group("dac", DAC)
    for g, fields in GROUPS.items():
        _check_group(g, fields)
    s = ST.defaults()
    assert ST.validate_patch(s, {}) == s                        # the defaults pass their own checks


def test_the_defaults_are_the_dac_package_s_own():
    """Bound to dac.thresholds where it holds them; the three held in modules that need numpy are the same values."""
    from dac import capture, filters
    from dac.signals import tones
    from dac.sink import files
    d = ST.SCHEMA["dac"]
    assert d["acquisitionS"].default == T.ACQUISITION_S_DEFAULT and d["capture"].default == T.CAPTURE_RATE_DEFAULT
    assert d["bandEdge"].default == T.UPPER_BAND_EDGE_HZ and d["notchQ"].default == T.AES17_NOTCH_Q
    assert d["gateExcessNs"].default == pytest.approx(T.GATE_EXCESS_MAX_S * 1e9, abs=1e-9) and d["gateMarginDb"].default == T.GATE_MARGIN_DB
    assert d["dsdRate"].choices == T.DSD_RATES and d["rate"].choices == files.PCM_RATES
    assert d["level"].default == tones.DEFAULT_LEVEL_DBFS
    assert ST.DAC_WARMUP_MIN == capture.WARM_UP_DEFAULT_S / 60.0 and d["warmupMin"].default == 0.0
    assert ST.DAC_READ_SHARE == filters.CAPTURE_USABLE_SHARE
    from dac import run
    assert d["settleS"].default == ST.DAC_SETTLE_S == run.SETTLE_S
    assert d["settleS"].hi == ST.DAC_SETTLE_MOST_S == run.SETTLE_MOST_S and d["settleS"].lo == 0.0
    assert M.AES17_NOTCH_Q == T.AES17_NOTCH_Q


def test_the_measurement_tables_are_unchanged():
    # the DAC-only measurements were registered after this group came: the earlier keys stand, in their order
    assert ST.MEASUREMENTS == MEASUREMENTS + ST.DAC_ONLY
    assert set(ST.TITLES) == set(ST.MEASUREMENTS) and set(ST.SHARED_RUN_KEYS) == set(ST.MEASUREMENTS)
    assert ST.SEQUENCED[:13] == ("thd", "fr", "noise", "tvf", "tvl", "xtalk", "wave", "imd", "maxout", "trend", "pop", "gen", "wf")
    assert ST.DAC_ONLY == ("dac", "nmod", "oob", "lowlevel", "jtest", "impulse") and all(g in ST.SCHEMA for g in ST.DAC_ONLY)
    assert ST.DAC_CAPABLE == ("thd", "noise", "tvf", "tvl", "xtalk", "imd", "trend") and set(ST.DAC_CAPABLE) <= set(ST.MEASUREMENTS)


def test_bad_values_are_refused():
    s = ST.defaults()
    for bad in ({"rate": 32000}, {"rate": "44.1k"}, {"format": "MQA"}, {"bits": 32}, {"dsdRate": 2800000}, {"transport": "Native"},
                {"seed": 1.5}, {"seed": -1}, {"level": 1.0}, {"acquisitionS": 0.1}, {"notchQ": 2.0}, {"source": "Bluetooth"}):
        with pytest.raises(ST.SettingsError) as e:
            ST.validate_patch(s, {"dac": bad})
        assert e.value.group == "dac" and e.value.key == next(iter(bad)), bad
    with pytest.raises(ST.SettingsError) as e:
        ST.validate_patch(s, {"dac": {"seed": 2147483648}})
    assert e.value.message == "at most 2147483647 (the maximum)"            # a whole number in full, never 2.14748e+09
    t = ST.validate_patch(s, {"dac": {"rate": "44100", "format": "dsd", "seed": "7", "notchQ": "1.41"}})
    assert (t["dac"]["rate"], t["dac"]["format"], t["dac"]["seed"], t["dac"]["notchQ"]) == (44100, "DSD", 7.0, 1.41)


def test_384_khz_capture_is_refused_unless_the_analyzer_s_own_check_lets_it_in():
    assert not hasattr(ST, "CAPTURE_384_AVAILABLE")                     # no switch of the program's own any more
    s = ST.defaults()
    with pytest.raises(ST.SettingsError) as e:
        ST.validate_patch(s, {"dac": {"capture": 384000}})
    assert (e.value.group, e.value.key) == ("dac", "capture")
    assert "384 kHz sample rate is greyed out: not checked on this analyzer" in e.value.message and "192 kHz" in e.value.message
    with pytest.raises(ST.SettingsError) as e:                         # the case the controller says, said
        ST.validate_patch(s, {"dac": {"capture": 384000}}, capture_384=False, why_384="Checked with other firmware")
    assert "greyed out: checked with other firmware" in e.value.message
    # the band-edge can go no higher than the capture reads (0.45 of its rate [design 12.8, 2.3])
    with pytest.raises(ST.SettingsError) as e:
        ST.validate_patch(s, {"dac": {"bandEdge": 90000}})
    assert e.value.key == "bandEdge" and "at most 86.4 kHz" in e.value.message
    assert ST.validate_patch(s, {"dac": {"bandEdge": 86400}})["dac"]["bandEdge"] == 86400.0
    # once the analyzer's own check has passed, the controller lets it in
    t = ST.validate_patch(s, {"dac": {"capture": 384000, "bandEdge": 96000}}, capture_384=True)
    assert (t["dac"]["capture"], t["dac"]["bandEdge"]) == (384000, 96000.0)


def test_dac_formats_parses_a_list_and_refuses_what_isn_t_one():
    assert ST.dac_formats("44.1k/16, 48k/24, DSD64") == [{"fmt": "pcm", "rate": 44100, "bits": 16}, {"fmt": "pcm", "rate": 48000, "bits": 24},
                                                         {"fmt": "dsd", "dsdRate": 2822400}]
    assert ST.dac_formats("") == [] and ST.dac_formats("  ") == []
    assert ST.dac_formats("96000/24; 176.4 kHz/24 , DSD128-48k, dsd 3.072 MHz, 48k/24, 48K/24") == [
        {"fmt": "pcm", "rate": 96000, "bits": 24}, {"fmt": "pcm", "rate": 176400, "bits": 24},
        {"fmt": "dsd", "dsdRate": 6144000}, {"fmt": "dsd", "dsdRate": 3072000}, {"fmt": "pcm", "rate": 48000, "bits": 24}]
    assert [f["dsdRate"] for f in ST.dac_formats("DSD64, DSD128, DSD256, DSD256-48k")] == [2822400, 5644800, 11289600, 12288000]
    assert [f["dsdRate"] for f in ST.dac_formats("DSD512, dsd512-48k, DSD1024, DSD1024-48k, DSD 49.152 MHz")] == [
        22579200, 24576000, 45158400, 49152000]
    for bad, says in (("DSD3", "'DSD3' isn't a DSD rate. Use DSD64, DSD128, DSD256, DSD512 or DSD1024. For the 48 kHz family, add -48k (DSD64-48k)."),
                      ("DSD2048", "'DSD2048' isn't a DSD rate"), ("44.1k/16, 48k", "'48k': give its word length too, as 48k/24"),
                      ("32k/16", "'32k/16': 32000 Hz isn't offered"), ("48k/32", "'48k/32': 32 bits isn't offered"),
                      ("MQA", "'MQA' isn't a format")):
        with pytest.raises(ValueError) as e:
            ST.dac_formats(bad)
        assert str(e.value).startswith(says), (bad, str(e.value))
    s = ST.defaults()
    assert ST.validate_patch(s, {"dac": {"formats": "44.1k/16, DSD64"}})["dac"]["formats"] == "44.1k/16, DSD64"
    with pytest.raises(ST.SettingsError) as e:
        ST.validate_patch(s, {"dac": {"formats": "48k/24, DSD3"}})
    assert (e.value.group, e.value.key) == ("dac", "formats") and "'DSD3'" in e.value.message


def test_dac_digital_and_the_setup_private_device():
    s = ST.defaults()
    assert ST.dac_digital(s) is False
    assert ST.dac_digital(ST.validate_patch(s, {"dac": {"source": "Audio device"}})) is True
    assert ST.dac_digital(ST.validate_patch(s, {"dac": {"source": "Test files"}})) is True
    assert ST.dac_digital({k: v for k, v in s.items() if k != "dac"}) is False          # a project from before the group
    assert ST.SETUP_PRIVATE == (("dac", "device"),)


def test_the_schema_route_publishes_the_groups(tmp_path):
    pytest.importorskip("matplotlib")
    from app.client import Client
    from app.controller import Controller
    from app.server import AppServer
    from app.store import Store
    ctl = Controller(Store(tmp_path / "data", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    try:
        sc = Client(api_file=tmp_path / "api.json").schema()
        assert set(sc["measurements"]) == set(MEASUREMENTS) | set(ST.DAC_ONLY)       # registered after this group came
        sc = sc["groups"]
        for g in ("dac",) + tuple(GROUPS):
            assert set(sc[g]) == set(DAC if g == "dac" else GROUPS[g])
        assert sc["dac"]["capture"]["choices"] == [192000, 384000] and sc["dac"]["notchQ"]["default"] == 3.0
        assert sc["thd"]["weight"]["choices"][-1] == "CCIR-RMS" and sc["thd"]["notch"]["choices"][-1] == "AES17-2020, second-order"
    finally:
        ctl.shutdown()
        srv.stop()


def _noise_raw(fs=48000, n=32768, k=4):
    """White noise of an exactly flat spectrum (equal bins, random phases), read through the Rectangle window, so the
    weighted figure is the curve's own mean over the band's bins and nothing of chance."""
    rng = np.random.default_rng(11)
    arr = {}
    for c in "LR":
        blocks = []
        for _ in range(k):
            X = np.exp(2j * np.pi * rng.random(n // 2 + 1))
            X[0] = X[-1] = 0.0
            blocks.append(np.fft.irfft(X, n))
        x = np.array(blocks)
        arr[c] = (x * 1e-3 / x.std()).astype(np.float64)
    meta = {"channels": "LR", "fft": n, "avg": k, "input_range": 0, "output_range": 8, "overloaded": False,
            "block_starts": [i * n for i in range(k)], "ext_db": [0.0, 0.0]}
    return E.Raw("noise", fs, arr, meta)


def test_white_noise_reads_ccir_rms_1_67_db_over_unweighted_the_same_as_arm():
    raw = _noise_raw()
    got = {}
    for w in ("CCIR-RMS", "ARM", "None"):
        s = ST.validate_patch(ST.defaults(), {"noise": {"weight": w, "fft": 32768, "avg": 4, "win": "Rectangle"}})
        got[w] = E.analyse_noise(raw, s)["channels"]["L"]
    assert got["CCIR-RMS"]["rms"] == got["ARM"]["rms"]
    over = got["CCIR-RMS"]["rms"] - got["None"]["rms"]
    assert over == pytest.approx(B["white_weighted_db"]["ccir"], abs=0.01)                       # [design Appendix B]: +1.67 dB
    assert got["None"]["itu468"] - got["CCIR-RMS"]["rms"] == pytest.approx(B["w468_db"][2000], abs=0.002)   # 468 less 5.629 dB
    f = np.linspace(10.0, 40000.0, 4001)
    assert np.array_equal(M.weighting_gain("CCIR-RMS", f), M.weighting_gain("ARM", f))
    assert E.weighting_of({"weight": "CCIR-RMS"}) == E.weighting_of({"weight": "ARM"}) == "ARM"
    with pytest.raises(ValueError, match="CCIR-RMS"):
        M.weighting_gain("CCIR", f)


def _tone_raw(f0, extra, fs=48000, n=32768):
    t = np.arange(n) / fs
    rng = np.random.default_rng(2)
    arr = {}
    for c in "LR":
        x = 0.5 * math.sqrt(2) * np.sin(2 * np.pi * f0 * t + 0.3)
        for f, dbc in extra:
            x = x + 0.5 * math.sqrt(2) * 10 ** (dbc / 20) * np.sin(2 * np.pi * f * t + 1.1)
        arr[c] = (x + rng.normal(0.0, 1e-8, n)).reshape(1, n)
    meta = {"tone": True, "f": f0, "dbv": 20 * math.log10(0.5), "channels": "LR", "fft": n, "avg": 1, "out_wiring": "balanced",
            "in_wiring": "balanced", "exact": False, "drive": None, "load_ohms": 0.0, "ext_db": [0.0, 0.0], "input_range": 6,
            "output_range": 8, "overloaded": False, "block_starts": [0]}
    return E.Raw("thd", fs, arr, meta)


def test_the_aes17_second_order_notch_takes_the_predicted_share_of_a_harmonic():
    """A 1 kHz tone with H2 at -40 dBc: through the second-order notch of Q 3 THD+N reads 10 log10 |H(2 f0)|^2 =
    -0.209 dB lower than through the ±10 Hz notch; a line at 1.5 times the tone loses about 0.65 dB (0.645 dB at
    exactly 1.5 times, by the response worked out in this file's module docstring); THD is untouched."""
    fs, n = 48000, 32768
    f0 = signals.bin_centred(1000.0, fs, n)
    for other in (2 * f0, signals.bin_centred(1500.0, fs, n)):
        raw = _tone_raw(f0, [(other, -40.0)])
        r = {}
        for notch in ("±10 Hz (QA40x)", "AES17-2020, second-order"):
            s = ST.validate_patch(ST.defaults(), {"thd": {"fft": n, "freq": f0, "xtalk": "Off", "notch": notch}})
            r[notch] = E.analyse_thd(raw, s)["channels"]["L"]
        lobe, aes = r["±10 Hz (QA40x)"], r["AES17-2020, second-order"]
        predicted = float(10 * np.log10(M.aes17_notch_gain(np.array([other]), f0, 3.0))[0])
        assert lobe["thdn"] == pytest.approx(-40.0, abs=0.002)
        assert aes["thdn"] - lobe["thdn"] == pytest.approx(predicted, abs=0.003), other
        assert aes["thd"] == lobe["thd"]
    assert float(10 * np.log10(M.aes17_notch_gain(np.array([2000.0]), 1000.0, 3.0))[0]) == pytest.approx(-0.2093, abs=1e-4)
    assert float(10 * np.log10(M.aes17_notch_gain(np.array([2000.0]), 1000.0, 1.41))[0]) == pytest.approx(-0.876, abs=1e-3)   # [design 10.1]'s 0.87 dB [AES17 5.2.8]
    assert E.NOTCH_WIDTHS["AES17-2020, second-order"] == "aes17"


def test_the_notch_s_q_and_shape_are_printed_with_the_reading():
    from dac import filters as F
    fs, n = 48000, 32768
    f0 = signals.bin_centred(1000.0, fs, n)
    x = _tone_raw(f0, [(2 * f0, -40.0)]).arrays["L"][0]
    sp = M.spectrum(x, fs, "hann")
    r = M.analyse_tone_spectrum(sp, f0, notch_width="aes17")
    assert r.notch_q == 3.0 and r.notch_words == "notch Q 3, second-order (AES17-2020), the tone's lobe ±4.39 Hz removed"
    assert r.notch_words.startswith(F.Notch(f0).describe())               # the dac package's words for the same notch
    q141 = M.analyse_tone_spectrum(sp, f0, notch_width="aes17", notch_q=1.41)
    assert q141.notch_q == 1.41 and "Q 1.41" in q141.notch_words and q141.thdn_db < r.thdn_db - 0.6
    plain = M.analyse_tone_spectrum(sp, f0)
    assert plain.notch_q is None and plain.notch_words == "notch ±10 Hz, removed bins"
    # one response, two places: the driver's and the dac package's notches agree
    f = np.linspace(0.0, 96000.0, 2001)
    assert np.allclose(M.aes17_notch_gain(f, 997.0), F.notch_response(F.Notch(997.0), f), rtol=1e-12, atol=1e-15)


def test_every_new_topic_has_a_title_and_paragraphs():
    keys = {f.topic for g in ("dac",) + tuple(GROUPS) for f in ST.SCHEMA[g].values()}
    assert keys >= {"dac_source", "dac_device", "dac_format", "dac_rate", "dac_bits", "dac_dsd_rate", "dac_transport", "dac_dither",
                    "dac_zero", "dac_profile", "dac_seed", "dac_level", "dac_band_edge", "dac_capture", "dac_read", "dac_checks",
                    "dac_full_scale", "dac_output", "dac_control", "dac_shows", "dac_answers", "dac_power", "dac_warmup", "dac_notch",
                    "dac_gate", "dac_formats", "nmod_what", "oob_what", "lowlevel_what", "jtest_bits",
                    "dac_input_bits", "dac_emphasis", "dac_temperature", "lowlevel_offsets", "lowlevel_tone_at"}
    for k in sorted(keys):
        t = HELP.get(k)
        assert t and t.get("title") and t.get("paras") and all(isinstance(p, str) and p for p in t["paras"]), k
        words = " ".join(t["paras"])
        assert "e+" not in words, k
        for us in ("analyze", "color", "behavior", "normaliz"):
            assert us not in words.replace("analyzer", ""), (k, us)
    assert "AES17-2020, second-order" in " ".join(HELP["thdn"]["paras"]) and "Q 3" in " ".join(HELP["thdn"]["paras"])
    assert "CCIR-RMS" in " ".join(HELP["weight"]["paras"]) and "1.67 dB" in " ".join(HELP["weight"]["paras"])
    assert "greyed out" in " ".join(HELP["dac_capture"]["paras"])


# -- a project saved at 384 kHz, the switch, the detector and the seed [design 12.2, 12.8] -----------------------------

def test_a_project_saved_with_384_khz_capture_opens_at_192_and_every_setting_still_changes(tmp_path):
    """A project saved with dac.capture 384000 (while the switch was on, or edited) is opened at 192 kHz, its band edge
    within what 192 kHz reads; before, it opened as saved and then every later change, in any group, was refused."""
    from app.controller import Controller
    from app.store import Store
    ctl = Controller(Store(tmp_path / "data", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    try:
        ctl.new_project("Capture")
        path = ctl.session.path
        ctl.close_project()
        f = path / "project.json"
        data = json.loads(f.read_text(encoding="utf-8"))
        data["settings"]["dac"].update(capture=384000, bandEdge=96000.0)
        f.write_text(json.dumps(data), encoding="utf-8")
        ctl.open_project(str(path))
        assert (ctl.settings["dac"]["capture"], ctl.settings["dac"]["bandEdge"]) == (192000, 86400.0)
        ctl.patch_settings({"thd": {"fft": 16384}})
        assert ctl.settings["thd"]["fft"] == 16384
    finally:
        ctl.shutdown()


def test_one_switch_governs_both_384_khz_captures(tmp_path):
    """The controller's own switch (the tests' hook) lets dac.capture 384000 in as it lets analyzer.capture384 in; with
    it off both are refused."""
    from app.controller import ApiError, Controller
    from app.store import Store
    on = Controller(Store(tmp_path / "on", config_dir=tmp_path / "c1"), demo=True, fake_realtime=False, capture_384=True)
    off = Controller(Store(tmp_path / "off", config_dir=tmp_path / "c2"), demo=True, fake_realtime=False)
    try:
        on.patch_settings({"dac": {"capture": 384000, "bandEdge": 96000}})
        assert (on.settings["dac"]["capture"], on.settings["dac"]["bandEdge"]) == (384000, 96000.0)
        with pytest.raises(ApiError) as e:
            off.patch_settings({"dac": {"capture": 384000}})
        assert "greyed out" in str(e.value)
        r = off.apply_setup({"format": "qa403-setup", "settings": {"dac": {"capture": 384000}}})
        assert any(x.startswith("dac.capture") for x in r["ignored"]) and off.settings["dac"]["capture"] == 192000
    finally:
        on.shutdown()
        off.shutdown()


def test_ccir_rms_is_read_rms_only():
    s = ST.validate_patch(ST.defaults(), {"noise": {"weight": "468", "detector": "Quasi-peak"}})
    t = ST.validate_patch(s, {"noise": {"weight": "CCIR-RMS"}})            # choosing it turns the detector to RMS
    assert (t["noise"]["weight"], t["noise"]["detector"]) == ("CCIR-RMS", "RMS")
    for det in ("Quasi-peak", "Average"):
        for base, patch in ((t, {"noise": {"detector": det}}), (s, {"noise": {"weight": "CCIR-RMS", "detector": det}})):
            with pytest.raises(ST.SettingsError) as e:
                ST.validate_patch(base, patch)
            assert (e.value.group, e.value.key) == ("noise", "detector") and "468" in e.value.message and "ARM" in e.value.message
    assert ST.validate_patch(t, {"noise": {"weight": "ARM", "detector": "Average"}})["noise"]["detector"] == "Average"


def test_the_seed_is_kept_as_a_whole_number():
    for v in (7, 7.0, "7"):
        seed = ST.validate_patch(ST.defaults(), {"dac": {"seed": v}})["dac"]["seed"]
        assert seed == 7 and type(seed) is int, v
    assert type(ST.defaults()["dac"]["seed"]) is int


def test_the_aes17_notch_widened_for_a_leaking_tone_is_said_as_the_10_hz_one_is():
    """[AES17 5.2.8; design Decision 8]: a 1000.3 Hz tone between bins read by Window through Hann at 32k: its leakage
    widens the removed lobe to ±189 Hz with either notch, and the band left out of THD+N and SNR is named with them for
    both (it was said only for ±10 Hz)."""
    fs, n, f0 = 48000, 32768, 1000.3
    t = np.arange(n * 4) / fs
    rng = np.random.default_rng(3)
    arr = {c: (math.sqrt(2) * np.sin(2 * np.pi * f0 * t) + 1e-3 * math.sqrt(2) * np.sin(2 * np.pi * (f0 + 60) * t)
               + rng.normal(0, 1e-7, t.size)).reshape(4, n) for c in "LR"}
    meta = {"tone": False, "channels": "LR", "fft": n, "avg": 4, "out_wiring": "balanced", "in_wiring": "balanced", "exact": False,
            "drive": None, "load_ohms": 0.0, "ext_db": [0.0, 0.0], "input_range": 6, "output_range": 8, "overloaded": False,
            "block_starts": [i * n for i in range(4)]}
    said = {}
    for notch in ("±10 Hz (QA40x)", "AES17-2020, second-order"):
        s = ST.validate_patch(ST.defaults(), {"thd": {"fft": n, "avg": 4, "fund": "Typed", "fundHz": f0, "fit": "Window", "xtalk": "Off",
                                                      "notch": notch, "win": "Hann"}})
        r = E.analyse_thd(E.Raw("thd", fs, arr, meta), s)
        assert max(r["channels"][c]["notchHz"] for c in "LR") > 150
        said[notch] = [c["text"] for c in r["checks"] if "THD+N's notch was widened" in c["text"]]
    # the same words but for the closing sentence, which gives each notch's own width where the tone is read on its bin
    assert len(said["±10 Hz (QA40x)"]) == 1 and len(said["AES17-2020, second-order"]) == 1
    assert said["±10 Hz (QA40x)"][0].endswith(" keeps it at ±10 Hz.")
    assert said["AES17-2020, second-order"][0].endswith(" keeps it at ±4.39 Hz.")
    assert said["AES17-2020, second-order"][0].rsplit(". ", 1)[0] == said["±10 Hz (QA40x)"][0].rsplit(". ", 1)[0]


def test_the_thd_result_and_readings_carry_the_notch_s_q_and_shape():
    from app import readings
    fs, n = 48000, 32768
    f0 = signals.bin_centred(1000.0, fs, n)
    raw = _tone_raw(f0, [(2 * f0, -40.0)])
    for notch, q, words in (("AES17-2020, second-order", 3.0, "notch Q 3, second-order (AES17-2020), the tone's lobe ±4.39 Hz removed"),
                            ("±10 Hz (QA40x)", None, "notch ±10 Hz, removed bins")):
        s = ST.validate_patch(ST.defaults(), {"thd": {"fft": n, "freq": f0, "xtalk": "Off", "notch": notch}})
        r = E.analyse_thd(raw, s)
        for c in "LR":
            assert (r["channels"][c]["notchQ"], r["channels"][c]["notchWords"]) == (q, words)
        rows = [x for x in readings.readings_rows("thd", r, s["thd"]) if x[0] == "THD+N notch, Q and shape"]
        assert rows == ([["THD+N notch, Q and shape", words, words]] if q else [])


def _dithered_16(fs, n=65536, k=24):
    """A perfect 16-bit DAC's output for [AES17 6.4.1]'s dynamic range: a 997 Hz tone at -60 dBFS, TPDF-dithered
    [AES17 5.1.3] and rounded to 16 bits (full scale 1.0)."""
    rng = np.random.default_rng(5)
    t = np.arange(n * k) / fs
    x = 10 ** (-60 / 20) * 32768 * np.sin(2 * np.pi * 997.0 * t) + rng.random(n * k) - rng.random(n * k)
    return M.average_spectra((np.round(x) / 32768).reshape(k, n), fs, "hann")


def test_appendix_b_dynamic_range_of_a_dithered_16_bit_dac_through_ccir_rms_and_the_aes17_notch():
    """[design Appendix B; AES17 6.4.1]: dynamic range (60 dB plus the -60 dBFS tone's THD+N) unweighted, CCIR-RMS
    through removed bins, and CCIR-RMS through the second-order notch of Q 3, 1.41 and 1.2, at 44.1 and 48 kHz; and what
    the notch takes, which the noise's chance hardly moves."""
    ways = {"unweighted": ("none", "lobe", 3.0), "ccir_none": ("CCIR-RMS", "lobe", 3.0), "ccir_q3": ("CCIR-RMS", "aes17", 3.0),
            "ccir_q1.41": ("CCIR-RMS", "aes17", 1.41), "ccir_q1.2": ("CCIR-RMS", "aes17", 1.2)}
    for fs in (44100, 48000):
        sp = _dithered_16(fs)
        dr = {}
        for key, (w, kind, q) in ways.items():
            r = M.analyse_tone_spectrum(sp, 997.0, 20.0, 20000.0, weighting=w, notch_width=kind, notch_q=q)
            dr[key] = 60.0 - r.thdn_db
            assert dr[key] == pytest.approx(B["dr16"][fs][key], abs=0.05), (fs, key)
        for key in ("ccir_q3", "ccir_q1.41", "ccir_q1.2"):
            assert dr[key] - dr["ccir_none"] == pytest.approx(B["dr16"][fs][key] - B["dr16"][fs]["ccir_none"], abs=0.015), (fs, key)


def test_the_api_reference_writes_every_bound_in_full():
    import re
    import sys
    sys.path.insert(0, str(ROOT / "scripts"))
    import gen_api_reference as G
    text = G.render()
    assert "| `seed` | Random seed | 0 … 2147483647 |" in text
    assert not re.search(r"\d[eE][+-]\d", text)                         # 2.14748e+09, 1e+06, 1e-05 were printed so
    assert G.plain(0.00001) == "0.00001" and G.plain(10000000.0) == "10000000" and G.plain(2.8284) == "2.8284"


# -- what is said of the DAC [AES17 3.7, 4.1, 4.4] and the low-level signals [design 10.2 X6, X8] ------------

def test_the_input_word_length_is_0_or_8_to_32_whole_bits_and_changes_what_plays():
    s = ST.defaults()
    f = ST.SCHEMA["dac"]["inputBits"]
    assert (f.kind, f.unit, f.default, type(f.default)) == ("run", "bits", 0, int)
    for v, want in ((16, 16), ("20", 20), (8, 8), (32, 32), (0, 0), (24.0, 24)):
        got = ST.validate_patch(s, {"dac": {"inputBits": v}})["dac"]["inputBits"]
        assert got == want and type(got) is int, v
    for bad, words in ((1, "0 (not entered) or 8 to 32 bits"), (7, "0 (not entered) or 8 to 32 bits"), (33, "at most 32 (the maximum)"),
                       (-1, "at least 0 bits"), (16.5, "expected a whole number"), ("many", "expected a number in bits"), (True, "not true")):
        with pytest.raises(ST.SettingsError) as e:
            ST.validate_patch(s, {"dac": {"inputBits": bad}})
        assert (e.value.group, e.value.key) == ("dac", "inputBits") and words in e.value.message, (bad, e.value.message)
    # a run-kind field of the dac group: a change is a new run's, for the DAC's own pages and a digital run of the others
    assert ("dac", "inputBits") in ST.DAC_RUN_KEYS and "inputBits" not in ST.DAC_ANALYSIS_KEYS
    s["dac"]["source"] = "Audio device"
    snap = json.loads(json.dumps(s))
    t = ST.validate_patch(s, {"dac": {"inputBits": 16}})
    for m in ("lowlevel", "thd"):
        assert {"group": "dac", "key": "inputBits", "label": f.label, "was": 0, "recorded": True, "used": True} in ST.changes(m, t, snap)["run"], m     # (since 0.17.0)
    # PCM only: a DSD stream has no word length, so a DSD run doesn't mark it
    dsd = ST.validate_patch(snap, {"dac": {"format": "DSD"}})
    t = ST.validate_patch(dsd, {"dac": {"inputBits": 16}})
    assert all(x["key"] != "inputBits" for x in ST.changes("lowlevel", t, dsd)["run"])


def test_emphasis_and_temperature_are_labels_with_not_stated_as_their_defaults():
    s = ST.defaults()
    e, t = ST.SCHEMA["dac"]["emphasis"], ST.SCHEMA["dac"]["temperatureC"]
    assert (e.kind, e.default, t.kind, t.default, t.unit) == ("label", "Not stated", "label", 0.0, "°C")
    assert ST.validate_patch(s, {"dac": {"emphasis": "off (supplementary)"}})["dac"]["emphasis"] == "Off (supplementary)"
    assert ST.validate_patch(s, {"dac": {"temperatureC": "23.5"}})["dac"]["temperatureC"] == 23.5
    for bad in ({"emphasis": "On"}, {"emphasis": "Off"}, {"temperatureC": -5}, {"temperatureC": 61}, {"temperatureC": "warm"}):
        with pytest.raises(ST.SettingsError) as ex:
            ST.validate_patch(s, {"dac": bad})
        assert ex.value.key == next(iter(bad)), bad
    # labels describe the run: nothing is marked when they change
    s["dac"]["source"] = "Audio device"
    snap = json.loads(json.dumps(s))
    now = ST.validate_patch(s, {"dac": {"emphasis": "On, as the maker recommends", "temperatureC": 30.0}})
    for m in ST.DAC_ONLY + ST.DAC_CAPABLE:
        assert ST.changes(m, now, snap) == {"run": [], "applied": []}, m


def test_the_offsets_and_the_tone_s_frequency_are_run_settings_in_force_only_where_the_measurement_uses_them():
    s = ST.defaults()
    L = ST.SCHEMA["lowlevel"]
    assert [L[k].kind for k in ("offsetPlan", "offset", "toneAt")] == ["run"] * 3
    assert (L["offset"].unit, L["offset"].default, L["offset"].lo, L["offset"].hi) == ("of full scale", 0.5, -1.0, 1.0)
    t = ST.validate_patch(s, {"lowlevel": {"offset": "-1", "offsetPlan": "one offset", "toneAt": "near 1 kHz, clear of mains and usb lines"}})
    assert t["lowlevel"] == dict(s["lowlevel"], offset=-1.0, offsetPlan="One offset", toneAt="Near 1 kHz, clear of mains and USB lines")
    for bad in ({"offset": 1.01}, {"offset": -1.5}, {"offsetPlan": "Three offsets"}, {"toneAt": "997 Hz"}):
        with pytest.raises(ST.SettingsError) as ex:
            ST.validate_patch(s, {"lowlevel": bad})
        assert (ex.value.group, ex.value.key) == ("lowlevel", next(iter(bad))), bad
    # in force: the offset only with One offset (and a measurement that plays the tone on an offset); the plan of
    # offsets with that measurement; the tone's frequency with the low-level tone
    rel = {k: L[k].relevant for k in ("offsetPlan", "offset", "toneAt")}
    for what in ST.SCHEMA["lowlevel"]["what"].choices:
        for plan in ST.LOWLEVEL_OFFSET_PLANS:
            g = dict(s["lowlevel"], what=what, offsetPlan=plan)
            offsets = what in ("Tone on an offset", "All")
            assert rel["offsetPlan"](g) is offsets, (what, plan)
            assert rel["offset"](g) is (offsets and plan == "One offset"), (what, plan)
            assert rel["toneAt"](g) is (what in ("Low-level tone", "All")), (what, plan)
    # so a changed offset marks the next run only where it plays
    s["dac"]["source"] = "Audio device"
    for what, plan, marked in (("Tone on an offset", "One offset", True), ("Tone on an offset", ST.LOWLEVEL_OFFSET_PLANS[0], False),
                               ("All", "One offset", True), ("Low-level tone", "One offset", False)):
        snap = ST.validate_patch(s, {"lowlevel": {"what": what, "offsetPlan": plan}})
        now = ST.validate_patch(snap, {"lowlevel": {"offset": 0.25}})
        assert any(x["key"] == "offset" for x in ST.changes("lowlevel", now, snap)["run"]) is marked, (what, plan)


def test_the_window_help_names_the_four_costs_the_four_recommended_and_what_no_window_removes():
    """[design F4/F5 2, 3]: the window setting's help says what each cost means, which four are recommended, and
    that no window removes the gain-wander skirts near -110 dBc within about 120 Hz of a tone."""
    paras = HELP["win"]["paras"]
    low = [p.lower() for p in paras]
    # (1) the statement the specification requires, all of it in one paragraph
    skirt = [p for p in low if "110" in p and "120 hz" in p and "gain" in p and "wander" in p and "no window" in p]
    assert len(skirt) == 1, "no paragraph says no window removes the gain-wander skirts near -110 dBc within 120 Hz"
    assert "−110 dbc" in skirt[0] or "-110 dbc" in skirt[0]
    # (2) the four recommended by name, beside the word
    rec = [p for p in low if "recommended" in p and all(w.lower() in p for w in ST.WINDOWS_RECOMMENDED)]
    assert len(rec) >= 1, "no paragraph names " + ", ".join(ST.WINDOWS_RECOMMENDED) + " as recommended"
    assert len(ST.WINDOWS_RECOMMENDED) == 4
    # (3) the four costs, each by its name
    text = " ".join(low)
    for cost in ("main lobe", "noise bandwidth", "error between bins", "highest side lobe"):
        assert cost in text, cost
    # the figure given for Kaiser 14 is the window's own (about -106 dB at any length), not the 100 dB once written
    k14 = M.window_costs("kaiser14", 8192).highest_side_lobe_db
    assert abs(k14 + 106) < 0.5 and "skirts about 106 db down" in text and "skirts 100 db down" not in text


def test_the_temperature_help_leaves_room_for_the_maker_s_own_conditions():
    """[AES17 4.1]: 23 +/- 5 C unless the maker specifies otherwise; a temperature outside that range is a departure
    only where the maker has given no conditions of its own."""
    text = " ".join(HELP["dac_temperature"]["paras"])
    assert "23 ± 5 °C" in text and "AES17-2020" in text and "4.1" not in text      # (the standard named, no clause number: 0.17.1)
    assert "unless the maker specifies other conditions" in text and "DUT filter, mode and firmware" in text
