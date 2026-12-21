"""The spectrum of one tone of a digital run, drawn from its raw capture for display: the same columns the analogue
page's spectrum is drawn from (app.engine.spectrum_graph's shape: each column's loudest, quietest and power-mean bin),
so the one painter draws both, its zoom read again at full resolution, in dBFS.

A display product only: nothing here is a reading, and nothing read from it changes one. The procedures' figures,
their floors (the remainder after the fitted lines) and the fitted lines themselves stay what the run kept. dBFS is
against the DAC's full scale as the run found it from the tone's own line (the capture's fitFullScaleV, the RMS volts of
a full-scale sine), else the gain to full scale the run measured; with neither there is no picture in dBFS, and none is
made up. A part played between pilots (a tone too weak to time by itself) is drawn from the stretch between them: the
blocks around the middle of the capture whose level stays within PILOT_SPAN_DB of the middle block's, less a tenth at
each end, the pilots' edges and the filter's ringing there left out (a display's own rule: the procedures cut their
records their own way).
"""
from __future__ import annotations

import math
from typing import Any, Dict, Optional, Tuple

import numpy as np

from qa403 import measure as M

from . import engine as E
from .settings import WINDOW_KEYS


PILOT_BLOCK = 2048
PILOT_SPAN_DB = 6.0


def _between_pilots(x: np.ndarray) -> np.ndarray:
    n = len(x) // PILOT_BLOCK
    if n < 5:
        return x
    rms = np.sqrt(np.mean(x[:n * PILOT_BLOCK].reshape(n, PILOT_BLOCK) ** 2, axis=1)) + 1e-30
    mid = n // 2
    near = np.abs(20 * np.log10(rms / rms[mid])) <= PILOT_SPAN_DB
    a = mid
    while a > 0 and near[a - 1]:
        a -= 1
    b = mid
    while b < n - 1 and near[b + 1]:
        b += 1
    trim = max(1, (b - a + 1) // 10)
    a, b = a + trim, b - trim
    return x[a * PILOT_BLOCK:(b + 1) * PILOT_BLOCK] if b > a else x


def _parts(raw: Any) -> Dict[str, Dict[str, Any]]:
    parts = (raw.meta or {}).get("parts") or {}
    if isinstance(parts, list):
        return {str(p.get("name")): p for p in parts if isinstance(p, dict) and p.get("name")}
    return {str(k): v for k, v in parts.items() if isinstance(v, dict)}


def _fit_v(entry: Dict[str, Any], c: str) -> Optional[float]:
    """The part's own fit on channel c: volts RMS of a full-scale sine (meta fitFullScaleV); None where not kept."""
    fit = (entry.get("meta") or {}).get("fitFullScaleV")
    fit = fit.get(c) if isinstance(fit, dict) else fit       # per channel, or one figure for both (an older capture)
    if isinstance(fit, (int, float)) and not isinstance(fit, bool) and math.isfinite(fit) and fit > 0:
        return float(fit)
    return None


def _full_scale_v(raw: Any, entry: Dict[str, Any], c: str) -> Optional[float]:
    """Volts RMS of a full-scale sine on channel c: the part's own fit, else the run's gain to full scale."""
    fit = _fit_v(entry, c)
    if fit is not None:
        return fit
    g = ((raw.meta or {}).get("gainDbVfsByChannel") or {}).get(c)
    if g is None:
        g = (raw.meta or {}).get("gainDbVfs")
    if isinstance(g, (int, float)) and math.isfinite(g):
        return 10 ** (float(g) / 20.0)
    return None


THREE_KIND = "three-tone"        # (0.50.0) a DAC IMD run's three tones: in dBFS against the part's fit, else in dBV
# (0.52.0) every signal of a DAC IMD run is drawn as the three tones are: the pairs and the multitone too
SET_KINDS = (THREE_KIND, "pair", "multitone")


def kept(raw: Any) -> list:
    """The parts of a run that a picture can be drawn of: a tone captured on both channels, with a full scale; and each
    signal of an Intermodulation run (SET_KINDS: the three tones, since 0.52.0 the pairs and the multitone), with or
    without one."""
    out = []
    if raw is None:
        return out
    for name, entry in _parts(raw).items():
        spec = entry.get("spec") or {}
        three = spec.get("kind") in SET_KINDS
        if not three and (spec.get("kind") != "sine" or spec.get("freq") is None):
            continue
        if all(f"{name}:{c}" in raw.arrays and (three or _full_scale_v(raw, entry, c)) for c in "LR"):
            out.append(name)
    return out


def part_spectrum(raw: Any, part: str, settings: Dict[str, Any], zoom: Optional[Tuple[float, float]] = None,
                  linear: bool = False, played_other: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """The columns of part `part`'s spectrum, both channels, in dBFS: {fmin, fmax, cols, lin, binHz, unit, toneHz,
    window, points, averages, Lmx, Lmn, Lav, Rmx, Rmn, Rav}; None where the capture or its full scale is not kept.
    The window and the FFT size are the run's own (its Level & distortion settings); the blocks are power averaged.
    played_other: for three tones, the set the run found the test files played hold in place of the setting's (its
    Three-tone record's playedOther): no frequency of the setting is then given (hz None), that set named instead."""
    entry = _parts(raw).get(part)
    if entry is None or part not in kept(raw):
        return None
    g = (settings or {}).get("thd") or {}
    win = WINDOW_KEYS.get(g.get("win") or "Hann", "hann")
    fs = int(((entry.get("meta") or {}).get("fsCapture")) or raw.fs)
    sps, n_used, blocks_used = {}, None, None
    spec = entry.get("spec") or {}
    three = spec.get("kind") in SET_KINDS
    # three tones (and, since 0.52.0, the IMD set's other signals): in dBFS against the run's fit alone, the one full scale their readings, cards and marks take
    # (dac.meas.spectra.three_tone, app.present_pages), never the gain; with no fit on a channel, both drawn in dBV, as read
    volts = three and not all(_fit_v(entry, c) for c in "LR")
    for c in "LR":
        x = np.asarray(raw.arrays[f"{part}:{c}"], dtype=float)
        if ((entry.get("meta") or {}).get("plan") or {}).get("pilots"):
            x = _between_pilots(x)
        n = min(int(g.get("fft") or 32768), 1 << int(math.floor(math.log2(max(len(x), 2)))))
        k = max(1, len(x) // n)
        blocks = [x[i * n:(i + 1) * n] for i in range(k)]
        sp = M.average_spectra(blocks, fs, win, "power") if k > 1 else M.spectrum(blocks[0], fs, win)
        # the RMS of a full-scale sine: 0 dBFS; else 1 V: 0 dBV
        ref = 1.0 if volts else _fit_v(entry, c) if three else _full_scale_v(raw, entry, c)
        sp = M.Spectrum(sp.f, sp.amp / ref, sp.pwr / (ref * ref), sp.fs, sp.window, sp.averages,
                        None if sp.peak_amp is None else sp.peak_amp / ref)
        sps[c], n_used, blocks_used = sp, n, k
    out = E.spectrum_graph(sps, fs, zoom, linear)
    if three:
        params = spec.get("params") or {}
        if spec.get("kind") == THREE_KIND:
            hz = None if played_other else [float(params[k]) for k in ("f1", "f2", "f3") if k in params]
        elif spec.get("kind") == "pair":
            from dac.signals import AES17_PAIRS          # (a pair by its name, or its two tones given)
            pair = AES17_PAIRS.get(str(params.get("name")))
            hz = ([float(pair[0]), float(pair[1])] if pair else
                  [float(params[k]) for k in ("f1", "f2") if k in params] or None)
        else:
            hz = None                                    # (the multitone: its tones are many)
        out.update(unit="dBV" if volts else "dBFS", toneHz=None, hz=hz,
                   window=g.get("win") or "Hann", points=n_used, averages=blocks_used, display=True)
        if played_other and spec.get("kind") == THREE_KIND:
            out["playedOther"] = str(played_other)
        return out
    out.update(unit="dBFS", toneHz=float((entry.get("spec") or {}).get("freq")), window=g.get("win") or "Hann",
               points=n_used, averages=blocks_used, display=True)
    return out
