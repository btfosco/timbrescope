"""Adds the analysis-option tables to the v2 mockup's data (mockup_v2_data.json, key "opt"), from the raw recordings
of 9 Nov 2026, so the mockup's window, band, weighting, harmonic-limit and mains options show real numbers.

For each window and each channel of the 1 kHz balanced reference (sweeps.npz ref_left / ref_right, 128k) and of the
settled noise floor (noise_settled.npz, 32k):
  - the spectrum as 640 log-spaced columns, 10 Hz - 24 kHz, max and min per column, dB x 10 (as the existing data);
  - per weighting (none, A, C): the fundamental's power and harmonics 2..23 (dBc), and the cumulative power of
    everything else (outside +/-10 Hz of the tone) at the grid frequencies, so any band's THD+N, level and SNR are
    differences of two numbers: the mockup works them out as the options change.
It also copies each level-sweep step's level and ranges from results.json, and takes the stepped frequency sweep
from the hardware run of 10 Nov 2026 (captures/2026-11-10_stepped_sweeps).
The script checks itself: the tables reproduce analyse_tone and analyse_noise at the preset bands to 0.01 dB, and the
Hann columns reproduce the columns already in the data.

    python3 mockup/v2/build_option_data.py
"""
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
from qa403 import measure as M  # noqa: E402

FS = 48000
CAP = os.path.join(ROOT, "captures", "2026-11-09_balanced_stereo")
DATA = os.path.join(HERE, "mockup_v2_data.json")
WINDOWS = {"rect": "rect", "bartlett": "bartlett", "hamming": "hamming", "hann": "hann", "bh": "blackmanharris",
           "flattop": "flattop"}
WEIGHTS = ("none", "A", "C")
F0 = 1000.1220703125
NOTCH_HZ = 10.0
MAX_H = 23


def grid():
    g = set([5.0, 10.0, 20.0, 22.0, 400.0, 20000.0, 22000.0, 24000.0])
    k = 0
    while 5 * 2 ** (k / 12) < 24000:
        g.add(round(5 * 2 ** (k / 12), 2))
        k += 1
    return np.array(sorted(g))


GRID = grid()


def columns(sp, cols, fmin, fmax):
    """Max and min of the bins' dBV in each of `cols` log-spaced columns; an empty column takes its nearest bin."""
    edges = fmin * (fmax / fmin) ** (np.arange(cols + 1) / cols)
    db = 20 * np.log10(np.maximum(sp.amp, 1e-12))
    mx, mn = [], []
    for i in range(cols):
        a, b = np.searchsorted(sp.f, edges[i]), np.searchsorted(sp.f, edges[i + 1])
        if b > a:
            seg = db[a:b]
        else:
            c = np.sqrt(edges[i] * edges[i + 1])
            seg = db[[int(np.argmin(np.abs(sp.f - c)))]]
        mx.append(int(round(10 * seg.max())))
        mn.append(int(round(10 * seg.min())))
    return mx, mn


def cumulative(f, pwr, exclude):
    """The power in each grid interval [g_i, g_i+1) (bin 0 and the excluded bins left out), in dB to 3 decimals.
    Stored per interval rather than as a running total, so a narrow band high up isn't the difference of two big
    rounded numbers (the right channel's DC settling puts a lot of power below 20 Hz)."""
    p = np.where(exclude, 0.0, pwr)
    p[0] = 0.0
    c = np.concatenate([[0.0], np.cumsum(p)])
    idx = np.searchsorted(f, GRID, side="left")          # bins with f < g
    seg = np.diff(c[idx])
    return [round(float(10 * np.log10(x)), 3) if x > 0 else -400.0 for x in seg]


def interp_cum(seg, g):
    """The mockup's own lookup: the running total of the intervals, interpolated linearly within an interval."""
    total = np.concatenate([[0.0], np.cumsum(10 ** (np.array(seg) / 10))])
    return float(np.interp(g, GRID, total))


def tone_tables(x, win):
    sp = M.spectrum(x, FS, win)
    lobe = M._LOBE[win]
    k0 = int(round(F0 / sp.bin_hz))
    near = (np.abs(sp.f - sp.f[k0]) <= max(NOTCH_HZ, (lobe + 1) * sp.bin_hz)) & (sp.f > 0)
    out = {}
    for wt in WEIGHTS:
        g = M.weighting_gain(wt, sp.f)
        pw = sp.pwr * g
        p1 = float(pw[max(k0 - lobe, 1):k0 + lobe + 1].sum())
        pn = float(pw[near].sum())                          # the notch: what level, THD+N and SNR use as the tone
        hs = []
        for h in range(2, MAX_H + 1):
            k = h * k0
            hs.append(round(float(10 * np.log10(pw[k - lobe:k + lobe + 1].sum() / p1)), 2))
        out[wt] = {"p1": round(float(10 * np.log10(p1)), 4), "pn": round(float(10 * np.log10(pn)), 4), "h": hs,
                   "cum": cumulative(sp.f, pw, near)}
    return sp, out


def js_tone(t, lo, hi, max_h=None):
    """What the mockup computes from the tables."""
    p1, pn = 10 ** (t["p1"] / 10), 10 ** (t["pn"] / 10)
    rest = interp_cum(t["cum"], hi) - interp_cum(t["cum"], lo)
    top = int(hi // F0)
    orders = range(2, (min(top, max_h) if max_h else top) + 1)
    ph = sum(10 ** (t["h"][h - 2] / 10) * p1 for h in orders)
    ph_band = sum(10 ** (t["h"][h - 2] / 10) * p1 for h in range(2, top + 1))
    return dict(level=10 * np.log10(pn + rest), thd=10 * np.log10(ph / p1), thdn=10 * np.log10(rest / pn),
                snr=10 * np.log10(pn / (rest - ph_band)))


def noise_tables(x, win):
    sp = M.spectrum(x, FS, win)
    out = {}
    for wt in WEIGHTS:
        pw = sp.pwr * M.weighting_gain(wt, sp.f)
        out[wt] = {"cum": cumulative(sp.f, pw, np.zeros_like(pw, dtype=bool))}
    lines = {}
    for mains in (50, 60):
        r = M.analyse_noise(x, FS, mains_hz=mains, window_name=win)
        lines[str(mains)] = [[l.freq_hz, round(l.level_dbv, 1), round(l.above_noise_db, 1)] for l in r.lines]
    return sp, out, lines


def main():
    d = json.load(open(DATA))
    sw = np.load(os.path.join(CAP, "sweeps.npz"))
    nz = np.load(os.path.join(CAP, "noise_settled.npz"))
    ref = {"L": sw["ref_left"].astype(float), "R": sw["ref_right"].astype(float)}
    noi = {"L": nz["left"].astype(float), "R": nz["right"].astype(float)}
    opt = {"grid": [float(g) for g in GRID], "f0": F0, "tone": {}, "noise": {}}
    worst = 0.0
    for key, win in WINDOWS.items():
        tw, nw = {"spec": {}}, {"spec": {}}
        for c in "LR":
            sp, tab = tone_tables(ref[c], win)
            tw[c] = tab
            tw["spec"][c + "mx"], tw["spec"][c + "mn"] = columns(sp, d["cols"], d["fmin"], d["fmax"])
            for (lo, hi), wt in [((20, 20000), "none"), ((22, 22000), "none"), ((20, 20000), "A"), ((20, 20000), "C"),
                                 ((10, 24000), "none")]:
                want = M.analyse_tone(ref[c], FS, F0, lo=lo, hi=hi, window_name=win, weighting=wt)
                got = js_tone(tab[wt], lo, hi)
                for name, a, b in (("level", got["level"], want.level_dbv), ("thd", got["thd"], want.thd_db),
                                   ("thdn", got["thdn"], want.thdn_db), ("snr", got["snr"], want.snr_db)):
                    if abs(a - b) > 0.01:
                        print(f"  differs: {key} {c} {lo}-{hi} {wt} {name}: tables {a:.4f}, engine {b:.4f}")
                    worst = max(worst, abs(a - b))
            if key == "hann":
                assert tw["spec"][c + "mx"] == d["spec"]["stereo"][c + "mx"] or \
                    np.max(np.abs(np.array(tw["spec"][c + "mx"]) - d["spec"]["stereo"][c + "mx"])) <= 1, "columns differ"
            sp, tab, lines = noise_tables(noi[c], win)
            nw[c] = dict(tab, lines=lines)
            nw["spec"][c + "mx"], nw["spec"][c + "mn"] = columns(sp, d["cols"], d["fmin"], d["fmax"])
            for wt in WEIGHTS:
                r = M.analyse_noise(noi[c], FS, window_name=win)
                if wt == "none":
                    got = 10 * np.log10(interp_cum(tab["none"]["cum"], 20000) - interp_cum(tab["none"]["cum"], 20))
                    worst = max(worst, abs(got - r.rms_dbv))
                if wt == "A":
                    got = 10 * np.log10(interp_cum(tab["A"]["cum"], 20000) - interp_cum(tab["A"]["cum"], 20))
                    worst = max(worst, abs(got - r.a_weighted_dbv))
        opt["tone"][key], opt["noise"][key] = tw, nw
    print(f"tables against the engine: worst difference {worst:.4f} dB")
    assert worst < 0.01
    for key in WINDOWS:
        print(f"  {key:9s}", "  ".join(
            f"{c}: THD {js_tone(opt['tone'][key][c]['none'], 20, 20000)['thd']:7.1f}  THD+N "
            f"{js_tone(opt['tone'][key][c]['none'], 20, 20000)['thdn']:7.1f}  level "
            f"{js_tone(opt['tone'][key][c]['none'], 20, 20000)['level']:+.4f}" for c in "LR"))
    d["opt"] = opt
    # Each step's level and ranges for the stepped-sweep views and table (the data had THD and THD+N only).
    res = json.load(open(os.path.join(CAP, "results.json")))
    for row, src in zip(d["tvf"], res["thdn_vs_frequency"]):
        assert abs(row["f"] - src["f"]) < 0.1
        for c in "LR":
            row[c]["level"] = round(src[c]["level_dbv"], 4)
    for row, src in zip(d["tvl"], res["thdn_vs_level"]):
        assert row["lvl"] == src["set_dbv"]
        row["rin"], row["rout"] = src["input_range"], src["output_range"]
        for c in "LR":
            row[c]["level"] = round(src[c]["level_dbv"], 4)
    # The stepped frequency sweep of 10 Nov 2026 (scripts/stepped_check.py) replaces the 15-step sweep of 9 Nov: 31 ISO
    # third-octave points 20 Hz - 20 kHz, with phase (at the measured delay, 46.3036 frames), SNR and H2-H5 per step.
    st = json.load(open(os.path.join(ROOT, "captures", "2026-11-10_stepped_sweeps", "results.json")))
    rnd = lambda v, k: None if v is None else round(float(v), k)
    d["tvf"] = [dict(f=round(r["f"], 3), rin=r["input_range"], tries=r["tries"],
                     **{c: dict(level=rnd(r[c]["level"], 4), gain=rnd(r[c]["gain"], 4), phase=rnd(r[c]["phase_at_46_3036"], 4),
                                thd=rnd(r[c]["thd"], 2), thdn=rnd(r[c]["thdn"], 2), snr=rnd(r[c]["snr"], 2),
                                h=[rnd(v, 2) for v in r[c]["h2_h5"]]) for c in "LR"})
                for r in st["frequency_sweep"]["rows"]]
    d["times"] = {"stereo": "9 Nov 21:51", "fr": "9 Nov 21:51", "tvl": "9 Nov 21:52", "noise": "9 Nov 21:53",
                  "unbal": "9 Nov 21:01", "trial": "9 Nov 19:57", "tvf": "10 Nov " + st["started"][11:16]}
    with open(DATA, "w") as f:
        json.dump(d, f, separators=(",", ":"))
    print(f"wrote {DATA}: {os.path.getsize(DATA) / 1024:.0f} KB")


if __name__ == "__main__":
    main()
