"""Fixed simulated units' characterisations and DAC runs judged against them, made the same way by any version, so a later
version's figures can be set beside those an earlier one saved:

- tests/data/char_golden_unbalanced.json, written by version 0.50.0 (commit d21e3db0) from this module: the unbalanced
  procedure's record at 192 kHz and a DAC run's Noise & hum at 192 kHz judged against it ("record", "dac", make_both),
  and a DAC's Level & distortion and Intermodulation at 48 kHz (captured at 192 kHz) judged against that record
  ("thd48", "imd48", make_more);
- tests/data/char_golden_balanced.json (make_balanced): the balanced procedure's record at 192 kHz and a whole DAC
  run's Level & distortion at 48 kHz with balanced inputs judged against it; no version before 0.51.0 could make it, so it is
  written by the commit that adds the file, and holds every later one to it.

Each file says in its "_header" which commit wrote it. Simulated analyzer and simulated DAC only; nothing is played to the
computer's audio devices. Whatever depends on the clock (when a part was made, how long it took, ids and paths) is left
out of what is compared; in what make_more and make_balanced write, a list longer than 16 items (a graph's points, a
spectrum) is held by the digest of its figures so written, with its length."""
import copy
import hashlib
import json
import math
import tempfile
from pathlib import Path

GOLDEN = Path(__file__).parent / "data" / "char_golden_unbalanced.json"
GOLDEN_BALANCED = Path(__file__).parent / "data" / "char_golden_balanced.json"
SEED = 7
DISTORTION = (1e-4, 1e-3)
RATE = 192000
# the bench as the person leaves it at each prompt of the unbalanced and the balanced procedures
_WIRING = {"shorted": {"IN L": None, "IN R": None}, "loopback": {"IN L": "OUT L", "IN R": "OUT R"},
           "swap": {"IN L": "OUT R", "IN R": "OUT L"}, "polarity": {"IN L": None, "IN R": None},
           "loopback-balanced": {"IN L": "OUT L±", "IN R": "OUT R±"},
           "swap-balanced": {"IN L": "OUT R±", "IN R": "OUT L±"}}
# what changes from one run to the next whatever the code: dates, durations, ids, folders, the clock's own readings
VOLATILE = {"made", "seconds", "at", "created", "id", "runId", "runIds", "path", "file", "folder", "finished", "started",
            "endedAt", "endedWords", "elapsedS", "wallS", "durationS", "took", "when", "savedAt"}

# figures the records gained after the golden files were written: left out, so that the rest is compared figure for figure
# (sharedNoise, 0.61.0: tests/test_shared_input_noise.py holds what it reads, and that a DAC run is handed none of it;
# acquisitions, how many of the run's recordings lost frames: tests/test_single_losses.py)
ADDED = {"sharedNoise", "acquisitions"}


class _Ctx:
    """The job's context as the controller gives it, the person answering at once and rewiring the simulated bench."""

    def __init__(self, qa, fake, make, wiring="unbalanced"):
        self.qa, self.fake, self._make, self.wiring = qa, fake, make, wiring
        self.char_wiring = wiring
        self.should_stop = lambda: False
        self.progress = lambda k, n, msg: None

    def pause(self, text, info):
        step = info["step"]
        if step in _WIRING:
            self.fake.wiring = dict(_WIRING[step])
        return "skip" if step == "polarity" else None

    def set_rate(self, rate):
        ceiling = self.qa.ceiling_dbv
        self.qa.close()
        self.qa = self._make(rate)
        if ceiling is not None:
            self.qa.arm(ceiling, output=self.wiring, channels="LR")


def record(rate=RATE, wiring="unbalanced", check=False):
    """The procedure's record for `wiring` at `rate` (its noise read at every rate) on a fixed simulated unit, at the
    level +16.5 dBV, the polarity left for another time. check (the unbalanced procedure's cabling check, made before its
    readings since 0.52.0): False leaves it out (the check itself stood in for here: the program has no way round it), so
    the record is set beside the one 0.50.0 stored, figure for figure; the balanced procedure's is always made."""
    from app import characterise as CH
    from qa403.analyzer import QA403
    from qa403.fake import FakeAnalyzer
    fake = FakeAnalyzer(realtime=False, distortion=DISTORTION, seed=SEED)

    def make(r):
        qa = QA403(fake, sample_rate=r, settle_s=0.0, relock_s=0.0)
        qa.connect()
        qa.input_wiring = wiring
        return qa
    qa = make(rate)
    qa.arm(16.5, output=wiring, channels="LR")
    ctx = _Ctx(qa, fake, make, wiring)
    was = CH._cabling_check
    if wiring == "unbalanced" and not check:
        CH._cabling_check = lambda job, swapped: None
    try:
        out = CH.run(ctx, steps=["shorted", "loopback", "swap", "polarity"], rates=[rate])
    finally:
        CH._cabling_check = was
    firmware = getattr(ctx.qa, "firmware", None)
    ctx.qa.close()
    return out, firmware


def unbalanced_record(check=False):
    """The unbalanced procedure's record at RATE (as 0.50.0 made it; check True: with today's cabling check before its
    readings, its figures within the simulated noise of those)."""
    return record(RATE, "unbalanced", check)


def dac_result(rec_in, firmware, meas="noise", wiring="unbalanced", dac_rate=None):
    """A DAC run of `meas` (the first simulated DAC through the audio-device route, at the DAC rate dac_rate where given)
    with `wiring` inputs on a fresh simulated unit, captured at RATE, judged against `rec_in` saved for it at RATE: the
    run's whole stored result."""
    import dac.native as N
    from app import characterise as CH
    from app.controller import Controller
    from app.store import Store
    from test_dac_window_pages import dac_checked
    tmp = Path(tempfile.mkdtemp(prefix="char-golden-"))
    import os
    os.environ[N.ENV_DIR] = str(tmp / "native")
    N.reset()
    ctl = Controller(Store(tmp / "d", config_dir=tmp / "c"), demo=True, fake_realtime=False)
    try:
        ctl.new_project("Golden")
        ctl.connect()
        dac = {"source": "Audio device", "checks": "Rate, level and continuity", "acquisitionS": 0.5}
        if dac_rate is not None:
            dac["rate"] = int(dac_rate)
        ctl.patch_settings({"analyzer": {"settle": 0.1}, "noise": {"mains": 50},
                            "path": {"mode": "Balanced" if wiring == "balanced" else "Unbalanced"}, "dac": dac})
        ctl.qa.settle_s = 0.0
        serial = ctl.qa.info.serial if ctl.qa.info else ""
        rec = copy.deepcopy(rec_in)
        for p in (rec.get("parts") or {}).values():
            p["firmware"] = ctl.qa.firmware if firmware is not None else p.get("firmware")
        CH.keep(ctl.store, RATE, wiring, rec, unit=serial)
        info = ctl.hookup_info()
        ctl.confirm_hookup([True] * len(info["checks"]), by="the test", key=info.get("key"))
        dac_checked(ctl)
        job = ctl.run(meas)
        for _ in range(8):
            job = ctl.wait_job(job["id"], 900)
            if job["state"] != "waiting":
                break
            ctl.continue_job(job["id"], by="the test")
        assert job["state"] == "done", job
        rid = job["runIds"][0]
        return ctl.session.run_record(rid)
    finally:
        ctl.shutdown()
        N.reset()


def normal(x, key=None, digest=False):
    """x with what changes from run to run (and what was added since, ADDED) left out, and numbers to nine significant figures (the same code on the
    same seed gives the same figures; the rounding only keeps a last bit of a float's printing out of it); with digest,
    a list longer than 16 items by the digest of its figures so written, with its length."""
    if isinstance(x, dict):
        return {k: normal(v, k, digest) for k, v in sorted(x.items()) if k not in VOLATILE | ADDED}
    if isinstance(x, (list, tuple)):
        got = [normal(v, None, digest) for v in x]
        if digest and len(got) > 16:
            text = json.dumps(got, sort_keys=True, ensure_ascii=False)
            return {"n": len(got), "digest": hashlib.sha256(text.encode("utf-8")).hexdigest()}
        return got
    if isinstance(x, float):
        return float(f"{x:.9g}") if math.isfinite(x) else str(x)
    return x


def _results(run):
    return run.get("results") if isinstance(run, dict) else run


def make_both():
    rec, firmware = unbalanced_record()
    result = dac_result(rec, firmware)
    return {"record": normal(rec), "dac": normal(_results(result))}


def make_more():
    """Level & distortion and Intermodulation of a DAC at 48 kHz (captured at 192 kHz), judged against the unbalanced
    record at 192 kHz (make_both's)."""
    rec, firmware = unbalanced_record()
    return {f"{meas}48": normal(_results(dac_result(rec, firmware, meas, dac_rate=48000)), digest=True)
            for meas in ("thd", "imd")}


def make_balanced():
    """The balanced procedure's record at 192 kHz, and a whole DAC run's Level & distortion at 48 kHz with balanced
    inputs judged against it."""
    rec, firmware = record(RATE, "balanced")
    return {"record": normal(rec, digest=True),
            "thd48": normal(_results(dac_result(rec, firmware, "thd", "balanced", dac_rate=48000)), digest=True)}


if __name__ == "__main__":
    import sys
    what = sys.argv[2] if len(sys.argv) > 2 else "both"
    got = {"both": make_both, "more": make_more, "balanced": make_balanced}[what]()
    Path(sys.argv[1]).write_text(json.dumps(got, indent=1, sort_keys=True, ensure_ascii=False))
    print("written", sys.argv[1])
