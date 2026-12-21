"""Fixed DAC runs made the same way by any version, so a later version's runs can be set beside those an earlier one
made (tests/data/dac_peak_golden.json, written by the branch's head before the peak was worked out before a signal
plays, from this module): on a fixed simulated analyzer and simulated DAC, a Level & distortion run of a few parts
and a DAC check of a few parts on the audio-device route and on the test-file route with each player, with a saved DAC check's L1 and L2 and without
one, and with a gain declared before the inputs: each run's whole Raw (its plans, every part's record and the
digests of its samples) and its analysed result.

Simulated analyzer and simulated DAC only; nothing is played to the computer's audio devices. What depends on the
computer's clock (the listener's timings on the test-file route, measured with time.monotonic) is left out of what is
compared."""
import hashlib
import json
import math
import re
import tempfile
from pathlib import Path

GOLDEN = Path(__file__).parent / "data" / "dac_peak_golden.json"
FS = 48000
SHARP = "sim-sharp-filter"
PARTS = {"thd": ("t1", "t20", "t60"), "dac": ("left", "right", "t20", "ladder:-6", "ladder:0")}
# a DAC check's figures as the controller hands them (Controller._dac_levels): L1 and L2 of the demo's sharp DAC
LEVELS = {"l1Dbfs": -0.5, "l2V": 1.88, "l2VByChannel": {"L": 1.88, "R": 1.89}, "l2BasisRange": None,
          "gainDbVfs": None, "gainDbVfsByChannel": None, "bitsInUse": None, "leadIn": None}
# timings from the computer's clock (app.dacsource's listener, the analyzer's time since its range changed), different
# on every run
VOLATILE = {"listenS", "onsetS", "rangeS", "recordS", "playerS", "playerAfterS", "system", "pilotAtS", "pilotHeldS",
            "startedAt", "sinceChangeS"}
CASES = (("direct", None, None, "thd"), ("direct", "levels", None, "thd"), ("direct", "levels", -6.0, "thd"),
         ("computer", None, None, "thd"), ("computer", "levels", None, "thd"), ("computer", "levels", -6.0, "thd"),
         ("person", None, None, "thd"), ("person", "levels", None, "thd"),
         ("direct", "levels", None, "dac"), ("computer", "levels", None, "dac"), ("person", None, None, "dac"))


def _settings(route, ext):
    from app import settings as ST
    s = ST.defaults()
    s["dac"].update({"source": "Audio device" if route == "direct" else "Test files", "device": SHARP,
                     "acquisitionS": 0.3, "checks": "Rate, level and continuity", "capture": FS,
                     "player": "I play them" if route == "person" else "This computer"})
    s["noise"]["mains"] = 50
    if ext is not None:
        s["path"]["extL"] = s["path"]["extR"] = float(ext)
    return s


def run(route, levels, ext, folder, plans=None, meas="thd"):
    """One run of `meas`: (the Raw, its settings). plans: the parts to play (by default PARTS of the run's own
    plans)."""
    import dac.native as N
    from app import dacsource as DS
    from app import engine as E
    from dac.run import Plan
    from dac.sim.presets import DEMO_DACS
    from qa403.analyzer import QA403
    from qa403.fake import FakeAnalyzer
    folder = Path(folder)
    s = _settings(route, ext)
    fake = FakeAnalyzer(realtime=False, seed=5)
    qa = QA403(fake, sample_rate=FS, settle_s=0.02, relock_s=0.0)
    qa.connect()
    E.set_bench(qa, s)
    real = DS.plans
    if plans is None:
        def plans(meas, st, **kw):
            by = {p.name: p for p in real(meas, st, **kw)}
            return [Plan(n, by[n].spec, seconds=0.3, ranges="one", pilots=by[n].pilots) for n in PARTS[meas]]
    DS.plans = plans
    try:
        ctx = E.Ctx(qa=qa, settings=s)
        ctx.dac_state_dir = folder / "state"
        ctx.dac_files_dir = folder / "files"
        ctx.dac_levels = dict(LEVELS) if levels else None
        if route != "direct":
            dac = next(make for dev, make in DEMO_DACS if dev.id == SHARP)()
            if route == "computer":
                ctx.dac_player = DS.file_player(s, qa, folder / "copies", sim_dac=dac)
            else:
                player = DS.demo_player(folder / "files", dac, qa=qa)
                ctx.pause = lambda words, details: player(details["number"])
        raw = DS.acquire(ctx, meas)
    finally:
        DS.plans = real
        qa.close()
    return raw, s


def normal(x, key=None):
    """x with what changes from run to run left out, and numbers to nine significant figures; a long list (a graph's
    points, a spectrum) by the digest of its figures so written, with its length."""
    if isinstance(x, dict):
        return {str(k): normal(v, k) for k, v in sorted(x.items(), key=lambda kv: str(kv[0])) if k not in VOLATILE}
    if isinstance(x, (list, tuple)):
        got = [normal(v) for v in x]
        if len(got) > 16:
            text = json.dumps(got, sort_keys=True, ensure_ascii=False)
            return {"n": len(got), "digest": hashlib.sha256(text.encode("utf-8")).hexdigest()}
        return got
    if isinstance(x, float):
        return float(f"{x:.9g}") if math.isfinite(x) else str(x)
    if isinstance(x, str) and "listening began at" in x:
        return re.sub(r"\d+(\.\d+)? s\b", "# s", x)       # a missed play's words carry the same timings
    return x


def whole(raw, s):
    """The Raw and its analysed result, as compared: the meta (plans and every part's record), each array's digest
    and the analysis."""
    import numpy as np
    from app import dacanalyse as DA
    arrays = {k: hashlib.sha256(np.ascontiguousarray(np.asarray(v, dtype=float)).tobytes()).hexdigest()
              for k, v in sorted(raw.arrays.items())}
    meta = json.loads(json.dumps(raw.meta, default=str))
    res = json.loads(json.dumps(DA.analyse(raw, s), default=str))
    return {"meta": normal(meta), "arrays": arrays, "result": normal(res)}


def key(route, levels, ext, meas):
    return f"{meas}|{route}|{levels or 'none'}|{ext if ext is not None else 0}"


def make_all():
    import app.engine  # noqa: F401  (the measurement modules are loaded through the engine, as the program does)
    out = {}
    for route, levels, ext, meas in CASES:
        with tempfile.TemporaryDirectory(prefix="peak-golden-") as tmp:
            raw, s = run(route, levels, ext, tmp, meas=meas)
            out[key(route, levels, ext, meas)] = whole(raw, s)
    return out


if __name__ == "__main__":
    import sys
    got = make_all()
    Path(sys.argv[1]).write_text(json.dumps(got, indent=1, sort_keys=True, ensure_ascii=False))
    print("written", sys.argv[1])
