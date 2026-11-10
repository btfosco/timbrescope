"""The app's measurements: how each is acquired on the analyzer, and how its recordings are analysed.

Acquisition keeps the raw recordings (Raw), so every analysis setting (window, band, weighting, harmonics, smoothing,
reference, units) can be applied again later from the same data, without measuring again. Analysis is pure: Raw plus
settings in, a JSON-able result out (readings per channel, graph data, a one-line summary, the loopback check).

Levels are dBV at the device / at the inputs, gains dB, phases degrees, frequencies Hz, times seconds unless named."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np

from qa403 import measure as M
from qa403 import signals
from qa403 import sweep as SW
from qa403.sweep import LOOPBACK_DELAY_FRAMES, phase_against_generator

from .settings import CEILING_DBV, WINDOW_KEYS, wiring

COLS = 960                         # spectrum display columns, log-spaced from FMIN to fs/2
FMIN = 10.0
WAVE_MS = 10.0                     # the waveform view's span
MAX_FRAMES = 1 << 23               # averages x FFT size per measurement, 8M frames (32 MB a channel)
ISO3 = (20, 25, 31.5, 40, 50, 63, 80, 100, 125, 160, 200, 250, 315, 400, 500, 630, 800, 1000, 1250, 1600, 2000, 2500,
        3150, 4000, 5000, 6300, 8000, 10000, 12500, 16000, 20000)
LOOPBACK_GAIN_DB = 0.1             # a straight loopback reads within this of 0 dB
SWEEP_MARGIN = 2048                          # silent frames each side of a log sweep (signals.log_sweep)
SMOOTH_PER_OCTAVE = {"None": 96, "48": 48, "24": 24, "12": 12, "6": 6, "3": 3}


class Cancelled(Exception):
    pass


class MeasureError(Exception):
    pass


@dataclass
class Raw:
    meas: str
    fs: int
    arrays: Dict[str, np.ndarray]
    meta: Dict[str, Any] = field(default_factory=dict)


@dataclass
class Ctx:
    """What a measurement needs from the app while it runs."""
    qa: Any
    settings: dict
    should_stop: Callable[[], bool] = lambda: False
    progress: Callable[[int, int, str], None] = lambda k, n, msg: None

    def check(self) -> None:
        if self.should_stop():
            raise Cancelled("cancelled")


# -- shared helpers ---------------------------------------------------------------------------------------------------------
def num(v, dp: int = 4) -> Optional[float]:
    if v is None:
        return None
    v = float(v)
    return round(v, dp) if math.isfinite(v) else None


def band_of(g: dict, fs: int) -> Tuple[float, float]:
    b = g.get("band", "20-20k")
    lo, hi = {"20-20k": (20.0, 20000.0), "22-22k": (22.0, 22000.0), "10-24k": (10.0, 24000.0)}.get(b, (g.get("lo", 20.0), g.get("hi", 20000.0)))
    hi = min(hi, fs / 2 * 0.999)
    return float(lo), float(hi)


def weighting_of(g: dict) -> str:
    return {"None": "none", "A": "A", "C": "C"}.get(g.get("weight", "None"), "none")


def columns(f: np.ndarray, db: np.ndarray, fmax: float, cols: int = COLS, fmin: float = FMIN) -> Tuple[list, list]:
    """dB per bin -> the max and min in each log-spaced column, in tenths of a dB."""
    edges = fmin * (fmax / fmin) ** (np.arange(cols + 1) / cols)
    idx = np.searchsorted(f, edges)
    lo, hi = idx[:-1], idx[1:]
    mx, mn = np.empty(cols), np.empty(cols)
    full = hi > lo
    if full.any():
        end = int(hi[full][-1])
        mx[full] = np.maximum.reduceat(db[:end], lo[full])
        mn[full] = np.minimum.reduceat(db[:end], lo[full])
    if (~full).any():
        centre = np.sqrt(edges[:-1] * edges[1:])[~full]
        near = np.clip(np.round(centre / (f[1] - f[0])).astype(int), 0, len(f) - 1)
        mx[~full] = mn[~full] = db[near]
    return np.round(mx * 10).astype(int).tolist(), np.round(mn * 10).astype(int).tolist()


def spectrum_graph(sps: Dict[str, M.Spectrum], fs: int) -> dict:
    out = {"fmin": FMIN, "fmax": fs / 2, "cols": COLS}
    for c, sp in sps.items():
        db = 20 * np.log10(np.maximum(sp.amp, 1e-12))
        out[c + "mx"], out[c + "mn"] = columns(sp.f, db, fs / 2)
    return out


def waveform_graph(xs: Dict[str, np.ndarray], fs: int, dc_removed: bool = False) -> dict:
    n = int(WAVE_MS / 1000 * fs)
    step = max(1, n // 600)
    out = {"ms": WAVE_MS, "dt": step / fs}
    for c, x in xs.items():
        seg = np.asarray(x[:n], dtype=float)
        if dc_removed:
            seg = seg - float(np.mean(x))
        out[c] = [round(float(v), 9) for v in seg[::step]]
    return out


def dft_at(x: np.ndarray, f: float, fs: int) -> complex:
    w = M.window("hann", len(x))
    k = np.arange(len(x))
    return complex(np.sum(x * w * np.exp(-2j * np.pi * f * k / fs)))


def distinct_bins(pts: List[float], fs: int, n: int) -> List[float]:
    """Stepped tones are played bin-centred, so set points that round to the same FFT bin would measure one tone twice
    (20 and 21.19 Hz are both bin 14 of a 32k FFT at 48 kHz): keep the first of each."""
    seen, out = set(), []
    for f in pts:
        k = int(round(f * n / fs))
        if k >= 1 and k not in seen:
            seen.add(k)
            out.append(f)
    return out


def _sweep_checks(steps: List[dict], played: str) -> List[dict]:
    out = []
    unsettled = sum(1 for st in steps if st["settled"] is False)
    if unsettled:
        out.append({"level": "warn", "text": f"{unsettled} step(s) never settled."})
    no_thd = sum(1 for st in steps if any(st.get(c) and st[c]["thd"] is None and st[c]["thdn"] is not None for c in played))
    if no_thd:
        out.append({"level": "warn", "text": f"{no_thd} low step(s) are too few FFT bins up to tell harmonics from the "
                                             "fundamental, so they have no THD: a larger FFT per step fixes that."})
    return out


def step_points(g: dict, kind: str) -> List[float]:
    """The set points of a stepped sweep, as the settings describe them."""
    if kind == "tvl":
        a, b, st = g["from"], g["to"], abs(g["step"])
        n = int(math.floor(abs(b - a) / st + 1e-9)) + 1
        pts = [a + math.copysign(st * i, b - a) for i in range(min(n, 400))]
        if abs(pts[-1] - b) > 1e-9:
            pts.append(b)
        return [round(p, 6) for p in pts]
    lo, hi = g["start"], g["stop"]
    pts = g["ppo"] if kind == "fr" else g["pts"]
    if pts in ("ISO3", "ISO"):
        iso = ISO3 if pts == "ISO3" else ISO3[::2]
        return [f for f in iso if lo * 0.999 <= f <= hi * 1.001]
    per = {"1": 1, "3": 3, "6": 6, "12": 12}.get(pts)
    linear = kind == "tvf" and g.get("spacing") == "Linear"
    n = max(2, int(round(math.log2(hi / lo) * per)) + 1) if per else int(pts)
    if linear:
        return list(np.linspace(lo, hi, n))
    return list(np.geomspace(lo, hi, n))


def _range_for(qa, setting, expected_dbv: float) -> int:
    return SW.auto_range(expected_dbv) if setting == "Auto" else int(setting)


def _set_range(ctx: Ctx, rng: int) -> None:
    if ctx.qa.input_range != rng:
        ctx.qa.set_input_range(rng)


def _tone_waves(fs: int, n: int, f: float, dbv: float, chans: str, exact: bool):
    """Lead-in + n + tail frames of a tone on the playing channels; exact=True keeps the frequency as typed."""
    if exact:
        lead = signals.lead_frames(fs)
        x = np.sqrt(2) * 10 ** (dbv / 20) * np.sin(2 * np.pi * f * np.arange(2 * lead + n) / fs)
    else:
        x, f = signals.tone(f, dbv, fs, n)
    z = np.zeros_like(x)
    return (x if "L" in chans else None), (x if "R" in chans else None), f, z


def _record_tone(ctx: Ctx, n: int, f: float, dbv: float, chans: str, exact: bool):
    qa = ctx.qa
    if exact:
        left, right, f, _ = _tone_waves(qa.sample_rate, n, f, dbv, chans, True)
        rec = qa.record_waveform(n, left=left, right=right)
        rec.tone_hz, rec.tone_dbv = f, dbv
        return rec
    return qa.record(n, tone_hz=f, tone_dbv=dbv, channels=chans)


def _auto_measure_range(ctx: Ctx, f: float, dbv: float, chans: str, exact: bool) -> int:
    """Auto range for a tone: measure once on +42 dBV, then the most sensitive range with 3 dB to spare."""
    _set_range(ctx, 42)
    rec = _record_tone(ctx, 8192, f, dbv, chans, exact)
    lv = max(M.dbv(float(np.sqrt(np.mean((x - x.mean()) ** 2)))) for x in (rec.left, rec.right))
    return SW.auto_range(lv)


def loopback_check(settings: dict, gain_db: Optional[float], delay_frames: Optional[float] = None, fs: int = 48000) -> List[dict]:
    """After a run: does the result look like what the Session says is connected?"""
    if gain_db is None or not math.isfinite(gain_db):
        return []
    dut = settings["session"]["dut"]
    loopish = abs(gain_db) <= LOOPBACK_GAIN_DB
    ref = LOOPBACK_DELAY_FRAMES.get(fs)
    if delay_frames is not None and ref is not None:
        loopish = loopish and abs(delay_frames - ref) < 1.0
    if dut == "none":
        if loopish:
            return [{"level": "ok", "text": f"Reads like a straight loopback: gain {gain_db:+.3f} dB" + (f", delay {delay_frames:.2f} frames" if delay_frames is not None else "") + "."}]
        return [{"level": "warn", "text": f"The Session says nothing is connected, but the gain reads {gain_db:+.2f} dB" + (f" and the delay {delay_frames:.1f} frames" if delay_frames is not None else "") + ": is a device in the loop, or a cable missing?"}]
    if loopish:
        return [{"level": "warn", "text": f"A device is named, but this reads like a bare loopback (gain {gain_db:+.3f} dB): is the device in the loop?"}]
    return [{"level": "ok", "text": f"The device's gain: {gain_db:+.2f} dB."}]


# -- Level & distortion ----------------------------------------------------------------------------------------------------
def acquire_thd(ctx: Ctx) -> Raw:
    s, qa = ctx.settings, ctx.qa
    g, w = s["thd"], wiring(s["path"])
    fs = qa.sample_rate
    fft, n_avg = int(g["fft"]), int(g["avg"])
    if fft * n_avg > MAX_FRAMES:
        raise MeasureError(f"averages x FFT size is {fft * n_avg} frames; at most {MAX_FRAMES} (for example 64 x 128k)")
    tone = g["wave"] == "Sine"
    chans = w["channels"]
    exact = g["round"] == "Off"
    f = float(g["freq"]) if exact else signals.bin_centred(float(g["freq"]), fs, fft)
    dbv = float(g["level"])
    meta = {"tone": tone, "f": f if tone else None, "dbv": dbv if tone else None, "channels": chans if tone else None,
            "fft": fft, "avg": n_avg, "out_wiring": w["out"], "in_wiring": w["in"], "exact": exact}
    steps = 1 + (1 if g["range"] == "Auto" and tone else 0) + (2 if tone and g["xtalk"] == "On" and chans == "LR" else 0)
    ctx.progress(0, steps, "Setting the input range")
    if g["range"] == "Auto":
        rng = _auto_measure_range(ctx, f, dbv, chans, exact) if tone else 0
    else:
        rng = int(g["range"])
    _set_range(ctx, rng)
    ctx.check()
    per = max(1, min(n_avg, MAX_FRAMES // fft, max(1, (1 << 22) // fft)))
    blocks_l, blocks_r, starts, over = [], [], [], False
    while len(blocks_l) < n_avg:
        k = min(per, n_avg - len(blocks_l))
        ctx.progress(steps - 1 if not tone or g["xtalk"] == "Off" or chans != "LR" else steps - 3, steps,
                     f"Acquiring {len(blocks_l) + 1}–{len(blocks_l) + k} of {n_avg}")
        rec = _record_tone(ctx, k * fft, f, dbv, chans, exact) if tone else qa.record(k * fft)
        over = over or rec.overloaded
        for j in range(k):
            blocks_l.append(rec.left[j * fft:(j + 1) * fft].astype(np.float32))
            blocks_r.append(rec.right[j * fft:(j + 1) * fft].astype(np.float32))
            starts.append(rec.block_start + j * fft)
        ctx.check()
    arrays = {"L": np.stack(blocks_l), "R": np.stack(blocks_r)}
    meta.update(input_range=qa.input_range, output_range=qa.output_range if tone else None, overloaded=over,
                block_starts=starts)
    if tone and g["xtalk"] == "On" and chans == "LR":
        for drive in "LR":
            ctx.progress(steps - (2 if drive == "L" else 1), steps, f"Crosstalk: {drive} driven")
            rec = _record_tone(ctx, fft, f, dbv, drive, exact)
            arrays["x" + drive + "L"], arrays["x" + drive + "R"] = rec.left.astype(np.float32), rec.right.astype(np.float32)
            ctx.check()
    return Raw("thd", fs, arrays, meta)


def _fundamental(g: dict, meta: dict, sp: M.Spectrum, lo: float, hi: float) -> float:
    if g["fund"] == "Typed":
        return float(g["fundHz"])
    if g["fund"] == "Generator" and meta.get("f"):
        return float(meta["f"])
    band = (sp.f >= lo) & (sp.f <= hi)
    i = np.flatnonzero(band)[int(np.argmax(sp.amp[band]))]
    return float(sp.f[i])


def analyse_thd(raw: Raw, s: dict) -> dict:
    g = s["thd"]
    fs, meta = raw.fs, raw.meta
    win = WINDOW_KEYS[g["win"]]
    lo, hi = band_of(g, fs)
    wt = weighting_of(g)
    maxh = {"H5": 5, "H10": 10}.get(g["harm"])
    harm_hi = hi if g["harm"] == "Band" else None      # H5 / H10: as far as the analyzer captures, not just the band
    tone = meta["tone"]
    sync = g["avgType"] == "Synchronous" and tone and raw.arrays["L"].shape[0] > 1
    sps, chans = {}, {}
    f0 = None
    for c in "LR":
        blocks = raw.arrays[c].astype(float)
        sp = M.average_spectra(list(blocks), fs, win, "sync" if sync else "power") if len(blocks) > 1 else M.spectrum(blocks[0], fs, win)
        sps[c] = sp
        if f0 is None:
            f0 = _fundamental(g, meta, sp, lo, hi)
        r = M.analyse_tone_spectrum(sp, f0, lo, hi, wt, maxh, harm_hi)
        rh = M.analyse_tone_spectrum(sp, f0, lo, fs / 2 * 0.999, "none", 10)
        fund = r.fundamental_dbv
        floors = dict(rh.harmonic_floors_dbc)
        harm = [{"n": h, "hz": num(h * f0, 3), "dbc": num(v, 2), "dbv": num(rh.fundamental_dbv + v, 2),
                 "floorDbc": num(floors.get(h), 1)} for h, v in rh.harmonics_dbc]
        ph = None
        if tone and meta.get("f") and abs(f0 - meta["f"]) < fs / len(blocks[0]):
            ph = phase_against_generator(blocks[0], meta["f"], fs, meta["block_starts"][0], loop_delay(raw),
                                         meta.get("phase0", 0.0))
        chans[c] = {"level": num(r.level_dbv), "fundamental": num(fund), "thd": num(r.thd_db, 3), "thdn": num(r.thdn_db, 3),
                    "snr": num(r.snr_db, 3), "peakHz": num(r.freq_hz, 3), "harmonics": harm, "phase": num(ph, 4),
                    "gain": num(fund - meta["dbv"], 4) if tone and meta.get("dbv") is not None else None}
    xl, xr = dft_at(raw.arrays["L"][0].astype(float), f0, fs), dft_at(raw.arrays["R"][0].astype(float), f0, fs)
    match = {"db": num(20 * math.log10(abs(xr) / abs(xl)) if abs(xl) > 0 and abs(xr) > 0 else None, 4),
             "deg": num(math.degrees(np.angle(xr / xl)) if abs(xl) > 0 else None, 4)}
    xtalk = None
    if "xLL" in raw.arrays:
        def ratio(drv, other):
            a = abs(dft_at(raw.arrays["x" + drv + drv].astype(float), f0, fs))
            b = abs(dft_at(raw.arrays["x" + drv + other].astype(float), f0, fs))
            return num(20 * math.log10(b / a), 2) if a > 0 and b > 0 else None
        xtalk = {"LR": ratio("L", "R"), "RL": ratio("R", "L")}
    gains = [chans[c]["gain"] for c in meta.get("channels") or "" if chans[c]["gain"] is not None]
    checks = loopback_check(s, float(np.mean(gains)) if gains else None)
    if meta.get("overloaded"):
        checks.append({"level": "bad", "text": "The input clipped: choose a higher input range."})
    first = {c: raw.arrays[c][0].astype(float) for c in "LR"}
    return {"meas": "thd", "fs": fs, "tone": {"hz": num(meta["f"], 4), "dbv": meta["dbv"], "channels": meta["channels"]} if tone else None,
            "fundamentalHz": num(f0, 4), "band": [lo, hi], "weighting": g["weight"], "window": g["win"],
            "averages": int(raw.arrays["L"].shape[0]), "averaging": "Synchronous" if sync else "Power",
            "inputRange": meta["input_range"], "outputRange": meta["output_range"], "overloaded": meta["overloaded"],
            "channels": chans, "match": match, "crosstalk": xtalk,
            "graph": {"spectrum": spectrum_graph(sps, fs), "waveform": waveform_graph(first, fs)},
            "summary": "THD+N " + " / ".join(("—" if chans[c]["thdn"] is None else f"{chans[c]['thdn']:.1f}") for c in "LR") + " dB",
            "checks": checks}


# -- Noise & hum -----------------------------------------------------------------------------------------------------------
def _quiet_range(ctx: Ctx, setting, n: int):
    """Auto: the most sensitive range that doesn't clip with the outputs off."""
    if setting != "Auto":
        _set_range(ctx, int(setting))
        return ctx.qa.record(n)
    for r in (0, 6, 12, 18, 24, 30, 36, 42):
        _set_range(ctx, r)
        rec = ctx.qa.record(n)
        if not rec.overloaded or r == 42:
            return rec
        ctx.check()


def acquire_noise(ctx: Ctx) -> Raw:
    s, qa = ctx.settings, ctx.qa
    g = s["noise"]
    fs = qa.sample_rate
    fft, n_avg = int(g["fft"]), int(g["avg"])
    if fft * n_avg > MAX_FRAMES:
        raise MeasureError(f"averages x FFT size is {fft * n_avg} frames; at most {MAX_FRAMES}")
    floors = g["floors"] == "On"
    total = 1 + (2 if floors else 0)
    ctx.progress(0, total, "Listening")
    per = max(1, min(n_avg, max(1, (1 << 22) // fft)))
    first = _quiet_range(ctx, g["range"], per * fft)
    blocks_l, blocks_r, over = [], [], first.overloaded
    rec = first
    while True:
        k = len(rec.left) // fft
        for j in range(k):
            if len(blocks_l) < n_avg:
                blocks_l.append(rec.left[j * fft:(j + 1) * fft].astype(np.float32))
                blocks_r.append(rec.right[j * fft:(j + 1) * fft].astype(np.float32))
        if len(blocks_l) >= n_avg:
            break
        ctx.check()
        rec = qa.record(min(per, n_avg - len(blocks_l)) * fft)
        over = over or rec.overloaded
    rng = qa.input_range
    arrays = {"L": np.stack(blocks_l), "R": np.stack(blocks_r)}
    if floors:
        for k, r in enumerate((6, 42), 1):
            ctx.check()
            ctx.progress(k, total, f"Floor on +{r} dBV")
            _set_range(ctx, r)
            f = qa.record(32768)
            arrays[f"F{r}L"], arrays[f"F{r}R"] = f.left.astype(np.float32), f.right.astype(np.float32)
        _set_range(ctx, rng)
    return Raw("noise", fs, arrays, {"input_range": rng, "fft": fft, "avg": n_avg, "overloaded": over,
                                     "in_wiring": wiring(s["path"])["in"]})


def hum_lines(sp: M.Spectrum, mains: float) -> List[dict]:
    out = []
    for h in (1, 2, 3):
        f = h * mains
        near = np.abs(sp.f - f) <= max(2.0, 1.5 * sp.bin_hz)
        around = (np.abs(sp.f - f) <= 30.0) & (np.abs(sp.f - f) > max(3.0, 3 * sp.bin_hz))
        if not near.any() or not around.any():
            continue
        level = M.dbv(float(sp.amp[near].max()))
        floor = float(np.median(20 * np.log10(np.maximum(sp.amp[around], 1e-15))))
        out.append({"hz": f, "dbv": num(level, 2), "above": num(level - floor, 2)})
    return out


def _band_rms(sp: M.Spectrum, lo: float, hi: float, wt: str) -> float:
    g = M.weighting_gain(wt, sp.f)
    band = (sp.f >= lo) & (sp.f <= hi)
    return M.db_power(float((sp.pwr * g)[band].sum()))


def analyse_noise(raw: Raw, s: dict) -> dict:
    g = s["noise"]
    fs = raw.fs
    win = WINDOW_KEYS[g["win"]]
    lo, hi = band_of(g, fs)
    wt = weighting_of(g)
    sps, chans = {}, {}
    for c in "LR":
        blocks = raw.arrays[c].astype(float)
        sp = M.average_spectra(list(blocks), fs, win, "power") if len(blocks) > 1 else M.spectrum(blocks[0], fs, win)
        sps[c] = sp
        rms = _band_rms(sp, lo, hi, wt)
        lines = hum_lines(sp, float(g["mains"]))
        big = max(lines, key=lambda l: l["dbv"] if l["dbv"] is not None else -999) if lines else None
        chans[c] = {"rms": num(rms, 3), "unweighted": num(_band_rms(sp, lo, hi, "none"), 3), "a": num(_band_rms(sp, lo, hi, "A"), 3),
                    "c": num(_band_rms(sp, lo, hi, "C"), 3), "dc_mv": num(1000 * float(np.mean(blocks)), 3), "lines": lines,
                    "biggestLine": big, "snr": num(float(g["snrRef"]) - rms, 3)}
    floors = None
    if "F6L" in raw.arrays:
        floors = {}
        for r in (6, 42):
            floors[str(r)] = {c: num(_band_rms(M.spectrum(raw.arrays[f"F{r}{c}"].astype(float), fs, "hann"), lo, hi, wt), 2) for c in "LR"}
    first = {c: raw.arrays[c][0].astype(float) for c in "LR"}
    return {"meas": "noise", "fs": fs, "band": [lo, hi], "weighting": g["weight"], "window": g["win"],
            "averages": int(raw.arrays["L"].shape[0]), "inputRange": raw.meta["input_range"], "overloaded": raw.meta["overloaded"],
            "channels": chans, "floors": floors, "mains": g["mains"],
            "graph": {"spectrum": spectrum_graph(sps, fs), "waveform": waveform_graph(first, fs, dc_removed=True)},
            "summary": "Noise " + " / ".join(f"{chans[c]['rms']:.1f}" for c in "LR") + " dBV",
            "checks": [{"level": "bad", "text": "The input clipped: choose a higher input range."}] if raw.meta["overloaded"] else []}


# -- Frequency response ----------------------------------------------------------------------------------------------------
def acquire_fr(ctx: Ctx) -> Raw:
    s, qa = ctx.settings, ctx.qa
    g, w = s["fr"], wiring(s["path"])
    fs = qa.sample_rate
    chans = w["channels"]
    dbv = float(g["level"])
    if g["method"] == "Stepped":
        pts = distinct_bins(step_points(g, "fr"), fs, 32768)
        rng = g["range"]
        if rng != "Auto":
            _set_range(ctx, int(rng))
        res = SW.frequency_sweep(qa, pts, dbv, n=32768, channels=chans, input_range="auto" if rng == "Auto" else int(rng),
                                 dwell_s=float(g["dwell"]), keep_raw=True, should_stop=ctx.should_stop,
                                 progress=lambda k, n, v: ctx.progress(k, n, f"{v:g} Hz"))
        if res.stopped and res.stopped.startswith("cancelled"):
            raise Cancelled(res.stopped)
        return _stepped_raw("fr", fs, res, {"method": "Stepped", "dbv": dbv, "channels": chans, "out_wiring": w["out"],
                                            "in_wiring": w["in"]})
    n = int(g["len"])
    f1, f2 = float(g["start"]), min(float(g["stop"]), fs * 0.49)
    full, block = signals.log_sweep(f1, f2, dbv, fs, n, fade_s=float(g["fade"]) / 1000.0)
    rng = _range_for(qa, g["range"], dbv)
    while True:
        ctx.progress(0, 1, "Sweeping")
        _set_range(ctx, rng)
        rec = qa.record_waveform(n, left=full if "L" in chans else None, right=full if "R" in chans else None)
        if not (rec.overloaded and g["range"] == "Auto" and rng < 42):
            break
        rng = SW.P.INPUT_RANGES_DBV[SW.P.INPUT_RANGES_DBV.index(rng) + 1]
        ctx.check()
    return Raw("fr", fs, {"stim": block.astype(np.float32), "L": rec.left.astype(np.float32), "R": rec.right.astype(np.float32)},
               {"method": "Chirp", "f1": f1, "f2": f2, "dbv": dbv, "channels": chans, "input_range": qa.input_range,
                "output_range": qa.output_range, "overloaded": rec.overloaded, "out_wiring": w["out"], "in_wiring": w["in"]})


def _interp(f, y, at, reach: float = 1.05):
    """y at frequency `at`, log-interpolated; a point up to 5 % beyond the ends takes the end's value (a stepped
    sweep's tones sit on FFT bins, so its first tone may be 20.5 Hz rather than 20)."""
    f, y = np.asarray(f), np.asarray(y)
    if len(f) == 0:
        return None
    if at < f[0]:
        if at * reach < f[0]:
            return None
        at = f[0]
    if at > f[-1]:
        if at > f[-1] * reach:
            return None
        at = f[-1]
    return float(np.interp(np.log(at), np.log(f), y))


def _group_delay(f, phase_deg) -> list:
    """Group delay in microseconds, -dphi/domega, from the phase unwrapped first: a phase that wraps through +/-180
    (an inverting stage does it at once) would otherwise read as a spike of tens of milliseconds."""
    f = np.asarray(f, dtype=float)
    ph = np.degrees(np.unwrap(np.radians(np.asarray(phase_deg, dtype=float))))
    out = []
    for i in range(len(f)):
        a, b = max(0, i - 1), min(len(f) - 1, i + 1)
        out.append(-(ph[b] - ph[a]) / 360.0 / (f[b] - f[a]) * 1e6 if f[b] > f[a] else 0.0)
    return out


def analyse_fr(raw: Raw, s: dict) -> dict:
    g = s["fr"]
    fs, meta = raw.fs, raw.meta
    stepped = meta["method"] == "Stepped"
    per = {}
    if stepped:
        steps = analyse_steps(raw, {"win": "Hann", "band": "10-24k", "weight": "None"}, "fr")
        for c in "LR":
            pts = [st for st in steps if st[c] is not None]
            per[c] = {"f": [st["f"] for st in pts], "gain": [st[c]["gain"] for st in pts], "phase": [st[c]["phase"] if st[c]["phase"] is not None else 0.0 for st in pts],
                      "delay": loop_delay(raw), "fitted": None}
    else:
        n_oct = SMOOTH_PER_OCTAVE[g["smooth"]]
        lo, hi = max(meta["f1"] * 1.05, 2.0), meta["f2"] / 1.05
        stim = raw.arrays["stim"].astype(float)
        sweep = (meta["f1"], meta["f2"], len(stim) - 2 * SWEEP_MARGIN)
        for c in "LR":
            fr = M.frequency_response(stim, raw.arrays[c].astype(float), fs, lo, hi, n_oct, delay_frames=loop_delay(raw),
                                      sweep=sweep)
            per[c] = {"f": fr.f.tolist(), "gain": fr.gain_db.tolist(), "phase": fr.phase_deg.tolist(), "delay": fr.delay_frames,
                      "fitted": fr.fitted_delay_frames, "gated": fr.gated}
    chans = {}
    played = meta.get("channels") or "LR"
    for c in "LR":
        p = per[c]
        g1 = _interp(p["f"], p["gain"], 1000.0)
        band = [(f, v) for f, v in zip(p["f"], p["gain"]) if 20 <= f <= 20000]
        flat = (min(v for _, v in band) - g1, max(v for _, v in band) - g1) if band and g1 is not None else (None, None)
        gd = _group_delay(p["f"], p["phase"])
        chans[c] = {"playing": c in played, "gain1k": num(g1), "flatMin": num(flat[0]), "flatMax": num(flat[1]),
                    "phase20": num(_interp(p["f"], p["phase"], 20.0), 3), "phase20k": num(_interp(p["f"], p["phase"], 20000.0), 3),
                    "gd20us": num(_interp(p["f"], gd, 20.0), 2), "delayFrames": num(p["delay"], 4),
                    "delayMs": num(p["delay"] / fs * 1000, 5) if p["delay"] is not None else None,
                    "fittedDelayFrames": num(p.get("fitted"), 4), "gated": bool(p.get("gated")),
                    "extraDelayUs": num((p["fitted"] - p["delay"]) / fs * 1e6, 3)
                    if p.get("fitted") is not None and p["delay"] is not None else None}
    rel = None
    fL, fR = per["L"]["f"], per["R"]["f"]
    if len(fL) == len(fR) and len(fL) > 0 and np.allclose(fL, fR):
        dg = np.array(per["L"]["gain"]) - np.array(per["R"]["gain"])
        dp = np.array(per["L"]["phase"]) - np.array(per["R"]["phase"])
        rel = {"f": fL, "gain": dg.tolist(), "phase": dp.tolist()}
        r1 = _interp(fL, dg, 1000.0)
        dev = [abs(v - r1) for f, v in zip(fL, dg) if 20 <= f <= 20000] if r1 is not None else []
        match = {"at1kDb": num(-r1 if r1 is not None else None), "bandDevDb": num(max(dev) if dev else None)}
    else:
        match = None
    # the series the graph shows, with the display settings applied
    graph = {}
    for c in "LR":
        p = per[c]
        f = np.asarray(p["f"])
        g1 = _interp(p["f"], p["gain"], 1000.0) or 0.0
        gain = np.asarray(p["gain"]) - (g1 if g["norm"] == "1 kHz" else 0.0)
        phase = np.asarray(p["phase"])
        tau = (p["delay"] or 0.0) / fs
        if g["delay"] == "Included":
            phase = ((phase - 360 * f * tau + 180) % 360 + 360) % 360 - 180
        gd = np.asarray(_group_delay(p["f"], p["phase"])) + (tau * 1e6 if g["delay"] == "Included" else 0.0)
        graph[c] = {"f": [round(float(v), 3) for v in f], "gain": [round(float(v), 5) for v in gain],
                    "phase": [round(float(v), 4) for v in phase], "gd": [round(float(v), 3) for v in gd]}
    if rel is not None:
        r1 = _interp(rel["f"], rel["gain"], 1000.0) or 0.0
        graph["rel"] = {"f": [round(float(v), 3) for v in rel["f"]],
                        "gain": [round(float(v) - (r1 if g["norm"] == "1 kHz" else 0.0), 5) for v in rel["gain"]],
                        "phase": [round(float(v), 4) for v in rel["phase"]], "gd": [round(float(v), 3) for v in _group_delay(rel["f"], rel["phase"])]}
    devs = [max(abs(chans[c]["flatMin"] or 0), abs(chans[c]["flatMax"] or 0)) for c in played if chans[c]["flatMin"] is not None]
    gains = [chans[c]["gain1k"] for c in played if chans[c]["gain1k"] is not None]     # already gains, against the generator
    delays = [chans[c]["fittedDelayFrames"] for c in played if chans[c]["fittedDelayFrames"] is not None]
    checks = loopback_check(s, float(np.mean(gains)) if gains else None, float(np.mean(delays)) if delays and not stepped else None, fs)
    if meta.get("overloaded"):
        checks.append({"level": "bad", "text": "The input clipped during the sweep: choose a higher input range."})
    return {"meas": "fr", "fs": fs, "method": meta["method"], "level": meta["dbv"], "channelsPlayed": played,
            "inputRange": meta.get("input_range"), "overloaded": meta.get("overloaded", False), "channels": chans,
            "match": match, "graph": graph, "smoothing": g["smooth"] if not stepped else None,
            "summary": "Flat within ±" + (f"{max(devs):.3f}" if devs else "—") + " dB, 20 Hz – 20 kHz",
            "checks": checks}


# -- stepped sweeps --------------------------------------------------------------------------------------------------------
def _stepped_raw(meas: str, fs: int, res, meta: dict) -> Raw:
    steps = []
    left, right = [], []
    for st in res.steps:
        l, r, start = st.raw
        left.append(l.astype(np.float32))
        right.append(r.astype(np.float32))
        steps.append({"set": st.set_value, "f": st.freq_hz, "dbv": st.level_dbv, "input_range": st.input_range,
                      "output_range": st.output_range, "tries": st.tries, "settled": st.settled, "overloaded": st.overloaded,
                      "retried": st.retried, "block_start": int(start)})
    if not steps:
        raise MeasureError(res.stopped or "no steps measured")
    meta = dict(meta, steps=steps, stopped=res.stopped)
    return Raw(meas, fs, {"L": np.stack(left), "R": np.stack(right)}, meta)


def acquire_tvf(ctx: Ctx) -> Raw:
    s, qa = ctx.settings, ctx.qa
    g, w = s["tvf"], wiring(s["path"])
    pts = distinct_bins(step_points(g, "tvf"), qa.sample_rate, int(g["fft"]))
    if not pts:
        raise MeasureError("no frequencies between From and To")
    rng = g["range"]
    res = SW.frequency_sweep(qa, pts, float(g["level"]), n=int(g["fft"]), channels=w["channels"],
                             input_range="auto" if rng == "Auto" else int(rng), dwell_s=float(g["dwell"]),
                             settle_db=g["settle"], keep_raw=True, should_stop=ctx.should_stop,
                             progress=lambda k, n, v: ctx.progress(k, n, f"{v:g} Hz"))
    if res.stopped and res.stopped.startswith("cancelled"):
        raise Cancelled(res.stopped)
    return _stepped_raw("tvf", qa.sample_rate, res, {"dbv": float(g["level"]), "channels": w["channels"],
                                                     "out_wiring": w["out"], "in_wiring": w["in"]})


def acquire_tvl(ctx: Ctx) -> Raw:
    s, qa = ctx.settings, ctx.qa
    g, w = s["tvl"], wiring(s["path"])
    levels = step_points(g, "tvl")
    stop = None if g["stopAt"] == "Off" else 20 * math.log10(float(g["stopAt"]) / 100)
    rng = g["range"]
    res = SW.level_sweep(qa, levels, float(g["freq"]), n=int(g["fft"]), channels=w["channels"],
                         input_range="auto" if rng == "Auto" else int(rng), dwell_s=float(g["dwell"]), settle_db=g["settle"],
                         stop_thdn_db=stop, keep_raw=True, should_stop=ctx.should_stop,
                         progress=lambda k, n, v: ctx.progress(k, n, f"{v:+g} dBV"))
    if res.stopped and res.stopped.startswith("cancelled"):
        raise Cancelled(res.stopped)
    return _stepped_raw("tvl", qa.sample_rate, res, {"f": float(g["freq"]), "channels": w["channels"],
                                                     "out_wiring": w["out"], "in_wiring": w["in"]})


def loop_delay(raw: Raw) -> Optional[float]:
    """The analyzer's own output-to-input delay, as stored with the run (older runs: the value in qa403.sweep)."""
    stored = (raw.meta.get("analyzer") or {}).get("loopbackDelayFrames")
    return float(stored) if stored is not None else LOOPBACK_DELAY_FRAMES.get(raw.fs)


def analyse_steps(raw: Raw, g: dict, kind: str) -> List[dict]:
    fs = raw.fs
    win = WINDOW_KEYS[g["win"]]
    lo, hi = band_of(g, fs)
    wt = weighting_of(g)
    delay = loop_delay(raw)
    played = raw.meta.get("channels") or "LR"
    out = []
    for i, st in enumerate(raw.meta["steps"]):
        row = {"set": st["set"], "f": num(st["f"], 4), "dbv": st["dbv"], "inputRange": st["input_range"],
               "outputRange": st["output_range"], "tries": st["tries"], "settled": st["settled"], "overloaded": st["overloaded"]}
        for c in "LR":
            if c not in played:
                row[c] = None
                continue
            x = raw.arrays[c][i].astype(float)
            r = M.analyse_tone(x, fs, st["f"], lo=lo, hi=hi, window_name=win, weighting=wt, max_harmonic=10)
            ph = phase_against_generator(x, st["f"], fs, st["block_start"], delay)
            row[c] = {"level": num(r.level_dbv), "fundamental": num(r.fundamental_dbv), "gain": num(r.fundamental_dbv - st["dbv"], 5),
                      "phase": num(ph, 4), "thd": num(r.thd_db, 3), "thdn": num(r.thdn_db, 3), "snr": num(r.snr_db, 3),
                      "h": [num(v, 2) for _, v in r.harmonics_dbc[:4]]}
        out.append(row)
    return out


def analyse_tvf(raw: Raw, s: dict) -> dict:
    g = s["tvf"]
    steps = analyse_steps(raw, g, "tvf")
    played = raw.meta.get("channels") or "LR"
    chans = {}
    for c in "LR":
        rows = [st for st in steps if st[c] is not None]
        if not rows:
            chans[c] = None
            continue
        worst = max(rows, key=lambda st: st[c]["thdn"])
        best = min(rows, key=lambda st: st[c]["thdn"])
        gains = [st[c]["gain"] for st in rows]
        chans[c] = {"worstThdn": worst[c]["thdn"], "worstAt": worst["f"], "bestThdn": best[c]["thdn"], "bestAt": best["f"],
                    "gainMin": num(min(gains)), "gainMax": num(max(gains)), "phaseFirst": rows[0][c]["phase"],
                    "phaseLast": rows[-1][c]["phase"], "thdFirst": rows[0][c]["thd"]}
    worst = [chans[c]["worstThdn"] for c in played if chans.get(c)]
    return {"meas": "tvf", "fs": raw.fs, "level": raw.meta["dbv"], "channelsPlayed": played, "steps": steps, "channels": chans,
            "stopped": raw.meta.get("stopped"), "window": g["win"], "band": list(band_of(g, raw.fs)), "weighting": g["weight"],
            "summary": f"{len(steps)} steps · worst THD+N " + (f"{max(worst):.1f}" if worst else "—") + " dB",
            "checks": _sweep_checks(steps, played)}


def analyse_tvl(raw: Raw, s: dict) -> dict:
    g = s["tvl"]
    steps = analyse_steps(raw, g, "tvl")
    played = raw.meta.get("channels") or "LR"
    chans = {}
    for c in "LR":
        rows = [st for st in steps if st[c] is not None]
        if not rows:
            chans[c] = None
            continue
        def near(level):
            return min(rows, key=lambda st: abs(st["dbv"] - level))
        top = [st for st in rows if st["dbv"] >= -20] or rows
        dep = max(rows, key=lambda st: abs(st[c]["gain"]))
        chans[c] = {"thdnAt": {str(lv): {"dbv": near(lv)["dbv"], "thdn": near(lv)[c]["thdn"]} for lv in (0, -10, -20, -40)},
                    "worstTopThdn": max(st[c]["thdn"] for st in top), "gainDeparture": dep[c]["gain"]}
    worst = [chans[c]["worstTopThdn"] for c in played if chans.get(c)]
    return {"meas": "tvl", "fs": raw.fs, "freq": raw.meta["f"], "channelsPlayed": played, "steps": steps, "channels": chans,
            "stopped": raw.meta.get("stopped"), "window": g["win"], "band": list(band_of(g, raw.fs)), "weighting": g["weight"],
            "summary": f"{len(steps)} levels · worst THD+N from −20 dBV " + (f"{max(worst):.1f}" if worst else "—") + " dB",
            "checks": ([{"level": "warn", "text": raw.meta["stopped"]}] if raw.meta.get("stopped") else [])}


# -- the table the app uses --------------------------------------------------------------------------------------------------
ACQUIRE = {"thd": acquire_thd, "noise": acquire_noise, "fr": acquire_fr, "tvf": acquire_tvf, "tvl": acquire_tvl}
ANALYSE = {"thd": analyse_thd, "noise": analyse_noise, "fr": analyse_fr, "tvf": analyse_tvf, "tvl": analyse_tvl}


def needs_tone(meas: str, settings: dict) -> bool:
    if meas == "noise":
        return False
    if meas == "thd":
        return settings["thd"]["wave"] == "Sine"
    return True


def peak_level(meas: str, settings: dict) -> float:
    """The largest level the measurement plays at the device, for the ceiling check before anything plays."""
    if meas == "thd":
        return settings["thd"]["level"]
    if meas == "tvl":
        return max(settings["tvl"]["from"], settings["tvl"]["to"])
    return settings[meas]["level"]


def verdict(meas: str, results: dict, limits: dict) -> Optional[dict]:
    """PASS/FAIL against the measurement's limit, per channel that played."""
    lim = limits.get(meas)
    if lim is None or results is None:
        return None
    ch = results.get("channels") or {}
    played = results.get("channelsPlayed") or (results.get("tone") or {}).get("channels") or "LR"
    vals = {}
    for c in "LR":
        r = ch.get(c)
        if r is None or (meas != "noise" and c not in played):
            continue
        if meas == "thd":
            v = r.get("thdn")
        elif meas == "noise":
            v = r.get("rms")
        elif meas == "fr":
            v = None if r.get("flatMin") is None else max(abs(r["flatMin"]), abs(r["flatMax"]))
        elif meas == "tvf":
            v = r.get("worstThdn")
        else:
            v = r.get("worstTopThdn")
        if v is not None:
            vals[c] = v
    if not vals:
        return None
    metric = {"thd": "THD+N", "noise": "Noise", "fr": "Deviation from 1 kHz", "tvf": "Worst THD+N", "tvl": "Worst THD+N, −20 to 0 dBV"}[meas]
    passes = {c: v <= lim for c, v in vals.items()}
    return {"metric": metric, "limit": lim, "values": vals, "pass": all(passes.values()), "perChannel": passes}
