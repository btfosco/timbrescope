"""Multitone tone density (imd.mtDensity, owner-19nov-mt2): three tones to an octave, the default, is the signal as it
always was, bit for bit; six and twelve keep every property the analysis rests on (each tone on a bin twice an odd
number, so second-order products land on multiples of 4, third-order between the tones, the odd bins the noise alone),
the gates hold their false-alarm rate with more stretches, and the setting reaches the run, its record and its words."""
import math

import numpy as np
import pytest

from app import engine  # noqa: F401  (imports imd in order)
from app import imd
from app import settings as ST

# the default plan and signal before the setting existed: sum of bin x (index + 1), crest factor (dB), RMS ratio
STORED = {(48000, 32768): (1801756, 11.748122738, 0.365686443661),
          (48000, 65536): (3603400, 11.638544815, 0.370329029524),
          (48000, 262144): (14413720, 13.92177279, 0.284725496096),
          (96000, 32768): (900772, 11.006778856, 0.398268588606),
          (192000, 32768): (451328, 10.376979351, 0.428219095956),
          (192000, 262144): (3603400, 11.638544488, 0.370329043489)}
BINS_48K_64K = [26, 34, 42, 54, 70, 86, 110, 138, 174, 218, 274, 342, 434, 546, 686, 862, 1086, 1370, 1722, 2170, 2730,
                3438, 4326, 5450, 6858, 8634, 10870, 13686, 17230, 21690, 27306]


def test_the_default_is_three_to_an_octave_and_unchanged():
    assert ST.defaults()["imd"]["mtDensity"] == 3
    assert imd.mt_density({}) == 3 and imd.mt_density(None) == 3 and imd.mt_density({"mtDensity": "12"}) == 12
    assert imd.periodic_plan("Multitone", 48000, 65536)["bins"] == BINS_48K_64K
    for (fs, n), (fp, crest, ratio) in STORED.items():
        for plan in (imd.periodic_plan("Multitone", fs, n), imd.periodic_plan("Multitone", fs, n, 3)):
            assert sum(k * (i + 1) for i, k in enumerate(plan["bins"])) == fp
            x, _ = imd.periodic_wave("Multitone", plan, n)
            assert round(20 * math.log10(1 / float(np.sqrt(np.mean(x ** 2)))), 9) == crest
        assert round(imd.rms_ratio({"std": "Multitone", "fft": n}, fs), 12) == ratio
        assert round(imd.rms_ratio({"std": "Multitone", "fft": n, "mtDensity": 3}, fs), 12) == ratio


@pytest.mark.parametrize("d", (3, 6, 12))
def test_each_density_on_allowed_bins_and_spaced_as_asked(d):
    count = {3: 31, 6: 61, 12: 121}[d]
    for fs in (48000, 96000, 192000):
        for n in (32768, 65536, 131072, 262144):
            hz = fs / n
            ks = np.asarray(imd.periodic_plan("Multitone", fs, n, d)["bins"])
            assert len(ks) == count
            assert np.all(ks % 4 == 2) and np.all(np.diff(ks) >= 4)            # twice an odd number, apart
            assert ks[0] >= 6 and ks[-1] * hz <= 20000 + 4 * hz
            # each tone on the bin nearest its target, or, where the coarse bins put that at or below the tone before, 4 bins
            # above it (the low-end rule: equal steps)
            want = np.asarray([max(6, 4 * int(round((f / hz - 2) / 4)) + 2) for f in np.geomspace(20, 20000, count)])
            assert ks[0] == want[0] and np.all(ks >= want)
            for i in range(1, count):
                assert ks[i] == want[i] or (want[i] <= ks[i - 1] + 4 and ks[i] == ks[i - 1] + 4), (fs, n, i)
            # and the tones' own targets keep the spacing asked for: 1/d of an octave, all the way up
            assert np.allclose(np.diff(np.log2(np.geomspace(20, 20000, count))) * d, 1.0, atol=0.004)


@pytest.mark.parametrize("d", (6, 12))
def test_products_classified_at_each_density(d):
    fs, n = 48000, 65536
    plan = imd.periodic_plan("Multitone", fs, n, d)
    x, rms = imd.periodic_wave("Multitone", plan, n)
    x = 0.5 * x
    rng = np.random.default_rng(3)

    def run(a2, a3):
        y = x + a2 * x ** 2 + a3 * x ** 3 + 1e-6 * rng.standard_normal(n)
        return imd.analyse_periodic(y, fs, "Multitone", plan, 0.5 * rms, 12.0)
    r2 = run(0.003, 0.0)
    assert r2["even"] is not None and (r2["odd"] is None or r2["odd"] < r2["even"] - 20)
    s = [x_ for x_ in r2["segments"] if x_["td"] is not None]
    assert len(s) > len(plan["bins"]) // 2
    assert all(x_["even"] is not None and (x_["odd"] is None or x_["odd"] < x_["even"] - 20) for x_ in s)
    r3 = run(0.0, 0.01)
    assert r3["odd"] is not None and (r3["even"] is None or r3["even"] < r3["odd"] - 20)
    s = [x_ for x_ in r3["segments"] if x_["td"] is not None and x_["odd"] is not None]
    assert len(s) > len(plan["bins"]) // 2
    assert all(x_["even"] is None or x_["even"] < x_["odd"] - 20 for x_ in s)
    assert len(r3["segments"]) == len(plan["bins"]) - 1 and len(r3["bands"]) == len(plan["bins"]) - 2


@pytest.mark.parametrize("d", (6, 12))
def test_a_clean_device_shows_no_products_at_each_density(d):
    """The gates count every stretch's td, even and odd and the band's: with 60 or 120 stretches a clean channel still
    shows a noise-made product about once in 2000 runs, as at three to an octave (the rate is set for one in 1000 across
    both channels; the stretches and the tones' bands are gated apart), on the coarse bins where the lowest stretches
    are narrowest (one product bin each). 3 in 5500 runs showed one at six to an octave; in 400, at most 2 may."""
    fs, n = 192000, 32768
    plan = imd.periodic_plan("Multitone", fs, n, d)
    x, rms = imd.periodic_wave("Multitone", plan, n)
    shown = 0
    for seed in range(400):
        r = imd.analyse_periodic(0.3 * x + 3e-6 * np.random.default_rng(seed).standard_normal(n), fs, "Multitone", plan,
                                 0.3 * rms, 12.0)
        shown += any(s[k] is not None for s in r["segments"] + r["bands"] for k in ("td", "even", "odd")) or \
            any(r[k] is not None for k in ("td", "even", "odd"))
    assert shown <= 2


def _run(patch, rate=48000):
    from qa403 import QA403
    from qa403.fake import FakeAnalyzer
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, seed=5)
    qa = QA403(fake, sample_rate=rate, relock_s=0, settle_s=0.0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"imd": dict({"std": "Multitone", "level": -10.0, "mtExtra": "Off"}, **patch)})
    raw = imd.acquire(engine.Ctx(qa, s))
    return raw, s


def test_the_run_plays_and_records_the_density():
    from app.readings import readings_rows
    raw, s = _run({"fft": 262144, "mtDensity": 12})
    r = imd.analyse(raw, s)
    assert r["tonesN"] == 121 and r["mtDensity"] == 12
    assert raw.meta["plan"]["density"] == 12 and len(raw.meta["plan"]["bins"]) == 121
    x, _ = imd.periodic_wave("Multitone", raw.meta["plan"], 262144)
    assert abs(r["crestDb"] - 20 * math.log10(1 / float(np.sqrt(np.mean(x ** 2))))) < 0.01
    assert not any("equal steps" in c["text"] for c in r["checks"])           # 0.18 Hz bins keep twelve to an octave
    assert raw.meta["plan"]["pushedTo"] == 0
    rows = {row[0]: row for row in readings_rows("imd", r, s["imd"])}
    assert rows["  tones played"][1].startswith("121, 12 to an octave, ")
    # an old run, from before the setting: its plan has no density, and it reads as three to an octave
    raw3, s3 = _run({"fft": 32768})
    del raw3.meta["plan"]["density"]
    r3 = imd.analyse(raw3, s3)
    assert r3["mtDensity"] == 3 and r3["tonesN"] == 31


def test_the_load_rating_follows_the_signal_played():
    """The power a load takes is the level's times rms_ratio squared: at each density the ratio is that of the signal
    acquire builds, not the default's."""
    for d in (6, 12):
        g = {"std": "Multitone", "fft": 65536, "mtDensity": d}
        x, _ = imd.periodic_wave("Multitone", imd.periodic_plan("Multitone", 48000, 65536, d), 65536)
        played = float(np.sqrt(np.mean(x ** 2))) * math.sqrt(2)          # the unit's peak is 1
        assert abs(imd.rms_ratio(g, 48000) - played) < 1e-9
        assert abs(imd.rms_ratio(g, 48000) - imd.rms_ratio({"std": "Multitone", "fft": 65536}, 48000)) > 0.01


def test_the_low_end_rule_is_said_with_the_size_that_keeps_the_spacing():
    """On bins too coarse for the density the lowest tones fall in equal steps of 4 bins: the check says so, up to where,
    and names the FFT size that keeps the spacing, or that none offered does at this rate."""
    raw, s = _run({"fft": 65536, "mtDensity": 12})
    r = imd.analyse(raw, s)
    t = [c["text"] for c in r["checks"] if "equal steps" in c["text"]]
    assert len(t) == 1 and "a twelfth of an octave" in t[0] and " up to 98.1 Hz " in t[0] and "128k at 48 kHz" in t[0], t
    raw, s = _run({"fft": 131072, "mtDensity": 12})
    assert not any("equal steps" in c["text"] for c in imd.analyse(raw, s)["checks"])
    raw, s = _run({"fft": 65536, "mtDensity": 12}, rate=192000)
    r = imd.analyse(raw, s)
    t = [c["text"] for c in r["checks"] if "equal steps" in c["text"]]
    assert len(t) == 1 and "no FFT size offered" in t[0], t
    # three to an octave keeps its threshold and its words: no check at 48 kHz on 32k
    raw, s = _run({"fft": 32768})
    assert not any("equal steps" in c["text"] for c in imd.analyse(raw, s)["checks"])
