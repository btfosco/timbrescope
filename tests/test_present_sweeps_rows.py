"""The step table's rows, each keyed by its step; the crosstalk points' standing against the analyzer's own as
app/baseline.py gives it; a bound's standing saying what made it a bound; a DAC card's extreme never a bound over a
reading, nor a withheld reading made "not measured" (0.11.0's fix round, items 3 to 5)."""
from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app import present as PR  # noqa: E402
from app import present_sweeps as SW  # noqa: E402
from test_present_sweeps import rec  # noqa: E402


def present(m, res, own=None):
    return PR.present(m, {"results": res, "verdict": None, "runId": "r0001", "own": own})


def fig(p, fid):
    return next(f for f in p["figures"] if f["id"] == fid)


# -- 3: rows keyed by the step -------------------------------------------------------------------------------------------

def test_a_left_out_step_before_the_worst_leaves_the_worst_on_its_own_row_and_its_check_on_its_card():
    r = copy.deepcopy(rec("aw_tvf")["results"])
    steps = r["steps"]
    w = max(range(len(steps)), key=lambda i: steps[i]["L"]["thdn"] if steps[i]["L"] and steps[i]["L"].get("thdn") is not None else -999)
    for c in "LR":
        r["channels"][c]["worstAt"], r["channels"][c]["worstThdn"] = steps[w]["f"], steps[w][c]["thdn"]
    r["missing"] = [{"f": (steps[0]["f"] * steps[1]["f"]) ** 0.5, "dbv": -10.0, "why": "no tone"}]
    r["checks"] = list(r.get("checks") or []) + [{"level": "warn", "id": "sweep.never_settled", "text": "Never settled at the worst step.",
                                                  "reason": "never-settled", "affects": ["thdn"], "at": [steps[w]["f"]], "outcome": "inconclusive"}]
    p = present("tvf", r)
    t = p["steps"]
    rows = fig(p, "worstThdn")["rows"]
    assert rows and all(t["said"][i] == PR._hz(steps[w]["f"]) for i in rows), (rows, [t["said"][i] for i in rows])
    assert t["rows"][1][-1].startswith("left out") and "left out" in t["flags"][1]
    k = next(k for k in p["checks"] if k["id"].startswith("sweep.never_settled"))
    assert "worstThdn" in k["bears"], k["bears"]


def test_a_left_out_step_of_a_falling_level_sweep_and_of_one_set_at_its_output_keeps_its_place_and_its_aim():
    r = copy.deepcopy(rec("aw_tvl")["results"])
    r["steps"] = list(reversed(r["steps"]))                 # a sweep from the top down
    a, b = r["steps"][0], r["steps"][1]
    r["missing"] = [{"dbv": (a["dbv"] + b["dbv"]) / 2, "target": (a["target"] + b["target"]) / 2, "why": "no tone"}]
    p = present("tvl", r)
    t = p["steps"]
    assert "left out" in t["flags"][1], t["flags"][:3]
    assert "aimed at" in t["rows"][1][-1], t["rows"][1]


def test_crosstalk_rows_are_keyed_by_frequency_when_a_direction_lacks_one_the_other_has():
    r = copy.deepcopy(rec("aw_xtalk")["results"])
    X = r["directions"]["RL"]
    gone = X["f"][2]
    for k in ("f", "db", "floor", "bound", "driven", "dp"):
        if isinstance(X.get(k), list):
            del X[k][2]
    r["missing"] = [{"f": gone, "driven": "R", "why": "no tone"}]
    p = present("xtalk", r)
    t = p["steps"]
    lr = r["directions"]["LR"]
    i3 = next(i for i, a in enumerate(t["axis"]) if a is not None and abs(a - lr["f"][3]) < 1e-6)
    rl_col = next(j for j, h in enumerate(t["head"]) if h == "Crosstalk" and j > 1)
    want = X["db"][2] if X["db"][2] is not None else X["bound"][2]
    assert abs(SW_num(t["rows"][i3][rl_col]) - want) < 1.0, (t["rows"][i3], want)
    i2 = next(i for i, a in enumerate(t["axis"]) if a is not None and abs(a - gone) < 1e-6)
    assert "R→L left out" in t["rows"][i2][-1], t["rows"][i2]


def SW_num(s):
    import re
    m = re.search(r"[−-]?\d+(?:\.\d+)?", str(s))
    return float(m.group(0).replace("−", "-"))


# -- 4: the loopback standing is the baseline's --------------------------------------------------------------------------

def _xt_one(f, db):
    """A crosstalk result of the same reading each way at the frequencies f."""
    d = {"f": list(f), "db": list(db), "floor": [-150.0] * len(f), "bound": [None] * len(f), "driven": [0.0] * len(f),
         "dp": [1] * len(f), "at1k": None, "at10k": None, "at20k": None, "unheard": [], "lone": [], "hum": [], "mainsOther": []}
    w = max(range(len(f)), key=lambda i: db[i])
    d["worst"] = {"hz": f[w], "db": db[w], "bound": False, "dp": 1}
    return {"directions": {"LR": copy.deepcopy(d), "RL": copy.deepcopy(d)}, "level": -10.0}


def _own(res, own_f, own_db, own_bound=None):
    from app import baseline as BL
    base = {"crosstalkCurve": {d: {"f": list(own_f), "db": list(own_db), "bound": list(own_bound or [None] * len(own_f))} for d in ("LR", "RL")}}
    return BL.against("xtalk", res, base)


def test_a_point_just_three_times_clear_of_the_analyzer_stands_as_the_baseline_says_on_its_card_and_its_row():
    res = _xt_one([100.0, 1000.0, 10000.0], [-120.0, -90.46, -120.0])
    own = _own(res, [100.0, 1000.0, 10000.0], [-130.0, -100.004, -130.0])
    p = present("xtalk", res, own)
    w = fig(p, "worst")["per"]["L→R"]
    assert w["standing"] == "measured" and "9.6 dB above" in w["why"], w
    t = p["steps"]
    row = next(r for r, a in zip(t["rows"], t["axis"]) if a == 1000.0)
    assert "+9.6 dB" in row and "limited" not in row[-1], row


def test_a_point_under_one_db_clear_is_said_as_the_baseline_shows_it():
    res = _xt_one([100.0, 1000.0, 10000.0], [-120.0, -99.0, -120.0])
    own = _own(res, [100.0, 1000.0, 10000.0], [-130.0, -99.96, -130.0])
    w = fig(present("xtalk", res, own), "worst")["per"]["L→R"]
    assert w["standing"] == "limited by the analyzer" and "can't be told" in w["why"], w
    assert w["own"]["margin"] == 0.9, w["own"]


def test_a_bound_far_off_on_the_analyzer_s_curve_leaves_a_point_between_counted_own_readings_judged():
    res = _xt_one([20.0, 500.0, 2000.0, 10000.0], [-120.0, -95.0, -95.0, -120.0])
    res["directions"]["LR"]["at1k"] = res["directions"]["RL"]["at1k"] = {"hz": 1000.0, "db": -95.0, "floor": None, "dp": 1}
    own = _own(res, [20.0, 500.0, 2000.0, 10000.0], [None, -100.0, -100.0, -130.0], [-140.0, None, None, None])
    c = fig(present("xtalk", res, own), "at1k")["per"]["L→R"]
    assert c["standing"] == "limited by the analyzer", c


def test_no_analyzer_figure_is_given_where_its_curve_was_never_characterised():
    res = _xt_one([100.0, 1000.0, 10000.0], [-120.0, -96.0, -95.0])          # its worst at 10 kHz
    own = _own(res, [100.0, 1000.0, 3000.0], [-130.0, -100.0, -100.0])        # characterised up to 3 kHz
    p = present("xtalk", res, own)
    t = p["steps"]
    row = next(r for r, a in zip(t["rows"], t["axis"]) if a == 10000.0)
    own_col = t["head"].index("Analyzer's loopback")
    assert row[own_col] == "—", row
    w = fig(p, "worst")["per"]["L→R"]
    assert w.get("own") is None or w["own"].get("value") is None, w


# -- 5: a bound's standing says what made it a bound -----------------------------------------------------------------------

@pytest.mark.parametrize("mark,standing,word", [
    ({"hz": 1000.0, "db": None, "floor": -100.4, "bound": True, "hum": True}, "a bound", "hum"),
    ({"hz": 1000.0, "db": None, "floor": -100.4, "bound": True, "mixed": True}, "a bound", "steps either side"),
    ({"hz": 1000.0, "db": -110.0, "floor": None, "bound": True}, "a bound", "uncounted"),
    ({"hz": 1000.0, "db": None, "floor": -130.6, "bound": True, "mixed": False}, "below the noise", "noise"),
])
def test_a_crosstalk_bound_stands_as_its_reason_says(mark, standing, word):
    c = SW._xt_cell(mark, None, "LR", [1000.0], [])
    assert c["standing"] == standing and word in c["why"], c


def _dac_tvf_with(fn):
    r = copy.deepcopy(rec("dc_tvf"))
    for p in r["results"]["dac"]["results"]:
        for x in p["readings"]:
            fn(x)
    return r["results"]


def test_a_dac_card_s_extreme_is_a_reading_never_a_bound_beyond_it():
    def bump(x):
        if str(x.get("key") or "").startswith("response:20") and x.get("channel") == "L":
            x.update(value=-40.0, bound="<")
    p = present("tvf", _dac_tvf_with(bump))
    c = fig(p, "responseDeparture")["per"]["L"]
    assert not c.get("bound") and "40" not in c["text"], c


def test_a_dac_card_whose_readings_were_all_withheld_says_withheld():
    def withhold(x):
        if str(x.get("key") or "").startswith("thdn:") and x.get("channel") == "R":
            x.update(value=None, reason="withheld: a splice in its record")
    p = present("tvf", _dac_tvf_with(withhold))
    worst = [f for f in p["figures"] if f["id"].startswith("worstThdn:")]
    assert worst and all(f["per"]["R"]["standing"] == "withheld" for f in worst), [f["per"]["R"] for f in worst]


def test_a_withheld_step_s_note_gives_its_reason_never_the_standing_twice():
    for reason, said in (("withheld: a slip in the stream was found in the record of xt:20:L; xt:20:R (7.3)",
                          "withheld: a dropout in its record"),
                         ("withheld: a splice in its record", "withheld: a splice in its record")):
        done = []

        def withhold(x, reason=reason, done=done):     # at one step only: a note every row shares is said above
            if str(x.get("key") or "").startswith("thdn:") and x.get("channel") == "R" and not done:
                done.append(x.update(value=None, reason=reason))
        p = present("tvf", _dac_tvf_with(withhold))
        notes = " | ".join(str(row[-1]) for row in p["steps"]["rows"]) + " | " + " ".join(map(str, p["steps"].get("said") or []))
        assert "withheld: withheld" not in notes and said in notes, notes
