"""Makes the fixtures of the words guard (tests/test_window_words.py) beside this file, on the simulated analyzer, from
the program as it stands (run from the repository's root: `python tests/fixtures/present/make_words_fixtures.py <tmp>
[wa wc wd ws]`): one run of every measurement page a project of each kind reads, each a run record as a project keeps
it, compressed (words_<store>_<page>.json.gz), its long series thinned to at most KEEP points each (every point of a
parallel series kept alike, so a graph still draws, its cursor reads and its markers stand; nothing of a recording is
kept):

  wa  a simulated power amplifier (20 dB, 8 ohms, some hum) after "Check the analyzer" kept a baseline in loopback:
      every analogue page (Impedance on the impedance jig, in a project of its own)
  wc  a DAC from test files played by this computer's (simulated) player, PCM 48 kHz 24-bit, the analyzer characterised:
      every page a DAC project reads
  wd  the same DAC on the audio-device route (this computer plays the codes to it), PCM 48 kHz 24-bit
  ws  the demo's DSD-capable DAC on the audio-device route, DSD64: every page that has a DSD form (its check fails its
      continuity on the simulator, as it always has: kept so, a failed check, and the pages after it run past it)
  wp  the DAC of wc with its files played by the person ("I play them"): its check and Level & distortion, for their
      prompts alone

Every stop a run makes at the bench (its prompt, as the window is sent it) is kept in words_prompts.json, by store and
page, for the guard to draw: the analyzer's characterisation's on each DAC store, each page's run, the person's own
playing of each file (wp) and a built-in recipe's pauses (wc runs "DAC quick look" whole).

Made by version 0.17.1 as it was built. Nothing plays a sound: the analyzer is simulated, the test files are played by
the simulated player and the audio device is the simulator's."""
from __future__ import annotations

import gzip
import json
import re
import subprocess
import sys
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import app.dacplayer as DP  # noqa: E402


def _refuse(*a, **k):
    raise RuntimeError("the fixtures play through the simulated player only")


DP.AFPLAY = "/usr/bin/false"
DP.subprocess = types.SimpleNamespace(**{k: getattr(subprocess, k) for k in dir(subprocess) if not k.startswith("__")})
DP.subprocess.Popen = _refuse

from app.controller import Controller  # noqa: E402
from app.store import Store  # noqa: E402

# the pages each project reads, in the order they are run
ANALOGUE = ("thd", "noise", "fr", "tvf", "tvl", "xtalk", "wave", "imd", "maxout", "trend", "pop", "gen", "wf", "zout", "cmrr")
DAC = ("dac", "thd", "tvf", "tvl", "xtalk", "noise", "imd", "trend", "nmod", "oob", "lowlevel", "jtest", "pop", "wf")
DSD = ("dac", "thd", "tvf", "tvl", "noise", "imd", "oob", "lowlevel")


PROMPTS: list = []
NOW = {"store": "", "page": ""}


def _through(c, job, timeout=900.0):
    """A job to its end, each stop at the bench answered as a person would (a choice skipped, a reading by hand typed);
    each prompt kept as it was sent."""
    t0 = time.time()
    while True:
        while c.job_info(job["id"])["state"] not in ("waiting", "done", "failed", "cancelled"):
            if time.time() - t0 > timeout:
                c.cancel_job(job["id"])
            time.sleep(0.05)
        j = c.job_info(job["id"])
        if j["state"] != "waiting":
            return j
        p = j.get("prompt") or {}
        PROMPTS.append({"store": NOW["store"], "page": NOW["page"], "prompt": p})
        kw = {"choice": "skip"} if p.get("needs") == "choice" else {"answer": "1"} if p.get("needs") == "answer" else {}
        c.continue_job(job["id"], by="the fixture maker", prompt=p.get("n"), **kw)
        while c.job_info(job["id"])["state"] == "waiting":
            time.sleep(0.05)


KEEP = 600


def _strip(v, k=""):
    if isinstance(v, float):
        return float(f"{v:.7g}")
    if isinstance(v, list):
        if len(v) > KEEP and all(isinstance(x, (int, float)) or x is None for x in v[:50]):
            step = -(-len(v) // KEEP)                   # (a long series thinned by one stride: its parallel series alike)
            return [_strip(x) for x in v[::step]]
        return [_strip(x) for x in v]
    if isinstance(v, dict):
        return {kk: _strip(x, kk) for kk, x in v.items()}
    return v


def _keep(c, store: str, m: str) -> None:
    rid = c.current[m]
    rec = c.session.run_record(rid)
    rec.pop("raw", None)
    rec["own"] = c.results(m).get("own")
    with gzip.open(HERE / f"words_{store}_{m}.json.gz", "wt", encoding="utf-8") as f:
        json.dump(_strip(rec), f, ensure_ascii=False, default=str)


def _run(c, store, m, ok=("done",), keep=True):
    t0 = time.time()
    NOW.update(store=store, page=m)
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the fixture maker")
    j = _through(c, c.run(m))
    print(f"{store} {m}: {j['state']} {time.time() - t0:.0f} s {j.get('error') or ''}", flush=True)
    if keep and j["state"] in ok and c.current.get(m):
        _keep(c, store, m)


def analogue(tmp: Path, store: str) -> None:
    from qa403.dut import OutputStage
    from qa403.fake import FakeAnalyzer
    stage = OutputStage(r_ohm=1.1, l_h=25e-6, load_ohm=8.0)
    box = {"device": False}

    def factory():
        return FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, realtime=False, crosstalk_db_1k=-95.0,
                            **(dict(dut_gain_db=20.0, dut_clip_v=12.0, dut_out=stage, hum=[(60.0, 3e-5), (180.0, 8e-6), (120.0, 2e-6)])
                               if box["device"] else {}))
    c = Controller(Store(tmp / store / "d", config_dir=tmp / store / "c"), demo=True, fake_realtime=False, fake_factory=factory)
    try:
        c.patch_settings({"analyzer": {"settle": 0.1}})
        c.new_project("Analyzer loopback", {"dut": "none"})
        c.connect()
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the fixture maker")
        assert _through(c, c.run_recipe("analyzer"))["state"] == "done"
        c.disconnect()
        box["device"] = True
        c.new_project("Power amplifier", {"dut": "device", "device": "Power amplifier"})
        c.connect()
        c.patch_settings({"session": {"load": 8},
                          "tvf": {"pts": "ISO3", "fft": 8192}, "tvl": {"fft": 8192}, "xtalk": {"fft": 8192},
                          "trend": {"duration": 6.0, "every": 1, "fft": 8192, "signal": "Tone", "level": -20.0},
                          "zout": {"load2": 4, "pts": "ISO3", "fft": 8192},
                          "wf": {"duration": 8.0, "source": "The analyzer"}, "pop": {"duration": 4.0}, "gen": {"duration": 2.0}})
        for m in ANALOGUE:
            _run(c, store, m)
        c.disconnect()
        c.new_project("Loudspeaker", {"dut": "jig"})
        c.patch_settings({"path": {"mode": "Unbalanced"}})
        c.connect()
        _run(c, store, "imp")
    finally:
        c.shutdown()


def _hear_the_person_s_stops(c) -> None:
    """"I play them" on the simulated analyzer: the demo plays each file itself, so the window is never asked; each ask
    is kept here as the window would be sent it (Controller._prompt_of, as a real stop makes it), and the demo then
    plays the file as before. Nothing plays a sound."""
    import app.dacsource as DS
    orig = DS._FileListener.part

    def part(self, plan, entry, sent):
        ask = self.ctx.pause
        if ask is not None and not getattr(ask, "_kept", False):
            def kept(text, info, _ask=ask):
                said = info if isinstance(info, dict) else {}
                words = Controller._spoken(said) if said.get("steps") is not None else text
                PROMPTS.append({"store": NOW["store"], "page": NOW["page"],
                                "prompt": Controller._prompt_of(words, {k: v for k, v in said.items() if k not in ("ownHead", "file")}, 1)})
                return _ask(text, info)
            kept._kept = True
            self.ctx.pause = kept
        return orig(self, plan, entry, sent)
    DS._FileListener.part = part


def dac(tmp: Path, store: str) -> None:
    if store == "wp":
        _hear_the_person_s_stops(None)
    c = Controller(Store(tmp / store / "d", config_dir=tmp / store / "c"), demo=True, fake_realtime=False)
    try:
        c.patch_settings({"analyzer": {"settle": 0.1}})
        c.connect()
        c.qa.settle_s = 0.0
        hk = c.characterisation()["hookup"]
        NOW.update(store=store, page="characterisation")
        j = _through(c, c.characterise(by="the fixture maker", confirm={"key": hk["key"], "checks": [True] * len(hk["checks"])},
                                       steps=["shorted", "loopback", "swap"]))
        assert j["state"] == "done", j
        name = {"wc": "DAC, test files", "wd": "DAC, audio device", "ws": "DSD DAC, audio device", "wp": "DAC, files I play"}[store]
        c.new_project(name, {"dut": "none"})
        src = ({"source": "Test files", "player": "This computer"} if store == "wc"
               else {"source": "Test files", "player": "I play them"} if store == "wp"
               else {"source": "Audio device", "device": "sim-dsd", "format": "DSD"} if store == "ws" else {"source": "Audio device"})
        c.patch_settings({"dac": dict(src, checks="Rate, level and continuity", acquisitionS=0.25),
                          "trend": {"duration": 8.0, "every": 0}, "wf": {"duration": 8.0}, "pop": {"duration": 4.0}})
        for m in (DSD if store == "ws" else ("dac", "thd") if store == "wp" else DAC):
            _run(c, store, m, keep=store != "wp")
            if store == "wp":
                print("wp prompts so far:", len([x for x in PROMPTS if x["store"] == "wp"]), flush=True)
            if store == "ws" and m == "dac":
                # (the simulated DSD converter's own check fails its continuity, as it always has: kept as it is, and the
                # pages after it run past the check's verdict, the maker's alone)
                c._dac_not_checked = lambda *a, **k: None
        if store == "wc":
            # a built-in recipe run whole: its pauses (a step's ask, a reading to type) as the window is sent them
            NOW.update(store=store, page="recipes")
            c.new_project("DAC, a recipe", {"dut": "device", "device": "Sharp-filter DAC"})     # (a recipe is for a device)
            c.patch_settings({"dac": dict(src, checks="Rate, level and continuity", acquisitionS=0.25)})
            c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the fixture maker")
            print("wc recipe:", _through(c, c.run_recipe("dac-quick"))["state"], flush=True)
    finally:
        c.shutdown()


def main() -> None:
    tmp = Path(sys.argv[1])
    for store in sys.argv[2:] or ["wa", "wc", "wd", "ws", "wp"]:
        (analogue if store == "wa" else dac)(tmp, store)
        f = HERE / "words_prompts.json"
        kept = [x for x in (json.loads(f.read_text(encoding="utf-8")) if f.exists() else []) if x["store"] != store]
        # (each kind of stop once: a stop asked again for the next file or step, its numbers aside, is the same words)
        seen, mine = set(), []
        for x in PROMPTS:
            p = x["prompt"]
            k = (x["store"], x["page"], re.sub(r"\d+(?:\.\d+)?", "#", str(p.get("head") or "") + "|" + str(p.get("text") or "")))
            if x["store"] == store and k not in seen:
                seen.add(k)
                mine.append(x)
        f.write_text(json.dumps(kept + mine, ensure_ascii=False, indent=0, default=str) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
