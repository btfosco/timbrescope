"""Noise modulation (Fielder; Cabot, Fundamentals of Modern Audio Measurement): the noise in each third-octave band at
every step of a level sweep, the tone and its harmonics left out, and how far each band moves over the levels."""
import math

import numpy as np
import pytest

from app import engine as E
from app import settings as ST
from qa403 import sweep as SW

FS = 48000
N = 16384
F_TYPED = 40.0


def sweep(noise_of_level, f=40.0, levels=range(-40, 1, 5), avg=4, h3=-80.0, range_of_level=lambda lv: 0):
    """A level sweep's raw record: each step the tone (bin-centred), its third harmonic, and white noise whose level
    the function gives against the step's level."""
    fb = round(f / (FS / N)) * FS / N
    steps = []
    rng = np.random.default_rng(7)
    for lv in levels:
        t = np.arange(N * avg) / FS
        a = math.sqrt(2) * 10 ** (lv / 20)
        x = a * np.sin(2 * np.pi * fb * t) + a * 10 ** (h3 / 20) * np.sin(2 * np.pi * 3 * fb * t)
        x = x + rng.normal(0, 10 ** (noise_of_level(lv) / 20), len(t))
        steps.append(SW.Step(set_value=float(lv), freq_hz=fb, level_dbv=float(lv), input_range=range_of_level(lv), output_range=None, readings={},
                             raw=(x, x, 0), n=N, averages=avg))
    # meta f is the frequency as typed, each step's its own as played (bin-centred), as acquire_tvl records them
    return E._stepped_raw("tvl", FS, SW.SweepResult("level", steps), {"f": float(F_TYPED), "channels": "LR", "drive": None}), fb


def test_steady_noise_barely_moves_and_the_tone_and_its_harmonics_are_left_out():
    raw, fb = sweep(lambda lv: -100.0)                      # -100 dBV of white noise at every level
    s = ST.validate_patch(ST.defaults(), {"tvl": {"freq": fb, "from": -40, "to": 0, "step": 5, "fft": N, "avg": 4}})
    nm = E.analyse_tvl(raw, s)["noiseMod"]
    L = nm["L"]
    assert nm["f"][0] == 20 and nm["f"][-1] == 20000 and len(L["bands"]) == 9
    # a third octave of white noise: its share of 24 kHz, whatever the tone's level (the tone at 40 Hz and H3 at 120 Hz out)
    k1 = nm["f"].index(1000)
    assert L["bands"][-1][k1] == pytest.approx(-100 + 10 * math.log10(1000 * (2 ** (1 / 6) - 2 ** (-1 / 6)) / 24000), abs=1.0)
    assert L["bands"][-1][nm["f"].index(40)] is None and L["bands"][-1][nm["f"].index(125)] < -110      # the tone's band: nothing left; H3 gone
    # chance alone: the worst of fifteen bands, each moving by up to about its chance figure
    assert L["worst"]["db"] < 2.0 and L["worst"]["db"] <= 2 * L["worst"]["chanceDb"] and L["from"] >= 400
    assert all(c is None or c > 0 for c in L["chance"]) and L["chance"][nm["f"].index(50)] > 2                  # few bins: much


def test_noise_that_rises_with_the_signal_is_named():
    raw, fb = sweep(lambda lv: -100.0 + max(0.0, lv + 20) * 0.4)    # 8 dB more noise at 0 dBV than under -20 dBV
    s = ST.validate_patch(ST.defaults(), {"tvl": {"freq": fb, "from": -40, "to": 0, "step": 5, "fft": N, "avg": 4}})
    r = E.analyse_tvl(raw, s)
    assert r["noiseMod"]["L"]["worst"]["db"] == pytest.approx(8.0, abs=1.2)
    from app import readings
    assert any(row[0].startswith("Noise modulation") and "dB at" in row[1] for row in readings.readings_rows("tvl", r))
    pytest.importorskip("matplotlib")
    from app import plots
    assert plots.render_png("tvl", r, ST.validate_patch(s, {"tvl": {"show": "Noise modulation"}}), width=500, height=300)[:4] == b"\x89PNG"


def test_the_mask_follows_the_tone_as_played_not_as_typed():
    # the harmonics of the played (bin-centred) tone walk away from multiples of the typed frequency: with the mask at
    # the typed one, H8 and up were summed as noise and read as tens of dB of modulation. Strong harmonics at every step:
    raw, fb = sweep(lambda lv: -110.0, h3=-60.0)
    assert fb != F_TYPED and raw.meta["f"] == F_TYPED
    s = ST.validate_patch(ST.defaults(), {"tvl": {"freq": F_TYPED, "from": -40, "to": 0, "step": 5, "fft": N, "avg": 4}})
    nm = E.analyse_tvl(raw, s)["noiseMod"]["L"]
    assert nm["worst"]["db"] < 2.0


def test_chance_is_the_spread_steady_noise_stays_under():
    # steady noise, 9 steps: the worst band must not beat what chance allows the worst of the bands counted (the old
    # chance figure, 3 sigma of one band, was beaten by steady noise about half the time)
    hits = 0
    for seed in range(4):
        raw, fb = sweep(lambda lv: -100.0, levels=range(-40, 1, 5))
        s = ST.validate_patch(ST.defaults(), {"tvl": {"freq": F_TYPED, "from": -40, "to": 0, "step": 5, "fft": N, "avg": 4}})
        w = E.analyse_tvl(raw, s)["noiseMod"]["L"]["worst"]
        assert w["chanceWorstDb"] >= w["chanceDb"] and w["excessDb"] == pytest.approx(w["db"] - w["chanceWorstDb"], abs=0.01)
        hits += w["excessDb"] > 0
    assert hits == 0
    per, worst = E.nm_chance([0.1, 0.2, None], 6)
    assert per[2] is None and 0.4 < per[0] < 0.55 and 0.8 < per[1] < 1.1 and worst >= per[1]


@pytest.mark.parametrize("avg", [1, 4])
def test_a_band_keeps_its_noise_with_a_low_tone_s_harmonics_taken_out(avg):
    # a 40 Hz tone's harmonics to fs/2 take out about half the bins: filled with the median of the bins round them (ln 2
    # of the mean for one spectrum), and the mask centred on the noisiest bin near each, every band read about 1 dB low
    on, off = {fc: [] for fc in (125, 1000, 8000)}, {fc: [] for fc in (125, 1000, 8000)}
    for seed in range(250):
        x = np.random.default_rng(seed).normal(0, 1e-5, N * avg)
        a, _ = E.noise_bands(x, FS, 0.0, N, avg, "hann")
        b, _ = E.noise_bands(x, FS, 40.0, N, avg, "hann")
        for fc in on:
            k = E.NM_BANDS.index(fc)
            off[fc].append(10 ** (a[k] / 10))
            on[fc].append(10 ** (b[k] / 10))
    for fc in on:
        assert 10 * math.log10(np.mean(on[fc]) / np.mean(off[fc])) == pytest.approx(0.0, abs=0.3 if avg == 1 else 0.2)


def test_a_sweep_across_input_ranges_keeps_the_spread_but_judges_nothing_against_chance():
    """window2-3: Auto moved up a range near the top, and the analyzer's own floor moved about 6 dB with it. The noise that
    moved is the analyzer's, not the device's: the spread stays as data, but no 'over chance' figure is given, and the check
    leads with what happened (the run line shows its first clause)."""
    # the floor steps 6 dB with the range, as the analyzer's does
    raw, fb = sweep(lambda lv: -100.0 + (6.0 if lv > -10 else 0.0), range_of_level=lambda lv: 6 if lv > -10 else 0)
    s = ST.validate_patch(ST.defaults(), {"tvl": {"freq": fb, "from": -40, "to": 0, "step": 5, "fft": N, "avg": 4}})
    r = E.analyse_tvl(raw, s)
    nm = r["noiseMod"]
    assert nm["ranges"] == [0, 6] and nm["rangesChanged"] is True
    w = nm["L"]["worst"]
    assert w["db"] == pytest.approx(6.0, abs=1.2) and w["excessDb"] is None and w["judged"] is False
    chk = [k for k in r["checks"] if "input range changed" in k["text"]]
    assert len(chk) == 1 and chk[0]["text"].startswith("The input range changed over the sweep (+0, +6 dBV): ")
    from app import readings
    rows = readings.readings_rows("tvl", r)
    excess = next(row for row in rows if "more than chance" in row[0])
    why = next(row for row in rows if "isn't judged" in row[0])
    assert excess[1:] == ["—", "—"] and why[1].startswith("the input range changed (+0, +6 dBV)")
    # one range: judged as before
    raw, fb = sweep(lambda lv: -100.0)
    nm = E.analyse_tvl(raw, s)["noiseMod"]
    assert nm["rangesChanged"] is False and nm["L"]["worst"]["excessDb"] is not None and "judged" not in nm["L"]["worst"]
