"""A typed number of tones: the most that fit is one in ten of the bins a tone may take (more leaves too few gaps for the
distortion to be read); mtCount is a key of a typed multitone's result alone; a preset, template or sequence step kept
before Multitone spacing gives Tones per octave; and the sentences said for a typed count are true."""
import copy

import pytest

from app import engine as E
from app import imd as I
from app import present_pages as PP
from app import recipes as RC
from app import settings as ST
from app.controller import Controller
from app.readings import readings_rows
from app.store import Store

from test_imd_mtcount import qa_with

# the keys main (0.48.0) gives an SMPTE and a Tones-per-octave result, and their channel L's (worked out from main's
# app/imd.py by the build's comparison script, the same device and settings as here)
MAIN_TOP = ["channels", "channelsPlayed", "checks", "crestDb", "crosstalk", "drive", "f1", "f2", "fs", "graph", "humInTdn", "kind",
            "level", "loadOhms", "maxOrder", "meas", "missing", "mode", "mtDensity", "offMains", "overloaded", "preRollS", "ratio",
            "reference", "retaken", "std", "steps", "stopped", "summary", "summing", "tonesN"]
MAIN_PAIR_L = ["amfm", "best", "bestAtMost", "bestUnder", "bound", "d2", "d3", "floor", "imd", "imdMax", "level", "levelAt1pct",
               "noSignal", "noSignalSteps", "notGivenSteps", "orderBounds", "orders", "products", "productsRead", "productsSeen",
               "seenDb", "summing", "tone1", "tone2", "unseenBound", "volts", "watts", "worst", "worstAtMost", "worstMax", "worstSeen"]
MAIN_MT_L = ["amfm", "bands", "best", "bestAtMost", "bestUnder", "bound", "d2", "d3", "even", "flatMax", "flatMin", "floor", "gain1k",
             "hum", "humLeft", "humOff", "humOnTone", "imd", "imdHum", "imdMax", "imdNoHum", "imdNotGiven", "level", "levelAt1pct",
             "noSignal", "noSignalSteps", "noise", "noiseDbv", "noiseOff", "notGivenSteps", "odd", "products", "productsRead",
             "productsSeen", "rms", "seenDb", "segments", "snr", "snrSine", "summing", "td", "tone1", "tone2", "tones", "unseenBound",
             "volts", "watts", "worst", "worstAtMost", "worstMax", "worstSeen"]


def read(distortion=(1e-3, 1e-3), **g):
    qa = qa_with(distortion=distortion)
    s = ST.defaults()
    s["imd"].update(dict(level=-6.0), **g)
    return I.analyse(I.acquire(E.Ctx(qa, s)), s)


# ---- C1 -----------------------------------------------------------------------------------------------------------------

def test_the_most_that_fit_is_one_in_ten_of_the_bins_a_tone_may_take_and_one_more_is_refused_with_why():
    slots = (I._mt_top_bin(48000, 32768) - 6) // 4 + 1
    assert slots == 3413 and I.mt_most(48000, 32768) == 341
    assert I.mt_refusal(48000, 32768, 341) is None
    assert I.mt_refusal(48000, 32768, 342) == (
        "342 tones don't fit between 20 Hz and 20 kHz at this FFT size and rate: at most 341 do. More would leave too few "
        "gaps between the tones for the distortion to be read. Choose a larger FFT size for more, or type 341 or fewer.")
    assert I.mt_most(48000, 65536) > 341


def test_a_cubic_device_reads_alike_at_the_most_that_fit_and_with_31_tones():
    """y = x + 0.01 x^3, the same level: at the most that fit (341) Odd orders and TD lie within 0.5 dB of the 31 tones'
    (0.15 dB when this was written); with every bin taken, as the build allowed (3411), the odd orders landed on the
    tones and read nothing above the noise."""
    g = dict(std="Multitone", fft=32768, mtSpacing="Number of tones", mtExtra="Off")
    few = read(distortion=(0.0, 1e-2), mtCount=31.0, **g)["channels"]["L"]
    most = read(distortion=(0.0, 1e-2), mtCount=float(I.mt_most(48000, 32768)), **g)["channels"]["L"]
    for k in ("odd", "td"):
        assert few[k] is not None and most[k] is not None
        assert abs(most[k] - few[k]) < 0.5, (k, most[k], few[k])


# ---- C2 -----------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("g, chan", [({"std": "SMPTE", "fft": 65536}, MAIN_PAIR_L), ({"std": "CCIF", "fft": 65536}, MAIN_PAIR_L),
                                     ({"std": "Multitone", "fft": 32768, "mtDensity": 3}, MAIN_MT_L)])
def test_no_other_result_gains_a_key(g, chan):
    r = read(**g)
    assert sorted(r) == MAIN_TOP and sorted(r["channels"]["L"]) == chan


def test_mtcount_is_a_key_of_a_typed_multitone_s_result():
    r = read(std="Multitone", fft=32768, mtSpacing="Number of tones", mtCount=7.0)
    assert sorted(set(r) - set(MAIN_TOP)) == ["mtCount"] and r["mtCount"] == 7 and r["mtDensity"] is None


# ---- C3 -----------------------------------------------------------------------------------------------------------------

@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    c.new_project("Amplifier")
    c.patch_settings({"imd": {"std": "Multitone", "mtSpacing": "Number of tones", "mtCount": 7.0}})
    yield c
    c.shutdown()


def _before(imd):
    """imd settings as a version before Multitone spacing kept them: no mtSpacing, no mtCount."""
    return {k: v for k, v in imd.items() if k not in ("mtSpacing", "mtCount")}


def test_a_preset_kept_before_the_spacing_gives_tones_per_octave(ctl):
    old = dict(_before(ST.defaults()["imd"]), std="Multitone", mtDensity=6)
    saved = ctl.store.presets()
    saved["imd"] = {"old": {"made": "2026-11-01T10:00:00", "settings": old, "limit": None}}
    ctl.store.save_presets(saved)
    ctl.apply_preset("imd", "old")
    g = ctl.settings["imd"]
    assert g["mtSpacing"] == "Tones per octave" and g["mtDensity"] == 6 and I.mt_count(g) is None


def test_a_template_kept_before_the_spacing_gives_tones_per_octave(ctl):
    setup = copy.deepcopy(ctl.setup(local=True))
    setup["settings"]["imd"] = dict(_before(setup["settings"]["imd"]), mtDensity=12)
    ctl.apply_setup(setup)
    assert ctl.settings["imd"]["mtSpacing"] == "Tones per octave" and ctl.settings["imd"]["mtDensity"] == 12


def test_a_sequence_step_kept_before_the_spacing_gives_tones_per_octave(ctl):
    patch = RC.step_patch({"meas": "imd", "settings": {"imd": {"std": "Multitone", "mtDensity": 6}}}, ctl.settings)
    assert patch["imd"]["mtSpacing"] == "Tones per octave"
    typed = RC.step_patch({"meas": "imd", "settings": {"imd": {"std": "Multitone", "mtSpacing": "Number of tones", "mtCount": 9.0}}}, ctl.settings)
    assert typed["imd"]["mtSpacing"] == "Number of tones"
    other = RC.step_patch({"meas": "imd", "settings": {"imd": {"std": "SMPTE"}}}, ctl.settings)
    assert "mtSpacing" not in other["imd"]


# ---- C4 -----------------------------------------------------------------------------------------------------------------

def test_two_tones_name_the_response_s_reference_as_played():
    r = read(std="Multitone", fft=32768, mtSpacing="Number of tones", mtCount=2.0)
    ref = min((t["hz"] for t in r["channels"]["L"]["tones"]), key=lambda f: abs(f - 1000))
    assert ref < 25
    names = [row[0] for row in readings_rows("imd", r)]
    assert any(n.startswith("Response, lowest against 20.") for n in names), names
    assert "Response, lowest against 1 kHz" not in names
    figs = {f["id"]: f for f in PP.analogue("imd", r, {})["figures"]}
    assert dict(figs["flatMin"]["detail"])["Against"].startswith("the tone at 20.") and dict(figs["flatMin"]["detail"])["Against"].endswith(", the nearest 1 kHz")
    # Tones per octave says what it said
    r31 = read(std="Multitone", fft=32768)
    assert "Response, lowest against 1 kHz" in [row[0] for row in readings_rows("imd", r31)]


def test_an_older_multitone_is_known_in_any_case_and_a_group_naming_a_number_of_tones_is_not_one():
    from app import settings as ST2
    assert ST2.older_multitone("imd", {"std": "multitone"})["mtSpacing"] == "Tones per octave"
    assert ST2.older_multitone("imd", {"std": " MULTITONE "})["mtSpacing"] == "Tones per octave"
    assert ST2.older_multitone("imd", {"mtDensity": 6})["mtSpacing"] == "Tones per octave"
    assert "mtSpacing" not in ST2.older_multitone("imd", {"std": "Multitone", "mtCount": 9})
    assert "mtSpacing" not in ST2.older_multitone("imd", {"std": "SMPTE"})
    assert ST2.older_multitone("imd", {"std": "Multitone", "mtSpacing": "Number of tones"})["mtSpacing"] == "Number of tones"


def test_the_lower_tone_cannot_be_typed_under_20_hz():
    from app import settings as ST2
    assert ST2.SCHEMA["imd"]["tf1"].lo == 20.0
