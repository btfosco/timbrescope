"""The app's engine side: one analyzer (the QA403 on USB, or the simulated one in demo mode), its live session, and
what the window shows, worked out block by block on a reader thread. Every method returns plain JSON-able data and
never raises: an error comes back as {"error": "..."}.

Safety is the engine's (qa403.analyzer, qa403.live) plus two rules here: a tone needs the hookup confirmed in the
window first, and nothing above CEILING_DBV at the device is played."""
from __future__ import annotations

import math
import threading
from typing import Optional

import numpy as np

from qa403 import QA403, AnalyzerBusy, AnalyzerNotFound, QA403Error
from qa403 import measure as M
from qa403.fake import FakeAnalyzer
from qa403.sweep import LOOPBACK_DELAY_FRAMES, phase_against_generator

from . import APP_VERSION

CEILING_DBV = 0.0
COLS = 960                       # display columns across the spectrum, log-spaced
FMIN = 10.0
WINDOWS = {"Rectangle": "rect", "Bartlett": "bartlett", "Hamming": "hamming", "Hann": "hann",
           "Blackman-Harris": "blackmanharris", "Flat top": "flattop"}
WIRINGS = ("balanced", "unbalanced")


def _num(v) -> Optional[float]:
    return None if v is None or not math.isfinite(v) else round(float(v), 4)


def columns(f: np.ndarray, db: np.ndarray, cols: int = COLS, fmin: float = FMIN, fmax: float = 24000.0):
    """dB per bin -> the max and min in each of `cols` log-spaced columns, as tenths of a dB (ints); a column too narrow
    to hold a bin takes the nearest one."""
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


class Backend:
    def __init__(self, demo: bool = False, demo_realtime: bool = True):
        self.lock = threading.RLock()
        self.demo = demo
        self.demo_realtime = demo_realtime
        self.qa: Optional[QA403] = None
        self.live = None
        self.reader: Optional[threading.Thread] = None
        self.cfg: dict = {}
        self.latest: Optional[dict] = None
        self.seq = 0
        self.error: Optional[str] = None

    # -- connection ---------------------------------------------------------------------------------------------
    def connect(self, demo: Optional[bool] = None) -> dict:
        with self.lock:
            self._stop_live()
            self._close()
            want_demo = self.demo if demo is None else bool(demo)
            try:
                if want_demo:   # a balanced stereo loopback, like the bench
                    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, realtime=self.demo_realtime)
                    qa = QA403(fake, input_wiring="balanced")
                else:
                    qa = QA403(input_wiring="balanced")
                qa.connect()
            except QA403Error as e:
                return {"error": str(e), "notFound": isinstance(e, AnalyzerNotFound), "busy": isinstance(e, AnalyzerBusy)}
            self.qa, self.demo, self.error = qa, want_demo, None
            return self.status()

    def status(self) -> dict:
        with self.lock:
            qa = self.qa
            st = {"version": APP_VERSION, "demo": self.demo, "connected": bool(qa and qa.connected), "error": self.error,
                  "running": bool(self.live is not None and self.live.running), "ceiling": CEILING_DBV}
            if qa is not None and qa.connected:
                st.update(serial=qa.info.serial if qa.info else "", rate=qa.sample_rate, inputRange=qa.input_range,
                          outputRange=qa.output_range, armed=qa.armed, wiring=qa.output_wiring if qa.armed else None)
            if self.live is not None:
                s = self.live.stats
                st["stats"] = dict(blocks=s.blocks, dropped=s.dropped, underruns=s.underruns, segments=s.segments)
            return st

    def shutdown(self) -> None:
        with self.lock:
            self._stop_live()
            self._close()

    def _close(self) -> None:
        if self.qa is not None:
            try:
                self.qa.close()
            except Exception:
                pass
            self.qa = None

    # -- live -----------------------------------------------------------------------------------------------------
    def start(self, cfg: dict) -> dict:
        """cfg: tone (bool), freq (Hz), level (dBV at the device), channels ('L', 'R', 'LR'), wiring ('balanced' or
        'unbalanced'), inputRange (dBV), block (frames), window (a WINDOWS name), confirmed (the hookup check)."""
        with self.lock:
            if self.qa is None or not self.qa.connected:
                return {"error": "Not connected to an analyzer."}
            self._stop_live()
            try:
                block = int(cfg.get("block", 32768))
                if cfg.get("window", "Hann") not in WINDOWS:
                    raise ValueError(f"unknown window {cfg.get('window')!r}")
                self.qa.set_input_range(int(cfg.get("inputRange", 6)))
                kw = {}
                if cfg.get("tone"):
                    if not cfg.get("confirmed"):
                        return {"error": "Confirm the hookup before the output plays."}
                    level = float(cfg["level"])
                    if level > CEILING_DBV:
                        return {"error": f"{level:+.1f} dBV is above the {CEILING_DBV:+.1f} dBV ceiling at the device."}
                    wiring = cfg.get("wiring", "balanced")
                    if wiring not in WIRINGS:
                        raise ValueError(f"unknown wiring {wiring!r}")
                    self.qa.arm(CEILING_DBV, output=wiring)
                    kw = dict(tone_hz=float(cfg["freq"]), tone_dbv=level, channels=cfg.get("channels", "LR"))
                self.cfg = dict(cfg, block=block)
                self.live = self.qa.live(block=block, queue_blocks=4, **kw)
            except (QA403Error, ValueError, KeyError) as e:
                self._disarm()
                return {"error": str(e)}
            self.error, self.latest = None, None
            self.reader = threading.Thread(target=self._read, args=(self.live,), name="qa403-app-reader", daemon=True)
            self.reader.start()
            return self.status()

    def stop(self) -> dict:
        with self.lock:
            self._stop_live()
            return self.status()

    def set_tone(self, freq: float, level: float, channels: Optional[str] = None) -> dict:
        with self.lock:
            if self.live is None or not self.live.running or not self.cfg.get("tone"):
                return {"error": "The output isn't playing."}
            if float(level) > CEILING_DBV:
                return {"error": f"{float(level):+.1f} dBV is above the {CEILING_DBV:+.1f} dBV ceiling at the device."}
            try:
                f = self.live.set_tone(float(freq), float(level), channels or self.cfg.get("channels", "LR"))
            except (QA403Error, ValueError) as e:
                return {"error": str(e)}
            self.cfg.update(freq=float(freq), level=float(level), channels=channels or self.cfg.get("channels", "LR"))
            return {"freq": f}

    def set_range(self, dbv: int) -> dict:
        with self.lock:
            if self.live is None or not self.live.running:
                return {"error": "Not running."}
            try:
                self.live.set_input_range(int(dbv))
            except (QA403Error, ValueError) as e:
                return {"error": str(e)}
            self.cfg["inputRange"] = int(dbv)
            return {"inputRange": int(dbv)}

    def set_window(self, name: str) -> dict:
        if name not in WINDOWS:
            return {"error": f"unknown window {name!r}"}
        with self.lock:
            self.cfg["window"] = name                 # analysis only: the next block uses it
            return {"window": name}

    def latest_after(self, seq: int) -> Optional[dict]:
        with self.lock:
            if self.latest is not None and self.latest["seq"] > int(seq):
                return self.latest
            return None

    def _stop_live(self) -> None:
        live, self.live = self.live, None
        if live is not None:
            live.stop()
        if self.reader is not None and self.reader is not threading.current_thread():
            self.reader.join(timeout=3)
        self.reader = None
        self._disarm()

    def _disarm(self) -> None:
        if self.qa is not None:
            self.qa.disarm()

    def _read(self, live) -> None:
        while True:
            try:
                blk = live.next_block(timeout=3.0)
            except Exception as e:                    # the session failed: it has already silenced and disarmed
                with self.lock:
                    self.error = str(e)
                return
            if blk is None:
                return
            payload = self._payload(blk)
            with self.lock:
                if self.live is not live:
                    return
                self.seq += 1
                payload["seq"] = self.seq
                self.latest = payload

    def _payload(self, blk) -> dict:
        win = WINDOWS.get(self.cfg.get("window", "Hann"), "hann")
        fs = blk.fs
        out = {"index": blk.index, "settled": blk.settled, "segment": blk.segment, "tone": _num(blk.tone_hz),
               "level": _num(blk.tone_dbv), "channels": blk.channels, "inputRange": blk.input_range,
               "outputRange": blk.output_range, "overloaded": blk.overloaded, "fs": fs, "block": len(blk.left),
               "fmin": FMIN, "fmax": fs / 2, "cols": COLS, "window": self.cfg.get("window", "Hann"), "spec": {}, "read": {}}
        for c, x in (("L", blk.left), ("R", blk.right)):
            sp = M.spectrum(x, fs, win)
            db = 20 * np.log10(np.maximum(sp.amp, 1e-12))
            out["spec"][c + "mx"], out["spec"][c + "mn"] = columns(sp.f, db, COLS, FMIN, fs / 2)
            if blk.tone_hz is not None:
                r = M.analyse_tone_spectrum(sp, blk.tone_hz)
                ph = phase_against_generator(x, blk.tone_hz, fs, blk.frame_start, LOOPBACK_DELAY_FRAMES.get(fs), blk.tone_phase)
                out["read"][c] = dict(level=_num(r.level_dbv), fund=_num(r.fundamental_dbv), thd=_num(r.thd_db),
                                      thdn=_num(r.thdn_db), snr=_num(r.snr_db), phase=_num(ph),
                                      h=[_num(v) for _, v in r.harmonics_dbc[:4]])
            else:
                nz = M.analyse_noise(x, fs)
                out["read"][c] = dict(rms=_num(nz.rms_dbv), a=_num(nz.a_weighted_dbv), dc=_num(1000 * nz.dc_v))
        return out
