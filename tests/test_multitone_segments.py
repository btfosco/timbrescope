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
