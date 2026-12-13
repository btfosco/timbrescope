"""Sweeps from an outside source: a test record, a test CD, a tape or a DAC plays its tones, and the analyzer only
listens (Metzler, Audio Measurement Handbook, on sweeps whose source is not the analyzer's own generator). The app
notices each new tone, waits until it holds steady, records it, and reads it as a stepped frequency sweep's step: the
level, THD, THD+N and harmonics at the frequency it measured. With no generator to measure against, a step's gain is
its level against the tone nearest a reference frequency (1 kHz unless set), and there is no phase.

    Listener(fs, need) is the part that decides, fed one block at a time; acquire(ctx) streams the inputs into it.

A tone is: at least half the power of the last half second in one spectral peak, louder than the silence threshold.
It is steady when three half-second looks in a row (a block apart) agree within 0.2 % (or a fifth of a look's
resolution) in frequency and 0.5 dB in level. It is new when it differs from the last tone recorded by 1 % (or one
resolution step) in frequency or 3 dB in level, or when silence or something that isn't a tone came between them.

test_file(...) writes a WAV file of the tones a sweep would play, each held long enough to be recorded, with a short
silence between them: the file to play from a computer through a DAC, or to burn to a CD, that this mode reads back.
"""
from __future__ import annotations

import collections
import math
import struct
from typing import Deque, List, Optional, Sequence, Tuple

import numpy as np

from . import engine as E
from . import settings as ST
from .settings import wiring
from qa403 import measure as M
from qa403 import sweep as SW

DETECT_S = 0.5                      # each look at the inputs: the last half second
DOMINANT = 0.5                      # a tone holds at least this share of the look's power in one peak
STEADY_LOOKS = 3                    # looks in a row that agree before the tone is recorded
CHANGE_LAG_S = 0.45                 # a change inside a look is noticed within this (half a look's peak switch, plus a block)
F_STEADY = 0.002                    # agreeing: within 0.2 % in frequency (or a fifth of a look's bin) ...
L_STEADY_DB = 0.5                   # ... and 0.5 dB in level (the digital preset; records and tapes wobble more)
# tvf.steadiness: how steady a look must hold before a tone is recorded, (fraction in frequency, dB in level). A steady
# digital source holds 0.2 % and 0.5 dB; a record's wow and a cassette's level wobble (+/-1 dB at 0.7 Hz) were recorded
# in 1 run of 4 at those, so the record and tape presets widen them
STEADINESS = {"Digital (CD, file)": (0.002, 0.5), "Record": (0.005, 1.0), "Tape": (0.01, 2.0)}
F_NEW = 0.01                        # a new tone: 1 % (or one bin) from the last one recorded ...
L_NEW_DB = 3.0                      # ... or 3 dB in level
MAX_TONES = 400


def block_size(fs: int) -> int:
    """A streamed block: about 85 ms at every rate."""
    return 4096 * max(1, int(fs) // 48000)


def look(x: np.ndarray, fs: int) -> Tuple[float, float]:
    """(frequency of the strongest peak, its share of the power): Hann window, the peak placed between its bins by a
    parabola through the log magnitudes."""
    n = len(x)
    X = np.abs(np.fft.rfft((x - x.mean()) * np.hanning(n)))
    p = X ** 2
    k_lo, k_hi = max(int(5.0 * n / fs), 1), min(int(0.45 * n), len(X) - 2)
    if k_hi <= k_lo + 2:
        return float("nan"), 0.0
    k = k_lo + 1 + int(np.argmax(X[k_lo + 1:k_hi]))
    total = float(p[k_lo:k_hi].sum())
    share = float(p[max(k - 3, 0):k + 4].sum()) / total if total > 0 else 0.0
    a, b, c = (math.log(max(v, 1e-30)) for v in X[k - 1:k + 2])
    den = a - 2 * b + c
    d = 0.5 * (a - c) / den if den < 0 else 0.0
    return (k + max(-0.5, min(0.5, d))) * fs / n, share


def fine(x: np.ndarray, fs: int, f0: float) -> float:
    """A tone's frequency to a small part of a bin: its Hann-windowed transform on a fine grid a bin either side of
    f0, the peak placed between the grid's points by a parabola (look() alone reads a 1 kHz tone 0.02 Hz low)."""
    n = len(x)
    xw = (x - x.mean()) * np.hanning(n)
    t = np.arange(n) / fs
    b = fs / n
    for span in (b, b / 20):
        grid = np.linspace(f0 - span, f0 + span, 21)
        mag = np.abs(np.exp(-2j * np.pi * np.outer(grid, t)) @ xw)
        k = int(np.argmax(mag))
        if 0 < k < len(grid) - 1:
            a_, b_, c_ = np.log(mag[k - 1:k + 2] + 1e-300)
            den = a_ - 2 * b_ + c_
            f0 = grid[k] + (0.5 * (a_ - c_) / den if den < 0 else 0.0) * (grid[1] - grid[0])
        else:
            f0 = grid[k]
    return float(f0)


def _dbv(x: np.ndarray) -> float:
    r = float(np.sqrt(np.mean((x - x.mean()) ** 2)))
    return 20 * math.log10(r) if r > 0 else -300.0


class Listener:
    """Fed the inputs a block at a time (feed), it records each steady new tone: `steps` holds {f, level, l, r,
    start, overloaded, inputRange} for each, `need` frames long. `ended` says why it finished, once it has."""

    def __init__(self, fs: int, need: int, chans: str = "LR", silence_dbv: float = -50.0, quiet_s: float = 5.0,
                 listen_s: float = 120.0, f_steady: float = F_STEADY, l_steady_db: float = L_STEADY_DB):
        self.fs, self.need, self.chans = int(fs), int(need), chans or "LR"
        self.f_steady, self.l_steady_db = float(f_steady), float(l_steady_db)     # the preset's tolerances (STEADINESS)
        self.silence_dbv, self.quiet_s, self.listen_s = float(silence_dbv), float(quiet_s), float(listen_s)
        self.win = int(DETECT_S * fs)
        self.bin = fs / self.win
        self.steps: List[dict] = []
        self.frames = 0                                  # every frame fed
        self.silent = 0                                  # frames of silence since the last tone
        self.ended: Optional[str] = None
        self.gap = True                                  # silence or another sound since the last tone recorded
        self.last: Optional[Tuple[float, float]] = None  # the last tone recorded: (Hz, dBV)
        self.looks_lost = 0                              # looks that weren't one steady tone (a glide, music, a change)
        self.reset()

    def reset(self) -> None:
        """Forget what has been heard so far of the tone now playing (after the input range changed)."""
        self.hist: Deque[Tuple[np.ndarray, np.ndarray]] = collections.deque()
        self.held = 0
        self.est: List[Tuple[float, float]] = []
        self.cap: Optional[dict] = None

    def _window(self, i: int) -> np.ndarray:
        x = np.concatenate([b[i] for b in self.hist])
        return x[-self.win:]

    def _steady(self, a: Tuple[float, float], b: Tuple[float, float], k: float = 1.0) -> bool:
        """Two looks agree within the tolerances (k times them: the capture's whole-stretch guard uses 2, so a slow glide
        that passes each look's test still ends the tone)."""
        return abs(b[0] - a[0]) <= k * max(self.f_steady * a[0], 0.2 * self.bin) and abs(b[1] - a[1]) <= k * self.l_steady_db

    def _new(self, t: Tuple[float, float]) -> bool:
        if self.gap or self.last is None:
            return True
        return abs(t[0] - self.last[0]) > max(F_NEW * self.last[0], self.bin) or abs(t[1] - self.last[1]) >= L_NEW_DB

    def feed(self, left: np.ndarray, right: np.ndarray, overloaded: bool = False, input_range: int = 0) -> Optional[dict]:
        """One block of each input. Returns the step just recorded, if this block completed one."""
        if self.ended:
            return None
        left, right = np.asarray(left, dtype=float), np.asarray(right, dtype=float)
        self.frames += len(left)
        self.hist.append((left, right))
        self.held += len(left)
        while self.held - len(self.hist[0][0]) >= self.win:
            self.held -= len(self.hist.popleft()[0])
        if self.frames >= self.listen_s * self.fs:
            self.ended = "time"
        if self.held < self.win:
            return None
        xs = {"L": self._window(0), "R": self._window(1)}
        lv = {c: _dbv(xs[c]) for c in self.chans}
        c = max(lv, key=lambda k: lv[k])
        if lv[c] < self.silence_dbv:                     # silence: the tone being recorded ended here
            self.silent += len(left)
            done = self._ended(int(input_range), DETECT_S)   # the whole look is quiet: it ended before the look began
            self.est, self.cap, self.gap = [], None, True
            if self.steps and self.silent >= self.quiet_s * self.fs:
                self.ended = self.ended or "quiet"
            return done
        self.silent = 0
        f, share = look(xs[c], self.fs)
        if not math.isfinite(f) or share < DOMINANT:     # not one tone: music, noise, two tones at a change
            done = self._ended(int(input_range))
            self.est, self.cap, self.gap = [], None, True
            self.looks_lost += 1
            return done
        t = (f, lv[c])
        if self.est and not self._steady(self.est[-1], t):
            done = self._ended(int(input_range))
            self.est, self.cap = [], None
            self.looks_lost += 1
            if done is not None:
                self.est.append(t)
                return done
        self.est.append(t)
        if self.cap is not None:
            if not self._steady(self.cap["tone"], t, 2.0):   # a slow glide passes each look's test, not this one
                done = self._ended(int(input_range))
                self.est, self.cap = [t], None
                return done
            self.cap["l"].append(left)
            self.cap["r"].append(right)
            self.cap["over"] = self.cap["over"] or bool(overloaded)
            self.cap["n"] += len(left)
        elif len(self.est) >= STEADY_LOOKS and self._new(t):
            # recorded from this block on: the look that ends here has held steady STEADY_LOOKS times
            self.cap = {"tone": t, "l": [left], "r": [right], "n": len(left), "over": bool(overloaded),
                        "start": self.frames - len(left), "channel": c}
        # a step is finished only once a whole look after its frames is still the same tone: each look covers the last
        # half second, so the blocks after a tone had ended still passed, and back-to-back tones of about a second were
        # recorded with the next tone's start in them (THD+N -8.6 dB for a clean -110.8)
        if self.cap is not None and self.cap["n"] >= self.need + self.win:
            return self._finish(int(input_range))
        return None

    def _ended(self, input_range: int, lag_s: float = CHANGE_LAG_S) -> Optional[dict]:
        """The tone being recorded has ended inside this look (another tone, a change; silence with lag_s a whole look):
        a change is noticed within `lag_s` of happening (a look's level moves 0.5 dB about an eighth of the way in, its
        peak switches over halfway, plus a block), so what came more than that before this look's end is still the
        tone. If that holds a whole step, the step is cut there and kept; else it is dropped."""
        cap = self.cap
        if cap is None:
            return None
        before = (self.frames - int(lag_s * self.fs)) - cap["start"]       # frames of it surely before the change
        if before >= self.need:
            cap["cut"] = True
            return self._finish(input_range)
        return None

    def _finish(self, input_range: int) -> dict:
        """The tone being recorded has its frames: a step, its frequency read again over the whole of it."""
        cap, self.cap = self.cap, None
        l, r = np.concatenate(cap["l"])[:self.need], np.concatenate(cap["r"])[:self.need]
        x = l if cap["channel"] == "L" else r
        f = fine(x, self.fs, look(x, self.fs)[0])
        st = {"f": float(f), "level": float(cap["tone"][1]), "l": l, "r": r, "start": cap["start"],
              "overloaded": cap["over"], "inputRange": input_range, "channel": cap["channel"], "cut": bool(cap.get("cut"))}
        self.steps.append(st)
        self.last, self.gap = (st["f"], st["level"]), False
        if len(self.steps) >= MAX_TONES:
            self.ended = "full"
        return st


def acquire(ctx: E.Ctx) -> E.Raw:
    """Listen for an outside source's tones: the steps of a stepped frequency sweep, recorded as they come."""
    s, qa = ctx.settings, ctx.qa
    g, w = s["tvf"], wiring(s["path"])
    fs = qa.sample_rate
    chans = w["channels"]
    n, avg = int(g["fft"]), int(g.get("avg") or 1)
    lo, hi = E.band_of(g, fs)
    wt = E.weighting_of(g, s)
    win = E.WINDOW_KEYS[g["win"]]
    B = block_size(fs)
    listen_s = float(g.get("listen") or 120.0)
    auto = g["range"] == "Auto"
    ctx.progress(0, 1, "Finding the input range")
    rng = E._auto_measure_range(ctx, None, None, chans, True) if auto else int(g["range"])
    E._set_range(ctx, rng)
    f_st, l_st = STEADINESS.get(g.get("steadiness", "Digital (CD, file)"), STEADINESS["Digital (CD, file)"])
    L = Listener(fs, n * avg, chans, float(g.get("silence", -50.0)), float(g.get("quiet", 5.0)), listen_s, f_st, l_st)
    steps: List[SW.Step] = []
    feed = E.step_feed(ctx, trace="provisional")
    raised: List[int] = []
    cancelled = False
    cut = 0                                              # steps cut where the tone ended inside a look (kept whole)
    first_fund: Dict[str, Optional[float]] = {}          # the first tone's level per input: the live points' gain reference
    with qa.live(block=B, queue_blocks=256) as sess:
        while not L.ended:
            if ctx.should_stop():
                cancelled = True
                break
            blk = sess.next_block()
            if blk is None:
                break
            if blk.overloaded and auto:
                rs = SW.P.INPUT_RANGES_DBV
                i = rs.index(blk.input_range) if blk.input_range in rs else len(rs) - 1
                if i < len(rs) - 1:                      # clipped: up a range, and what was heard of this tone dropped
                    sess.set_input_range(rs[i + 1])
                    raised.append(rs[i + 1])
                    L.reset()
                    continue
            st = L.feed(blk.left, blk.right, bool(blk.overloaded), int(blk.input_range))
            ctx.progress(min(L.frames, int(listen_s * fs)), int(listen_s * fs),
                         f"{len(L.steps)} tone{'' if len(L.steps) == 1 else 's'} heard" + (f", the last at {L.last[0]:.4g} Hz" if L.last else ": waiting for the first"))
            if st is None:
                continue
            readings = {}
            for c in chans:
                x = st["l"] if c == "L" else st["r"]
                # the live point as the analysis reads it: the tone put on a bin (no window), its gain against the first
                # tone heard (provisional: the analysis rebases on the tone nearest the reference). Read through Hann with
                # the gain in absolute dBV, a tone 0.03 % off nominal showed THD+N -61 dB live against -107 final.
                if g.get("fit", "Resample") == "Resample":
                    sp_live, _ = E.resampled_reading([x - x.mean()], fs, st["f"], refine=False, window=win)
                    r = M.analyse_tone_spectrum(sp_live, st["f"], lo, hi, wt, 10)
                else:
                    r = SW.tone_reading(x, fs, st["f"], n, avg, lo=lo, hi=hi, window_name=win, weighting=wt, max_harmonic=10)
                if first_fund.get(c) is None:
                    first_fund[c] = r.fundamental_dbv
                readings[c] = SW.Reading(r.level_dbv, r.fundamental_dbv, r.fundamental_dbv - (first_fund[c] or 0.0), None, r.thd_db, r.thdn_db, r.snr_db, list(r.harmonics_dbc))
            step = SW.Step(set_value=round(st["f"], 2), freq_hz=st["f"], level_dbv=0.0, input_range=st["inputRange"], output_range=None,
                           readings=readings, overloaded=st["overloaded"], raw=(st["l"], st["r"], st["start"]), n=n, averages=avg)
            steps.append(step)
            if st.get("cut"):
                cut += 1
            feed(step)
        dropped = int(sess.stats.dropped)
    if cancelled and len(steps) < E.KEEP_STEPS:
        raise E.Cancelled("cancelled")
    if not steps:
        raise E.MeasureError(f"No steady tone was heard in {L.frames / fs:.0f} s of listening: start the record, CD, tape or "
                             f"file playing its tones (each at least {least_tone_s(n, avg, fs):.1f} s long), and check the silence "
                             f"threshold ({float(g.get('silence', -50.0)):+g} dBV) is below their level.")
    why = {"time": None, "quiet": None, "full": f"{MAX_TONES} tones: the most a sweep holds"}.get(L.ended or "", None)
    res = SW.SweepResult("frequency", steps, stopped="cancelled" if cancelled else why, stop_reason="cancelled" if cancelled else None)
    return E._stepped_raw("tvf", fs, res, {
        "dbv": None, "channels": chans, "out_wiring": None, "in_wiring": w["in"], "drive": None, "load_ohms": E.load_ohms(s),
        "cancelled": cancelled, "emph": "None", "outside": {"heardS": round(L.frames / fs, 1), "ended": "cancelled" if cancelled else (L.ended or "stream"),
                                                            "raised": raised, "dropped": dropped, "lost": L.looks_lost, "cut": cut}})


def rebase(steps: List[dict], chans: str, ref_hz: float) -> Optional[dict]:
    """An outside source's steps: each one's gain made its level against the step nearest ref_hz (on each channel),
    and no phase. Returns {hz, dbv: {c: level}} for the reference step, None with no steps."""
    rows = [st for st in steps if any(st.get(c) for c in chans)]
    if not rows:
        return None
    ref = min(rows, key=lambda st: abs(math.log(max(st["f"], 1e-3) / ref_hz)))
    out = {"hz": ref["f"], "dbv": {}}
    for c in chans:
        if not ref.get(c) or ref[c].get("fundamental") is None:
            continue
        r0 = ref[c]["fundamental"]
        out["dbv"][c] = r0
        for st in rows:
            if st.get(c) and st[c].get("fundamental") is not None:
                st[c]["gain"] = E.num(st[c]["fundamental"] - r0, 5)
                st[c]["phase"] = None
    return out


LEAKY = ST.LEAKY_WINDOWS            # windows whose skirts read a tone between bins as noise


def outside_checks(meta: dict, steps: List[dict], window: str = "Hann") -> List[dict]:
    o = meta.get("outside") or {}
    out = [E.ck("ok", "outside.listened", f"Listened for {o.get('heardS', 0):g} s and recorded {len(steps)} tone{'' if len(steps) == 1 else 's'}; "
                                          + {"quiet": "it ended when the source fell silent.", "time": "it ended at the time set under Acquisition timeout.",
                                             "full": f"it ended at {MAX_TONES} tones.", "cancelled": "it was stopped."}.get(o.get("ended"), "the stream ended."),
                "listened")]
    if o.get("raised"):
        out.append(E.ck("warn", "outside.range_raised", f"The input clipped, so the range went up to +{o['raised'][-1]} dBV while it listened: the tone "
                                                         "playing then was recorded only if it went on long enough after. Start on that range to be sure of every tone.",
                        "range-raised"))
    if any(st.get("overloaded") for st in steps):
        out.append(E.ck("bad", "outside.clipped", "Some tones clipped the input: choose a higher input range.", "clipped",
                        ["thd", "thdn", "gain", "level"], at=[st["f"] for st in steps if st.get("overloaded")]))
    if o.get("dropped"):
        out.append(E.ck("warn", "outside.blocks_lost", f"{o['dropped']} block(s) were lost while it streamed: a tone being recorded then may be missing.",
                        "blocks-lost"))
    if window in LEAKY:                            # read through a window (tvf.fit "Window") that leaks
        out.append(E.ck("warn", "outside.window_leaks", f"An outside source's tones fall between the FFT's bins, and the {window} window's skirts then read as "
                                                         "noise: THD+N at low frequencies reads high. Choose Kaiser 14 (or Blackman-Harris) under Window: "
                                                         "it is worked out again from the recording.", "leakage", ["thdn"]))
    fs_ = [st["f"] for st in steps]
    if len(fs_) >= 3 and any(b < a for a, b in zip(fs_, fs_[1:])):
        out.append(E.ck("ok", "outside.out_of_order", "The tones didn't all rise in frequency: they are drawn by frequency, and the table keeps the order they came in.",
                        "out-of-order"))
    lost = int((meta.get("outside") or {}).get("lost") or 0)
    if lost:
        out.append(E.ck("ok", "outside.not_steady", f"{lost} look{'s' if lost != 1 else ''} at the inputs weren't one steady tone (a glide, a change, music, "
                                                    "noise): tones heard but never steady long enough aren't recorded. A record or tape that wobbles wants "
                                                    "the Record or Tape preset under The source holds a tone.", "not-steady"))
    return out


def test_tones(freqs: Sequence[float], fs: int, tone_s: float, gap_s: float, dbfs: float, channels: str = "LR",
               lead_s: float = 1.0) -> np.ndarray:
    """The test file's signal, frames x 2, full scale 1.0: silence, then each tone for tone_s (10 ms raised-cosine
    ends) and gap_s of silence after it; dbfs is the sine's peak against full scale."""
    ramp = int(0.01 * fs)
    nt, ng = int(round(tone_s * fs)), int(round(gap_s * fs))
    env = np.ones(nt)
    w = 0.5 - 0.5 * np.cos(np.pi * np.arange(ramp) / ramp)
    env[:ramp], env[-ramp:] = w, w[::-1]
    a = 10 ** (dbfs / 20)
    parts = [np.zeros(int(lead_s * fs))]
    t = np.arange(nt) / fs
    for f in freqs:
        parts.append(a * env * np.sin(2 * np.pi * f * t))
        parts.append(np.zeros(ng))
    x = np.concatenate(parts)
    return np.stack([x if "L" in channels else np.zeros_like(x), x if "R" in channels else np.zeros_like(x)], axis=1)


def wav_bytes(x: np.ndarray, fs: int, bits: int, seed: int = 0) -> bytes:
    """frames x 2 in [-1, 1] as a PCM WAVE file of 16 or 24 bits, with triangular dither of one step."""
    q = float(2 ** (bits - 1) - 1)
    rng = np.random.default_rng(seed)
    d = (rng.random(x.shape) - rng.random(x.shape))
    v = np.clip(np.round(x * q + d), -q - 1, q).astype(np.int32)
    if bits == 16:
        data = v.astype("<i2").tobytes()
    else:
        b = v.astype("<i4").view(np.uint8).reshape(-1, 4)[:, :3]
        data = b.tobytes()
    ba = 2 * bits // 8
    return (b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVE" + b"fmt " + struct.pack("<IHHIIHH", 16, 1, 2, fs, fs * ba, ba, bits)
            + b"data" + struct.pack("<I", len(data)) + data)


def least_tone_s(fft: int, avg: int, fs_analyzer: int) -> float:
    """How long a tone must last for this mode to record it: the looks that find it steady, then the step itself (a
    tone that goes on is finished once a whole look after the step is still the same tone; one that ends is cut where
    it ended, so it needs no more than this)."""
    return DETECT_S + STEADY_LOOKS * block_size(fs_analyzer) / fs_analyzer + fft * avg / fs_analyzer + 0.2
