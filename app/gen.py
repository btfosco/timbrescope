"""Signal generator: play any signal for as long as asked, and show what comes back.

The outputs play one loop of the chosen signal round and round, without a break: a sine, square, triangle or
sawtooth, two tones, white or pink noise, a tone burst, an amplitude- or frequency-modulated tone, or a WAVE file. The
right channel can lead or lag the left, or be inverted. While it plays the inputs are read block by block; when the time
is up (or Stop is pressed) the last blocks are kept and analysed as Level & distortion analyses a signal it listens to:
spectrum, waveform, bands, level, and distortion against the signal's own fundamental where it has one.

The level is the RMS of the sine with the same peak, as for the intermodulation signals: the ceiling at the device is a
peak, so every signal is held to it alike.
"""
from __future__ import annotations

import collections
import math
from pathlib import Path
from typing import Optional, Tuple

import numpy as np

from qa403 import signals
from qa403.acquisitions import acquiring
from qa403.errors import NotArmed

from . import engine as E
from . import settings as ST
from . import words as W
from .settings import wiring

MAX_FILE_S = 120.0
# the quiet first reading: these few steady tones are read in a short record, their lines' amplitudes added as if their
# peaks met (exact for AM: carrier and sidebands meet at the envelope's peak); every other signal is recorded whole (one
# loop), read by what its lines put on each input together where they can be fitted, else by its true peak (a noise)
QUIET_SHORT = ("Sine", "Two tones", "AM")
REPEATS_LOW = 0.5              # a noise of which less than this share of the power back repeats with its loop: not come back


def played_mod_hz(g: dict, fs: int, n: int) -> float:
    """The AM or FM rate the loop plays: the loop is one block of n frames, so the modulation goes to a whole number of
    cycles in it (signals.loop_wave), fs / n Hz apart: 1 Hz asked plays 5.86 Hz with an 8k block at 48 kHz."""
    return signals.bin_centred(float(g["modHz"]), fs, n)


def played_f2_hz(g: dict, fs: int, n: int) -> float:
    """Two tones: the second tone as the loop plays it, moved onto a bin of the n-frame block as the first is
    (signals.loop_wave): 7000 Hz asked plays 6984.38 Hz at 192 kHz with a 4096 block."""
    return signals.bin_centred(float(g["f2"]), fs, n)


def level_text(sig: dict) -> str:
    """The level as played, in words: for any signal but a sine the setting is the RMS of the sine with the same peak,
    so the signal's own RMS is given beside it (noise at -10 dBV that way is about -20 dBV RMS)."""
    t = f"{float(sig.get('dbv') or 0.0):+.1f} dBV"
    if sig.get("kind") in (None, "Sine"):
        return t
    rms = sig.get("rmsDbv")
    return t + " peak as a sine" + (f" ({rms:+.1f} dBV RMS)" if rms is not None else "")


def build(g: dict, fs: int, n: int, chans: str) -> Tuple[np.ndarray, np.ndarray, Optional[float], str]:
    """(left, right: one loop in volts at the device, the fundamental or None, what it is in words)."""
    kind = g["signal"]
    peak = math.sqrt(2) * 10 ** (float(g["level"]) / 20)
    if kind == "File":
        p = Path(str(g.get("file") or "")).expanduser()
        if not str(g.get("file") or "").strip():
            raise E.MeasureError("No file chosen: pick a WAVE file to play.")
        try:
            fl, fr, rate = signals.read_wav(p, MAX_FILE_S)
        except (OSError, ValueError) as e:
            raise E.MeasureError(f"Couldn't read {p.name}: {e}.") from None
        if rate != fs:
            raise E.MeasureError(f"{p.name} is at {rate} Hz and the analyzer at {fs} Hz: set the sample rate on the Analyzer page "
                                 "to the file's, or convert the file.")
        if len(fl) < 256:
            raise E.MeasureError(f"{p.name} holds under 256 frames.")
        # between the samples too, read as the loop it plays (the step from its end back to its start included), as
        # the live session's ceiling check reads it
        top = float(max(signals.true_peak_of(fl), signals.true_peak_of(fr)))
        if top <= 0:
            raise E.MeasureError(f"{p.name} is silent.")
        left, right, hz = fl / top, fr / top, None
        text = f"{p.name}, {len(fl) / fs:.1f} s, looped"
    else:
        # noise stops at the band's top by default: filled to 0.45 x the rate it carried 6-8 dB of ultrasonic power at
        # 192 kHz, to the device and its tweeters, and the audio-band level moved with the rate
        noise_top = {"20 kHz": 20000.0, "The band's top": E.band_of(g, fs)[1], "0.45 × the rate": None}.get(g.get("noiseTop", "20 kHz"), 20000.0)
        x, hz = signals.loop_wave(kind, fs, n, f=float(g["freq"]), f2=float(g["f2"]), ratio=float(g["ratio"]), on=int(g["on"]),
                                  period=int(g["period"]), down_db=None if g["down"] == "Silent" else float(g["down"]),
                                  mod_hz=float(g["modHz"]), depth=float(g["depth"]), deviation=float(g["deviation"]), noise_top_hz=noise_top)
        left = x
        # the right channel against the left: an exact fractional lead, in the frequency domain (the loop repeats exactly,
        # so a shift by any fraction of a frame is exact); whole frames gave 7.5 degree steps at 1 kHz, 75 at 10 kHz
        right = x
        if float(g["phaseR"]) and hz:
            d = float(g["phaseR"]) / 360.0 * fs / hz                     # frames of lead
            X = np.fft.rfft(x)
            fk = np.fft.rfftfreq(len(x), 1.0)
            right = np.fft.irfft(X * np.exp(2j * np.pi * fk * d), len(x))
        fz = hz or 0.0
        fm = played_mod_hz(g, fs, n)                    # the modulation as the one-block loop plays it, not as typed
        f2 = played_f2_hz(g, fs, n)                     # the second tone as the loop plays it, on a bin as the first is
        text = {"Sine": f"sine, {fz:g} Hz", "Two tones": f"{fz:g} Hz and {f2:g} Hz, {float(g['ratio']):g}:1",
                "Burst": f"{fz:g} Hz burst, {int(g['on'])} cycles in {int(g['period'])}", "AM": f"{fz:g} Hz, AM {float(g['depth']):g} % at {fm:.4g} Hz",
                "FM": f"{fz:g} Hz, FM ±{float(g['deviation']):g} Hz at {fm:.4g} Hz"}.get(
                    kind, f"{kind.lower()}, {fz:g} Hz" if hz else kind.lower())
    if g["polR"] == "Inverted":
        right = -right
    left = left * peak if "L" in chans else np.zeros(len(left))
    right = right * peak if "R" in chans else np.zeros(len(right))
    return left, right, hz, text


LINE_OVER = 100.0              # a bin over this many times the median of the bins around it: a steady line, not the noise
LINE_NEAR = (4, 16)            # the bins around a bin it is read against: 4 to 16 away (a Hann line's lobe is 2 each side)


def repeat_terms(a: np.ndarray, b: np.ndarray) -> Tuple[float, float]:
    """What two blocks (b already rolled to line up with a's loop) hold alike, and their power: (2 a·b, a·a + b·b), read
    in the frequency domain through Hann with every steady line taken out of the first. A hum (or any steady tone of the
    input's own) repeats almost exactly whenever a block holds close to a whole number of its cycles (60 Hz is 40.96
    cycles of 32768 frames at 48 kHz): counted, it read an open input's hum as 97 % of the noise come back. A line stands
    far over the bins around it and the noise played doesn't (a bin of a noise is 100 times the median of its neighbours
    about once in e^69), so the lines and their lobes go from what repeats and stay in the power: the share is of the
    noise played."""
    n = len(a)
    win = np.hanning(n + 1)[:n]                          # periodic: a loop of n frames lines up in both blocks alike
    A, B = np.fft.rfft(a * win), np.fft.rfft(b * win)
    w = np.full(len(A), 2.0)                             # each bin's weight in the sum over the whole spectrum
    w[0] = 1.0
    if n % 2 == 0:
        w[-1] = 1.0
    p = np.abs(A) ** 2 + np.abs(B) ** 2
    lo, hi = LINE_NEAR
    if len(p) > 2 * hi + 1:
        padded = np.pad(p, hi, mode="reflect")
        near = np.lib.stride_tricks.sliding_window_view(padded, 2 * hi + 1)
        ref = np.median(np.concatenate([near[:, :hi - lo + 1], near[:, hi + lo:]], axis=1), axis=1)
        line = p > LINE_OVER * ref
        # the line's lobe and the leakage beside it go too
        keep = ~np.convolve(line.astype(float), np.ones(2 * lo + 1), mode="same").astype(bool)
    else:
        keep = np.ones(len(p), bool)
    x = 2.0 * float(np.sum((w * (A * np.conj(B)).real)[keep]))
    return x, float(np.sum(w * p))


def acquire(ctx: E.Ctx) -> E.Raw:
    s, qa = ctx.settings, ctx.qa
    g, w = s["gen"], wiring(s["path"])
    fs, n, n_avg, chans = qa.sample_rate, int(g["fft"]), int(g["avg"]), w["channels"]
    if n * n_avg > E.MAX_FRAMES:
        raise E.MeasureError(f"averages x FFT size is {n * n_avg} frames; at most {E.MAX_FRAMES}")
    left, right, hz, text = build(g, fs, n, chans)
    dur = float(g["duration"])
    level = float(g["level"])
    # the quiet first reading (0.45.0, app.idle): the loop 40 dB lower on the top range, both inputs read, before
    # anything plays at the level (the automatic range's play among it)
    E.quiet_first(ctx, f"the Signal generator at {W.minus(f'{level:g}')} dBV", level, chans,
                  [E.loop_piece(left, right, fs, short=g["signal"] in QUIET_SHORT)])
    ctx.progress(0, 1, "Setting the input range")
    if g["range"] == "Auto":
        # one short play on the least sensitive range to see what comes back, then the range that takes it with room
        E._set_range(ctx, 42)
        lead = signals.lead_frames(fs)
        m = 8192
        idx = (np.arange(2 * lead + m) - lead) % len(left)
        with acquiring(counts=False):
            rec = qa.record_waveform(m, left=signals.fade_ends(left[idx], fs), right=signals.fade_ends(right[idx], fs))
        pk = max(float(np.max(np.abs(rec.left))), float(np.max(np.abs(rec.right))), 1e-6)
        E._set_range(ctx, E.auto_range(qa, 20 * math.log10(pk / math.sqrt(2)) + 3.0))
    else:
        E._set_range(ctx, int(g["range"]))
    blocks = collections.deque(maxlen=n_avg)
    t0, over, cancelled, el = None, False, False, 0.0
    # a noise loops once a block: two blocks of one stream hold it alike, the input's own noise and hum don't. What
    # repeats from one block to the next, over all of each, is the share of what came back that is the signal played
    rep, prev = {"L": [0.0, 0.0], "R": [0.0, 0.0]}, None
    with qa.live(block=n, queue_blocks=4, waveform=(left, right), waveform_hz=hz, tone_dbv=level) as sess:
        while True:
            if ctx.should_stop():
                cancelled = True
                break
            past = getattr(qa, "input_over", None)
            if past is not None:
                # a block read past what the analyzer's inputs take: the stream has silenced the outputs, and a run that
                # would take another block ends here rather than read on in silence (as every other run does: NotArmed)
                raise NotArmed(past["words"])
            blk = sess.next_block()
            if blk is None:
                break
            if not blk.settled:
                continue
            at = blk.index * n / fs
            if t0 is None:
                t0 = at
            el = at - t0 + n / fs
            blocks.append(blk)
            if hz is None and g["signal"] != "File":
                if prev is not None and prev.segment == blk.segment:
                    d = (int(blk.frame_start) - int(prev.frame_start)) % n
                    for c, a, b in (("L", prev.left, blk.left), ("R", prev.right, blk.right)):
                        a = np.asarray(a, float) - float(np.mean(a))
                        b = np.roll(np.asarray(b, float) - float(np.mean(b)), d)
                        x, p = repeat_terms(a, b)
                        rep[c][0] += x
                        rep[c][1] += p
                prev = blk
            over = over or bool(blk.overloaded)
            rms = float(np.sqrt(np.mean((blk.left - blk.left.mean()) ** 2)))
            # (0.52.0) the seconds measured, counted against the generator duration and named so: the play time in all
            # (the lead-in and whole blocks) is the panel's and the result's, said once each
            ctx.progress(min(int(el), int(dur)), max(1, int(dur)), W.minus(
                f"Playing {text} · {el:.0f} of {dur:.0f} s measured · IN L {20 * math.log10(max(rms, 1e-12)):+.1f} dBV"))
            if el >= dur - 1e-9 and len(blocks) >= n_avg:
                break
    # what the outputs carried, from the fade in to the end of the fade out: the lead-in, any block not kept and the
    # output queued ahead of the inputs included (whole blocks are read, so it can be well over gen.duration)
    played = sess.stats.sounding / fs
    if not blocks:
        if cancelled:
            raise E.Cancelled("cancelled")
        raise E.MeasureError("nothing came back: the stream ended before a block was complete")
    arrays = {"L": np.stack([b.left.astype(np.float32) for b in blocks]), "R": np.stack([b.right.astype(np.float32) for b in blocks])}
    return E.Raw("gen", fs, arrays, {"tone": False, "f": hz, "dbv": level, "channels": chans, "fft": n, "avg": len(blocks),
                                     "out_wiring": w["out"], "in_wiring": w["in"], "exact": False, "drive": None,
                                     "load_ohms": E.load_ohms(s), "input_range": qa.input_range, "output_range": blocks[-1].output_range,
                                     "overloaded": over, "block_starts": [int(b.frame_start) for b in blocks],
                                     "signal": g["signal"], "text": text, "played_s": round(played, 2), "cancelled": cancelled,
                                     "repeats": {c: round(max(0.0, v[0] / v[1]), 4) for c, v in rep.items() if v[1] > 0} or None,
                                     "ext_db": list(E.ext_db(s)),          # the gain before IN L, IN R the readings were divided by
                                     # the loop's own RMS, dBV: the level setting is the RMS of the sine with the same peak
                                     "rms_dbv": _rms_dbv(left if "L" in chans else right),
                                     "mod_hz": played_mod_hz(g, fs, n) if g["signal"] in ("AM", "FM") else None,
                                     "f2": played_f2_hz(g, fs, n) if g["signal"] == "Two tones" else None})


def _rms_dbv(x: np.ndarray) -> Optional[float]:
    rms = float(np.sqrt(np.mean(np.asarray(x, float) ** 2))) if len(x) else 0.0
    return round(20 * math.log10(rms), 2) if rms > 0 else None


def as_thd(s: dict) -> dict:
    """The settings Level & distortion's analysis reads, taken from this page's: it shares their names."""
    g = s["gen"]
    thd = dict(ST.defaults()["thd"])
    thd.update({k: g[k] for k in thd if k in g})
    thd["wave"] = "Off: listen only"
    return dict(s, thd=thd)


# the signals of several lines or a changing envelope: not one steady tone, so no reading against one (analyse)
NOT_ONE_TONE = ("Two tones", "AM", "FM", "Burst")


def one_tone_only(k: dict) -> bool:
    """Whether a check of analyse_thd's holds only of one steady tone read (it marks them "about": "tone"): its harmonics,
    its leakage through the window, the notch widened for it, its spread, or no tone found. A signal with no one tone
    leaves them out: a noise's strongest bin and a burst's or an FM's spread are the signal itself, not a tone lost in
    noise, leaking or wandering, and the readings they speak of are blank there."""
    return k.get("about") == "tone"


def mains_found(k: dict) -> bool:
    """Whether a check of analyse_thd's says the mains reads the other nominal (marked "about": "mains"). A signal of
    several lines leaves it out: FM's, AM's and two tones' sidebands and a burst's lines stand at multiples of 50 or 60 Hz
    as readily as hum does (FM at 100 Hz with 500 Hz deviation read 'A line stands at 50.08 Hz ... the mains here reads 50
    Hz' on a plain loopback)."""
    return k.get("about") == "mains"


def _leak_reading_kept(key: str) -> bool:
    """Whether a reading the leakage message names stands for a signal with no tone, or not one steady tone: THD+N, the
    harmonics and the density are withheld there, so none does."""
    return key != "thdn" and not key.startswith("H") and not key.startswith("density:")


def analyse(raw: E.Raw, s: dict) -> dict:
    meta = raw.meta
    r = E.analyse_thd(E.Raw("thd", raw.fs, raw.arrays, meta), as_thd(s))
    r["meas"] = "gen"
    # an output the generator left silent: its input holds crosstalk and noise, no gain, distortion or SNR
    E.blank_unplayed(r["channels"], meta.get("channels") or "LR")
    # a burst's cycle is a whole number of frames, so its frequency can be well off the one typed (7 kHz plays 6857 Hz
    # at 48 kHz; 15 and 20 kHz both 12 kHz): more than 1 % off is said
    if meta["signal"] == "Burst" and meta.get("f") and (s.get("gen") or {}).get("freq"):
        asked = float(s["gen"]["freq"])
        if abs(meta["f"] / asked - 1.0) > 0.01:
            r.setdefault("checks", []).append({"level": "warn", "text": f"The burst's tone plays at {meta['f']:.4g} Hz, {100 * (meta['f'] / asked - 1):+.1f} % from the "
                                                                       f"{asked:g} Hz asked: a burst's cycle is a whole number of frames ({round(raw.fs / meta['f'])} here). "
                                                                       "A frequency the rate divides evenly plays as typed."})
    r["signal"] = {"kind": meta["signal"], "text": meta["text"], "hz": E.num(meta.get("f"), 4), "dbv": meta["dbv"], "rmsDbv": meta.get("rms_dbv"),
                   "modHz": E.num(meta.get("mod_hz"), 4), "hz2": E.num(meta.get("f2"), 4), "channels": meta["channels"], "playedS": meta.get("played_s"),
                   "phaseR": float(g_phase) if (g_phase := float((s.get("gen") or {}).get("phaseR") or 0.0)) and meta.get("f") else None}
    # AM and FM: the loop is one block long, so the modulation plays at a whole number of cycles a block; more than 1 %
    # from the rate typed is said (1 Hz asked played 5.86 Hz with an 8k block at 48 kHz)
    if meta.get("mod_hz") and (s.get("gen") or {}).get("modHz"):
        asked, got = float(s["gen"]["modHz"]), float(meta["mod_hz"])
        if abs(got / asked - 1.0) > 0.01:
            r.setdefault("checks", []).append({"level": "warn", "text": f"The modulation plays at {got:.4g} Hz, {100 * (got / asked - 1):+.1f} % from the "
                                                                       f"{asked:g} Hz asked: the signal repeats once an FFT block ({int(meta.get('fft') or 0)} frames), so "
                                                                       f"the modulation makes a whole number of cycles in it, steps of {raw.fs / int(meta.get('fft') or 1):.3g} Hz. "
                                                                       "A larger FFT size brings it nearer."})
    # two tones: the second is moved onto a bin as the first is; more than 1 % from the frequency typed is said
    if meta.get("f2") and (s.get("gen") or {}).get("f2"):
        asked, got = float(s["gen"]["f2"]), float(meta["f2"])
        if abs(got / asked - 1.0) > 0.01:
            r.setdefault("checks", []).append({"level": "warn", "text": f"The second tone plays at {got:.4g} Hz, {100 * (got / asked - 1):+.1f} % from the "
                                                                       f"{asked:g} Hz asked: the signal repeats once an FFT block ({int(meta.get('fft') or 0)} frames), so "
                                                                       f"each tone sits on a bin, steps of {raw.fs / int(meta.get('fft') or 1):.3g} Hz. "
                                                                       "A larger FFT size brings it nearer."})
    # a signal with no tone in it (noise, a file): THD, THD+N, SNR, SINAD, ENOB and the harmonics read against its
    # strongest random bin and mean nothing; the level, wideband, crest and spectrum stand
    if meta["signal"] in ("White noise", "Pink noise", "File"):
        r["toneless"] = True
        # the generator played it and it came back: a signal was found, it has no tone. Read by the peak, analyse_thd
        # calls that 'no signal found' (its words for listening and hearing nothing); they don't belong here
        r["noSignal"] = False
        r["checks"] = [k for k in r.get("checks", []) if not one_tone_only(k)]
        for c in "LR":
            ch = r["channels"].get(c)
            if ch:
                ch.pop("noSignal", None)
                # (the noise alone and its density too: the whole band is the signal, and the level gives it; and the
                # spurs: a bin of the noise played, 94 dB over the floor above a band stopped at 20 kHz, is no other peak)
                for k in ("thd", "thdn", "snr", "sinad", "enob", "thdFloor", "thdBound", "thdEven", "thdOdd", "thdGroup", "thdnLevel", "thdLevel", "phase", "polarity", "made",
                          "noiseLevel", "density", "spurs"):
                    ch[k] = None
                ch["harmonics"] = []
                # the leakage message on none of those [design F4/F5 4]
                if "leakLimited" in ch:
                    ch["leakLimited"] = E.leak_kept(ch["leakLimited"], _leak_reading_kept)
        # no strongest line is named: a random bin of the noise is no frequency of the signal's
        r["fundamentalHz"] = None
        r["summary"] = f"Played {meta['text']} at {level_text(r['signal'])} for {meta.get('played_s', 0):g} s · back " + " / ".join(
            f"{r['channels'][c]['level']:.1f}" for c in "LR" if r["channels"].get(c) and r["channels"][c].get("level") is not None) + " dBV"
        r.setdefault("checks", []).append({"level": "ok", "text": "No tone in this signal: THD, THD+N and SNR don't apply, so they are left blank; the level, "
                                                                   "the wideband reading, the crest factor and the spectrum stand."})
        # a noise loops once a block, so what came back of it repeats from block to block and the input's own noise
        # doesn't: an input that holds little of it (a lead out, the device off) reads its own floor, which is said
        rep = meta.get("repeats") or {}
        for c in meta.get("channels") or "LR":
            ch = r["channels"].get(c)
            if not ch or rep.get(c) is None:
                continue
            ch["repeats"] = E.num(100.0 * rep[c], 3)
            if rep[c] < REPEATS_LOW:
                lv = ch.get("level")
                r["checks"].append({"level": "warn", "text": f"IN {c}: little of the noise played came back ({W.sig(100.0 * rep[c])} % of what it read "
                                    "repeats with the loop the outputs play), so its level" + (f", {W.sig(lv)} dBV," if lv is not None else "")
                                    + " is mostly noise or hum of its own, not the signal. Check the lead to that input and that the device is on."})
    # a signal of several lines or a changing envelope (two tones, AM, FM, a burst) is not one steady tone: the second
    # tone reads as a harmonic, the modulation's sidebands as hum or noise, a burst's quiet part as the noise, and the
    # median cycle (the two peaks) is the quiet part or the trough. Only the level, the wideband reading, the true peak,
    # the crest factor, the spectrum and the frequency stand (and a burst's recovery, below)
    if meta["signal"] in NOT_ONE_TONE:
        r["notOneTone"] = True
        # it was played and came back: the strongest peak standing low over a burst's spread spectrum is no 'no signal'
        r["noSignal"] = False
        r["checks"] = [k for k in r.get("checks", []) if not one_tone_only(k) and not mains_found(k)]
        median_cycle = meta["signal"] in ("Burst", "AM")
        for c in "LR":
            ch = r["channels"].get(c)
            if ch:
                ch.pop("noSignal", None)
                for k in ("thd", "thdn", "snr", "sinad", "enob", "thdFloor", "thdBound", "thdEven", "thdOdd", "thdGroup", "thdnLevel", "thdLevel", "made",
                          "spurs", "noiseLevel", "density", "leakageDbc") + (("peakPos", "peakNeg", "asym") if median_cycle else ()):
                    if k in ch:
                        ch[k] = None
                ch["harmonics"] = []
                ch["leakageOver"] = ch["harmonicsUnread"] = False
                if "leakLimited" in ch:
                    ch["leakLimited"] = E.leak_kept(ch["leakLimited"], _leak_reading_kept)
                if "spreadHz" in ch:
                    ch["spreadHz"], ch["spreadCrowded"], ch["spreadOver"], ch["spreadByHarmonics"] = None, False, False, False
        what = {"Burst": "A burst", "AM": "An AM tone", "FM": "An FM tone", "Two tones": "Two tones"}[meta["signal"]]
        r.setdefault("checks", []).append({"level": "ok", "text": f"{what} {'are' if meta['signal'] == 'Two tones' else 'is'} not one steady tone: THD, THD+N, SNR, SINAD, "
                                                                   "the noise and its make-up don't apply, so they are left blank"
                                                                   + (" (and the two peaks, which are read from the median cycle)" if median_cycle else "")
                                                                   + "; the level, the wideband reading, the true peak, the crest factor and the spectrum stand."})
    r["stopped"] = "cancelled" if meta.get("cancelled") else None
    # a burst with a quieter tone between: what the device does after being driven hard (recovery.py)
    r["recovery"] = None
    g = s["gen"]
    if meta["signal"] == "Burst" and g.get("down") != "Silent" and meta.get("f"):
        from . import recovery as RV
        r["recovery"] = RV.analyse({c: raw.arrays[c].astype(float) for c in "LR"}, raw.fs, float(meta["f"]), int(g["on"]), int(g["period"]),
                                   float(g["down"]), meta.get("channels") or "LR", g.get("timing", "Within 1 dB"))
        if r["recovery"] is None:
            r.setdefault("checks", []).append({"level": "warn", "text": "The recovery after the burst couldn't be read: the block must hold at "
                                               "least two burst periods (a larger FFT size, or fewer cycles in the period), and the burst must come back."})
        elif any((ch or {}).get("unsettled") for ch in (r["recovery"].get("channels") or {}).values()):
            r.setdefault("checks", []).append({"level": "warn", "text": "The device hadn't settled before the next burst: the quiet part (or the burst) was "
                                               "still moving by more than 0.1 dB where the references are taken, so the recovery, release and compression "
                                               "read short. Lengthen the period (a longer Burst period, or a shorter Burst length), so the quiet part outlasts the release."})
        if r["recovery"] is not None and g.get("timing") == "ANSI S3.22" and abs(float(g["down"]) - RV.ANSI_STEP_DB) > 0.5:
            r.setdefault("checks", []).append({"level": "ok", "text": f"ANSI S3.22's criteria (within 3 dB after the step up, 4 dB after the step down) "
                                               f"applied to a {float(g['down']):g} dB step: the standard times a {RV.ANSI_STEP_DB:g} dB step (55 to 90 dB SPL) "
                                               "at 250 to 4000 Hz, and the times depend strongly on the step. Set Interburst attenuation to 35 dB to follow it."})
    r["summary"] = f"Played {meta['text']} at {level_text(r['signal'])} for {meta.get('played_s', 0):g} s · back " + " / ".join(
        f"{r['channels'][c]['level']:.1f}" for c in "LR" if r["channels"].get(c) and r["channels"][c].get("level") is not None) + " dBV"
    if meta.get("cancelled"):
        r.setdefault("checks", []).append({"level": "warn", "text": "Stopped early: the last blocks are saved."})
    return r
