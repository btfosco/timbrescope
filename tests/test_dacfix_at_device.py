"""Where the analyzer's own figures stand [AES17 5.2.11]: a run's readings are the device's, the gain set before each input
(Signal path) taken off every sample, while the characterisation reads the analyzer at its inputs. One function puts its
figures at the device (dac.capture.own_figures): its noise is higher there behind an attenuator by the attenuator's loss, its
distortion is looked up at the level the tone has at the input, and a run that did not save the gain is not judged. No
standing gets easier to earn. Expected values are worked out by hand in each test; simulated analyzer and DAC only."""
import dataclasses

import pytest

import tests.test_dac_aes17 as TA
import tests.test_dac_aes17_more as TM
import tests.test_dac_app_analyse as TP
import tests.test_dac_beyond_lowlevel as TL
import tests.test_dac_beyond_spectra as TS
import tests.test_dac_checks as TK
from app import dacanalyse as DA
from dac import capture as CP
from dac import meas
from dac import model as M
from dac import run as RUN
from dac.capture import Characterisation, characterisation_from
from dac.model import spec
from dac.sim.dac import SimulatedDac

_native_dir = TA._native_dir
FS = 192000


def _put(inp, left, right=None):
    """inp with the gain set before each input; None: a run that did not save it."""
    path = {} if left is None else {"extL": left, "extR": left if right is None else right}
    return dataclasses.replace(inp, settings=dict(inp.settings, path=path))


# ---- a whole run ------------------------------------------------------------------------------------------------------------

def test_out_of_band_noise_of_a_whole_run_is_judged_at_the_device(tmp_path):
    """The analyzer's noise above the band is set 20 dB under the reading: 20 dB clear with nothing before the inputs, level
    with it behind 20 dB of attenuation on the left, still 20 dB clear on the right."""
    b = TP.Bench(tmp_path, fs=FS, noise_v=5e-5)
    try:
        # (a tone first: it times the DAC's clock for the digital zero after it)
        raw = TP.make_raw(b, "oob", [RUN.Plan("sweep0:997", TP._sine(0.0), 0.5, "one"), RUN.Plan(
            "zero", spec("zero", TP.RATE, bits=24, dither="tpdf", zero="dither"), 1.0, "one")], l1=0.0, l2=2.0)
    finally:
        b.close()
    rng = raw.meta["parts"][1]["range"]

    def read(own, path):
        n = len(CP.high_noise_bands(FS))
        rows = {c: [-250.0] * (n - 1) + [own[c]] for c in "LR"}               # all of it in the last band read
        raw.meta["characterisation"] = characterisation_from({
            "noise": [{"range": rng, "rate": FS, "L": -116.0, "R": -116.0}], "highNoise": [dict(rows, range=rng, rate=FS)]}).to_json()
        s = TP.settings()
        s["path"].update(path)
        DA.clear_cache()
        out = DA.analyse(raw, s)["dac"]["results"]
        return {r["channel"]: M.Reading.from_json(r) for p in out for r in p["readings"] if r["key"] == "oobNoise"}
    v = {c: r.value for c, r in read({"L": -200.0, "R": -200.0}, {}).items()}
    own = {c: v[c] - 20.0 for c in "LR"}
    for path, left in (({}, 20.0), ({"extL": -20.0}, 0.0)):
        got = read(own, path)
        assert got["L"].standing.margin_db == pytest.approx(left, abs=0.01), got["L"].standing
        assert got["L"].standing.word == ("verified" if left else "limited by the analyzer")
        assert got["R"].standing.word == "verified" and got["R"].standing.margin_db == pytest.approx(20.0, abs=0.01)


# ---- the one function -------------------------------------------------------------------------------------------------------

LB = {2: -120.0, 14: -110.0, 24: -100.0, 40: -90.0}                    # the third harmonic by the distance under the range
CZ = Characterisation(noise_dbv={"0|192000": {"L": -110.0, "R": -112.0}},
                      harmonics={f"0|{u}": {c: {"3": v} for c in "LR"} for u, v in LB.items()},
                      imd_baseline={f"0|{u}": {c: {"41": v} for c in "LR"} for u, v in LB.items()},
                      mains_dbv={"0|192000": {"50": {"L": [-130.0] * 5, "R": [-131.0] * 5}}})


def _at(left, right=0.0):
    return CP.own_figures(CZ.to_json(), {"path": {"extL": left, "extR": right}})


def test_the_noise_at_the_device_is_higher_by_the_loss_before_the_input():
    for ext, noise, mains in ((0.0, -110.0, -130.0), (-10.0, -100.0, -120.0), (-20.0, -90.0, -110.0), (20.0, -110.0, -130.0)):
        cz = _at(ext)
        assert cz.own_noise(0, FS, "L") == noise and cz.own_mains(0, FS, "L", 50) == [mains] * 5, ext
        assert cz.own_noise(0, FS, "R") == -112.0                       # each input by its own gain
    # not known for the gain not saved, on that channel alone
    cz = CP.own_figures(CZ, {"path": {"extR": 0.0}})
    assert cz.own_noise(0, FS, "L") is None and cz.loopback(0, 14.0, 3, "L") is None and not cz.gain_known("L")
    assert cz.own_noise(0, FS, "R") == -112.0
    # as read, at the inputs, for whoever asks the characterisation itself; the gain is never saved with it
    assert CZ.own_noise(0, FS, "L") == -110.0 and _at(-20.0).to_json() == CZ.to_json()


@pytest.mark.parametrize("look", (lambda cz, u: cz.loopback(0, u, 3, "L"), lambda cz, u: cz.imd_baseline_dbc(0, u, 41, "L")))
def test_the_distortion_is_the_one_at_the_tones_level_at_the_input(look):
    """A tone 4 dB under the range at the device is 14 or 24 dB under it at the input behind 10 or 20 dB."""
    assert look(_at(0.0), 14.0)["dbc"] == -110.0
    assert look(_at(-10.0), 4.0)["dbc"] == -110.0 and look(_at(-20.0), 4.0)["dbc"] == -100.0
    # 20 dB of gain puts a tone 34 dB under at the device 14 dB under at the input: -110, not less than -90 as before
    assert look(_at(20.0), 40.0)["dbc"] == -90.0
    # further under than any distance read: not known
    assert look(_at(-20.0), 24.0) is None
    # nearer the top than any read: no limit
    assert look(_at(20.0), 21.0)["heldNearerTop"]


def test_a_figure_that_was_no_limit_at_the_devices_level_is_shown_and_not_judged_against():
    """6 dB over the range's name at the device, 14 dB under it at the input: nothing was judged there before."""
    lb = _at(-20.0).loopback(0, -6.0, 3, "L")
    assert lb["dbc"] == -110.0 and lb["heldNearerTop"] and lb["beforeDb"] == -20.0
    assert "Probe / preamp gain of −20 dB, so the figure is shown but not used to judge the reading" in lb["words"], lb["words"]


# ---- every place that sets a reading against the analyzer's own -------------------------------------------------------------

@pytest.fixture(scope="module")
def parts():
    dac = {"filter": "sharp", "noise_v": 2e-6}
    zero = TM._part("zero", TM._sig("zero", rate=48000), SimulatedDac(noise_v=5e-5), fs=FS, seconds=1.0)
    zero.capture.input_range = 0
    t60 = TA._part("t60", TA._sine(level=-60.0), SimulatedDac(**dict(dac, noise_v=2e-5)), fs=FS)
    t60.capture.input_range = 0
    return {"zero": zero, "t60": t60}


def _whole(noise=-116.0, harm=-140.0):
    """Figures at every distance a tone here can have, so that only where they stand decides."""
    return Characterisation(noise_dbv={f"0|{FS}": {"L": noise, "R": noise}},
                            harmonics={f"0|{u}": {c: {str(h): harm for h in range(2, 21)} for c in "LR"} for u in range(0, 100, 2)},
                            mains_dbv={f"0|{FS}": {"50": {c: [noise - 20.0] * 5 for c in "LR"}}}).to_json()


CASES = (("aes17.dynamic_range", "dynamicRange", "t60", TA._inp, {"l2": 2.0, "record": {"l2BasisRange": {"": 0}}}),
         ("aes17.idle_noise", "idleNoise", "zero", TA._inp, {"l2": 2.0}),
         ("aes17more.power_line", "powerLine", "zero", TM._inp, {}),
         ("checks.k1_analyzer", "k1Thdn:t60", "t60", TK._inp, {"l2": 2.0}),
         ("checks.k1_analyzer", "k1DynamicRange", "t60", TK._inp, {"l2": 2.0}),
         ("spectra.x2_figures", "snr", "t60", TS._inp, {"l2_v": 2.0, "l1_dbfs": 0.0}),
         ("spectra.x2_figures", "sinad", "t60", TS._inp, {"l2_v": 2.0, "l1_dbfs": 0.0}),
         ("lowlevel.x26_own_noise", "ownNoise:t60", "t60", TL._inp, {"l2_v": 2.0, "l1_dbfs": 0.0}))


@pytest.mark.parametrize("proc, key, part, make, kw", CASES)
def test_ten_db_before_the_input_takes_ten_db_off_the_margin(parts, proc, key, part, make, kw):
    def read(noise, ext):
        res = meas.run(proc, _put(make({part: parts[part]}, analyzer=_whole(noise), **kw), ext))
        r = res.reading(key, "L")
        assert r is not None and not r.is_dash, (key, [x.key for x in res.readings])
        return r
    plain = read(-116.0, 0.0).standing
    assert plain.word == "verified" and plain.margin_db > 9.55, plain
    # with nothing before the inputs, the figure is the one it was
    for ext in (-10.0, -20.0):
        st = read(-116.0, ext).standing
        by_hand = read(-116.0 - ext, 0.0).standing                 # an analyzer that much noisier, nothing before it
        assert st.margin_db == pytest.approx(by_hand.margin_db, abs=1e-6) and st.word == by_hand.word, (ext, st, by_hand)
        assert st.margin_db < plain.margin_db - 5.0, (ext, st)
    # a gain before the input never makes it easier
    assert read(-116.0, 20.0).standing.margin_db == pytest.approx(plain.margin_db, abs=0.05)
    got = read(-116.0, None)
    assert got.standing.word == "not judged", got.standing


@pytest.mark.parametrize("proc, key, part, make, kw", [c for c in CASES if c[1] not in ("powerLine", "sinad")])
def test_a_run_that_did_not_save_the_gain_says_so(parts, proc, key, part, make, kw):
    st = meas.run(proc, _put(make({part: parts[part]}, analyzer=_whole(), **kw), None)).reading(key, "L").standing
    assert "did not save whether a preamplifier or an attenuator was connected before them" in st.text, st.text


def test_the_power_line_figure_says_the_gain_was_not_saved(parts):
    r = meas.run("aes17more.power_line", _put(TM._inp({"zero": parts["zero"]}, analyzer=_whole()), None)).reading("powerLine", "L")
    assert any("did not save whether a preamplifier or an attenuator" in d for d in r.departures), r.departures


def test_a_harmonic_behind_an_attenuator_is_judged_by_the_analyzers_at_its_input():
    """The DAC's third harmonic at -100 dBc of a tone 4 dB under the range; the analyzer's own is -120 dBc down to there and
    -103 dBc 10 dB further down: 20 dB clear with nothing before the input, 3 dB behind 10 dB of attenuation."""
    a3 = 4.0 * 10.0 ** (-100.0 / 20.0) / (10.0 ** (-10.0 / 20.0)) ** 2
    part = TA._part("t1", TA._sine(level=-10.0), SimulatedDac(filter="sharp", noise_v=1e-6, a3=a3), fs=FS, rng=0)
    rows = {3: -120.0, 4.5: -120.0, 14: -103.0}
    char = Characterisation(noise_dbv={f"0|{FS}": {"L": -116.0, "R": -116.0}}, harmonics={
        f"0|{u}": {c: {str(h): v if h == 3 else -140.0 for h in range(2, 21)} for c in "LR"} for u, v in rows.items()}).to_json()
    for ext, margin, word in ((0.0, 20.0, "verified"), (-10.0, 3.0, "interval")):
        for proc, key in (("aes17.thdn", "h3"), ("checks.k1_analyzer", "k1H3:t1")):
            make = TA._inp if proc.startswith("aes17") else TK._inp
            r = meas.run(proc, _put(make({"t1": part}, l2=2.0, analyzer=char), ext)).reading(key, "L")
            assert r.standing.margin_db == pytest.approx(margin, abs=0.3) and r.standing.word == word, (ext, proc, r.standing)


def test_a_loud_tone_behind_an_attenuator_is_no_easier_to_verify_than_it_was():
    """2 V at the device, 6 dB over the 0 dBV range's name, reads 14 dB under it behind 20 dB. Its harmonics were judged
    against nothing before, and still are; the words say why."""
    part = TA._part("t0", TA._sine(level=0.0), SimulatedDac(filter="sharp", noise_v=2e-6, a3=1e-3), fs=FS, rng=0)
    res = meas.run("aes17.thdn_vs_level", _put(TA._inp({"lvl:0": dataclasses.replace(part, name="lvl:0")}, l2=2.0, analyzer=_whole()), -20.0))
    assert res.reading("thdnLevel:0", "L").standing.word in ("not judged", "limited by the analyzer")
    r = meas.run("aes17.thdn", _put(TA._inp({"t1": part}, l2=2.0, analyzer=_whole()), -20.0)).reading("h3", "L")
    assert r.standing.word == "not judged" and "with nothing connected before the inputs" in r.standing.text, r.standing
    assert "held from" not in r.standing.text, r.standing
