"""Makes the frozen Level & distortion fixtures beside this file from the program as it stands (run once, from the
repository's root, with a temporary folder: `python tests/fixtures/present/make_fixtures.py <tmp>`). The fixtures are
run records as a project keeps them (results, verdict, settings), with `own` (how the run stands against the
analyzer's own, from a baseline given here) and `ungraded` where the page has them; the claims beside each
(claims_<name>.json) are tests/present_claims.claims of it, frozen with it.

The older saved shapes are made from today's DAC run the way older runs hold it: a headline reading kept only in
`channels` and `channelBounds`, series kept only under their procedures, a part record as a list."""
from __future__ import annotations

import copy
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from app import baseline as BL  # noqa: E402
from app.controller import Controller  # noqa: E402
from app.store import Store  # noqa: E402
from present_claims import HERE, claims, num  # noqa: E402

# the analyzer's own THD+N as a baseline holds it: the left close to what a loopback reads, the right far under it
BASE = {"floors": {"6": {"L": {"flat": -110.0, "a": -112.0}, "R": {"flat": -110.0, "a": -112.0}}},
        "thd": {"L": {"thd": -117.0}, "R": {"thd": -135.0}}, "at": "2026-11-20T10:00:00Z"}


def shrink(v):
    """Floats of a graph to seven significant digits: the fixtures stay small; their claims are frozen from them."""
    if isinstance(v, float):
        return float(f"{v:.7g}")
    if isinstance(v, list):
        return [shrink(x) for x in v]
    if isinstance(v, dict):
        return {k: shrink(x) for k, x in v.items()}
    return v


def kept(c, rid, own_base=None):
    rec = copy.deepcopy(c.session.run_record(rid))
    rec.pop("raw", None)
    rec["results"] = shrink(rec["results"])
    m = rec["meas"]
    rec["own"] = BL.against(m, rec["results"], own_base) if own_base else None
    return rec


def run(c, m, patch=None):
    if patch:
        c.patch_settings(patch)
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the fixture maker")
    j = c.wait_job(c.run(m)["id"], 600)
    assert j["state"] == "done", j
    return c.current[m]


def trimmed(name, rec):
    if name != "analogue_thd" and not name.startswith("dac_"):     # the variants need the readings and the spectrum only
        g = rec["results"].get("graph") or {}
        rec["results"]["graph"] = {k: v for k, v in g.items() if k == "spectrum"}
    return rec


def write(name, rec):
    (HERE / f"{name}.json").write_text(json.dumps(rec, ensure_ascii=False, indent=None, default=str), encoding="utf-8")
    (HERE / f"claims_{name}.json").write_text(json.dumps(claims(rec), ensure_ascii=False, indent=1), encoding="utf-8")


def clipped(tmp: Path, save) -> None:
    """A device with 20 dB of gain on the 0 dBV range: the analyzer's input clips."""
    from qa403.fake import FakeAnalyzer
    c = Controller(Store(tmp / "d", config_dir=tmp / "c"), demo=True, fake_realtime=False,
                   fake_factory=lambda: FakeAnalyzer(wiring={"IN L": "OUT L", "IN R": "OUT R"}, dut_gain_db=20.0))
    try:
        c.new_project("Clipped", {"dut": "device", "device": "A 20 dB stage"})
        c.patch_settings({"analyzer": {"settle": 0.1}, "path": {"mode": "Unbalanced"}})
        c.connect()
        rid = run(c, "thd", {"thd": {"range": 0, "level": -10.0}})
        rec = kept(c, rid)
        assert rec["results"].get("overloaded"), "the input did not clip"
        save("analogue_thd_clipped", rec)
    finally:
        c.shutdown()


def make(tmp: Path) -> dict:
    """Every fixture, made afresh by the program as it stands (the same runs in the same order: the simulation is
    seeded, so the same program makes the same records): {name: record}."""
    made = {}

    def save(name, rec):
        made[name] = trimmed(name, rec)
    c = Controller(Store(tmp / "d", config_dir=tmp / "c"), demo=True, fake_realtime=False)
    try:
        c.new_project("Fixtures", {"dut": "none"})
        c.patch_settings({"analyzer": {"settle": 0.1}})
        c.connect()
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the fixture maker")
        save("analogue_thd", kept(c, run(c, "thd"), BASE))
        save("analogue_thd_left", kept(c, run(c, "thd", {"path": {"chan": "Left"}}), BASE))
        c.patch_settings({"path": {"chan": "Both"}})
        rid = run(c, "thd", {"thd": {"range": "Auto", "level": -10.0}, "limits": {"on": True, "thd": -120.0}})
        save("analogue_thd_failed", kept(c, rid))
        rec = kept(c, rid)
        rec["results"]["stopped"] = "cancelled during the run"          # a run a cancel cut short: no grade
        rec["verdict"] = None
        save("analogue_thd_cancelled", rec)
        c.patch_settings({"limits": {"on": False}})
        clipped(tmp / "clip", save)
        # 0.6.0 had no wait for the input to settle: the run made today is made as that one was, without it
        c.patch_settings({"dac": {"source": "Audio device", "checks": "Rate, level and continuity", "acquisitionS": 0.25,
                                  "settleS": 0}})
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the fixture maker")
        run(c, "dac")
        rec = kept(c, run(c, "thd"))
        save("dac_thd", rec)
        # older shapes of the same run
        old = copy.deepcopy(rec)
        d = old["results"]["dac"]
        old["results"]["graph"] = {}
        for p in d["results"]:
            p["readings"] = [r for r in p["readings"] if r.get("key") not in d.get("headline", [])]
            p["series"] = []
        d["channelBounds"] = {c_: {} for c_ in ("L", "R")}
        save("dac_thd_old_readings", old)
        old = copy.deepcopy(rec)
        old["results"]["graph"] = {}
        save("dac_thd_old_series", old)
        old = copy.deepcopy(rec)
        old["results"]["graph"] = {}
        for p in old["results"]["dac"]["results"]:
            p["series"] = []
            parts = (p.get("record") or {}).get("parts")
            if isinstance(parts, dict):
                p["record"]["parts"] = [dict(v, name=k) for k, v in parts.items()]
        save("dac_thd_old_records", old)
    finally:
        c.shutdown()
    return made


def main(tmp: Path) -> None:
    for name, rec in make(tmp).items():
        write(name, rec)


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp()))
