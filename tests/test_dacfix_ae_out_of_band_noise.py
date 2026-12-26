"""Out-of-band noise [AES17 6.4.3] judged by the three-times rule [AES17 5.2.11] against the analyzer's own noise in the
same band. The characterisation's shorted-input records, which give the analyzer's noise from 20 Hz to 20 kHz, give it
above the band too, in bands 2 kHz wide, since where the reading starts follows the band-edge set [AES17 5.2.6]. A
characterisation made before that was read stays current and leaves the reading not judged. Simulated analyzer only."""
import json
import math

import numpy as np
import pytest

from app import characterise as CH
from dac.capture import Characterisation, characterisation_from
from dac.meas import aes17more as M
from dac.sim.dac import SimulatedDac

from conftest import whole_characterisation
from tests.test_dac_aes17_more import SETTINGS, _get, _inp, _native_dir, _part, _readable, _sig  # noqa: F401

FS = 192000
WHITE = 1e-9                         # V/√Hz, planted


def _level(lo, hi, density=WHITE):
    return 10.0 * math.log10(density ** 2 * (hi - lo))


def _record(n=1 << 18, density=WHITE, seed=1):
    return np.random.default_rng(seed).normal(0.0, density * math.sqrt(FS / 2.0), n)


def _char(density=WHITE, rng=0):
    bands = CH.high_noise_dbv(_record(density=density), FS)
    return characterisation_from({"noise": [{"range": rng, "rate": FS, "L": -116.0, "R": -116.0}],
                                  "highNoise": [{"range": rng, "rate": FS, "L": bands, "R": bands}]})


def test_a_shorted_record_gives_the_noise_above_the_band_for_any_band_edge():
    ch = Characterisation.from_json(json.loads(json.dumps(_char().to_json())))
    assert ch == _char()
    # a band that the range asked for cuts counts whole: 13 kHz is inside 12 to 14, 27.3 to 28.1 inside 26 to 30
    for lo, hi, whole in ((26000.0, 86400.0, (26000.0, 86400.0)), (13000.0, 86400.0, (12000.0, 86400.0)),
                          (31200.0, 80000.0, (30000.0, 80000.0)), (27300.0, 28100.0, (26000.0, 30000.0))):
        assert ch.own_high_noise(0, FS, "L", lo, hi) == pytest.approx(_level(*whole), abs=0.3), (lo, hi)
    # nothing outside what was read, and nothing for another range or rate
    assert ch.own_high_noise(0, FS, "L", 26000.0, 90000.0) is None
    assert ch.own_high_noise(0, FS, "L", 5000.0, 86400.0) is None
    assert ch.own_high_noise(6, FS, "L", 26000.0, 86400.0) is None
    assert ch.own_high_noise(0, 96000, "L", 26000.0, 43200.0) is None


def test_the_shorted_step_reads_it_from_the_noise_records_it_makes():
    from tests.test_dac_characterise import FLOOR_DBV, Ctx, _analyzer
    fake, qa = _analyzer()
    out = CH.run(Ctx(qa, fake), ["shorted"])
    qa.close()
    assert set(out["highNoiseDbv"]) == set(out["noiseDbv"])
    ch = Characterisation.from_json(json.loads(json.dumps(out)))
    for rng in (0, 6):
        want = FLOOR_DBV[rng] + 10.0 * math.log10(3600.0 / 19980.0)       # 18 to 21.6 kHz: the band 19.5 cuts whole
        assert ch.own_high_noise(rng, 48000, "L", 19500.0, 21600.0) == pytest.approx(want, abs=0.6), rng


@pytest.fixture(scope="module")
def zero():
    # white noise of 1 nV/√Hz from the simulated analyzer's own input, the DAC adding ten times that
    noise = 1e-8 * math.sqrt(FS / 2.0)
    p = _part("zero", _sig("zero", rate=48000), SimulatedDac(noise_v=noise), fs=FS, seconds=1.0, noise_dbv=-150.0)
    p.capture.input_range = 0
    return p


def _read(zero, char, path=(0.0, 0.0), **dac):
    """path: the gain set before each input, dB; None: a run that did not save it."""
    settings = {**SETTINGS, "dac": {**SETTINGS["dac"], **dac}, "path": {"extL": path[0], "extR": path[1]} if path else {}}
    res = M.oob_noise(_inp({"zero": zero}, settings=settings, analyzer=None if char is None else char.to_json(),
                           l2_v=2.0, record={"l2BasisRange": {"": int(zero.capture.input_range)}}))
    _readable(res)
    return res


def test_noise_three_times_over_the_analyzers_own_is_verified(zero):
    for edge in (20000.0, 15000.0):
        res = _read(zero, _char(), bandEdge=edge)
        for key in ("oobNoise", "oobNoiseReL2"):
            r = _get(res, key, "L")
            assert r.standing.word == "verified" and r.bound is None, (key, r.standing)
            assert not any(d.startswith("AES17 5.2.11") for d in r.departures), r.departures
            assert r.named == "by the method of AES17 6.4.3, in part"
    v = _get(_read(zero, _char()), "oobNoise", "L")
    assert v.standing.margin_db == pytest.approx(v.value - _level(26000.0, 86400.0), abs=0.3)


def _planted(level_dbv, in_band):
    """A characterisation with level_dbv in the 2 kHz band that starts at in_band and next to nothing in the others, on
    both channels."""
    n = 38                                     # 12 kHz to 86.4 kHz, 2 kHz at a time
    bands = [-250.0] * n
    bands[int((in_band - 12000.0) / 2000.0)] = level_dbv
    return characterisation_from({"noise": [{"range": 0, "rate": FS, "L": -116.0, "R": -116.0}],
                                  "highNoise": [{"range": 0, "rate": FS, "L": bands, "R": bands}]})


def test_a_line_of_the_analyzers_in_a_band_the_range_cuts_counts_whole():
    """For a band edge of 15 kHz the reading starts at 19.5 kHz. A line of the analyzer's at 19.8 kHz, -100 dBV, lies in
    its band from 18 to 20 kHz: all of it is in the reading, not the quarter of the band that is."""
    own = _planted(-100.0, 18000.0).own_high_noise(0, FS, "L", 19500.0, 86400.0)
    assert own == pytest.approx(-100.0, abs=1e-6)
    # a band that only touches the range is no part of it
    assert _planted(-100.0, 18000.0).own_high_noise(0, FS, "L", 20000.0, 86400.0) < -200.0


@pytest.mark.parametrize("under_db, word", ((4.0, "limited by the analyzer"), (9.5, "limited by the analyzer"),
                                             (9.6, "verified")))
def test_the_margin_is_held_to_9_54_db_with_the_analyzers_line_near_the_edge(zero, under_db, word):
    v = _get(_read(zero, None, bandEdge=15000.0), "oobNoise", "L").value
    res = _read(zero, _planted(v - under_db, 18000.0), bandEdge=15000.0)
    for key in ("oobNoise", "oobNoiseReL2"):
        r = _get(res, key, "L")
        assert r.standing.word == word, (key, r.standing)
        assert r.standing.margin_db == pytest.approx(under_db, abs=0.01), r.standing


def test_the_analyzers_noise_is_put_at_the_device_through_what_stands_before_each_input(zero):
    """The run's levels are the device's: behind a 20 dB attenuator the analyzer's own noise reads 20 dB higher there."""
    v = {c: _get(_read(zero, None), "oobNoise", c).value for c in "LR"}
    at_input = _planted(v["L"] - 20.0, 40000.0)
    res = _read(zero, at_input, path=(-20.0, 0.0))
    left, right = _get(res, "oobNoise", "L"), _get(res, "oobNoise", "R")
    assert left.standing.margin_db == pytest.approx(0.0, abs=0.01) and left.standing.word == "limited by the analyzer"
    assert right.standing.word == "verified" and right.standing.margin_db == pytest.approx(20.0 + v["R"] - v["L"], abs=0.01)
    assert res.record["oobNoise"]["ownDbv"]["L"] == pytest.approx(v["L"], abs=0.01)
    assert _get(res, "oobNoiseReL2", "L").standing.word == "limited by the analyzer"
    # a preamplifier the other way: its own noise is not known, so the analyzer's is not counted lower for its gain
    r = _get(_read(zero, _planted(v["L"] - 5.0, 40000.0), path=(20.0, 0.0)), "oobNoise", "L")
    assert r.standing.margin_db == pytest.approx(5.0, abs=0.01), r.standing


def test_a_run_that_did_not_save_what_stood_before_the_inputs_is_not_judged(zero):
    r = _get(_read(zero, _char(), path=None), "oobNoise", "L")
    assert r.standing.word == "not judged"
    assert any("did not save whether a preamplifier or an attenuator was connected" in d for d in r.departures), r.departures


def test_the_page_says_what_the_reading_says(zero):
    from tests.test_present_dacpages import pres, rec
    older = characterisation_from({"noise": [{"range": 0, "rate": FS, "L": -116.0, "R": -116.0}]})
    for char, path, word, said in ((_char(), (0.0, 0.0), "verified", "clear of the analyzer's own"),
                                   (_char(density=8e-9), (0.0, 0.0), "limited by the analyzer", ""),
                                   (older, (0.0, 0.0), "not judged", "made with a version that did not measure it"),
                                   (_char(), None, "not judged", "did not save whether a preamplifier or an attenuator")):
        r = rec("dc_oob")
        q = next(q for q in r["results"]["dac"]["results"] if q["procedure"] == "aes17more.oob_noise")
        q["readings"] = [x.to_json() for x in _read(zero, char, path=path).readings]
        p = pres("dc_oob", r)
        for f in (f for f in p["figures"] if f["id"] in ("oobNoise", "oobNoiseReL2")):
            for x in f["per"].values():
                assert x["standing"] == word and said in x["whyWhole"], (word, f["id"], x)
                assert "holds no figure of its own" not in x["whyWhole"], x
        assert p["judgesOwn"] is True


def test_the_page_finds_why_the_analyzers_own_is_not_known_by_the_readings_own_words(zero):
    """The page looks for words of the reading's departure (OWN_NOISE_WHY): each case there is found by its own, and by no
    other's, so that the two can't drift apart."""
    from app import present_pages as PP
    older = characterisation_from({"noise": [{"range": 0, "rate": FS, "L": -116.0, "R": -116.0}]})
    said = {}
    for name, char, path in (("older", older, (0.0, 0.0)), ("path", _char(), None), ("never", None, (0.0, 0.0))):
        for key in ("oobNoise", "oobNoiseReL2"):
            r = _get(_read(zero, char, path=path), key, "L")
            got = [PP.OWN_NOISE_CAUSE.match(d) for d in r.departures]
            text, = [m.group(1) for m in got if m]
            said.setdefault(name, set()).update(i for i, (find, _) in enumerate(PP.OWN_NOISE_WHY) if find in text)
    assert all(len(v) == 1 for v in said.values()) and len(set.union(*said.values())) == len(PP.OWN_NOISE_WHY) == 3, said
    for words in (M.HIGH_NOISE_OLDER, M.HIGH_NOISE_AT_INPUTS, M.HIGH_NOISE_UNKNOWN):
        assert sum(find in words for find, _ in PP.OWN_NOISE_WHY) == 1, words


def test_noise_nearer_the_analyzers_own_is_a_bound(zero):
    res = _read(zero, _char(density=8e-9))
    for key in ("oobNoise", "oobNoiseReL2"):
        r = _get(res, key, "L")
        assert r.standing.word == "limited by the analyzer" and r.bound == "<", (key, r.standing)
        assert any(d.startswith("AES17 5.2.11") for d in r.departures), r.departures


def test_without_the_figure_it_stays_not_judged_and_says_why(zero):
    r = _get(_read(zero, None), "oobNoise", "L")
    assert r.standing.word == "not judged"
    assert any("is not known" in d and "not characterised for this input range" in d and "did not measure it" not in d for d in r.departures), r.departures
    older = characterisation_from({"noise": [{"range": 0, "rate": FS, "L": -116.0, "R": -116.0}]})
    assert "highNoiseDbv" not in older.to_json()
    r = _get(_read(zero, older), "oobNoise", "L")
    assert r.standing.word == "not judged"
    assert any("did not measure it" in d and "26 kHz to 86.4 kHz" in d for d in r.departures), r.departures


def test_a_characterisation_without_the_figure_stays_current():
    fig = whole_characterisation(FS, "unbalanced", 60)
    assert "highNoiseDbv" not in fig
    assert CH.standing(fig, "unbalanced", firmware=60)["state"] == "current"


def test_the_figure_is_merged_and_reaches_each_rates_record_as_the_noise_does(tmp_path):
    f = tmp_path / "baselines.json"
    fig = whole_characterisation(48000, "unbalanced", 60)
    bands = CH.high_noise_dbv(_record(), FS)
    fig["highNoiseDbv"] = {"0|192000": {"L": bands, "R": bands}}
    CH.keep(f, 48000, "unbalanced", fig, unit="unit")
    kept = Characterisation.from_json(CH.kept(f, FS, "unbalanced", unit="unit"))
    assert kept.own_high_noise(0, FS, "L", 26000.0, 86400.0) == pytest.approx(_level(26000.0, 86400.0), abs=0.3)


@pytest.mark.parametrize("name", ("dc_oob", "dc_oob_192k", "dc_oob_44k", "dx_oob_drop", "dx_oob_nochar"))
def test_the_stored_pages_of_main_move_only_by_the_cause_and_the_flag(name):
    """With the sentence main gave put back on the two cards of out-of-band noise, and the flag that a characterisation
    judges none of the page's readings, each page is main's, hash for hash."""
    import json
    import sys
    from pathlib import Path
    from app import present as PR
    here = Path(__file__).resolve().parent / "fixtures" / "present"
    sys.path.insert(0, str(here))
    import make_main_presentations as MK
    main = json.loads((here / "main_presentations.json").read_text(encoding="utf-8"))
    n, r = next((n, r) for n, r in MK.fixtures() if n == f"pages_{name}.json.gz")
    pr = PR.present("oob", MK.got_of(r))
    cards = [f for f in pr["figures"] if f["id"] in ("oobNoise", "oobNoiseReL2")]
    assert len(cards) == 2 and pr["judgesOwn"] is True
    for f in cards:
        assert set(f["per"]) == {"LR"} and f["per"]["LR"]["whyWhole"] == (
            "Not judged: the analyzer's own noise from 26 kHz to 86.4 kHz is not known, so it may supply all of this figure.")
        f["per"]["LR"]["whyWhole"] = ("Not judged: the analyzer's characterisation holds no figure of its own for this "
                                      "reading, so there is nothing to set beside it.")
    pr["judgesOwn"] = False
    assert MK.digest(pr) == main[f"{n}|oob"]
