"""The claims a kept Level & distortion run makes, as one canonical table: every reading with its bound, interval and
standing, every check's verdict, the grade against the limits and the gaps in each series. Two of them compared say
whether anything a page could show of the run has moved: the frozen fixtures under tests/fixtures/present/ against
what the program makes of them now, and a run made today against the run frozen from 0.6.0's code.

Not a test file: the tests that use it are test_present_claims.py and test_present_contract.py."""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional

HERE = Path(__file__).resolve().parent / "fixtures" / "present"

# the analogue readings of one channel that a page shows or grades (tiles.js T.thd, limits.grade, baseline.against)
ANALOGUE_KEYS = ("level", "volts", "watts", "thd", "thdBound", "thdn", "snr", "sinad", "enob", "gain", "phase", "polarity",
                 "thdEven", "thdOdd", "thdGroup", "thdLevel", "thdnLevel", "noiseLevel", "asym", "rmsWide", "crest",
                 "noSignal", "harmonicsUnread", "harmonicsBeside", "spreadCrowded", "leakageOver", "leakLimited",
                 "snrMeasured", "dynamicRange")
ANALOGUE_TOP = ("overloaded", "toneless", "notOneTone", "noSignal", "band", "weighting", "weightingUser", "notch", "stopped")


def num(v: Any) -> Any:
    """A figure to nine significant digits (float noise never counts as a claim moving); anything else as it is."""
    if isinstance(v, bool) or v is None:
        return v
    if isinstance(v, (int, float)):
        if not math.isfinite(float(v)):
            return str(v)
        return float(f"{float(v):.9g}")
    if isinstance(v, list):
        return [num(x) for x in v]
    if isinstance(v, dict):
        return {k: num(x) for k, x in v.items()}
    return v


def claims(rec: Dict[str, Any]) -> Dict[str, Any]:
    """The claims of a kept run (a run record: results, verdict, own): readings, checks, grade, series gaps."""
    res = rec.get("results") or {}
    out: Dict[str, Any] = {"grade": num(rec.get("verdict")), "ungraded": rec.get("ungraded")}
    if res.get("generic") or res.get("dac"):
        return dict(out, **_dac(res))
    chans = res.get("channels") or {}
    out["readings"] = {c: {k: num(chans[c].get(k)) for k in ANALOGUE_KEYS if k in chans[c]} for c in sorted(chans)}
    out["run"] = {k: num(res.get(k)) for k in ANALOGUE_TOP if k in res}
    out["match"] = num(res.get("match"))
    out["crosstalk"] = num(res.get("crosstalk"))
    out["checks"] = [[c.get("level"), c.get("text")] for c in res.get("checks") or []]
    own = rec.get("own")
    # (the figures each channel stands at; what is said of each channel beside them is new since 0.6.0, and kept apart)
    out["own"] = None if not own else {"channels": {c: num({k: v for k, v in x.items() if k in ("own", "above", "alone")})
                                                    for c, x in (own.get("channels") or {}).items()},
                                       "close": own.get("close"), "same": own.get("same"),
                                       "least": num(own.get("least"))}
    out["series"] = _gaps((res.get("graph") or {}).get("spectrum") or {})
    return out


def _gaps(sp: Dict[str, Any]) -> Dict[str, Any]:
    """Where a spectrum's columns hold nothing, by its own keys (Lmx, Lmn, Lav, Rmx, ...: each channel's loudest,
    quietest and power-mean bin per column): the positions only (a gap moving is a claim moving), and how many columns
    each holds."""
    out = {}
    for k, v in sorted(sp.items()):
        if isinstance(v, list):
            out[k] = {"columns": len(v), "gaps": [i for i, x in enumerate(v) if x is None]}
    return out


def _dac(res: Dict[str, Any]) -> Dict[str, Any]:
    d = res.get("dac") or {}
    readings, checks = [], []
    for p in d.get("results") or []:
        for r in p.get("readings") or []:
            st = r.get("standing") or {}
            readings.append({"procedure": p.get("procedure"), "key": r.get("key"), "channel": r.get("channel"),
                             "value": num(r.get("value")), "unit": r.get("unit"), "bound": r.get("bound"),
                             "interval": num(r.get("interval")), "standing": st.get("word") if st else None,
                             "margin": num(st.get("marginDb")) if st else None, "named": r.get("named"),
                             "reason": r.get("reason")})
        for k in p.get("checks") or []:
            checks.append({"procedure": p.get("procedure"), "name": k.get("name"), "word": k.get("word")})
    series = {}
    for name, v in ((res.get("graph") or {}).get("views") or {}).items():
        for s in v.get("series") or []:
            series[f"{name}|{s.get('key')}"] = {"gaps": [i for i, y in enumerate(s.get("y") or []) if y is None],
                                                "bounds": [b for b in (s.get("bounds") or []) if b]}
    return {"readings": readings, "checks": checks,
            "paths": [{"name": x.get("name"), "word": x.get("word")} for x in d.get("paths") or []],
            "top": [[c.get("level"), c.get("text")] for c in res.get("checks") or []],
            "headline": list(d.get("headline") or []), "channels": num(res.get("channels")),
            "channelBounds": d.get("channelBounds"), "series": series}


def load(name: str) -> Dict[str, Any]:
    return json.loads((HERE / f"{name}.json").read_text(encoding="utf-8"))


def frozen(name: str) -> Dict[str, Any]:
    return json.loads((HERE / f"claims_{name}.json").read_text(encoding="utf-8"))


FIXTURES: List[str] = ["analogue_thd", "analogue_thd_left", "analogue_thd_clipped", "analogue_thd_failed",
                       "analogue_thd_cancelled", "dac_thd", "dac_thd_old_readings", "dac_thd_old_series",
                       "dac_thd_old_records"]


def fixture(name: str) -> Optional[Dict[str, Any]]:
    p = HERE / f"{name}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
