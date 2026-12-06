"""A sweep's checks as its page says them (0.11.0's fix round, item 6): a clean run never warned of checks not made; a
warning that names a direction, or no figure at all, never dropped into "Measured cleanly"; a failed check's notice
states the fault, never the check's name; a sweep whose every step overloaded the input says so; a stop during the
noise floor, after every step, never called a stop before the last step."""
from __future__ import annotations

import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app import engine as E  # noqa: E402
from app import present as PR  # noqa: E402
from test_present_sweeps import rec  # noqa: E402


def present(m, res, own=None):
    return PR.present(m, {"results": res, "verdict": None, "runId": "r0001", "own": own})


def test_a_clean_analogue_sweep_is_never_warned_of_checks_not_made():
    for name in ("aw_tvf", "aw_tvl", "aw_xtalk"):
        r = copy.deepcopy(rec(name)["results"])
        r["checks"] = []
        p = present(r.get("meas") or name.split("_")[1], r)
        line = p["line"]
        assert "No checks made" not in line["head"] and "nothing was checked" not in line.get("text", ""), (name, line)
        if not p["notices"]:
            assert line["level"] == "ok", (name, line)


def _xt(checks):
    r = copy.deepcopy(rec("aw_xtalk")["results"])
    r["checks"] = checks
    return r


def test_a_crosstalk_warning_on_one_direction_or_on_no_figure_is_never_measured_cleanly():
    straddled = {"level": "warn", "id": "xtalk.limit_straddled", "text": "The limit lies between L→R's bound and its reading.",
                 "reason": "bound-straddles-limit", "affects": ["worst:L→R"], "outcome": "inconclusive"}
    p = present("xtalk", _xt([straddled]))
    k = p["checks"][0]
    assert "worst" in k["bears"] and k["material"], k
    assert p["line"]["head"] != "Measured cleanly", p["line"]
    lost = {"level": "warn", "id": "outside.blocks_lost", "text": "Two blocks of the outside source were lost.",
            "reason": "blocks-lost", "affects": [], "outcome": "inconclusive"}
    p = present("xtalk", _xt([lost]))
    assert p["checks"][0]["material"] and p["line"]["head"] != "Measured cleanly", p["line"]


def test_a_failed_gate_check_s_notice_states_the_fault_not_the_check_s_name():
    late = {"level": "bad", "id": "xtalk.late", "text": "L→R's response came 0.2 s after the sweep's gate: not read.",
            "reason": "too-late", "affects": ["worst:L→R"], "outcome": "failed",
            "at": list(rec("aw_xtalk")["results"]["directions"]["LR"]["f"])}
    p = present("xtalk", _xt([late]))
    bad = [n for n in p["notices"] if n["level"] == "bad"]
    assert bad and not bad[0]["text"].startswith("Response inside the sweep's gate"), bad
    assert "late" in bad[0]["text"].lower(), bad


def test_a_sweep_whose_every_step_overloaded_says_so():
    r = copy.deepcopy(rec("aw_tvf")["results"])
    for st in r["steps"]:
        st["overloaded"] = True
    p = present("tvf", r)
    best = next(f for f in p["figures"] if f["id"] == "bestThdn")
    assert all("overloaded" in (c or {}).get("why", "") for c in best["per"].values()), best["per"]
    assert p["line"]["head"] != "Measured cleanly", p["line"]


def test_a_stop_in_the_noise_floor_is_not_a_stop_before_the_last_step():
    assert E.FLOOR_CANCELLED == PR.FLOOR_CANCELLED                   # (the presentation keeps the engine's words)
    r = copy.deepcopy(rec("aw_tvf")["results"])
    r["stopped"] = E.FLOOR_CANCELLED
    r["checks"] = [{"level": "warn", "id": "sweep.stopped", "text": E.stopped_check(E.FLOOR_CANCELLED), "reason": "floor-stopped",
                    "affects": ["*"]}]
    p = present("tvf", r)
    words = " ".join([p["line"]["head"], p["line"].get("text", "")] + [k.get("tip", "") + " " + k.get("cell", "") for k in p["checks"]]
                     + [str((f["per"].get("LR") or {}).get("why")) for f in p["figures"] if f["id"] == "steps"])
    assert "before its last step" not in words and "stopped early" not in words and "before its end" not in words, words
    assert "floor" in words, words


def test_the_checks_line_counts_the_rows_its_table_shows():
    """One rule for the count, on every page: each row of the checks table once, by the result its row shows (said in
    the line's hover): never a row's members, never its cells."""
    from test_present_sweeps import NEW, OLD
    for name in NEW + OLD:
        r = rec(name)
        p = PR.present(r["meas"], {"results": r["results"], "verdict": None, "runId": "r0001", "own": None})
        t = p["checkTable"]
        rows = t["run"] + t["tone"]
        assert sum(t["counts"].values()) == len(rows), (name, t["counts"], len(rows))
        assert t["failedCount"] == sum(1 for x in rows if x["label"] == "failed"), name
    js = (Path(__file__).resolve().parents[1] / "app" / "ui" / "js" / "present.js").read_text(encoding="utf-8")
    assert "Each row of the checks below counted once, by the result its row shows" in js
