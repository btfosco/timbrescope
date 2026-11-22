"""Multitone distortion against frequency: each stretch between two tones read apart, even orders on multiples of 4,
odd orders on bins twice an odd number, the noise from the odd bins taken off; the stretches add, as powers, to about
the TD+N figure."""
import math

import numpy as np

from app import engine  # noqa: F401  (imports imd in order)
from app import imd

FS, N = 48000, 65536


def _run(a2=0.0, a3=0.0, noise=1e-7, seed=3):
    plan = imd.periodic_plan("Multitone", FS, N)
    x, rms = imd.periodic_wave("Multitone", plan, N)
    x = 0.5 * x
    y = x + a2 * x ** 2 + a3 * x ** 3 + noise * np.random.default_rng(seed).standard_normal(N)
    return imd.analyse_periodic(y, FS, "Multitone", plan, 0.5 * rms, 12.0), plan


def _sum_db(vals):
    return 10 * math.log10(sum(10 ** (v / 10) for v in vals))


def test_stretches_cover_the_band():
    r, plan = _run()
    s = r["segments"]
    assert len(s) == len(plan["bins"]) - 1
    assert s[0]["lo"] < 25 and s[-1]["hi"] > 17000
    assert all(a["hi"] == b["lo"] for a, b in zip(s, s[1:]))
    assert all(x["lo"] < x["hz"] < x["hi"] for x in s)


def test_clean_reads_noise_only():
    r, _ = _run(noise=1e-6)
    s = r["segments"]
    assert sum(x["td"] is not None for x in s) <= 1          # chance alone, at most one stretch
    tdn = _sum_db([x["tdn"] for x in s])
    assert abs(tdn - r["imd"]) < 0.5                          # the stretches add to the TD+N figure
    assert abs(_sum_db([x["noise"] for x in s]) - r["noise"]) < 0.5


def test_even_and_odd_orders_land_apart():
    r2, _ = _run(a2=0.003)
    s = [x for x in r2["segments"] if x["td"] is not None]
    assert len(s) > 20
    assert all(x["even"] is not None and (x["odd"] is None or x["odd"] < x["even"] - 20) for x in s)
    r3, _ = _run(a3=0.01)
    s = [x for x in r3["segments"] if x["td"] is not None and x["odd"] is not None]
    assert len(s) > 20
    assert all(x["even"] is None or x["even"] < x["odd"] - 20 for x in s)
    # the products in every stretch, added, make about the distortion figure
    assert abs(_sum_db([x["td"] for x in r3["segments"] if x["td"] is not None]) - r3["td"]) < 1.0


def test_even_plus_odd_is_the_products():
    r, _ = _run(a2=0.003, a3=0.01)
    for x in r["segments"]:
        if x["td"] is not None and x["even"] is not None and x["odd"] is not None:
            assert abs(_sum_db([x["even"], x["odd"]]) - x["td"]) < 0.01


def test_view_labels_keep_the_spectrums_notes():
    from app import plots, settings as ST
    s = ST.defaults()
    assert plots.view_label("imd", "imd") == "" and plots.view_label("imd", "mtdist") == "Distortion against frequency"
    assert plots.default_view("imd", s) == "imd"
    s["imd"].update(std="Multitone", mode="Single", view="Distortion against frequency")
    assert plots.default_view("imd", s) == "mtdist" and plots.view_setting("imd", s) == "Distortion against frequency"
    s["imd"]["std"] = "SMPTE"                                       # the view only applies to a multitone
    assert plots.default_view("imd", s) == "imd"


def test_f_tail_is_the_ratio_of_bin_means_tail():
    """imd2-3: one bin of noise over the mean of six is F(2, 12); its tail at 10 times, against a Monte Carlo of it."""
    rng = np.random.default_rng(7)
    ratio = rng.exponential(size=200000) / rng.exponential(size=(200000, 6)).mean(axis=1)
    mc = float((ratio > 10.0).mean())
    assert abs(imd.f_tail(10.0, 1, 6) - mc) < 0.1 * mc
    assert abs(imd.f_tail(imd.f_gate(1e-5, 3, 20), 3, 20) - 1e-5) < 1e-7


def test_wide_band_gate_is_quick_and_unchanged():
    """imd-03-b6-1: the band's gate at FFT 262144 (about 27000 product bins over as many noise bins) took 1 to 4 s on the
    first Multitone analysis, summing the F tail a term at a time over every bisection step, only to be replaced by the
    SEEN floor. It is now SEEN clear straight away there, and the tail is summed as an array, to the same value."""
    import math
    import time
    t = time.perf_counter()
    g = imd._mt_gate(31 * 3 * 2 + 1, 27011, 27013)                  # a size no other test asked for: not cached
    assert time.perf_counter() - t < 0.05                           # was 0.3 s and more for each such gate
    assert g == 1.0 + imd.SEEN
    assert imd.f_gate(1e-9, 27011, 27013) < 1.1                    # the quantile it skips: under the floor indeed
    for x, m, q in ((2.0, 3, 20), (1.3, 500, 800), (4.0, 100, 50), (50.0, 1, 3)):
        a = q / (q + m * x)
        old = sum(math.exp(math.lgamma(q + j) - math.lgamma(q) - math.lgamma(j + 1) + q * math.log(a) + j * math.log1p(-a))
                  for j in range(m))
        assert abs(imd.f_tail(x, m, q) - old) <= 1e-9 * old


def test_clean_multitone_shows_no_noise_made_products_in_a_stretch():
    """imd2-3: on a clean loopback a stretch read its noise as products in 47 % of runs on the 32k FFT and 19 % on the 64k
    (one product bin passed 4 times the noise 2 to 8 % of the time, per stretch and channel). The gate is now set for
    one noise-made product in 1000 measurements, every stretch and both channels together."""
    shown = 0
    for n in (32768, 65536):
        plan = imd.periodic_plan("Multitone", FS, n)
        x, rms = imd.periodic_wave("Multitone", plan, n)
        for seed in range(150):
            r = imd.analyse_periodic(0.3 * x + 3e-6 * np.random.default_rng(seed).standard_normal(n), FS, "Multitone", plan,
                                     0.3 * rms, 12.0)
            shown += any(s[k] is not None for s in r["segments"] for k in ("td", "even", "odd")) or \
                any(r[k] is not None for k in ("td", "even", "odd"))
    assert shown == 0


def test_clean_multitone_counts_no_noise_made_crosstalk_tone():
    """imd2-3: a tone's crosstalk counted at 8 times the noise round it, one bin against about 24: 0.1 % a tone and, over
    62 tones, a counted tone in 6 % of clean runs. The gate is now the F quantile for 0.1 % across every tone both ways."""
    fs, n = 48000, 32768
    plan = imd.periodic_plan("Multitone", fs, n)
    x, _ = imd.periodic_wave("Multitone", plan, n)
    counted = 0
    for seed in range(150):
        rng = np.random.default_rng(seed)
        quiet = [1e-6 * rng.standard_normal(n) for _ in range(2)]
        raw = engine.Raw("imd", fs, {"L": x[None, :], "R": x[None, :], "xLL": 0.3 * x, "xLR": quiet[0], "xRR": 0.3 * x,
                                     "xRL": quiet[1]}, {})
        xt = imd.multitone_extras(raw, plan, "LR")["crosstalk"]
        counted += any(v is not None for d in ("LR", "RL") for v in xt[d]["db"])
    assert counted == 0


def test_a_real_device_and_a_real_leak_still_read():
    """imd2-3: the stricter gates still read a device's products in every stretch (TD as before, -75.6 dB) and a real
    leak at every tone."""
    from app import settings as ST
    from qa403 import QA403
    from qa403.fake import FakeAnalyzer

    def run(**kw):
        fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, seed=5, **kw)
        qa = QA403(fake, sample_rate=48000, relock_s=0, settle_s=0.0)
        qa.connect()
        qa.arm(ST.CEILING_DBV, output="balanced")
        s = ST.validate_patch(ST.defaults(), {"imd": {"fft": 65536, "std": "Multitone", "level": -10.0}})
        return imd.analyse(imd.acquire(engine.Ctx(qa, s)), s)
    r = run(distortion=(1e-3, 1e-3))
    for c in "LR":
        ch = r["channels"][c]
        assert abs(ch["td"] - (-75.63)) < 0.5
        assert sum(x["td"] is not None for x in ch["segments"]) >= 25
    r = run(crosstalk_db_1k=-80.0)
    for d in ("LR", "RL"):
        assert sum(v is not None for v in r["crosstalk"][d]["db"]) >= 25


def test_each_tone_against_its_own_band_as_iec_60268_21_refers_it():
    """owner-19nov-mt1: the stretches were given against the tones' total only, 10 log 31 = 14.9 dB under the same
    distortion referred to the tone beside it. Each tone but the first and last now also has its band, from the tone
    before it to the tone after, against that tone: every unexcited line in the band summed, over the tone's power."""
    plan = imd.periodic_plan("Multitone", FS, N)
    x, rms = imd.periodic_wave("Multitone", plan, N)
    x = 0.5 * x
    y = x + 0.003 * x ** 2 + 0.01 * x ** 3 + 1e-6 * np.random.default_rng(3).standard_normal(N)
    r = imd.analyse_periodic(y, FS, "Multitone", plan, 0.5 * rms, 12.0)
    ks, b, s = plan["bins"], r["bands"], r["segments"]
    p = np.abs(np.fft.rfft(y - y.mean()) / (N / 2)) ** 2 / 2
    assert len(b) == len(ks) - 2
    for i, x_ in enumerate(b):
        assert x_["hz"] == round(ks[i + 1] * FS / N, 4) and x_["lo"] == s[i]["lo"] and x_["hi"] == s[i + 1]["hi"]
        lines = [k for k in range(ks[i] + 1, ks[i + 2]) if k != ks[i + 1]]
        exact = 10 * math.log10(p[lines].sum() / p[ks[i + 1]])
        assert abs(x_["tdn"] - exact) < 0.02, (i, x_["tdn"], exact)
        assert abs(x_["tone"] - 10 * math.log10(p[ks[i + 1]])) < 0.01
    # against one of 31 equal tones, about 10 log 31 higher than the two stretches against their total
    mid = b[14]
    both = _sum_db([s[14]["tdn"], s[15]["tdn"]])
    assert abs((mid["tdn"] - both) - 10 * math.log10(31)) < 0.3, (mid["tdn"], both)
    assert mid["td"] is not None and mid["even"] is not None and mid["odd"] is not None


def test_the_readings_and_the_plot_name_the_reference():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from app import plots, settings as ST
    from app.readings import readings_rows
    r, _ = _run(a2=0.003, a3=0.01)
    res = {"meas": "imd", "std": "Multitone", "mode": "Single", "humInTdn": True, "channels": {"L": r, "R": None}}
    g = dict(ST.defaults()["imd"], std="Multitone")
    rows = {row[0]: row for row in readings_rows("imd", res, g)}
    assert "  products, the worst stretch between two tones" in rows
    assert "  products, the worst band against the tone in it" not in rows
    g["mtRef"] = "Each tone"
    rows = {row[0]: row for row in readings_rows("imd", res, g)}
    assert "  products, the worst stretch between two tones" not in rows
    w = max(r["bands"], key=lambda x: x["td"])
    assert rows["  products, the worst band against the tone in it"][1].startswith(f"{w['td']:.1f} dB, ")
    assert "  all but the tones, the worst band against the tone in it" in rows
    s = ST.defaults()
    s["imd"].update(std="Multitone", view="Distortion against frequency", mtRef="Each tone")
    fig, ax = plt.subplots()
    plots.draw(ax, "imd", res, s, view="mtdist")
    assert ax.get_ylabel() == "dB against the tone in each band"
    assert any("IEC 60268-21" in t.get_text() for t in ax.get_legend().get_texts())
    plt.close(fig)
