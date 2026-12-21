"""A fixed simulated unit's characterisation and a DAC run judged against it, made the same way by any version, so a
later version's figures can be set beside those an earlier one saved (tests/data/char_golden_unbalanced.json, written
by version 0.50.0 from this module): the unbalanced procedure's record, and the whole result of a DAC run read with
unbalanced inputs against that record.

Simulated analyzer and simulated DAC only; nothing is played to the computer's audio devices. Whatever depends on the
clock (when a part was made, how long it took, ids and paths) is left out of what is compared."""
import copy
import json
import math
import tempfile
from pathlib import Path

GOLDEN = Path(__file__).parent / "data" / "char_golden_unbalanced.json"
SEED = 7
DISTORTION = (1e-4, 1e-3)
RATE = 192000
# the bench as the person leaves it at each prompt of the unbalanced procedure
_WIRING = {"shorted": {"IN L": None, "IN R": None}, "loopback": {"IN L": "OUT L", "IN R": "OUT R"},
           "swap": {"IN L": "OUT R", "IN R": "OUT L"}, "polarity": {"IN L": None, "IN R": None}}
# what changes from one run to the next whatever the code: dates, durations, ids, folders, the clock's own readings
VOLATILE = {"made", "seconds", "at", "created", "id", "runId", "runIds", "path", "file", "folder", "finished", "started",
            "endedAt", "endedWords", "elapsedS", "wallS", "durationS", "took", "when", "savedAt"}


class _Ctx:
    """The job's context as the controller gives it, the person answering at once and rewiring the simulated bench."""

    def __init__(self, qa, fake, make):
        self.qa, self.fake, self._make = qa, fake, make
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
            self.qa.arm(ceiling, output="unbalanced", channels="LR")


def unbalanced_record():
    """The unbalanced procedure's record at RATE (its noise read at every rate) on a fixed simulated unit, at the
    level +16.5 dBV, the polarity left for another time."""
    from app import characterise as CH
    from qa403.analyzer import QA403
    from qa403.fake import FakeAnalyzer
    fake = FakeAnalyzer(realtime=False, distortion=DISTORTION, seed=SEED)

    def make(rate):
        qa = QA403(fake, sample_rate=rate, settle_s=0.0, relock_s=0.0)
        qa.connect()
        qa.input_wiring = "unbalanced"
        return qa
    qa = make(RATE)
    qa.arm(16.5, output="unbalanced", channels="LR")
    ctx = _Ctx(qa, fake, make)
    out = CH.run(ctx, steps=["shorted", "loopback", "swap", "polarity"], rates=[RATE])
    firmware = getattr(ctx.qa, "firmware", None)
    ctx.qa.close()
    return out, firmware


def dac_result(record, firmware):
    """A DAC run (Noise & hum, the first simulated DAC through the audio-device route) with unbalanced inputs on a
    fresh simulated unit, judged against `record` saved for it: the run's whole stored result."""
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
        ctl.patch_settings({"analyzer": {"settle": 0.1}, "noise": {"mains": 50}, "path": {"mode": "Unbalanced"},
                            "dac": {"source": "Audio device", "checks": "Rate, level and continuity",
                                    "acquisitionS": 0.5}})
        ctl.qa.settle_s = 0.0
        serial = ctl.qa.info.serial if ctl.qa.info else ""
        rec = copy.deepcopy(record)
        for p in (rec.get("parts") or {}).values():
            p["firmware"] = ctl.qa.firmware if firmware is not None else p.get("firmware")
        CH.keep(ctl.store, RATE, "unbalanced", rec, unit=serial)
        info = ctl.hookup_info()
        ctl.confirm_hookup([True] * len(info["checks"]), by="the test", key=info.get("key"))
        dac_checked(ctl)
        job = ctl.run("noise")
        for _ in range(8):
            job = ctl.wait_job(job["id"], 600)
            if job["state"] != "waiting":
                break
            ctl.continue_job(job["id"], by="the test")
        assert job["state"] == "done", job
        rid = job["runIds"][0]
        return ctl.session.run_record(rid)
    finally:
        ctl.shutdown()
        N.reset()


def normal(x, key=None):
    """x with what changes from run to run left out, and numbers to nine significant figures (the same code on the
    same seed gives the same figures; the rounding only keeps a last bit of a float's printing out of it)."""
    if isinstance(x, dict):
        return {k: normal(v, k) for k, v in sorted(x.items()) if k not in VOLATILE}
    if isinstance(x, (list, tuple)):
        return [normal(v) for v in x]
    if isinstance(x, float):
        return float(f"{x:.9g}") if math.isfinite(x) else str(x)
    return x


def make_both():
    record, firmware = unbalanced_record()
    result = dac_result(record, firmware)
    return {"record": normal(record), "dac": normal(result.get("results") if isinstance(result, dict) else result)}


if __name__ == "__main__":
    import sys
    got = make_both()
    Path(sys.argv[1]).write_text(json.dumps(got, indent=1, sort_keys=True, ensure_ascii=False))
    print("written", sys.argv[1])
