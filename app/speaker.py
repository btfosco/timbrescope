"""The response an amplifier gives into a loudspeaker, worked out from its output impedance.

An amplifier's output impedance and the loudspeaker's own impedance form a divider: the loudspeaker gets
Zs / (Zs + Zout) of what the amplifier would give into nothing. A resistor on the bench has the same impedance at every
frequency, so the divider takes the same off everywhere and the response stays flat. A loudspeaker's impedance swings
severalfold (a peak at the bass resonance, another around the crossover, a rise with the voice coil's inductance), so
the divider takes off different amounts at different frequencies: the response follows the impedance curve, by more
the higher the output impedance. With a valve amplifier's two or three ohms that is a decibel or two, plainly audible
as a change of tonal balance; with a tenth of an ohm it is nothing.

The loudspeaker here is either a simulated one (a generic two-way: voice-coil resistance, a bass resonance, a crossover
bump, the voice coil's inductance, scaled to 8 or 4 ohms nominal), or an impedance curve of one's own: imported from a
file (frequency, ohms, degrees on each line, the ZMA format measuring programs write) or taken from an Impedance run of
this app's own jig. The result is the response against its own value at 1 kHz (or the nearest frequency the sweep and
the curve both reach), from the output impedance measured, at the tones the loudspeaker's curve covers.
"""
from __future__ import annotations

import math
import re
from typing import List, Optional, Tuple

import numpy as np

SIMULATED = {"Simulated 8 Ω": 8.0, "Simulated 4 Ω": 4.0}
REF_HZ = 1000.0
MAX_POINTS = 4000


def simulated(f, nominal: float = 8.0) -> np.ndarray:
    """The impedance of a generic two-way loudspeaker of `nominal` ohms, complex, at each frequency: 0.8 x nominal of
    voice-coil resistance; a bass resonance at 50 Hz adding 4 x nominal at its top (Q 1.2); a crossover bump at 1.8 kHz
    adding 1.25 x nominal (Q 0.7); and the voice coil's inductance, 0.25 mH at 8 ohms, shunted by 2 x nominal so its
    rise levels off. At 8 ohms: 7.7 ohms at its lowest (near 350 Hz), 38 at the bass peak, 17 around 1.8 kHz, 20 at 20 kHz."""
    f = np.asarray(f, dtype=float)
    k = nominal / 8.0

    def peak(r, f0, q):
        return r / (1 + 1j * q * (f / f0 - f0 / f))
    sl = 2j * np.pi * f * 0.25e-3 * k
    rp = 2.0 * nominal
    return 0.8 * nominal + peak(4.0 * nominal, 50.0, 1.2) + peak(1.25 * nominal, 1800.0, 0.7) + sl * rp / (sl + rp)


def check_points(points) -> List[List[float]]:
    """An impedance curve, checked and sorted: [[Hz, ohms, degrees], ...], or [Hz, ohms] where a point gives no phase (a
    curve with no phases at all takes the minimum phase its magnitude implies, curve_z; explicit zeros stay resistive)."""
    out = []
    if not isinstance(points, list):
        raise ValueError("points: a list of [Hz, ohms, degrees].")
    for p in points:
        if not isinstance(p, (list, tuple)) or len(p) < 2:
            raise ValueError("Each point is [Hz, ohms, degrees] (or [Hz, ohms]).")
        try:
            f, z, deg = float(p[0]), float(p[1]), float(p[2]) if len(p) > 2 and p[2] is not None else 0.0
        except (TypeError, ValueError):
            raise ValueError("Each point is [Hz, ohms, degrees]: numbers.") from None
        if not (math.isfinite(f) and math.isfinite(z) and math.isfinite(deg)) or f <= 0 or z <= 0:
            raise ValueError("Frequencies and ohms are above zero.")
        out.append([f, z, deg] if (len(p) > 2 and p[2] is not None) else [f, z])
    out.sort(key=lambda p: p[0])
    out = [p for i, p in enumerate(out) if i == 0 or p[0] > out[i - 1][0]]
    if len(out) < 3 or len(out) > MAX_POINTS:
        raise ValueError(f"An impedance curve needs 3 to {MAX_POINTS} points.")
    return out


def parse_text(text: str) -> List[List[float]]:
    """Points from a ZMA-style text file: frequency, ohms, degrees on each line (degrees may be missing); lines that
    don't start with a number are skipped. A file written with decimal commas ("20;8,1;-12") is read as such: a comma
    between digits with no decimal point anywhere in the file is a decimal mark, not a separator ("8,1" was 8 and 1),
    where every line also separates its numbers some other way (a semicolon, a tab or a space). Commas alone between
    whole numbers ("20,8,1") separate them: 20 Hz, 8 Ω, 1° (read as 20.8 and 0.1 before)."""
    pts = []
    lines = [ln for ln in text.splitlines() if re.match(r"^\s*[-+.\d]", ln)]
    body = "\n".join(lines)
    decimal_comma = ("." not in body and re.search(r"\d,\d", body) is not None
                     and all(re.search(r"[\d,]\s*[;\t ]\s*[-+\d]", ln.strip()) for ln in lines))
    for ln in text.splitlines():
        if not re.match(r"^\s*[-+.\d]", ln):
            continue
        if decimal_comma:
            ln = re.sub(r"(?<=\d),(?=\d)", ".", ln)
        nums = re.findall(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", ln)
        if len(nums) >= 2:
            pts.append([float(nums[0]), float(nums[1])] + ([float(nums[2])] if len(nums) > 2 else []))
    return pts


def minimum_phase_deg(f: np.ndarray, mag: np.ndarray) -> np.ndarray:
    """The minimum-phase angle (degrees) that goes with a magnitude curve, for an import that gives ohms alone: a
    loudspeaker's impedance is near minimum phase, and taking it as resistive moved the prediction by up to 0.25 dB.
    Bode's gain-phase relation: phi(w0) = (1/pi) integral dA/du ln coth(|u|/2) du, A = ln|Z|, u = ln(w/w0), on a dense
    log-frequency grid, the curve held flat two decades beyond its ends."""
    f = np.asarray(f, dtype=float)
    mag = np.asarray(mag, dtype=float)
    du = 0.01
    u = np.arange(math.log(f[0]) - 4.6, math.log(f[-1]) + 4.6, du)          # two decades of flat run-out either side
    A = np.interp(u, np.log(f), np.log(mag))
    dA = np.gradient(A, du)
    out = np.zeros(len(f))
    for k, lf0 in enumerate(np.log(f)):
        v = np.abs(u - lf0)
        kern = np.where(v > 1e-9, np.log(1.0 / np.tanh(np.maximum(v, 1e-9) / 2.0)), 0.0)
        out[k] = (dA * kern).sum() * du / math.pi
    return np.degrees(out)


def curve_z(points: List[List[float]], f) -> np.ndarray:
    """The curve's impedance at each frequency, complex: ohms and degrees interpolated on a log frequency scale, the end
    values held beyond the ends. Points without a phase (every angle 0) take the minimum phase their magnitude implies."""
    f = np.asarray(f, dtype=float)
    fx = np.array([p[0] for p in points], dtype=float)
    mg = np.array([p[1] for p in points], dtype=float)
    angles = np.array([p[2] if len(p) > 2 else 0.0 for p in points], dtype=float)
    if not any(len(p) > 2 for p in points) and len(points) >= 3:      # no phase given anywhere: the minimum phase the magnitude implies
        angles = minimum_phase_deg(fx, mg)
    x = np.log(fx)
    mag = np.exp(np.interp(np.log(f), x, np.log(mg)))
    deg = np.interp(np.log(f), x, np.unwrap(np.radians(angles)))
    return mag * np.exp(1j * deg)


def speaker_z(which: str, own: Optional[dict]):
    """(a function giving the loudspeaker's impedance at any frequencies, its name) for the setting `which`; (None, why)
    when it is the imported one and none has been imported; (None, "") when off."""
    if which in SIMULATED:
        return (lambda f: simulated(f, SIMULATED[which])), which.replace("Simulated", "a simulated") + " two-way"
    if which == "Imported":
        if not own or not own.get("points"):
            return None, "No loudspeaker impedance has been imported."
        return (lambda f: curve_z(own["points"], f)), str(own.get("name") or "the imported loudspeaker")
    return None, ""


def covered(which: str, own: Optional[dict]) -> Optional[Tuple[float, float]]:
    """The frequencies the loudspeaker's impedance is known over, (lowest, highest) Hz: an imported curve's first and
    last points (beyond them curve_z only holds its end values, which is no knowledge of the loudspeaker there); None
    for a simulated one, known at every frequency."""
    if which == "Imported" and own and own.get("points"):
        fx = [float(p[0]) for p in own["points"]]
        return min(fx), max(fx)
    return None


def ref_hz(f, lo: Optional[float] = None, hi: Optional[float] = None) -> float:
    """The frequency the response is taken against: 1 kHz, or the nearest of the sweep's first and last tones (and of
    lo, hi: the range the loudspeaker's curve covers) when 1 kHz lies outside them."""
    f = np.asarray(f, dtype=float)
    a, b = float(f[0]), float(f[-1])
    if lo is not None:
        a = max(a, float(lo))
    if hi is not None:
        b = min(b, float(hi))
    return min(max(REF_HZ, a), b) if a <= b else min(max(REF_HZ, float(f[0])), float(f[-1]))


def response(f, zout: np.ndarray, zs_of, emf_db=None, ref: Optional[float] = None) -> np.ndarray:
    """The response into the loudspeaker in dB against its value at `ref` (default ref_hz(f): 1 kHz, the nearest end
    if 1 kHz is outside). The reference is worked out at that frequency itself: the output impedance (smooth) read there
    between the sweep's points, the loudspeaker's (which may not be smooth at all) taken exactly there. zs_of:
    frequencies -> the loudspeaker's impedance. emf_db: the amplifier's own open-circuit response (dB) at each f, added:
    the divider alone said how the loudspeaker bends a flat amplifier; with the amplifier's own response in, it is what
    arrives at the loudspeaker."""
    f = np.asarray(f, dtype=float)
    zout = np.asarray(zout, dtype=complex)
    db = 20 * np.log10(np.abs(zs_of(f) / (zs_of(f) + zout)))
    fr = ref_hz(f) if ref is None else float(ref)
    zo_ref = complex(np.interp(math.log(fr), np.log(f), zout.real), np.interp(math.log(fr), np.log(f), zout.imag))
    zs_ref = complex(zs_of(np.array([fr]))[0])
    out = db - 20 * math.log10(abs(zs_ref / (zs_ref + zo_ref)))
    if emf_db is not None:
        e = np.asarray(emf_db, dtype=float)
        out = out + (e - float(np.interp(math.log(fr), np.log(f), e)))
    return out
